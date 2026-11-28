---
description: PR 본문에 붙일 "결정" 섹션(이 브랜치에서 추가·번복·정정된 결정 표)을 만든다
argument-hint: "[base 브랜치, 기본 origin/develop]"
---

1. `git fetch origin` 후 실행한다(base는 `$ARGUMENTS`, 없으면 `origin/develop`).
   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/bin/tracecheck.py" decisions --base <base>
   ```
2. 출력된 `## 결정` 표를 고치지 말고 PR 본문 끝(템플릿이 있으면 마지막 섹션 앞)에 넣는다. 표의 문장을 요약하거나 다시 쓰지 않는다.
3. 표에 `표시 없는 수정`이나 `삭제`가 있으면 PR을 만들기 전에 멈추고 알린다. 결정 기록 규칙(traceability:decision-records 스킬 3절)대로 고친 뒤 다시 만든다.
4. 리뷰어가 결정을 바로 찾을 수 있도록, 표 아래에 한 줄을 덧붙인다: "결정 원문: `<notes.md 경로>`".
