<!-- 대상 저장소 CLAUDE.md의 결정 기록 규칙 자리에 붙인다. 규칙 본문은 플러그인 스킬에 있으므로 여기에 복사하지 않는다. -->
### 결정 추적성 (agent-traceability-kit)

- 결정을 기록·수정할 때, 결정에서 나온 커밋을 만들 때, 기존 결정과 어긋나는 지시를 받았을 때는 `traceability:decision-records` 스킬을 먼저 읽고 따른다.
- 결정 항목: `- **D-<폴더이름>-NN** [사용자|에이전트] 결정. 까닭.` / 커밋: `Decision: D-…` 트레일러.
- `[사용자]` 결정은 사용자 승인 없이 번복하지 않는다.
- 리뷰(`/check-spec`)에서 `/traceability:check-reversal`을, PR 생성(`/finish-work`)에서 `/traceability:pr-decisions`를 함께 실행한다.
