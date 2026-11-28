---
description: 코드 위치(파일:줄)에서 그 코드를 만든 결정 항목을 찾는다
argument-hint: "<파일:줄> [파일:줄 ...]"
---

`$ARGUMENTS`의 위치마다 실행한다.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/bin/tracecheck.py" trace <파일:줄>
```

- 결과의 결정 항목(`notes.md:줄`)을 열어 해당 항목 전체를 인용한다.
- `Decision: 트레일러 없음`이면 그 커밋의 PR(`git log -1 --format=%B <커밋>`의 `(#번호)`)을 알려 주고, 결정을 찾지 못했다고 쓴다. 추측으로 결정을 붙이지 않는다.
- 끝에 위치별 결과를 표(위치 | 커밋 | 결정 ID | notes.md 위치)로 정리한다.
