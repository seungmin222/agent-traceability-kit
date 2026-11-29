---
description: 이 브랜치에서 바뀐 결정 항목이 번복 규칙을 지켰는지 검토한다 (수정 없음)
argument-hint: "[base 브랜치, 기본 origin/develop]"
---

이 브랜치의 결정 변경을 검토한다. 파일을 수정하지 않는다.

1. `git fetch origin` 후 아래를 실행해 변경 목록을 얻는다(base는 `$ARGUMENTS`, 없으면 `origin/develop`).
   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/bin/tracecheck.py" decisions --base <base> --json
   python3 "${CLAUDE_PLUGIN_ROOT}/bin/tracecheck.py" check --base <base> --warn-only
   ```
2. `check` 결과에서 실패한 규칙을 그대로 옮긴다.
3. 기계 검사로 알 수 없는 것을 항목마다 판단한다.
   - `corrected`(정정): `old`와 `new`의 뜻이 정말 같은가. 수치·조건·범위·주체·예외가 하나라도 달라졌으면 "정정이 아니라 번복"으로 보고한다.
   - `reversed`(번복) 중 `decider`가 `사용자`인 것: 표시의 `승인:` 근거(링크·메시지 id)가 가리키는 기록에 사용자가 그 번복을 승인한 내용이 실제로 있는가. 열어 볼 수 없거나 내용이 다르면 "승인 근거 확인 불가/불일치"로 보고한다.
   - `added`: 같은 브랜치나 다른 notes.md의 기존 결정과 충돌하지 않는가. `grep -rn "<핵심어>" <notes_glob 경로>`로 관련 결정을 찾아 비교한다.
   - `added`의 주체: 대화에서 사용자가 고른 것이 `[에이전트]`로, 에이전트가 정한 것이 `[사용자]`로 적히지 않았는가.
4. 결과를 [규칙 위반 / 번복 의심 / 충돌 / 확인 필요] 네 구분으로, 결정 ID와 `파일:줄`을 붙여 짧게 정리한다. 문제가 없으면 "결정 변경 N건, 문제 없음"이라고만 쓴다.
