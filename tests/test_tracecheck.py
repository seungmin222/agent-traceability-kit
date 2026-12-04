"""tracecheck 테스트: 임시 git 저장소를 만들어 실제 커밋으로 검사한다.

실행: python3 -m unittest discover -s tests
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "plugins", "traceability", "bin"))

import tracecheck  # noqa: E402

NOTES = "docs/prompts/feat/rental-cancel/notes.md"


def notes(*items: str, extra: str = "") -> str:
    body = "\n".join(items)
    return textwrap.dedent(
        f"""\
        # feat/rental-cancel 결정 기록 (REQ-018)

        ## 요약
        - 요약 줄은 결정 항목이 아니다.

        ## 취소 규칙
        {{body}}
        {extra}
        ## 남은 일
        - 후속 테스트
        """
    ).replace("{body}", body)


class Repo:
    def __init__(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = self.dir.name
        self.git("init", "-q", "-b", "develop")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.commit({"README.md": "x\n"}, "chore: 초기 (REQ-000)")
        self.git("switch", "-q", "-c", "feat/rental-cancel")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.path, check=True, capture_output=True, text=True).stdout

    def commit(self, files: dict, message: str):
        for rel, content in files.items():
            full = os.path.join(self.path, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(content)
            self.git("add", rel)
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD").strip()

    def run(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.path)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = tracecheck.main(list(argv))
        finally:
            os.chdir(cwd)
        return code, out.getvalue() + err.getvalue()

    def close(self):
        self.dir.cleanup()


D1 = "- **D-rental-cancel-01** [사용자] 결제 전 취소는 수수료가 없다. 왜: 정책 표."
D2 = "- **D-rental-cancel-02** [에이전트] 취소 사유는 code point로 센다."


class ParseTest(unittest.TestCase):
    cfg = tracecheck.DEFAULTS

    def test_decisions_and_excluded_sections(self):
        ds, ps = tracecheck.parse_notes(notes(D1, D2), NOTES, self.cfg)
        self.assertEqual([d.id for d in ds], ["D-rental-cancel-01", "D-rental-cancel-02"])
        self.assertEqual(ds[0].decider, "사용자")
        self.assertEqual(ps, [])

    def test_untagged_item_is_reported(self):
        _, ps = tracecheck.parse_notes(notes(D1, "- ID 없는 결정"), NOTES, self.cfg)
        self.assertEqual([p.rule for p in ps], ["decision-format"])
        self.assertIn(":8", ps[0].where)

    def test_sub_bullets_belong_to_decision(self):
        ds, ps = tracecheck.parse_notes(notes(D1 + "\n  - 세부 내용"), NOTES, self.cfg)
        self.assertEqual(ps, [])
        self.assertIn("세부 내용", ds[0].text)

    def test_slug_must_match_folder(self):
        _, ps = tracecheck.parse_notes(notes("- **D-other-01** [사용자] x"), NOTES, self.cfg)
        self.assertEqual([p.rule for p in ps], ["decision-id"])

    def test_code_fence_ignored(self):
        _, ps = tracecheck.parse_notes(notes(D1, extra="```\n- 예시\n```\n"), NOTES, self.cfg)
        self.assertEqual(ps, [])

    def test_numbered_and_plus_bullets_are_checked(self):
        _, ps = tracecheck.parse_notes(notes(D1, "1. 번호 목록 결정", "+ 더하기 글머리 결정"), NOTES, self.cfg)
        self.assertEqual([p.rule for p in ps], ["decision-format", "decision-format"])

    def test_heading_must_be_excluded_word_not_prefix(self):
        _, ps = tracecheck.parse_notes(notes(D1, extra="## 참고한 정책\n- 연체료 2배\n## 참고 (링크)\n- 링크\n"), NOTES, self.cfg)
        self.assertEqual([p.rule for p in ps], ["decision-format"])
        self.assertIn("연체료", notes(D1, extra="## 참고한 정책\n- 연체료 2배\n").splitlines()[int(ps[0].where.rsplit(":", 1)[1]) - 1])

    def test_locations(self):
        d = D1 + "\n  - 위치: `CancelService#cancel`, rental/Fee.java · RefundPolicy"
        ds, _ = tracecheck.parse_notes(notes(d), NOTES, self.cfg)
        self.assertEqual(ds[0].locations, ["CancelService#cancel", "rental/Fee.java", "RefundPolicy"])

    def test_enclosing_method(self):
        src = ["public class A {", "\tpublic void cancel(Long id,", "\t\t\tString why) {",
               "\t\tif (x) {", "\t\t\tfoo(bar);", "\t\t}", "\t}", "\tprivate static int fee() {", "\t\treturn calc(1);", "\t}"]
        self.assertEqual(tracecheck.enclosing_method(src, 4), "cancel")
        self.assertEqual(tracecheck.enclosing_method(src, 8), "fee")
        self.assertEqual(tracecheck.enclosing_method(src, 1), "cancel")  # 선언 줄 자체
        self.assertEqual(tracecheck.enclosing_method(src, 7), "fee")  # 아래 메서드 선언 줄
        self.assertEqual(tracecheck.enclosing_method(["class A {", "\tvoid a() {", "\t\tservice.run(x);"], 2), "a")
        self.assertEqual(tracecheck.enclosing_method(["export function useX() {", "  return go(1);"], 1), "useX")

    def test_glob(self):
        r = tracecheck.glob_to_regex("docs/prompts/**/notes.md")
        self.assertTrue(r.match("docs/prompts/feat/a/notes.md"))
        self.assertTrue(r.match("docs/prompts/notes.md"))
        self.assertFalse(r.match("docs/other/notes.md"))

    def test_trailers(self):
        msg = "feat: x (REQ-001)\n\nbody\n\nDecision: D-a-01, D-a-02\nDecision: D-b-01\n"
        self.assertEqual(tracecheck.decision_trailers(msg), {"D-a-01", "D-a-02", "D-b-01"})


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()

    def tearDown(self):
        self.repo.close()

    def check(self):
        return self.repo.run("check", "--base", "develop")

    def test_pass(self):
        self.repo.commit({NOTES: notes(D1)}, "docs(rental): 취소 결정 (REQ-018)\n\nDecision: D-rental-cancel-01")
        self.repo.commit({"a.java": "x"}, "feat(rental): 취소 구현 (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("`D-rental-cancel-01` | 추가", out)

    def test_missing_req(self):
        self.repo.commit({"a.java": "x"}, "feat: REQ 없음")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("[commit-req]", out)

    def test_exempt_merge_subject(self):
        self.repo.commit({"a.java": "x"}, 'Revert "something"')
        code, out = self.repo.run("check", "--base", "develop", "--skip-notes-check")
        self.assertEqual(code, 0, out)

    def test_missing_trailer(self):
        self.repo.commit({NOTES: notes(D1)}, "docs: 결정 (REQ-018)")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("[commit-decision]", out)
        self.assertIn("D-rental-cancel-01", out)

    def test_untagged_decision(self):
        self.repo.commit({NOTES: notes("- 태그 없음")}, "docs: 결정 (REQ-018)")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("[decision-format]", out)

    def test_edit_without_marker_fails(self):
        self.repo.commit({NOTES: notes(D1)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01")
        self.repo.git("switch", "-q", "develop")
        self.repo.git("merge", "-q", "--ff-only", "feat/rental-cancel")
        self.repo.git("switch", "-q", "-c", "feat/next")
        changed = D1.replace("수수료가 없다", "수수료 10%")
        self.repo.commit({NOTES: notes(changed)}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("[reversal]", out)

    def test_adding_location_is_not_an_edit(self):
        # 머지된 결정에 나중에 `위치:`만 붙이면 트레일러·번복 표시 없이 통과한다.
        self.repo.commit({NOTES: notes(D1, D2)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01, D-rental-cancel-02")
        self.repo.git("switch", "-q", "develop")
        self.repo.git("merge", "-q", "--ff-only", "feat/rental-cancel")
        self.repo.git("switch", "-q", "-c", "feat/next")
        located = D1 + "\n  - 위치: CancelService#cancel"
        self.repo.commit({NOTES: notes(located, D2)}, "docs: 위치 추가 (REQ-018)")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertNotIn("[commit-decision]", out)
        self.assertNotIn("[reversal]", out)
        # 위치를 고쳐도 마찬가지다.
        moved = D1 + "\n  - 위치: CancelService#cancel, RefundPolicy"
        self.repo.commit({NOTES: notes(moved, D2)}, "docs: 위치 수정 (REQ-018)")
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_location_plus_text_change_still_edit(self):
        self.repo.commit({NOTES: notes(D1)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01")
        self.repo.git("switch", "-q", "develop")
        self.repo.git("merge", "-q", "--ff-only", "feat/rental-cancel")
        self.repo.git("switch", "-q", "-c", "feat/next")
        changed = D1.replace("수수료가 없다", "수수료 10%") + "\n  - 위치: CancelService#cancel"
        self.repo.commit({NOTES: notes(changed)}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("[reversal]", out)

    def _base_with_d1(self):
        self.repo.commit({NOTES: notes(D1, D2)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01, D-rental-cancel-02")
        self.repo.git("switch", "-q", "develop")
        self.repo.git("merge", "-q", "--ff-only", "feat/rental-cancel")
        self.repo.git("switch", "-q", "-c", "feat/next")

    def test_user_reversal_by_user_passes(self):
        self._base_with_d1()
        changed = D1.replace("수수료가 없다", "수수료 10%") + " (번복 2026-11-29 [사용자] PG 정책 변경, 승인: https://example.com/msg/1)"
        self.repo.commit({NOTES: notes(changed, D2)}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("번복 (2026-11-29, 사용자)", out)

    def test_user_reversal_with_parentheses_in_reason_passes(self):
        # 까닭 안의 괄호에서 표시가 끝난 것으로 읽어 승인 근거를 놓치던 결함(6차 재현)
        self._base_with_d1()
        changed = D1.replace("수수료가 없다", "수수료 10%") + (
            " (번복 2026-11-29 [사용자] 장기 연체자 구분(5일째 상한) 도입, 승인: https://example.com/msg/1)"
        )
        self.repo.commit({NOTES: notes(changed, D2)}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_user_reversal_with_parentheses_but_no_approval_fails(self):
        self._base_with_d1()
        changed = D1.replace("수수료가 없다", "수수료 10%") + " (번복 2026-11-29 [사용자] 구분(5일째 상한) 도입)"
        self.repo.commit({NOTES: notes(changed, D2)}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("승인 근거", out)

    def test_user_reversal_with_empty_approval_fails(self):
        # 2차 Inspection H1: `승인: 없음`처럼 다시 찾아갈 수 없는 근거는 받지 않는다
        self._base_with_d1()
        changed = D1.replace("수수료가 없다", "수수료 10%") + " (번복 2026-11-29 [사용자] PG 정책 변경, 승인: 없음)"
        self.repo.commit({NOTES: notes(changed, D2)}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("승인 근거", out)

    def test_user_reversal_with_message_id_passes(self):
        self._base_with_d1()
        changed = D1.replace("수수료가 없다", "수수료 10%") + " (번복 2026-11-29 [사용자] PG 정책 변경, 승인: 스레드 메시지 cmsg_013tHRb8Zb6ZX1iH)"
        self.repo.commit({NOTES: notes(changed, D2)}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_editing_old_marker_fails(self):
        # 2차 Inspection H2: 지난 번복 표시를 살짝 고쳐 옛 승인으로 새 수정을 덮는 경우
        reversed_d1 = D1.replace("수수료가 없다", "수수료 10%") + " (번복 2026-11-29 [사용자] PG 정책 변경, 승인: https://example.com/msg/1)"
        self.repo.commit({NOTES: notes(reversed_d1, D2)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01, D-rental-cancel-02")
        self.repo.git("switch", "-q", "develop")
        self.repo.git("merge", "-q", "--ff-only", "feat/rental-cancel")
        self.repo.git("switch", "-q", "-c", "feat/next")
        sneaky = reversed_d1.replace("수수료 10%", "수수료 50%").replace("PG 정책 변경,", "PG 정책 변경.,")
        self.repo.commit({NOTES: notes(sneaky, D2)}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("지난 번복·정정 표시", out)
        # 지난 표시는 두고 새 표시를 덧붙이면 통과
        self.repo.git("reset", "-q", "--hard", "HEAD~1")
        ok = reversed_d1.replace("수수료 10%", "수수료 50%") + " (번복 2026-12-05 [사용자] 다시 조정, 승인: https://example.com/msg/2)"
        self.repo.commit({NOTES: notes(ok, D2)}, "docs: c (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_config_read_from_head(self):
        # 설정은 작업 트리가 아니라 검사하는 커밋에서 읽는다
        self.repo.commit({".traceability.json": '{"req_pattern": "ABC-\\\\d+"}', NOTES: notes(D1)},
                         "docs: a ABC-1\n\nDecision: D-rental-cancel-01")
        code, out = self.repo.run("check", "--base", "develop", "--skip-notes-check")
        self.assertEqual(code, 0, out)

    def test_user_reversal_by_agent_fails(self):
        self._base_with_d1()
        changed = D1.replace("수수료가 없다", "수수료 10%") + " (번복 2026-11-29 [에이전트] 더 단순)"
        self.repo.commit({NOTES: notes(changed, D2)}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("[사용자]만 번복", out)

    def test_agent_decision_reversal_by_agent_passes(self):
        self._base_with_d1()
        changed = D2 + " (번복 2026-11-29 [에이전트] grapheme 기준으로)"
        self.repo.commit({NOTES: notes(D1, changed)}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-02")
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_removal_fails(self):
        self._base_with_d1()
        self.repo.commit({NOTES: notes(D2)}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("삭제", out)

    def test_decider_change_fails(self):
        self._base_with_d1()
        changed = D1.replace("[사용자]", "[에이전트]") + " (정정 2026-11-29 [에이전트] 표기)"
        self.repo.commit({NOTES: notes(changed, D2)}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("결정 주체", out)

    def test_duplicate_id(self):
        other = "docs/prompts/feat/rental-cancel2/notes.md"
        self.repo.commit({NOTES: notes(D1)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01")
        dup = "# x\n\n## y\n- **D-rental-cancel-01** [사용자] 중복\n"
        self.repo.commit({other: dup}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("[decision-id]", out)

    def test_legacy_notes_untouched_are_ignored(self):
        self.repo.git("switch", "-q", "develop")
        self.repo.commit({"docs/prompts/feat/old/notes.md": "# old\n\n## a\n- 예전 형식\n"}, "docs: old (REQ-001)")
        self.repo.git("switch", "-q", "feat/rental-cancel")
        self.repo.git("rebase", "-q", "develop")
        self.repo.commit({"a.java": "x"}, "feat: x (REQ-018)")
        code, out = self.repo.run("check", "--base", "develop", "--skip-notes-check")
        self.assertEqual(code, 0, out)
        code, out = self.repo.run("check", "--base", "develop", "--scope", "all", "--skip-notes-check")
        self.assertEqual(code, 1)
        self.assertIn("[decision-format]", out)

    def test_code_change_without_notes_fails(self):
        self.repo.commit({"src/A.java": "x"}, "feat: x (REQ-018)")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("[notes-updated]", out)
        self.assertIn("src/A.java", out)
        # 예외 라벨(Action skip-label → --skip-notes-check)
        code, out = self.repo.run("check", "--base", "develop", "--skip-notes-check")
        self.assertEqual(code, 0, out)
        self.assertIn("건너뜀(예외 라벨)", out)

    def test_code_change_with_notes_passes(self):
        self.repo.commit({NOTES: notes(D1)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01")
        self.repo.commit({"src/A.java": "x"}, "feat: x (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_docs_only_change_passes_without_notes(self):
        self.repo.commit({"docs/api.md": "x", ".github/workflows/ci.yml": "x", "README.md": "y"}, "docs: x (REQ-018)")
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_require_notes_can_be_disabled(self):
        self.repo.commit({".traceability.json": '{"require_notes": false}', "src/A.java": "x"}, "feat: x (REQ-018)")
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_check_commit_and_trace(self):
        self.repo.commit({NOTES: notes(D1)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01")
        self.repo.commit({"src/A.java": "line1\nline2\n"}, "feat: a (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.repo.run("check-commit", "HEAD")
        self.assertEqual(code, 0, out)
        code, out = self.repo.run("trace", "src/A.java:2")
        self.assertEqual(code, 0)
        self.assertIn("D-rental-cancel-01 [사용자] " + NOTES, out)

    def test_unknown_trailer_id_fails(self):
        self.repo.commit({NOTES: notes(D1)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01")
        self.repo.commit({"a.java": "x"}, "feat: b (REQ-018)\n\nDecision: D-rental-cancel-99")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("D-rental-cancel-99", out)

    def test_user_reversal_without_approval_fails(self):
        self._base_with_d1()
        changed = D1.replace("수수료가 없다", "수수료 10%") + " (번복 2026-11-29 [사용자] PG 정책 변경)"
        self.repo.commit({NOTES: notes(changed, D2)}, "docs: b (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("승인 근거", out)

    def test_trace_ranks_by_location(self):
        d1 = D1 + "\n  - 위치: CancelService#cancel"
        d2 = D2 + "\n  - 위치: CancelService#reason"
        self.repo.commit({NOTES: notes(d1, d2)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01, D-rental-cancel-02")
        src = "class CancelService {\n\tvoid cancel() {\n\t\tfree();\n\t}\n\tvoid reason() {\n\t\tcount();\n\t}\n}\n"
        self.repo.commit({"src/CancelService.java": src}, "feat: a (REQ-018)\n\nDecision: D-rental-cancel-01, D-rental-cancel-02")
        code, out = self.repo.run("trace", "src/CancelService.java:3")
        self.assertEqual(code, 0)
        lines = [l for l in out.splitlines() if "D-rental-cancel" in l]
        self.assertIn("위치 일치(메서드), 줄 근거 없음] D-rental-cancel-01", lines[0])
        self.assertIn("커밋 후보, 줄 근거 없음] D-rental-cancel-02", lines[1])
        code, out = self.repo.run("trace", "src/CancelService.java:6")
        self.assertIn("위치 일치(메서드), 줄 근거 없음] D-rental-cancel-02", [l for l in out.splitlines() if "D-rental" in l][0])
        # 선언 줄은 메서드 위치 일치를 그 줄의 근거로 본다
        code, out = self.repo.run("trace", "src/CancelService.java:2")
        self.assertIn("줄 근거: 메서드 선언 줄] D-rental-cancel-01", out)

    def test_trace_follows_pr_commits_after_squash(self):
        r = self.repo
        d1 = D1 + "\n  - 위치: Fee"
        r.commit({NOTES: notes(d1, D2)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01, D-rental-cancel-02")
        r.commit({"src/Fee.java": "class Fee {\n\tint free = 0;\n}\n"}, "feat: fee (REQ-018)\n\nDecision: D-rental-cancel-01")
        r.commit({"src/Reason.java": "class Reason {\n\tint len = 1;\n}\n"}, "feat: reason (REQ-018)\n\nDecision: D-rental-cancel-02")
        branch_head = r.git("rev-parse", "HEAD").strip()
        r.git("switch", "-q", "develop")
        r.git("merge", "-q", "--squash", "feat/rental-cancel")
        r.git("commit", "-q", "-m", "feat: 취소 (#7)\n\n* a\nDecision: D-rental-cancel-01, D-rental-cancel-02\n* fee\nDecision: D-rental-cancel-01\n* reason\nDecision: D-rental-cancel-02")
        r.git("update-ref", "refs/pull/7/head", branch_head)
        code, out = r.run("trace", "src/Reason.java:2")
        self.assertEqual(code, 0, out)
        self.assertIn("PR #7의 원래 커밋", out)
        self.assertIn("D-rental-cancel-02", out)
        self.assertNotIn("D-rental-cancel-01", out)
        code, out = r.run("trace", "src/Fee.java:2")
        self.assertIn("[같은 파일(클래스 단위 위치), 줄 근거 없음] D-rental-cancel-01", out)
        self.assertNotIn("D-rental-cancel-02", out)
        # PR ref가 없으면 squash 커밋의 트레일러 전체로 돌아간다
        r.git("update-ref", "-d", "refs/pull/7/head")
        code, out = r.run("trace", "src/Reason.java:2")
        self.assertIn("D-rental-cancel-01", out)
        self.assertIn("D-rental-cancel-02", out)

    def test_trace_line_evidence(self):
        """그 줄의 식별자가 결정 본문에 나오는 후보를 앞에 두고, 같은 notes.md에서 본문만 맞는 결정도 찾는다."""
        da = "- **D-rental-cancel-01** [에이전트] 사유는 OWNER_CANCEL·NO_SHOW 두 개만 둔다. 왜: 부르는 곳이 둘뿐."
        db = "- **D-rental-cancel-02** [에이전트] 취소 기록에 UK(rental_id, reason)를 둔다. 왜: 중복 방지.\n  - 위치: V1__cancel.sql"
        dc = "- **D-rental-cancel-03** [에이전트] 취소 이력은 지우지 않는다. 왜: 분쟁 대응."
        self.repo.commit({NOTES: notes(da, db, dc)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01, D-rental-cancel-02, D-rental-cancel-03")
        sql = "CREATE TABLE cancels (\n  reason VARCHAR(30) NOT NULL COMMENT 'OWNER_CANCEL, NO_SHOW',\n  rental_id BIGINT\n);\n"
        self.repo.commit({"db/V1__cancel.sql": sql}, "feat: a (REQ-018)\n\nDecision: D-rental-cancel-02")
        code, out = self.repo.run("trace", "db/V1__cancel.sql:2", "db/V1__cancel.sql:3")
        self.assertEqual(code, 0, out)
        first, second = out.split("## db/V1__cancel.sql:3")
        rows = [l for l in first.splitlines() if l.strip().startswith("- [")]
        self.assertIn("본문 일치, 줄 근거: NOSHOW, OWNERCANCEL] D-rental-cancel-01", rows[0])
        self.assertIn("D-rental-cancel-02", rows[1])
        self.assertNotIn("D-rental-cancel-03", first)
        self.assertIn("사유는 OWNER_CANCEL·NO_SHOW 두 개만 둔다", first)  # 결정 원문을 함께 출력
        self.assertIn("줄 근거: rentalid] D-rental-cancel-02", second)

    def test_line_tokens(self):
        self.assertEqual(tracecheck.line_tokens("member.getTrustScore(), trust_score"), {"member", "trustscore"})
        self.assertEqual(tracecheck.line_tokens("public void run(Long id) {"), set())
        self.assertEqual(tracecheck.line_tokens("Reason.REVIEW, review"), {"reason", "REVIEW", "review"})

    def test_trace_ignores_method_context_words(self):
        """메서드 여러 줄에 나오는 말(memberId)은 줄 근거가 아니다: 예외 줄은 근거 없음으로 나온다."""
        d = "- **D-rental-cancel-01** [에이전트] memberId 행을 잠그고 갱신한다. 왜: 동시성.\n  - 위치: Writer#update"
        self.repo.commit({NOTES: notes(d)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01")
        src = ("class Writer {\n\tvoid update(Long memberId) {\n\t\trepo.lock(memberId)\n"
               "\t\t\t.orElseThrow(() -> new IllegalStateException(\"x\" + memberId));\n\t}\n}\n")
        self.repo.commit({"src/Writer.java": src}, "feat: a (REQ-018)\n\nDecision: D-rental-cancel-01")
        code, out = self.repo.run("trace", "src/Writer.java:4")
        self.assertIn("위치 일치(메서드), 줄 근거 없음] D-rental-cancel-01", out)

    def test_squash_body_keeps_trailers(self):
        """COMMIT_MESSAGES squash: 트레일러가 본문 중간에 있어도 찾는다."""
        msg = "feat: 묶음 (#80)\n\n* docs: a (REQ-018)\n\nDecision: D-rental-cancel-01\n\n* feat: b (REQ-018)\n"
        self.repo.commit({NOTES: notes(D1)}, msg)
        code, out = self.repo.run("check-commit", "HEAD")
        self.assertEqual(code, 0, out)

    def test_decisions_markdown(self):
        self.repo.commit({NOTES: notes(D1, D2)}, "docs: a (REQ-018)\n\nDecision: D-rental-cancel-01 D-rental-cancel-02")
        code, out = self.repo.run("decisions", "--base", "develop")
        self.assertEqual(code, 0)
        self.assertIn("| `D-rental-cancel-02` | 추가 | 에이전트 | 취소 사유는 code point로 센다. |", out)


if __name__ == "__main__":
    unittest.main()


class HookTest(unittest.TestCase):
    HOOK = os.path.join(ROOT, "plugins", "traceability", "hooks", "post_commit.py")

    def run_hook(self, cwd, command):
        import json
        payload = json.dumps({"tool_input": {"command": command}, "cwd": cwd})
        return subprocess.run([sys.executable, self.HOOK], input=payload, capture_output=True, text=True)

    def test_hook_blocks_bad_commit_and_ignores_other_commands(self):
        repo = Repo()
        try:
            repo.commit({NOTES: notes(D1)}, "docs: 트레일러 없음 (REQ-018)")
            bad = self.run_hook(repo.path, 'git commit -m "x"')
            self.assertEqual(bad.returncode, 2)
            self.assertIn("Decision:", bad.stderr)
            self.assertEqual(self.run_hook(repo.path, "git status").returncode, 0)
            repo.git("commit", "-q", "--amend", "-m", "docs: 고침 (REQ-018)\n\nDecision: D-rental-cancel-01")
            self.assertEqual(self.run_hook(repo.path, "git commit --amend").returncode, 0)
        finally:
            repo.close()

    def test_hook_skips_repos_without_kit(self):
        # user 범위 설치면 키트를 안 쓰는 저장소에서도 훅이 돈다. 그런 저장소와 git 밖에서는 막지 않는다.
        repo = Repo()
        try:
            repo.commit({"a.txt": "x"}, "chore: REQ 없음")
            self.assertEqual(self.run_hook(repo.path, 'git commit -m "x"').returncode, 0)
            repo.commit({".traceability.json": "{}"}, "chore: 설정 추가")
            self.assertEqual(self.run_hook(repo.path, 'git commit -m "x"').returncode, 2)
        finally:
            repo.close()
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.run_hook(d, 'git commit -m "x"').returncode, 0)

    def test_hook_follows_git_dash_c(self):
        repo = Repo()
        try:
            repo.commit({NOTES: notes(D1)}, "docs: 트레일러 없음 (REQ-018)")
            parent = os.path.dirname(repo.path)
            name = os.path.basename(repo.path)
            self.assertEqual(self.run_hook(parent, f'git -C {name} commit -m "x"').returncode, 2)
            self.assertEqual(self.run_hook(repo.path, 'git -c user.name=a commit -m "x"').returncode, 2)
            self.assertEqual(self.run_hook(repo.path, 'git log --grep commit').returncode, 0)
        finally:
            repo.close()
