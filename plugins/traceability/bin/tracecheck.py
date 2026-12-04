#!/usr/bin/env python3
"""tracecheck: Why-What 추적성 검사 도구 (표준 라이브러리만 사용).

결정 기록(notes.md)과 커밋 메시지 사이의 연결을 검사한다.

  check          PR 범위(base..head)의 모든 규칙 검사 (CI용)
  check-commit   커밋 하나 검사 (Claude Code 훅용)
  decisions      범위 안에서 추가·변경·번복된 결정 목록 (PR 본문, 번복 확인용)
  trace          코드 위치(파일:줄) → 커밋 → Decision ID → notes.md 결정 항목
  lint           현재 작업 트리의 notes.md 형식만 검사

설정은 저장소 루트의 `.traceability.json`에서 읽고, 없으면 DEFAULTS를 쓴다.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field

DEFAULTS = {
    # 결정 기록 파일 위치. `**`는 0개 이상의 디렉터리, `*`는 한 단계 이름.
    "notes_glob": "docs/prompts/**/notes.md",
    # 커밋마다 있어야 하는 요구사항 ID 패턴. 빈 문자열이면 검사하지 않는다.
    "req_pattern": r"REQ-\d{3}",
    # REQ 검사에서 빼는 커밋 제목 패턴 (예: 머지·되돌리기).
    "commit_exempt_pattern": r"^(Merge |Revert \")",
    # 결정 주체 표기. 첫 번째 값이 "사람" 주체로, 에이전트가 번복할 수 없다.
    "deciders": ["사용자", "에이전트"],
    # 이 문자열로 시작하는 제목 아래의 글머리표는 결정 항목이 아니다.
    "non_decision_headings": ["요약", "남은 일", "메모", "참고"],
    # 결정 문장을 바꿀 때 붙이는 표시. 번복=뜻이 바뀜, 정정=표현만 바뀜.
    "reversal_marker": "번복",
    "correction_marker": "정정",
    # [사용자] 결정을 번복할 때 표시 안에 있어야 하는 승인 근거. 링크나 메시지 id처럼 다시 찾아갈 수 있는 것만 받는다
    # (`승인: 없음`·`승인: 구두`는 근거가 아니다). 다른 플랫폼의 id 형식은 저장소 설정에서 더한다.
    "approval_pattern": r"(https?://[^\s)]+|cmsg_\w{8,})",
    # 결정 항목 안에서 그 결정이 적용된 코드 위치를 적는 표지. 예: `위치: Inquiry#canTransitTo`
    "location_label": "위치",
    # notes-updated 규칙: 코드를 바꾼 PR은 결정 기록 파일도 하나 이상 바꿔야 한다. false면 검사하지 않는다.
    "require_notes": True,
    # notes-updated 규칙에서 "코드"로 치지 않는 경로(문서·설정·CI). 이것만 바꾼 PR은 notes.md 없이 통과한다.
    "non_code_globs": ["docs/**", "**/*.md", "**/*.txt", ".github/**", ".claude/**", "**/.gitignore", "**/.gitattributes"],
}

CONFIG_FILE = ".traceability.json"


# ---------------------------------------------------------------- git helpers


def git(*args: str, check: bool = True) -> str:
    proc = subprocess.run(
        ["git", *args], capture_output=True, text=True, encoding="utf-8"
    )
    if check and proc.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} 실패: {proc.stderr.strip()}")
    return proc.stdout


def file_at(rev: str, path: str) -> str | None:
    proc = subprocess.run(
        ["git", "show", f"{rev}:{path}"], capture_output=True, text=True, encoding="utf-8"
    )
    return proc.stdout if proc.returncode == 0 else None


def files_at(rev: str) -> list[str]:
    if rev == "WORKTREE":
        out = git("ls-files", "--cached", "--others", "--exclude-standard")
    else:
        out = git("ls-tree", "-r", "--name-only", rev)
    return [line for line in out.splitlines() if line]


def read_rev(rev: str, path: str) -> str | None:
    if rev == "WORKTREE":
        try:
            with open(path, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return None
    return file_at(rev, path)


# ---------------------------------------------------------------- config


def load_config(rev: str = "WORKTREE") -> dict:
    """설정은 검사하는 커밋(`check`는 --head)의 `.traceability.json`에서 읽는다. 없으면 작업 트리, 그다음 기본값."""
    cfg = dict(DEFAULTS)
    raw = read_rev(rev, CONFIG_FILE) if rev != "WORKTREE" else None
    if raw is None:
        raw = read_rev("WORKTREE", CONFIG_FILE)
    if raw:
        cfg.update(json.loads(raw))
    return cfg


def glob_to_regex(glob: str) -> re.Pattern:
    out, i = "", 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif glob.startswith("**", i):
            out += ".*"
            i += 2
        elif glob[i] == "*":
            out += "[^/]*"
            i += 1
        else:
            out += re.escape(glob[i])
            i += 1
    return re.compile(out + r"\Z")


def notes_files(cfg: dict, rev: str) -> list[str]:
    pat = glob_to_regex(cfg["notes_glob"])
    return sorted(p for p in files_at(rev) if pat.match(p))


# ---------------------------------------------------------------- notes parser


@dataclass
class Decision:
    id: str
    decider: str
    text: str
    path: str
    line: int
    markers: list[tuple[str, str, str, str]] = field(default_factory=list)  # (kind, date, decider, 표시 전체)
    locations: list[str] = field(default_factory=list)  # `위치:`에 적은 코드 위치

    def body(self, cfg: dict) -> str:
        """표시·`위치:` 줄을 뺀 결정 본문. 본문이 바뀌었는지 비교할 때 쓴다."""
        return normalize(strip_markers(strip_locations(self.text, cfg), cfg))


@dataclass
class Problem:
    rule: str
    where: str
    message: str

    def __str__(self) -> str:
        return f"[{self.rule}] {self.where}: {self.message}"


def slug_of(path: str) -> str:
    parts = path.split("/")
    return parts[-2] if len(parts) >= 2 else ""


def decision_re(cfg: dict) -> re.Pattern:
    deciders = "|".join(re.escape(d) for d in cfg["deciders"])
    return re.compile(
        r"^[-*] \*\*(?P<id>D-[A-Za-z0-9._-]+?-\d{2,3})\*\* \[(?P<decider>" + deciders + r")\]\s*"
    )


def marker_re(cfg: dict) -> re.Pattern:
    kinds = f"{re.escape(cfg['reversal_marker'])}|{re.escape(cfg['correction_marker'])}"
    deciders = "|".join(re.escape(d) for d in cfg["deciders"])
    # 까닭 안의 괄호(예: "구분(5일째 상한)")에서 표시가 끝난 것으로 읽지 않도록 두 겹까지 짝 맞춘 괄호를 허용한다.
    nested = r"\((?:[^()]|\([^()]*\))*\)"
    return re.compile(
        r"\((?P<kind>" + kinds + r") (?P<date>\d{4}-\d{2}-\d{2}) \[(?P<decider>" + deciders + r")\]"
        r"(?:[^()]|" + nested + r")*\)"
    )


def strip_markers(text: str, cfg: dict) -> str:
    return marker_re(cfg).sub("", text)


def strip_locations(text: str, cfg: dict) -> str:
    """`  - 위치: …` 하위 항목 줄을 뺀다. 위치는 결정의 뜻이 아니라 코드와 잇는 색인이라,
    붙이거나 고쳐도 결정 수정(트레일러·번복 표시 대상)으로 보지 않는다."""
    label = re.escape(cfg.get("location_label", "위치"))
    return re.sub(r"(?m)^[ \t]+(?:[-*+]|\d+[.)])[ \t]+" + label + r"\s*[:：].*(?:\n|$)", "", text)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def parse_locations(text: str, cfg: dict) -> list[str]:
    """`위치: A#m, path/B.java` → ["A#m", "path/B.java"]."""
    out: list[str] = []
    label = re.escape(cfg.get("location_label", "위치"))
    for m in re.finditer(label + r"\s*[:：]\s*([^\n]+)", text):
        for tok in re.split(r"[,·]\s*|\s+", m.group(1)):
            tok = tok.strip("`'\"()[].;")
            if tok and re.search(r"[A-Za-z]", tok):
                out.append(tok)
    return out


def parse_notes(content: str, path: str, cfg: dict) -> tuple[list[Decision], list[Problem]]:
    decisions: list[Decision] = []
    problems: list[Problem] = []
    excluded = False
    in_fence = False
    current: Decision | None = None
    d_re, m_re = decision_re(cfg), marker_re(cfg)
    expected_slug = slug_of(path)

    def close():
        nonlocal current
        if current is not None:
            current.markers = [
                (m["kind"], m["date"], m["decider"], m.group(0)) for m in m_re.finditer(current.text)
            ]
            current.locations = parse_locations(current.text, cfg)
            decisions.append(current)
            current = None

    for no, line in enumerate(content.splitlines(), start=1):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            close()
            continue
        if in_fence:
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            close()
            level, title = len(heading.group(1)), heading.group(2).strip()
            if level == 1:
                excluded = False
            else:
                excluded = any(re.match(re.escape(h) + r"(?=$|[\s(:·,])", title) for h in cfg["non_decision_headings"])
            continue
        if re.match(r"^(?:[-*+]|\d+[.)]) ", line):
            close()
            if excluded:
                continue
            m = d_re.match(line)
            if not m:
                problems.append(
                    Problem(
                        "decision-format",
                        f"{path}:{no}",
                        "결정 항목에 결정 ID와 주체가 없습니다. "
                        f"형식: `- **D-{expected_slug or '<slug>'}-01** [{cfg['deciders'][0]}] 결정 내용`",
                    )
                )
                continue
            current = Decision(m["id"], m["decider"], line, path, no)
            slug = re.match(r"D-(.+)-\d{2,3}$", m["id"]).group(1)
            if expected_slug and slug != expected_slug:
                problems.append(
                    Problem(
                        "decision-id",
                        f"{path}:{no}",
                        f"`{m['id']}`의 이름 부분은 폴더 이름 `{expected_slug}`와 같아야 합니다.",
                    )
                )
            continue
        if current is not None:
            if line.strip() == "" or line.startswith((" ", "\t")):
                current.text += "\n" + line
            else:
                close()
    close()
    return decisions, problems


def decisions_at(cfg: dict, rev: str, paths: list[str] | None = None) -> tuple[dict[str, Decision], list[Problem]]:
    result: dict[str, Decision] = {}
    problems: list[Problem] = []
    for path in paths if paths is not None else notes_files(cfg, rev):
        content = read_rev(rev, path)
        if content is None:
            continue
        ds, ps = parse_notes(content, path, cfg)
        problems += ps
        for d in ds:
            if d.id in result:
                other = result[d.id]
                problems.append(
                    Problem("decision-id", f"{path}:{d.line}", f"`{d.id}`가 {other.path}:{other.line}에도 있습니다.")
                )
            else:
                result[d.id] = d
    return result, problems


# ---------------------------------------------------------------- change model


@dataclass
class Change:
    kind: str  # added | reversed | corrected | edited | removed | marker-edited
    new: Decision | None
    old: Decision | None

    @property
    def id(self) -> str:
        return (self.new or self.old).id


def diff_decisions(old: dict[str, Decision], new: dict[str, Decision], cfg: dict) -> list[Change]:
    changes: list[Change] = []
    for did, d in new.items():
        o = old.get(did)
        if o is None:
            changes.append(Change("added", d, None))
            continue
        if normalize(strip_locations(o.text, cfg)) == normalize(strip_locations(d.text, cfg)):
            continue
        if d.markers[: len(o.markers)] != o.markers:
            # 지난 번복·정정 표시를 고치거나 지웠다. 지난 표시의 승인으로 새 수정을 덮을 수 없게 따로 잡는다.
            changes.append(Change("marker-edited", d, o))
            continue
        new_markers = d.markers[len(o.markers):]
        kinds = {m[0] for m in new_markers}
        if cfg["reversal_marker"] in kinds:
            changes.append(Change("reversed", d, o))
        elif cfg["correction_marker"] in kinds:
            changes.append(Change("corrected", d, o))
        else:
            changes.append(Change("edited", d, o))
    for did, o in old.items():
        if did not in new:
            changes.append(Change("removed", None, o))
    return changes


def change_problems(changes: list[Change], cfg: dict, where_prefix: str = "") -> list[Problem]:
    human = cfg["deciders"][0]
    problems: list[Problem] = []
    for c in changes:
        if c.kind == "removed":
            problems.append(
                Problem("reversal", f"{where_prefix}{c.old.path}:{c.old.line}",
                        f"`{c.id}`가 삭제됐습니다. 결정은 지우지 말고 `({cfg['reversal_marker']} YYYY-MM-DD [주체] 이유)`를 붙여 고칩니다.")
            )
        elif c.kind == "marker-edited":
            problems.append(
                Problem("reversal", f"{where_prefix}{c.new.path}:{c.new.line}",
                        f"`{c.id}`의 지난 번복·정정 표시가 바뀌었거나 지워졌습니다. 지난 표시는 그대로 두고, 새로 바꾼 것은 새 표시를 덧붙입니다.")
            )
        elif c.kind == "edited":
            problems.append(
                Problem("reversal", f"{where_prefix}{c.new.path}:{c.new.line}",
                        f"`{c.id}`의 내용이 바뀌었는데 `({cfg['reversal_marker']} …)` 또는 `({cfg['correction_marker']} …)` 표시가 없습니다.")
            )
        elif c.kind in ("reversed", "corrected") and c.old.decider == human:
            last = c.new.markers[-1]
            if c.kind == "reversed" and last[2] != human:
                problems.append(
                    Problem("reversal", f"{where_prefix}{c.new.path}:{c.new.line}",
                            f"`{c.id}`는 [{human}] 결정이라 [{human}]만 번복할 수 있습니다.")
                )
            elif c.kind == "reversed" and cfg.get("approval_pattern") and not re.search(cfg["approval_pattern"], last[3]):
                problems.append(
                    Problem("reversal", f"{where_prefix}{c.new.path}:{c.new.line}",
                            f"`{c.id}`의 [{human}] 번복 표시에 승인 근거(승인 메시지·결정 카드 링크)가 없습니다. "
                            f"예: `({cfg['reversal_marker']} YYYY-MM-DD [{human}] 까닭, 승인: <링크>)`")
                )
        if c.new is not None and c.old is not None and c.old.decider == human and c.new.decider != human:
            problems.append(
                Problem("reversal", f"{where_prefix}{c.new.path}:{c.new.line}",
                        f"`{c.id}`의 결정 주체를 [{human}]에서 바꿀 수 없습니다.")
            )
    return problems


# ---------------------------------------------------------------- commits


def decision_trailers(message: str) -> set[str]:
    ids: set[str] = set()
    for m in re.finditer(r"^Decision:\s*(.+)$", message, flags=re.MULTILINE):
        ids.update(x for x in re.split(r"[,\s]+", m.group(1)) if x)
    return ids


def commit_list(base: str, head: str) -> list[str]:
    out = git("rev-list", "--reverse", "--no-merges", f"{base}..{head}")
    return [c for c in out.splitlines() if c]


def commit_message(sha: str) -> str:
    return git("log", "-1", "--format=%B", sha)


def changed_notes(cfg: dict, sha: str) -> list[str]:
    pat = glob_to_regex(cfg["notes_glob"])
    out = git("diff-tree", "--no-commit-id", "--name-only", "-r", "--root", sha)
    return [p for p in out.splitlines() if pat.match(p)]


def parent_of(sha: str) -> str | None:
    out = git("rev-list", "--parents", "-n", "1", sha).split()
    return out[1] if len(out) > 1 else None


def check_commit(cfg: dict, sha: str) -> tuple[list[Problem], list[Change]]:
    problems: list[Problem] = []
    msg = commit_message(sha)
    subject = msg.splitlines()[0] if msg else ""
    short = sha[:7]
    where = f"커밋 {short} \"{subject[:60]}\""
    if cfg.get("req_pattern") and not re.match(cfg["commit_exempt_pattern"], subject):
        if not re.search(cfg["req_pattern"], msg):
            problems.append(Problem("commit-req", where, f"요구사항 ID(`{cfg['req_pattern']}`)가 없습니다."))
    paths = changed_notes(cfg, sha)
    if not paths:
        return problems, []
    parent = parent_of(sha)
    old, _ = decisions_at(cfg, parent, paths) if parent else ({}, [])
    new, _ = decisions_at(cfg, sha, paths)
    changes = diff_decisions(old, new, cfg)
    trailers = decision_trailers(msg)
    missing = sorted(c.id for c in changes if c.id not in trailers)
    if missing:
        problems.append(
            Problem("commit-decision", where,
                    "결정 항목을 추가·수정했지만 `Decision:` 트레일러에 없는 ID: " + ", ".join(missing))
        )
    return problems, changes


# ---------------------------------------------------------------- commands


def merge_base(base: str, head: str) -> str:
    return git("merge-base", base, head).strip()


def notes_updated_problems(cfg: dict, base: str, head: str, skipped: bool) -> list[Problem]:
    """코드 파일을 바꿨는데 결정 기록 파일은 하나도 안 바꾼 PR을 잡는다(과제 1 계획의 CI 검사).
    오타 수정처럼 결정이 없는 PR은 예외 라벨(Action `skip-label`) → `--skip-notes-check`로 넘긴다."""
    if skipped:
        return []
    non_code = [glob_to_regex(g) for g in cfg.get("non_code_globs", [])]
    out = git("diff", "--name-only", f"{base}..{head}")
    code = [p for p in out.splitlines() if p and not any(r.match(p) for r in non_code)]
    if not code:
        return []
    shown = ", ".join(code[:3]) + (f" 외 {len(code) - 3}개" if len(code) > 3 else "")
    return [Problem("notes-updated", f"{base[:7]}..{head}",
                    f"코드 파일({shown})을 바꿨지만 결정 기록(`{cfg['notes_glob']}`)이 하나도 바뀌지 않았습니다. "
                    "결정을 기록하거나, 결정이 없는 변경이면 예외 라벨을 붙이세요.")]


def run_check(args) -> int:
    cfg = load_config(args.head)
    base = merge_base(args.base, args.head)
    problems: list[Problem] = []
    commits = commit_list(base, args.head)
    for sha in commits:
        ps, _ = check_commit(cfg, sha)
        problems += ps
    # 브랜치 전체 기준: 형식·중복·번복 규칙
    head_all, fmt = decisions_at(cfg, args.head)
    touched = set()
    for sha in commits:
        touched.update(changed_notes(cfg, sha))
    if args.scope == "all":
        problems += fmt
    else:
        problems += [p for p in fmt if p.where.split(":")[0] in touched or p.rule == "decision-id"]
    if cfg.get("require_notes") and not touched:
        problems += notes_updated_problems(cfg, base, args.head, getattr(args, "skip_notes_check", False))
    base_all, _ = decisions_at(cfg, base)
    changes = diff_decisions(base_all, head_all, cfg)
    problems += change_problems(changes, cfg)
    # 트레일러에 적은 ID는 head의 notes.md에 있어야 한다(오타·없는 결정 방지).
    for sha in commits:
        unknown = sorted(i for i in decision_trailers(commit_message(sha)) if i not in head_all)
        if unknown:
            problems.append(Problem("commit-decision", f"커밋 {sha[:7]}",
                                    "`Decision:` 트레일러의 ID가 notes.md에 없습니다: " + ", ".join(unknown)))
    report(problems, changes, commits, args)
    return 1 if problems and not args.warn_only else 0


def run_check_commit(args) -> int:
    cfg = load_config()
    problems, changes = check_commit(cfg, args.rev)
    problems += change_problems(changes, cfg)
    sha = git("rev-parse", args.rev).strip()
    paths = changed_notes(cfg, sha)
    if paths:
        _, fmt = decisions_at(cfg, sha, paths)
        problems += fmt
    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


def run_lint(args) -> int:
    cfg = load_config()
    _, problems = decisions_at(cfg, "WORKTREE")
    for p in problems:
        print(p)
    if not problems:
        print("notes.md 형식 문제 없음")
    return 1 if problems else 0


KIND_LABEL = {"added": "추가", "reversed": "번복", "corrected": "정정", "edited": "표시 없는 수정", "removed": "삭제", "marker-edited": "지난 표시 수정"}


def run_decisions(args) -> int:
    cfg = load_config()
    base = merge_base(args.base, args.head)
    old, _ = decisions_at(cfg, base)
    new, _ = decisions_at(cfg, args.head)
    changes = diff_decisions(old, new, cfg)
    if args.json:
        print(json.dumps([
            {
                "id": c.id,
                "kind": c.kind,
                "decider": (c.new or c.old).decider,
                "old": normalize(c.old.text) if c.old else None,
                "new": normalize(c.new.text) if c.new else None,
                "path": (c.new or c.old).path,
                "line": (c.new or c.old).line,
            }
            for c in changes
        ], ensure_ascii=False, indent=1))
        return 0
    print(decisions_markdown(changes, cfg))
    return 0


def summary_of(d: Decision, cfg: dict) -> str:
    first = d.text.splitlines()[0]
    first = decision_re(cfg).sub("", first)
    return normalize(strip_markers(first, cfg))


def decisions_markdown(changes: list[Change], cfg: dict) -> str:
    if not changes:
        return "## 결정\n\n이 PR에서 추가·변경된 결정 없음"
    lines = ["## 결정", "", "| ID | 구분 | 주체 | 내용 |", "| --- | --- | --- | --- |"]
    for c in sorted(changes, key=lambda c: c.id):
        d = c.new or c.old
        text = summary_of(d, cfg).replace("|", "\\|")
        if c.kind in ("reversed", "corrected"):
            _, date, who, _ = c.new.markers[-1]
            label = f"{KIND_LABEL[c.kind]} ({date}, {who})"
        else:
            label = KIND_LABEL[c.kind]
        lines.append(f"| `{c.id}` | {label} | {d.decider} | {text} |")
    return "\n".join(lines)


CONTROL_WORDS = {"if", "for", "while", "switch", "catch", "return", "new", "else", "try", "synchronized", "do",
                 "throw", "case", "await", "yield"}
JAVA_DECL_RE = re.compile(
    r"^(?:(?:public|private|protected|static|final|abstract|synchronized|default|native)\s+)*"
    r"(?:<[^>]+>\s+)?([\w<>\[\],.?]+)\s+(\w+)\s*\("
)


def indent_level(raw: str) -> int:
    ws = raw[: len(raw) - len(raw.lstrip())]
    return ws.count("\t") + ws.count(" ") // 4


def enclosing_method(lines: list[str], idx: int) -> str | None:
    """idx(0부터) 줄을 감싸는 메서드·함수 이름을 위로 거슬러 찾는다(Java·JS·Python 휴리스틱)."""
    for i in range(min(idx, len(lines) - 1), -1, -1):
        raw = lines[i]
        text = raw.strip()
        if not text or text.startswith(("//", "*", "/*", "@", "#")):
            continue
        m = re.match(r"(?:async\s+)?def\s+(\w+)|(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+(\w+)", text)
        if m:
            return m.group(1) or m.group(2)
        m = re.match(r"(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:\(|\w+\s*=>)", text)
        if m:
            return m.group(1)
        # 물은 줄이 선언 줄 자체여도 그 메서드로 본다(호출 줄은 JAVA_DECL_RE의 "타입 이름(" 모양에 맞지 않는다).
        if indent_level(raw) > 2:
            continue
        m = JAVA_DECL_RE.match(text)
        if m and m.group(1) not in CONTROL_WORDS and m.group(2) not in CONTROL_WORDS and "=" not in text.split("(")[0]:
            return m.group(2)
    return None


def location_match(loc: str, path: str, method: str | None) -> int:
    """2 = 파일·메서드 일치, 1 = 파일 일치(위치에 메서드 없음), 0 = 불일치."""
    stem = os.path.splitext(os.path.basename(path))[0]
    target, _, meth = loc.partition("#")
    if "/" in target or "." in target:
        file_ok = path.endswith(target) or os.path.splitext(path)[0].endswith(target)
    else:
        file_ok = target == stem
    if not file_ok:
        return 0
    if not meth:
        return 1
    return 2 if method and meth.rstrip("()") == method else 0


PR_SUBJECT_RE = re.compile(r"\(#(\d+)\)\s*$")


def pr_head(number: str) -> str | None:
    """PR의 원래 브랜치 head. 로컬에 없으면 origin의 refs/pull/N/head를 받아 온다."""
    for ref in (f"refs/pull/{number}/head", f"refs/traceability/pull/{number}"):
        out = git("rev-parse", "--verify", "-q", ref + "^{commit}", check=False).strip()
        if out:
            return out
    git("fetch", "-q", "origin", f"+refs/pull/{number}/head:refs/traceability/pull/{number}", check=False)
    out = git("rev-parse", "--verify", "-q", f"refs/traceability/pull/{number}^{{commit}}", check=False).strip()
    return out or None


def pr_origin_commit(sha: str, path: str, orig_line: int) -> tuple[str, str] | None:
    """squash 커밋 sha의 orig_line 줄을 PR 원래 커밋들 안에서 다시 blame한다. (커밋, PR 번호) 또는 None."""
    msg = commit_message(sha)
    m = PR_SUBJECT_RE.search(msg.splitlines()[0] if msg else "")
    if not m:
        return None
    head = pr_head(m.group(1))
    parent = parent_of(sha)
    if not head or not parent:
        return None
    s_lines = (file_at(sha, path) or "").splitlines()
    h_lines = (file_at(head, path) or "").splitlines()
    if not (0 < orig_line <= len(s_lines)) or not h_lines:
        return None
    text = s_lines[orig_line - 1]
    if orig_line <= len(h_lines) and h_lines[orig_line - 1] == text:
        n = orig_line
    else:
        same = [i + 1 for i, t in enumerate(h_lines) if t == text]
        if not same:
            return None
        n = min(same, key=lambda i: abs(i - orig_line))
    base = git("merge-base", parent, head, check=False).strip()
    if not base:
        return None
    out = git("blame", "-w", "-M", "-C", "--porcelain", "-L", f"{n},{n}", f"{base}..{head}", "--", path, check=False)
    if not out or "\nboundary" in out:
        return None
    return out.split()[0], m.group(1)


CODE_EXTS = {".java", ".kt", ".js", ".jsx", ".ts", ".tsx", ".py", ".go", ".cs", ".swift"}
TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
STOP_WORDS = {
    # Java·JS·Python
    "public", "private", "protected", "static", "final", "void", "return", "class", "record", "interface", "enum",
    "this", "super", "null", "true", "false", "new", "throw", "throws", "override", "import", "package", "const",
    "function", "async", "await", "string", "long", "integer", "boolean", "double", "float", "list", "optional",
    "bigdecimal", "localdate", "localdatetime", "instant", "transactional", "else", "while", "catch", "self", "none",
    "value", "values", "builder", "build", "test", "assert", "equals", "orelse", "orelsethrow", "stream", "collect",
    # SQL
    "create", "table", "alter", "index", "unique", "primary", "foreign", "references", "default", "comment",
    "varchar", "char", "bigint", "decimal", "datetime", "timestamp", "text", "select", "from", "where", "insert",
    "into", "update", "delete", "join", "group", "order", "limit", "engine", "charset", "constraint", "current",
}


def norm_token(tok: str) -> str:
    if tok.isupper() and len(tok) >= 3:  # 상수(REVIEW, OWNER_CANCEL)는 변수 review와 구분한다
        return tok.replace("_", "")
    t = re.sub(r"^(get|set|is|has)(?=[A-Z])", "", tok)
    return t.replace("_", "").lower()


def line_tokens(text: str) -> set[str]:
    """코드 한 줄·결정 본문에서 비교할 식별자. get/set 접두와 밑줄을 지워 trustScore·trust_score·getTrustScore를 같게 본다."""
    out = set()
    for tok in TOKEN_RE.findall(text):
        t = norm_token(tok)
        if (len(t) >= 4 or t.isupper()) and t.lower() not in STOP_WORDS:
            out.add(t)
    return out


def decision_tokens(d: Decision, cfg: dict) -> set[str]:
    text = decision_re(cfg).sub("", strip_markers(strip_locations(d.text, cfg), cfg))
    return line_tokens(text)


def trace_one(location: str, cfg: dict, found: dict[str, Decision]) -> dict:
    path, _, line = location.rpartition(":")
    if not path or not line.isdigit():
        raise SystemExit("위치는 `파일:줄` 형식입니다. 예: backend/src/Foo.java:42")
    blame = git("blame", "-w", "-M", "-C", "--porcelain", "-L", f"{line},{line}", "--", path)
    header = blame.split()
    sha, orig_line = header[0], int(header[1])
    fm = re.search(r"^filename (.+)$", blame, flags=re.MULTILINE)
    orig_path = fm.group(1) if fm else path
    msg = commit_message(sha)
    origin = pr_origin_commit(sha, orig_path, orig_line)
    source, source_msg, via = sha, msg, "커밋"
    if origin:
        o_msg = commit_message(origin[0])
        if decision_trailers(o_msg):
            source, source_msg, via = origin[0], o_msg, f"PR #{origin[1]}의 원래 커밋"
    trailer_ids = decision_trailers(source_msg)
    lines = (read_rev("WORKTREE", path) or "").splitlines()
    idx = int(line) - 1
    code = lines[idx].strip() if 0 <= idx < len(lines) else ""
    method = enclosing_method(lines, idx) if os.path.splitext(path)[1] in CODE_EXTS else None
    on_decl = bool(method and re.search(r"\b" + re.escape(method) + r"\s*\(", code)) and enclosing_method(lines[: idx + 1], idx) == method \
        and not code.rstrip().endswith(";")

    def score(d: Decision) -> int:
        return max((location_match(loc, path, method) for loc in d.locations), default=0)

    # 후보: 그 줄을 쓴 커밋의 트레일러 + `위치:`가 메서드까지 맞는 결정 + 같은 notes.md에서 이 줄과 식별자가 2개 이상 겹치는 결정
    ids = set(trailer_ids) | {i for i, d in found.items() if score(d) == 2}
    notes_of = {found[i].path for i in ids if i in found}
    pool = [d for d in found.values() if d.path in notes_of]
    toks = {d.id: decision_tokens(d, cfg) for d in pool}
    # 같은 notes.md의 절반 넘는 결정에 나오는 말(도메인 공통어)은 근거로 치지 않는다.
    common = {t for t in set().union(*toks.values()) if sum(t in v for v in toks.values()) * 2 > len(pool)} if pool else set()
    # 그 파일의 3줄 이상에 나오는 말(memberId, review처럼 메서드 전체의 문맥)은 이 줄만의 근거로 치지 않는다.
    context = {t for t in line_tokens(code) if sum(t in line_tokens(l) for l in lines) >= 3}
    code_toks = line_tokens(code) - common - context
    shared = {i: sorted(code_toks & v) for i, v in toks.items()}
    ids |= {i for i, w in shared.items() if len(w) >= 2}
    rows = []
    for i in ids:
        d = found.get(i)
        if d is None:
            rows.append({"id": i, "missing": True, "match": -1, "in_commit": True, "evidence": [], "decl": False})
            continue
        m = score(d)
        body = normalize(decision_re(cfg).sub("", strip_markers(strip_locations(d.text, cfg), cfg)))
        rows.append({"id": i, "path": d.path, "line": d.line, "decider": d.decider, "text": summary_of(d, cfg),
                     "body": body, "locations": d.locations, "match": m, "in_commit": i in trailer_ids,
                     "evidence": shared.get(i, []), "decl": on_decl and m == 2})
    rows.sort(key=lambda r: (-(bool(r["evidence"]) or r["decl"]), -len(r["evidence"]), -(r["match"] == 2),
                             -r["in_commit"], -r["match"], r["id"]))
    return {"location": location, "code": code, "commit": sha, "subject": msg.splitlines()[0] if msg else "",
            "source_commit": source, "source": via, "method": method, "decisions": rows}


def evidence_label(r: dict) -> str:
    where = {2: "위치 일치(메서드)", 1: "같은 파일(클래스 단위 위치)"}.get(r["match"], "커밋 후보" if r["in_commit"] else "본문 일치")
    if r["evidence"]:
        return f"{where}, 줄 근거: {', '.join(r['evidence'])}"
    if r["decl"]:
        return f"{where}, 줄 근거: 메서드 선언 줄"
    return f"{where}, 줄 근거 없음"


def run_trace(args) -> int:
    cfg = load_config()
    found, _ = decisions_at(cfg, "WORKTREE")
    results = [trace_one(loc, cfg, found) for loc in args.locations]
    if args.json:
        print(json.dumps(results if len(results) > 1 else results[0], ensure_ascii=False, indent=1))
        return 0
    print("후보는 순서일 뿐이다. \"줄 근거\"는 그 줄의 식별자·값이 결정 본문에 나오는지다.")
    print("줄 근거가 있는 후보를 먼저 보고, 모든 후보가 \"줄 근거 없음\"이면 그 줄만의 결정이 없는지(\"결정 없음\") 먼저 검토한다.")
    for out in results:
        rows = out["decisions"]
        print()
        print(f"## {out['location']} ({out['method'] or '메서드 모름'}) ← {out['commit'][:7]} {out['subject']}")
        print(f"   코드: {out['code']}")
        if out["source_commit"] != out["commit"]:
            print(f"   {out['source']}: {out['source_commit'][:7]}")
        if not rows:
            print("   Decision: 트레일러 없음, `위치:`·본문이 맞는 결정 없음 → 결정 없음")
        for r in rows:
            if r.get("missing"):
                print(f"   - {r['id']}: notes.md에서 찾지 못함")
                continue
            print(f"   - [{evidence_label(r)}] {r['id']} [{r['decider']}] {r['path']}:{r['line']}")
            print(f"     {r['body']}")
    return 0


def report(problems: list[Problem], changes: list[Change], commits: list[str], args) -> None:
    rules = {
        "commit-req": "모든 커밋에 요구사항 ID",
        "decision-format": "모든 결정 항목에 결정 ID와 주체",
        "decision-id": "결정 ID 형식·중복",
        "commit-decision": "결정 항목을 바꾼 커밋에 Decision: 트레일러",
        "reversal": "번복·정정 표시와 번복 권한",
        "notes-updated": "코드를 바꾼 PR은 결정 기록도 갱신",
    }
    lines = [f"# 추적성 검사: 커밋 {len(commits)}건, 결정 변경 {len(changes)}건", "", "| 규칙 | 결과 |", "| --- | --- |"]
    for rule, label in rules.items():
        n = sum(1 for p in problems if p.rule == rule)
        result = "통과" if n == 0 else f"실패 {n}건"
        if rule == "notes-updated" and getattr(args, "skip_notes_check", False):
            result = "건너뜀(예외 라벨)"
        lines.append(f"| {label} | {result} |")
    if problems:
        lines += ["", "## 실패 항목", ""] + [f"- {p}" for p in problems]
    lines += ["", decisions_markdown(changes, load_config())]
    text = "\n".join(lines)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    if os.environ.get("GITHUB_ACTIONS"):
        for p in problems:
            loc = p.where.split(":")
            if len(loc) == 2 and loc[1].isdigit():
                print(f"::error file={loc[0]},line={loc[1]}::{p.message}")
            else:
                print(f"::error::{p}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tracecheck", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="PR 범위 검사")
    c.add_argument("--base", default="origin/develop")
    c.add_argument("--head", default="HEAD")
    c.add_argument("--scope", choices=["changed", "all"], default="changed",
                   help="형식 검사 대상: 이 범위에서 바뀐 notes.md만(기본) 또는 전체")
    c.add_argument("--warn-only", action="store_true", help="실패해도 종료 코드 0")
    c.add_argument("--skip-notes-check", action="store_true",
                   help="notes-updated 규칙을 건너뛴다(결정이 없는 PR의 예외 라벨용)")
    c.set_defaults(func=run_check)

    cc = sub.add_parser("check-commit", help="커밋 하나 검사")
    cc.add_argument("rev", nargs="?", default="HEAD")
    cc.set_defaults(func=run_check_commit)

    d = sub.add_parser("decisions", help="범위 안의 결정 변경 목록")
    d.add_argument("--base", default="origin/develop")
    d.add_argument("--head", default="HEAD")
    d.add_argument("--json", action="store_true")
    d.set_defaults(func=run_decisions)

    t = sub.add_parser("trace", help="코드 위치에서 결정 찾기")
    t.add_argument("locations", nargs="+", metavar="파일:줄", help="여러 개를 한 번에 줄 수 있다")
    t.add_argument("--json", action="store_true")
    t.set_defaults(func=run_trace)

    lint = sub.add_parser("lint", help="작업 트리 notes.md 형식 검사")
    lint.set_defaults(func=run_lint)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
