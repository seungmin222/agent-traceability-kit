# agent-traceability-kit

코딩 에이전트(Claude Code)와 일할 때 **"이 코드는 왜 이렇게 됐나"(Why)** 를 **코드·커밋(What)** 에서 거슬러 찾을 수 있게 해 주는 설치형 키트입니다.

에이전트는 대화 중에 많은 것을 정합니다. 그 결정이 대화에만 남으면 세션이 끝난 뒤에는 아무도 까닭을 모릅니다. 사용자가 고른 것을 다음 세션의 에이전트가 모르고 뒤집기도 합니다. 이 키트는 세 가지를 강제합니다.

1. 결정은 `notes.md`에 **ID와 결정 주체**(`[사용자]`/`[에이전트]`)를 붙여 기록한다.
2. 결정을 바꾼 커밋은 `Decision: <ID>` 트레일러로 결정과 이어진다.
3. `[사용자]` 결정은 **사용자만 번복**할 수 있고, 번복은 지우지 않고 표시를 남긴다.

```
코드 줄 ──git blame──▶ 커밋 ──Decision: D-rental-cancel-01──▶ notes.md 결정 항목 (왜, 누가)
```

## 구성

| 구성 요소 | 위치 | 하는 일 |
| --- | --- | --- |
| 검사 CLI | `plugins/traceability/bin/tracecheck.py` | 표준 라이브러리만 쓰는 Python 스크립트. 아래 모든 기능의 바탕 |
| Claude Code 플러그인 | `plugins/traceability/` | 결정 기록 규칙 스킬, 슬래시 커맨드 3개, 커밋 직후 검사 훅(`.traceability.json`이나 결정 기록 파일이 있는 저장소에서만) |
| GitHub Action | `action.yml` | PR마다 추적성 규칙 검사, 결과를 Job Summary 표로 출력 |
| 템플릿 | `templates/` | 설정 파일, 워크플로, CLAUDE.md에 붙일 문단 |
| 판정 기준 | `docs/criteria.md` | 각 규칙이 무엇을 통과·실패로 가르는지 |

### 슬래시 커맨드

| 커맨드 | 용도 |
| --- | --- |
| `/traceability:check-reversal [base]` | 브랜치에서 바뀐 결정을 검토: 규칙 위반, "정정"으로 위장한 번복, 승인 근거 없는 `[사용자]` 결정 번복, 기존 결정과의 충돌 |
| `/traceability:pr-decisions [base]` | PR 본문에 넣을 `## 결정` 표 생성 |
| `/traceability:trace <파일:줄> [파일:줄 ...]` | (보조) notes.md의 `위치:`로 찾지 못할 때, git 기록으로 결정 후보 찾기. 후보마다 줄 근거와 결정 원문을 함께 보여 줌 |

### 코드에서 결정 찾기

먼저 notes.md의 `위치:`를 grep합니다. `trace`는 `위치:`로 찾지 못했거나, `위치:`가 없는 예전 기록, 이름이 바뀐 코드, 같은 이름이 여러 기록에 나올 때 쓰는 보조 도구입니다. `위치:`가 잘 적힌 작은 기록에서는 직접 읽는 쪽이 `trace`보다 빠르고 정확도는 같았습니다([`docs/criteria.md`](docs/criteria.md) 1~5차 측정).

### 검사 규칙 (`tracecheck check`)

| 규칙 | 실패 조건 |
| --- | --- |
| `commit-req` | 머지·되돌리기가 아닌 커밋에 요구사항 ID(`req_pattern`)가 없다 |
| `decision-format` | 바뀐 `notes.md`에 ID·주체가 없는 결정 항목이 있다 |
| `decision-id` | ID가 폴더 이름과 맞지 않거나 중복된다 |
| `commit-decision` | 결정 항목을 추가·수정한 커밋에 그 ID의 `Decision:` 줄이 없다 |
| `commit-decision` (추가) | `Decision:` 트레일러의 ID가 PR head의 `notes.md`에 없다 |
| `reversal` | 결정 문장이 표시 없이 바뀌었거나 삭제됐다, `[사용자]` 결정을 `[에이전트]`가 번복했거나 승인 근거 없이 번복했다, 주체를 바꿨다 |

## 결정 기록 형식

```markdown
# feat/rental-cancel 결정 기록 (REQ-018)

## 요약
- 요약·남은 일·메모·참고 아래는 검사하지 않는다.

## 취소 수수료
- **D-rental-cancel-01** [사용자] 결제 전 취소는 수수료가 없다. 결제가 없으면 돌려줄 돈도 없어서다.
- **D-rental-cancel-02** [에이전트] 취소 사유 길이는 code point로 센다. 이모지 1개를 1자로 보기 위해서다. (번복 2026-11-29 [에이전트] grapheme이 아니라 code point로 통일)
  - 위치: CancelService#cancel, RefundPolicy
  - 세부 내용은 들여 쓴 하위 항목으로 쓴다.
- **D-rental-cancel-03** [사용자] 결제 후 취소는 수수료 10%다. (번복 2026-11-30 [사용자] PG 정책 변경, 승인: https://…/thread/123)
```

`위치:`는 `trace`가 코드 줄에서 결정을 좁히는 근거입니다. 결정의 뜻이 아니라 색인이므로, 이미 머지된 결정에 나중에 붙이거나 고쳐도 번복 표시·`Decision:` 트레일러가 필요 없습니다. `[사용자]` 결정의 번복 표시에는 승인 근거(링크·메시지 id)가 있어야 합니다.

```
feat(rental): 결제 전 취소 수수료 면제 (REQ-018)

Decision: D-rental-cancel-01
```

자세한 규칙: [`plugins/traceability/skills/decision-records/SKILL.md`](plugins/traceability/skills/decision-records/SKILL.md)

## 설치

### 1. 플러그인 (에이전트 쪽)

Claude Code에서:

```
/plugin marketplace add seungmin222/agent-traceability-kit
/plugin install traceability@agent-traceability-kit
```

팀 전체에 켜려면 대상 저장소의 `.claude/settings.json`에 넣습니다.

```json
{
  "extraKnownMarketplaces": {
    "agent-traceability-kit": { "source": { "source": "github", "repo": "seungmin222/agent-traceability-kit" } }
  },
  "enabledPlugins": { "traceability@agent-traceability-kit": true }
}
```

Claude Code on the web 같은 클라우드·헤드리스 세션은 저장소 신뢰 확인 단계가 없어 위 설정만으로는 설치되지 않습니다. 환경의 setup script에 아래를 넣습니다(기본 범위 `user`라 세션이 어느 폴더에서 시작해도 로드됩니다).

```bash
claude plugin marketplace add seungmin222/agent-traceability-kit
claude plugin install traceability@agent-traceability-kit
```

그다음 [`templates/CLAUDE.snippet.md`](templates/CLAUDE.snippet.md)의 문단을 대상 저장소 `CLAUDE.md`에 붙입니다. 규칙 본문은 스킬에 있으므로 복사하지 않습니다.

### 2. CI (저장소 쪽)

[`templates/traceability.yml`](templates/traceability.yml)을 `.github/workflows/`에 복사합니다. `fetch-depth: 0`이 꼭 필요합니다. 예전 `notes.md`가 많은 저장소는 기본값 `scope: changed`로 두면 PR에서 건드린 파일만 검사합니다.

### 3. 설정 (선택)

기본값이 맞지 않으면 [`templates/.traceability.json`](templates/.traceability.json)을 저장소 루트에 두고 고칩니다 (`notes_glob`, `req_pattern`, 결정 주체 이름, 제외할 제목).

### 로컬에서 실행

```bash
python3 plugins/traceability/bin/tracecheck.py check --base origin/develop   # PR 범위 전체
python3 plugins/traceability/bin/tracecheck.py lint                          # notes.md 형식만
python3 plugins/traceability/bin/tracecheck.py trace backend/src/Foo.java:42 backend/src/Bar.java:7 # 코드 → 결정
```

## squash 머지와 함께 쓰기

GitHub의 squash 커밋 메시지 설정이 **Default to commit messages**(COMMIT_MESSAGES)이면 브랜치 커밋 메시지가 squash 커밋 본문에 이어 붙어서 `Decision:` 줄이 남습니다. `tracecheck`는 트레일러를 본문 어디에서든 찾으므로, 머지 뒤에도 `trace`가 동작합니다. 다만 squash 커밋 하나에 브랜치의 결정이 모두 모이므로, `trace`는 squash 제목의 `(#번호)`로 PR의 원래 커밋(GitHub가 남겨 두는 `refs/pull/<번호>/head`)을 받아 그 줄을 실제로 쓴 커밋의 트레일러로 좁힙니다. 그래서 코드 커밋에는 그 커밋이 구현한 결정만 적습니다. 결정 항목의 `위치:`는 그 안에서 순서를 정하는 보조입니다. **PR 제목·본문**으로 squash하는 설정이면 PR 본문에 `Decision:` 줄을 넣어야 합니다.

## 알려진 한계

- `trace`의 줄 근거는 식별자 겹침이라, 결정 본문이 코드 이름을 쓰지 않으면 근거 없음으로 나온다(예: DTO 이름이 결정에 없을 때). "줄 근거 없음"은 "결정 없음"의 후보일 뿐 판정이 아니다.
- `trace`의 위치 대응은 휴리스틱이다. 감싸는 메서드는 들여쓰기와 선언 모양(Java·JS·Python)으로 찾고, 클래스 단위 `위치:`는 그 클래스의 모든 줄과 "파일 일치"로 맞는다. 결과의 `[위치 일치]`는 후보 순서일 뿐이라 결정 항목을 열어 그 줄을 설명하는지 확인해야 한다.
- 결정 주체(`[사용자]`)와 번복 승인 근거는 기록하는 에이전트가 직접 쓴다. CI는 형식만 보고, 근거가 실제 승인을 가리키는지는 `/traceability:check-reversal`이 확인한다.
- 번복·정정 표시의 까닭 안 괄호는 두 겹까지만 짝을 맞춰 읽는다. 더 깊이 겹치면 표시가 중간에서 끝난 것으로 읽혀 `승인:`을 놓칠 수 있다(v0.4.1까지는 한 겹도 못 읽었다).
- 클라우드 세션에서는 setup script로 설치하지 않으면 플러그인이 로드되지 않는다(위 "설치").

## 개발

```bash
python3 -m unittest discover -s tests -v
```

## 로드맵

- [x] 결정 기록 규칙, 검사 CLI, GitHub Action, Claude Code 플러그인
- [ ] 적용 사례: [p2p-rental-platform](https://github.com/seungmin222/p2p-rental-platform)에 설치하고 브랜치 1개를 이 환경으로 진행
- [ ] 결정 검색: `notes.md` 결정 항목을 LangChain + Chroma + 로컬 한국어 임베딩으로 색인, 키워드+의미 하이브리드 검색, MCP 서버로 에이전트에 연결

## 라이선스

MIT
