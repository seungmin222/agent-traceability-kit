#!/usr/bin/env bash
# 1분 데모: 임시 git 저장소를 만들어 키트의 검사(check)와 코드→결정 찾기(trace)를 보여 준다.
# 필요한 것: git, python3 (표준 라이브러리만). Claude Code·GitHub 계정은 필요 없다.
# 사용: bash examples/demo.sh        (임시 폴더는 끝나면 지운다. 남기려면 KEEP=1)
set -euo pipefail

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TC=(python3 "$KIT/plugins/traceability/bin/tracecheck.py")
WORK="$(mktemp -d)"
[ "${KEEP:-0}" = "1" ] || trap 'rm -rf "$WORK"' EXIT
cd "$WORK"

step() { printf '\n\033[1;34m━━ %s\033[0m\n' "$*"; }
run() { local shown="$*"; printf '\033[2m$ %s\033[0m\n' "${shown//$KIT\//}"; "$@" || true; }

git init -q -b develop
git config user.name demo && git config user.email demo@example.com
echo "# 대여 서비스" > README.md && git add . && git commit -qm "chore: 시작 (REQ-000)"
git switch -qc feat/rental-cancel

NOTES=docs/prompts/feat/rental-cancel/notes.md
mkdir -p "$(dirname "$NOTES")" src
cat > "$NOTES" <<'MD'
# feat/rental-cancel 결정 기록 (REQ-018)

## 취소 수수료
- **D-rental-cancel-01** [사용자] 결제 전 취소는 수수료가 없다. 결제가 없으면 돌려줄 돈도 없어서다.
  - 위치: CancelService#cancel
- **D-rental-cancel-02** [에이전트] 취소 사유 길이는 code point로 센다. 이모지 1개를 1자로 보기 위해서다.
  - 위치: CancelService#validateReason
MD
git add "$NOTES" && git commit -qm $'docs(rental): 취소 결정 기록 (REQ-018)\n\nDecision: D-rental-cancel-01, D-rental-cancel-02'

# 코드 커밋에는 그 커밋이 구현한 결정만 트레일러로 적는다.
cat > src/CancelService.java <<'JAVA'
public class CancelService {
    public long cancel(Rental rental) {
        if (!rental.isPaid()) {
            return 0L; // 결제 전 취소 수수료 없음
        }
        return rental.price() / 10;
    }
}
JAVA
git add src && git commit -qm $'feat(rental): 결제 전 취소 수수료 면제 (REQ-018)\n\nDecision: D-rental-cancel-01'
cat > src/CancelService.java <<'JAVA'
public class CancelService {
    public long cancel(Rental rental) {
        if (!rental.isPaid()) {
            return 0L; // 결제 전 취소 수수료 없음
        }
        return rental.price() / 10;
    }

    void validateReason(String reason) {
        if (reason.codePointCount(0, reason.length()) > 200) {
            throw new IllegalArgumentException("too long");
        }
    }
}
JAVA
git commit -qam $'feat(rental): 취소 사유 길이 검사 (REQ-018)\n\nDecision: D-rental-cancel-02'

step "1. 규칙을 지킨 브랜치: 모든 검사 통과"
run "${TC[@]}" check --base develop

step "2. 코드 한 줄에서 '왜'를 찾기 (먼저 notes.md의 위치: grep, 보조로 trace)"
run git grep -n "위치:.*cancel" -- "$NOTES"
run "${TC[@]}" trace src/CancelService.java:4

step "3. 브랜치를 머지한 뒤 다음 브랜치에서 규칙을 어긴 커밋"
echo "   에이전트가 [사용자] 결정을 승인 없이 뒤집고, REQ ID와 Decision: 트레일러를 빠뜨렸다."
git switch -q develop && git merge -q --ff-only feat/rental-cancel && git switch -qc feat/rental-fee
python3 - "$NOTES" <<'PY'
import sys
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
s = s.replace("결제 전 취소는 수수료가 없다.", "결제 전 취소도 수수료 5%다. (번복 2026-12-04 [에이전트] 수익 보전)")
open(p, "w", encoding="utf-8").write(s)
PY
git commit -qam "fix: 취소 수수료 조정"
run "${TC[@]}" check --base develop

step "4. Claude Code 안에서는: 커밋 직후 훅이 같은 검사를 돌려 에이전트에게 돌려준다"
printf '\033[2m$ (에이전트가 git commit을 실행한 직후 PostToolUse 훅)\033[0m\n'
echo '{"tool_input":{"command":"git commit -am fix"},"cwd":"'"$WORK"'"}' \
  | python3 "$KIT/plugins/traceability/hooks/post_commit.py" 2>&1 || echo "→ 종료 코드 2: 에이전트가 이 메시지를 받고 세션 안에서 고친다"

printf '\n임시 저장소: %s%s\n' "$WORK" "$([ "${KEEP:-0}" = "1" ] && echo '' || echo ' (지움)')"
