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


def load_config() -> dict:
    cfg = dict(DEFAULTS)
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
    markers: list[tuple[str, str, str]] = field(default_factory=list)  # (kind, date, decider)

    def body(self, cfg: dict) -> str:
        """표시를 뺀 결정 본문. 본문이 바뀌었는지 비교할 때 쓴다."""
        return normalize(strip_markers(self.text, cfg))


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
    return re.compile(
        r"\((?P<kind>" + kinds + r") (?P<date>\d{4}-\d{2}-\d{2}) \[(?P<decider>" + deciders + r")\][^)]*\)"
    )


def strip_markers(text: str, cfg: dict) -> str:
    return marker_re(cfg).sub("", text)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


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
                (m["kind"], m["date"], m["decider"]) for m in m_re.finditer(current.text)
            ]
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
                excluded = any(title.startswith(h) for h in cfg["non_decision_headings"])
            continue
        if re.match(r"^[-*] ", line):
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
    kind: str  # added | reversed | corrected | edited | removed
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
        if normalize(o.text) == normalize(d.text):
            continue
        new_markers = d.markers[len(o.markers):] if d.markers[: len(o.markers)] == o.markers else d.markers
        kinds = {k for k, _, _ in new_markers}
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


def run_check(args) -> int:
    cfg = load_config()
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
    base_all, _ = decisions_at(cfg, base)
    changes = diff_decisions(base_all, head_all, cfg)
    problems += change_problems(changes, cfg)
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


KIND_LABEL = {"added": "추가", "reversed": "번복", "corrected": "정정", "edited": "표시 없는 수정", "removed": "삭제"}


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
            k, date, who = c.new.markers[-1]
            label = f"{KIND_LABEL[c.kind]} ({date}, {who})"
        else:
            label = KIND_LABEL[c.kind]
        lines.append(f"| `{c.id}` | {label} | {d.decider} | {text} |")
    return "\n".join(lines)


def run_trace(args) -> int:
    cfg = load_config()
    path, _, line = args.location.rpartition(":")
    if not path or not line.isdigit():
        raise SystemExit("위치는 `파일:줄` 형식입니다. 예: backend/src/Foo.java:42")
    blame = git("blame", "--porcelain", "-L", f"{line},{line}", "--", path)
    sha = blame.split()[0]
    msg = commit_message(sha)
    ids = sorted(decision_trailers(msg))
    found, _ = decisions_at(cfg, "WORKTREE")
    out = {
        "location": args.location,
        "commit": sha,
        "subject": msg.splitlines()[0] if msg else "",
        "decisions": [
            {"id": i, "path": found[i].path, "line": found[i].line, "decider": found[i].decider,
             "text": summary_of(found[i], cfg)} if i in found else {"id": i, "missing": True}
            for i in ids
        ],
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print(f"{args.location} ← {sha[:7]} {out['subject']}")
        if not ids:
            print("  Decision: 트레일러 없음")
        for d in out["decisions"]:
            if d.get("missing"):
                print(f"  {d['id']}: notes.md에서 찾지 못함")
            else:
                print(f"  {d['id']} [{d['decider']}] {d['path']}:{d['line']} {d['text']}")
    return 0


def report(problems: list[Problem], changes: list[Change], commits: list[str], args) -> None:
    rules = {
        "commit-req": "모든 커밋에 요구사항 ID",
        "decision-format": "모든 결정 항목에 결정 ID와 주체",
        "decision-id": "결정 ID 형식·중복",
        "commit-decision": "결정 항목을 바꾼 커밋에 Decision: 트레일러",
        "reversal": "번복·정정 표시와 번복 권한",
    }
    lines = [f"# 추적성 검사: 커밋 {len(commits)}건, 결정 변경 {len(changes)}건", "", "| 규칙 | 결과 |", "| --- | --- |"]
    for rule, label in rules.items():
        n = sum(1 for p in problems if p.rule == rule)
        lines.append(f"| {label} | {'통과' if n == 0 else f'실패 {n}건'} |")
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
    t.add_argument("location", help="파일:줄")
    t.add_argument("--json", action="store_true")
    t.set_defaults(func=run_trace)

    lint = sub.add_parser("lint", help="작업 트리 notes.md 형식 검사")
    lint.set_defaults(func=run_lint)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
