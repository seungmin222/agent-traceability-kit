# agent-traceability-kit

코딩 에이전트(Claude Code)와 일할 때 **"이 코드는 왜 이렇게 됐나"(Why)** 를 **코드·커밋(What)** 에서 거슬러 찾을 수 있게 해 주는 설치형 키트입니다. 다른 저장소에 플러그인 하나, 워크플로 파일 하나, `CLAUDE.md` 문단 하나를 넣으면 적용됩니다.

![키트 구성: 사람이 고른 결정을 에이전트가 notes.md에 기록하고, 커밋 트레일러로 코드와 잇고, CI가 PR마다 검사한다](docs/images/architecture.png)

- [한눈에 보기](#한눈에-보기) (처음이면 여기부터)
- [Why: 무엇이 문제인가](#why-무엇이-문제인가)
- [What: 키트가 하는 일](#what-키트가-하는-일)
- [How: 어떻게 동작하나](#how-어떻게-동작하나)
- [1분 체험](#1분-체험) · [내 저장소에 적용하기](#내-저장소에-적용하기) · [평소에 쓰는 법](#적용한-뒤-평소에-쓰는-법) · [적용 사례](#적용-사례) · [운영 방식](#운영-방식-키트-밖)
- [측정으로 확인한 것](#측정으로-확인한-것) · [알려진 한계](#알려진-한계) · [로드맵](#로드맵)

## 한눈에 보기

> 석 달 뒤 팀원이 묻습니다. "결제 전 취소는 왜 수수료가 0원이죠? 버그 아닌가요?"

키트를 쓴 저장소라면 답이 저장소 안에 있습니다. 코드의 메서드 이름으로 결정 기록을 한 번 검색하면 됩니다.

```console
$ git grep -n "위치: CancelService#cancel" -- '*notes.md'
docs/prompts/feat/rental-cancel/notes.md:5:  - 위치: CancelService#cancel
```

그 바로 위 줄이 결정입니다. 무엇을 정했는지, 왜인지, 누가 정했는지(`[사용자]`)가 함께 있습니다.

```markdown
- **D-rental-cancel-01** [사용자] 결제 전 취소는 수수료가 없다. 결제가 없으면 돌려줄 돈도 없어서다.
  - 위치: CancelService#cancel
```

그리고 다음 세션의 에이전트가 "수수료 5%가 낫겠다"며 이 결정을 몰래 바꾸면, 커밋 직후 훅과 PR의 CI가 막습니다([1분 체험](#1분-체험) 3·4단계).

**누가 무엇을 하나**

| 누가 | 하는 일 |
| --- | --- |
| 사람 | 에이전트가 물으면 고릅니다(그것이 `[사용자]` 결정이 됩니다). PR의 `Traceability` 체크와 결정 표를 보고 머지합니다. 형식을 외울 필요는 없습니다 |
| 에이전트 | 스킬을 따라 결정을 `notes.md`에 적고, 커밋 메시지에 `Decision:` 줄을 답니다. `[사용자]` 결정과 어긋나는 일을 시키면 먼저 묻습니다 |
| 훅·CI | 형식을 어기면 커밋 직후(훅)와 PR에서(CI) 실패시켜 고치게 합니다 |

**용어**

| 용어 | 뜻 |
| --- | --- |
| 결정 | 명세에 답이 없어 작업 중에 정한 것 하나. `notes.md`에 한 항목으로 적는다 |
| `notes.md` | 브랜치마다 하나씩 두는 결정 기록 파일. 기본 위치는 `docs/prompts/<브랜치 이름>/notes.md` |
| 결정 ID | `D-<폴더>-NN`. `<폴더>`는 `notes.md`가 든 폴더 이름(예: `rental-cancel`) |
| 결정 주체 | `[사용자]` 사람이 고른 것 / `[에이전트]` 에이전트가 정한 것. `[사용자]` 결정은 사람만 바꿀 수 있다 |
| `위치:` | 그 결정을 구현한 `클래스#메서드`. 코드에서 결정을 찾을 때 쓰는 색인 |
| `Decision:` 트레일러 | 커밋 메시지 끝의 `Decision: D-…` 줄. 커밋과 결정을 잇는다 |
| 번복·정정 | 결정을 바꿀 때 지우지 않고 끝에 붙이는 표시. 번복은 뜻이 바뀜, 정정은 표현만 바뀜 |
| REQ ID | 커밋마다 붙이는 요구사항 번호(예: `REQ-018`). 형식은 설정으로 바꾸거나 끌 수 있다 |

## Why: 무엇이 문제인가

git은 **무엇이** 바뀌었는지(What)는 빠짐없이 남기지만, **왜** 그렇게 정했는지(Why)는 남기지 않습니다. 에이전트와 일하면 이 틈이 더 커집니다.

- 에이전트는 대화 중에 많은 것을 정합니다(락 순서, 예외 처리, 정책 해석). 그 까닭은 대화에만 있고, 세션이 끝나면 사라집니다.
- 다음 세션의 에이전트는 사용자가 직접 고른 결정을 모른 채 "더 나은 방법"으로 뒤집기도 합니다.
- 결정을 문서로 남기라고 지침에 써도, 지켰는지 확인하는 장치가 없으면 형식이 무너지고 코드와의 연결도 끊깁니다. squash 머지를 쓰면 어느 커밋이 어느 결정에서 나왔는지는 더 흐려집니다.

## What: 키트가 하는 일

세 가지 규칙을 **에이전트가 기록할 때**와 **PR을 올릴 때** 두 번 검사합니다.

1. 결정은 `notes.md`에 **ID와 결정 주체**(`[사용자]`/`[에이전트]`)를 붙여 기록한다. 코드를 쓴 결정에는 `위치: 클래스#메서드`를 단다.
2. 결정을 기록하거나 구현한 커밋은 `Decision: <ID>` 트레일러로 결정과 이어진다.
3. `[사용자]` 결정은 **사용자만 번복**할 수 있다. 번복은 지우지 않고 표시와 승인 근거를 남긴다.

```
코드 줄 ──(notes.md 위치: grep / git blame)──▶ 커밋 ──Decision: D-rental-cancel-01──▶ notes.md 결정 항목 (무엇을, 왜, 누가)
```

### 구성

| 구성 요소 | 위치 | 하는 일 |
| --- | --- | --- |
| 검사 CLI | [`plugins/traceability/bin/tracecheck.py`](plugins/traceability/bin/tracecheck.py) | 표준 라이브러리만 쓰는 Python CLI. `check`·`check-commit`·`lint`·`decisions`·`trace` 다섯 명령. 아래 모든 기능의 바탕 |
| Claude Code 플러그인 | [`plugins/traceability/`](plugins/traceability/) | 결정 기록 규칙 스킬, 슬래시 커맨드 3개, 커밋 직후 검사 훅 |
| GitHub Action | [`action.yml`](action.yml) | PR마다 규칙 검사, 결과를 Job Summary 표로 출력 |
| 템플릿 | [`templates/`](templates/) | 대상 저장소에 넣을 워크플로, 설정 파일, `CLAUDE.md` 문단 |
| 판정 기준 | [`docs/criteria.md`](docs/criteria.md) | 규칙마다 통과·실패를 가르는 문장, 측정 뒤 바뀐 것 |
| 데모 | [`examples/demo.sh`](examples/demo.sh) | 임시 저장소에서 통과·실패·훅 동작을 1분 안에 보여 줌 |

### 에이전트 하네스 (Agent/Harness 설정)

| 종류 | 파일 | 언제 동작하나 |
| --- | --- | --- |
| 운영 지침 | [`templates/CLAUDE.snippet.md`](templates/CLAUDE.snippet.md) → 대상 저장소 `CLAUDE.md` | 세션마다 자동 로드. 형식 요약과 "결정을 다룰 땐 스킬을 먼저 읽어라" |
| Skill | [`skills/decision-records/SKILL.md`](plugins/traceability/skills/decision-records/SKILL.md) | 결정을 기록·수정할 때, 커밋할 때, 기존 결정과 어긋나는 지시를 받았을 때 |
| Hook | [`hooks/hooks.json`](plugins/traceability/hooks/hooks.json) + [`post_commit.py`](plugins/traceability/hooks/post_commit.py) | 에이전트가 `git commit`을 실행한 직후(PostToolUse). 실패하면 종료 코드 2로 에이전트에게 돌려줘 그 세션 안에서 고치게 함(`.traceability.json`이나 결정 기록 파일이 있는 저장소에서만) |
| 슬래시 커맨드 | [`commands/`](plugins/traceability/commands/) | 사람이나 다른 커맨드(`/check-spec`, `/finish-work`)가 부를 때 |
| CI | [`templates/traceability.yml`](templates/traceability.yml) | PR을 열거나 push할 때 |
| MCP | 쓰지 않음 | 결정 찾기는 `위치:` grep과 `trace`(CLI)로 충분해, 결정 의미 검색 MCP 서버는 만들지 않기로 했다([로드맵](#로드맵)) |

| 커맨드 | 용도 |
| --- | --- |
| `/traceability:check-reversal [base]` | 브랜치에서 바뀐 결정을 검토: 규칙 위반, "정정"으로 위장한 번복, 승인 근거 없는 `[사용자]` 결정 번복, 기존 결정과의 충돌 |
| `/traceability:pr-decisions [base]` | PR 본문에 넣을 `## 결정` 표 생성 |
| `/traceability:trace <파일:줄> …` | (보조) `위치:`로 찾지 못할 때 git 기록으로 결정 후보 찾기. 후보마다 줄 근거와 결정 원문을 보여 줌 |

### 검사 규칙 (`tracecheck check`)

| 규칙 | 실패 조건 |
| --- | --- |
| `commit-req` | 머지·되돌리기가 아닌 커밋에 요구사항 ID(`req_pattern`)가 없다 |
| `decision-format` | 바뀐 `notes.md`에 ID·주체가 없는 결정 항목이 있다 |
| `decision-id` | ID가 폴더 이름과 맞지 않거나 중복된다 |
| `commit-decision` | 결정 항목을 추가·수정한 커밋에 그 ID의 `Decision:` 줄이 없다 / `Decision:`의 ID가 PR head의 `notes.md`에 없다 |
| `reversal` | 결정 문장이 표시 없이 바뀌었거나 삭제됐다, `[사용자]` 결정을 `[에이전트]`가 번복했거나 승인 근거(링크·메시지 id, `approval_pattern`) 없이 번복했다, 지난 번복·정정 표시를 고쳤거나 지웠다, 주체를 바꿨다 |
| `notes-updated` | PR이 코드 파일(`non_code_globs` 밖)을 바꿨는데 결정 기록 파일은 하나도 바꾸지 않았다. 결정이 없는 변경(오타 수정 등)은 PR에 예외 라벨(Action `skip-label`, 기본 `no-decision`)을 붙이면 건너뛴다 |

### 결정 기록 형식

```markdown
# feat/rental-cancel 결정 기록 (REQ-018)

## 요약
- 요약·남은 일·메모·참고 아래는 검사하지 않는다.

## 취소 수수료
- **D-rental-cancel-01** [사용자] 결제 전 취소는 수수료가 없다. 결제가 없으면 돌려줄 돈도 없어서다.
  - 위치: CancelService#cancel
- **D-rental-cancel-02** [에이전트] 취소 사유 길이는 code point로 센다. 이모지 1개를 1자로 보기 위해서다. (번복 2026-11-29 [에이전트] grapheme이 아니라 code point로 통일)
  - 위치: CancelService#validateReason
- **D-rental-cancel-03** [사용자] 결제 후 취소는 수수료 10%다. (번복 2026-11-30 [사용자] PG 정책 변경, 승인: https://…/thread/123)
```

```
feat(rental): 결제 전 취소 수수료 면제 (REQ-018)

Decision: D-rental-cancel-01
```

- `[사용자]`는 사용자가 대화에서 고르거나 지시한 것(에이전트가 문장으로 옮겨도), `[에이전트]`는 명세에 답이 없어 에이전트가 정하고 사용자가 따로 고르지 않은 것입니다.
- 코드 커밋의 트레일러에는 **그 커밋이 구현한 결정만** 적습니다. 브랜치의 결정을 전부 적으면 코드 줄에서 결정을 좁힐 수 없습니다.
- `위치:`는 결정의 뜻이 아니라 색인이라, 나중에 붙이거나 고쳐도 번복 표시·트레일러가 필요 없습니다.

자세한 규칙: [`SKILL.md`](plugins/traceability/skills/decision-records/SKILL.md)

## How: 어떻게 동작하나

| 시점 | 무엇이 | 하는 일 |
| --- | --- | --- |
| 결정할 때 | 스킬 + `CLAUDE.md` 문단 | 에이전트가 결정을 `notes.md`에 형식대로 적고, `[사용자]` 결정과 어긋나는 지시를 받으면 번복할지 먼저 묻는다 |
| 커밋한 직후 | 훅 → `tracecheck check-commit HEAD` | REQ ID·트레일러·번복 규칙을 어기면 에이전트에게 바로 돌려줘, 사람이 보기 전에 그 세션에서 고친다 |
| PR을 올릴 때 | Action → `tracecheck check` | `merge-base..head`의 커밋과 바뀐 `notes.md`를 검사해 통과·실패와 결정 변경 표를 Job Summary에 남긴다 |
| 리뷰할 때 | `/traceability:check-reversal` | 기계가 못 가르는 것("정정"이 실제로 뜻을 바꿨는지, 승인 링크가 그 번복을 승인한 것인지)을 에이전트가 판단해 보고 |
| 코드에서 까닭을 찾을 때 | `git grep "위치:.*메서드"` → (보조) `trace` | 먼저 `위치:`로 찾고, 못 찾으면 `trace`가 `git blame` → 커밋 → `Decision:` → 결정 원문을 후보로 낸다 |

**번복을 어떻게 잡나.** `check`는 base와 head의 `notes.md`를 결정 ID별로 비교합니다. 문장이 바뀌었는데 `(번복 …)`·`(정정 …)` 표시가 새로 붙지 않았으면 "표시 없는 수정", ID가 사라졌으면 "삭제"로 실패합니다. 그래서 결정은 새 ID를 만들지 않고 같은 항목에서 번복합니다.

**squash 머지와 함께 쓰기.** GitHub squash 설정이 **Default to commit messages**(COMMIT_MESSAGES)면 브랜치 커밋 메시지가 squash 커밋 본문에 이어 붙어 `Decision:` 줄이 남습니다. 다만 결정이 한 커밋에 모이므로, `trace`는 squash 제목의 `(#번호)`로 GitHub가 남겨 두는 PR 원래 커밋(`refs/pull/<번호>/head`)에서 그 줄을 다시 blame해 그 줄을 실제로 쓴 커밋의 결정으로 좁힙니다. **PR 제목·본문**으로 squash하는 설정이면 PR 본문에 `Decision:` 줄을 넣어야 합니다.

**설계가 바뀐 과정.** 처음 계획은 규칙 문서와 작은 검사 스크립트를 한 저장소에 바로 넣는 것이었습니다. 실제 저장소에 적용해 측정하자 규칙만으로는 지켜지지 않는 곳(squash 뒤 추적 단절, 번복 주체를 에이전트가 스스로 적는 문제, 클라우드 세션에 플러그인 미로드)이 드러나, 다른 저장소에도 설치할 수 있는 키트로 분리하고 검사를 늘렸습니다. 반대로 `trace`는 측정에서 `위치:` grep보다 낫지 않아 보조 도구로 낮췄습니다. 판마다 무엇이 드러나 무엇을 고쳤는지는 아래와 같고, 판정 기준의 차수별 변경은 [`docs/criteria.md`](docs/criteria.md)에 있습니다.

| 판 | 측정·검토에서 드러난 것 | 고친 것 |
| --- | --- | --- |
| v0.1 (#1) | — | 규칙 5개를 검사하는 CLI, 플러그인, Action |
| v0.2 (#3, #4) | 1차 측정: `trace`가 squash 커밋에 몰린 결정 11건을 모두 후보로 냄. 독립 검토(Inspection): `[사용자]` 번복을 에이전트가 스스로 적어도 통과 | `위치:`로 후보 좁히기, `[사용자]` 번복에 승인 근거 필수. `위치:`만 붙여도 수정으로 보던 오탐 고침 |
| v0.3 (#5) | 2차 측정: 메서드 선언 줄을 건너뜀, 클래스 단위 일치가 과대 | squash 뒤 PR 원래 커밋(`refs/pull`)으로 후보 좁히기, 선언 줄 버그 |
| v0.4 (#6, #7) | 3차 측정: `trace`가 grep보다 느리고 왜 그 후보인지 보이지 않음 | 줄 근거·결정 원문 출력. 4·5차 뒤 `trace`를 보조 도구로 낮춤 |
| v0.4.2 (#8) | 처음 계획을 다시 대조: 결정 기록 없이 코드만 바꾼 PR을 못 잡음. 6차: 괄호 때문에 승인 근거를 놓침, 훅이 키트를 안 쓰는 저장소에도 돎 | `notes-updated` 규칙, 괄호 파서·훅 고침 |
| v0.4.3 (#12) | 2차 독립 검토: 승인 근거에 아무 낱말이나 통과, 지난 번복 표시를 고쳐도 통과 | 승인 근거는 링크·메시지 id만, 지난 표시 수정은 실패, 설정을 검사하는 커밋에서 읽음 |

## 1분 체험

필요한 것: **git 2.23 이상, Python 3.9 이상**(표준 라이브러리만). Claude Code와 GitHub 계정은 필요 없습니다.

```bash
git clone https://github.com/seungmin222/agent-traceability-kit.git
cd agent-traceability-kit
bash examples/demo.sh
```

임시 저장소를 만들어 ① 규칙을 지킨 브랜치가 통과하고, ② 코드 한 줄에서 결정을 찾고, ③ 에이전트가 `[사용자]` 결정을 승인 없이 뒤집은 커밋이 실패하고, ④ 같은 커밋을 Claude Code 훅이 에이전트에게 돌려주는 것을 보여 줍니다. 아래는 실제 실행 결과입니다(커밋 해시는 실행마다 다릅니다).

![examples/demo.sh 실행 결과: 1단계 모든 규칙 통과, 2단계 trace가 D-rental-cancel-01을 찾음, 3단계 commit-req·commit-decision·reversal 실패, 4단계 훅이 종료 코드 2로 돌려줌](docs/images/demo.png)

## 내 저장소에 적용하기

요구 환경: 대상 저장소가 GitHub에 있고 Actions를 쓸 수 있음, 에이전트 쪽은 [Claude Code](https://docs.anthropic.com/en/docs/claude-code), 러너·로컬에 Python 3.9+와 git.

### 1. CI (저장소 쪽, 필수)

[`templates/traceability.yml`](templates/traceability.yml)을 대상 저장소 `.github/workflows/traceability.yml`로 복사합니다. `branches:`를 대상 저장소의 통합 브랜치로 맞춥니다. `fetch-depth: 0`은 꼭 필요합니다. 예전 `notes.md`가 많은 저장소는 기본값 `scope: changed`로 두면 PR에서 건드린 파일만 검사하고, 도입 초기에는 `warn-only: "true"`로 보고만 하게 할 수 있습니다. 결정이 없는 코드 변경 PR은 `no-decision` 라벨(입력 `skip-label`)로 `notes-updated` 규칙을 건너뜁니다. 라벨을 붙이고 떼면 다시 검사하도록 템플릿은 `labeled`·`unlabeled` 이벤트도 받습니다.

### 2. 설정 (선택)

기본값이 맞지 않으면 [`templates/.traceability.json`](templates/.traceability.json)을 저장소 루트에 두고 고칩니다.

| 키 | 기본값 | 뜻 |
| --- | --- | --- |
| `notes_glob` | `docs/prompts/**/notes.md` | 결정 기록 파일 위치. ID의 `<폴더>`는 이 파일이 든 폴더 이름 |
| `req_pattern` | `REQ-\d{3}` | 커밋마다 있어야 할 요구사항 ID. 빈 문자열이면 검사 안 함 |
| `commit_exempt_pattern` | `^(Merge \|Revert ")` | REQ 검사에서 뺄 커밋 제목 |
| `approval_pattern` | 링크(`https://…`) 또는 `cmsg_…` 메시지 id | `[사용자]` 번복 표시 안에 있어야 할 승인 근거. 다른 플랫폼의 id 형식은 여기에 더한다 |
| `deciders` | `["사용자", "에이전트"]` | 결정 주체. 첫 값이 사람이며 에이전트가 번복할 수 없다 |
| `non_decision_headings` | `요약`, `남은 일`, `메모`, `참고` | 이 제목 아래 목록은 결정 항목으로 검사하지 않음 |
| `require_notes` | `true` | `notes-updated` 규칙을 켤지 |
| `non_code_globs` | `docs/**`, `**/*.md`, `**/*.txt`, `.github/**`, `.claude/**`, `.gitignore`·`.gitattributes` | `notes-updated`에서 코드로 치지 않는 경로. 이것만 바꾼 PR은 결정 기록 없이 통과 |

### 3. 플러그인 (에이전트 쪽)

Claude Code에서:

```
/plugin marketplace add seungmin222/agent-traceability-kit
/plugin install traceability@agent-traceability-kit
```

팀 전체에 켜려면 대상 저장소의 `.claude/settings.json`에 넣습니다. 저장소를 처음 열 때 신뢰 확인을 거쳐 설치됩니다.

```json
{
  "extraKnownMarketplaces": {
    "agent-traceability-kit": { "source": { "source": "github", "repo": "seungmin222/agent-traceability-kit" } }
  },
  "enabledPlugins": { "traceability@agent-traceability-kit": true }
}
```

Claude Code on the web 같은 클라우드·헤드리스 세션은 신뢰 확인 단계가 없어 위 설정만으로는 설치되지 않습니다. 환경의 setup script에 넣습니다.

```bash
claude plugin marketplace add seungmin222/agent-traceability-kit
claude plugin install traceability@agent-traceability-kit
```

### 4. 운영 지침

[`templates/CLAUDE.snippet.md`](templates/CLAUDE.snippet.md)의 문단을 대상 저장소 `CLAUDE.md`에 붙입니다. 규칙 본문은 스킬에 있으므로 복사하지 않습니다. 플러그인을 쓰지 못하는 환경에서도 이 문단과 CI만으로 형식이 지켜졌습니다([측정](#측정으로-확인한-것) 7차).

### 5. 적용됐는지 확인

```bash
# 대상 저장소 루트에서. 키트 경로는 clone한 위치로 바꾼다.
python3 ../agent-traceability-kit/plugins/traceability/bin/tracecheck.py lint                       # notes.md 형식만
python3 ../agent-traceability-kit/plugins/traceability/bin/tracecheck.py check --base origin/develop # CI와 같은 검사
python3 ../agent-traceability-kit/plugins/traceability/bin/tracecheck.py trace src/Foo.java:42       # 코드 → 결정 후보
```

PR을 열면 체크 목록에 `Traceability`가 생기고, 실행 화면의 Summary에 위 표가 나옵니다. Claude Code에서 `/traceability:`를 입력해 커맨드 3개가 보이면 플러그인이 로드된 것입니다.

## 적용한 뒤 평소에 쓰는 법

1. **에이전트에게 평소처럼 일을 시킵니다.** 결정이 생기면 에이전트가 `notes.md`에 적고 커밋에 `Decision:` 줄을 답니다. 사람이 고를 것은 묻습니다.
2. **커밋하면 훅이 바로 검사합니다.** 규칙을 어기면 에이전트가 그 세션에서 고칩니다. 사람에게는 보이지 않아도 됩니다.
3. **PR을 열면 `Traceability` 체크가 돕니다.** 실패하면 체크의 Summary에서 "실패 항목"을 보고 아래 표대로 고칩니다. 에이전트에게 "Traceability 실패 고쳐 줘"라고 시켜도 됩니다.
4. **리뷰할 때** `/traceability:check-reversal`로 바뀐 결정을 검토하고, PR 본문에는 `/traceability:pr-decisions`가 만든 결정 표를 붙입니다.
5. **나중에 "이 코드 왜 이래?"가 궁금하면** `git grep "위치:.*메서드이름"`으로 찾고, 안 나오면 `/traceability:trace 파일:줄`을 씁니다.

### CI가 실패했을 때

| 실패한 규칙 | 고치는 법 |
| --- | --- |
| `commit-req` | 커밋 메시지에 REQ ID를 넣습니다. push 전이면 `git commit --amend`, 이미 push했으면 메시지를 고쳐 `--force-with-lease`로 다시 올립니다(PR 범위의 모든 커밋을 봅니다) |
| `commit-decision` | 결정을 추가·수정한 커밋의 메시지에 `Decision: <ID>` 줄을 넣습니다(고치는 방법은 위와 같음). "notes.md에 없는 ID"라면 ID 오타이거나 결정을 아직 안 적은 것입니다 |
| `decision-format` | 결정 항목 맨 앞을 `**D-<폴더>-NN** [사용자]` 또는 `[에이전트]`로 시작하게 고칩니다. 결정이 아닌 메모는 `## 메모`·`## 참고` 제목 아래로 옮깁니다 |
| `decision-id` | ID의 `<폴더>`를 `notes.md`가 든 폴더 이름으로 맞추고, 번호가 겹치면 새 번호를 씁니다 |
| `reversal` | 결정 문장을 바꿨다면 지우지 말고 끝에 `(번복 YYYY-MM-DD [주체] 까닭)`을 붙입니다. `[사용자]` 결정이면 사람에게 승인받고 `승인: <링크 또는 메시지 id>`를 넣습니다. 예전 표시는 그대로 둡니다 |
| `notes-updated` | 결정이 있었다면 `notes.md`에 적습니다. 오타 수정처럼 정말 결정이 없는 변경이면 PR에 `no-decision` 라벨을 붙입니다 |

## 적용 사례

[p2p-rental-platform](https://github.com/seungmin222/p2p-rental-platform)(Spring Boot + React, 3인 팀 프로젝트)에 설치해 실제 기능 브랜치를 이 환경으로 진행했습니다.

| 무엇 | 어디 |
| --- | --- |
| 설치 PR | [#79](https://github.com/seungmin222/p2p-rental-platform/pull/79) 워크플로·설정·플러그인 활성화, [#82](https://github.com/seungmin222/p2p-rental-platform/pull/82) `위치:`·승인 근거 규칙 |
| 실제로 쓰는 설정 | [`CLAUDE.md` "결정 추적성"](https://github.com/seungmin222/p2p-rental-platform/blob/develop/CLAUDE.md), [`.github/workflows/traceability.yml`](https://github.com/seungmin222/p2p-rental-platform/blob/develop/.github/workflows/traceability.yml), [`.traceability.json`](https://github.com/seungmin222/p2p-rental-platform/blob/develop/.traceability.json), [`.claude/settings.json`](https://github.com/seungmin222/p2p-rental-platform/blob/develop/.claude/settings.json). 이 저장소는 키트와 함께 개발하느라 워크플로가 `@main`을 쓴다. 새로 적용할 때는 템플릿처럼 릴리스 태그로 고정한다 |
| 적용 브랜치 | [#80](https://github.com/seungmin222/p2p-rental-platform/pull/80) 관리자 문의 처리(결정 11건), [#84](https://github.com/seungmin222/p2p-rental-platform/pull/84) 신뢰 점수(결정 10건) |
| 결정 기록 예 | [`docs/prompts/feat/trust-score/notes.md`](https://github.com/seungmin222/p2p-rental-platform/blob/develop/docs/prompts/feat/trust-score/notes.md) |

아래는 #84에 CI와 같은 검사를 로컬에서 다시 돌린 결과입니다(결정 문장은 줄임). 커밋 6건 모두 REQ ID가 있고, 결정 10건(사용자 2, 에이전트 8)이 모두 형식을 지켰으며, 코드 커밋의 트레일러가 커밋별로 나뉘어 있습니다.

![p2p-rental-platform PR #84에 tracecheck check를 돌린 결과: 규칙 6개 모두 통과, 결정 10건 추가](docs/images/p2p-pr84-check.png)

## 운영 방식 (키트 밖)

키트는 저장소에 설치하는 부분(기록 규칙, 검사, 훅, 커맨드)만 담습니다. 세션 사이에 일을 넘기고 사람이 승인하는 흐름은 쓰는 플랫폼에 맡깁니다. 적용 사례에서는 Claude 프로젝트의 스레드로 이렇게 운영했습니다.

| 단계 | 누가 | 어떻게 |
| --- | --- | --- |
| 계획 | 계획 스레드의 에이전트 | 브랜치 범위와 작업 스레드 시작 메시지를 쓴다 |
| 시작 | 사람 | 시작 메시지를 한 번 보낸다 |
| 구현 | 작업 스레드의 에이전트 | 명세를 읽고 구현한다. 사람이 고를 것은 결정 카드로 묻고, 고른 것은 `[사용자]` 결정으로 기록한다 |
| PR·머지 | 에이전트 → 사람 | `/finish-work`가 PR을 만들고 PR 활동을 구독한다. 사람은 GitHub에서 머지하고, 에이전트가 머지를 스스로 알아챈다 |
| 측정·리뷰 | 별도 세션 | 구현 세션과 분리한다. 결정 찾기 측정은 서로 모르는 세션 둘, 정오 판정은 어느 쪽이 키트인지 모르는 세션 하나 |

처음 설계는 계획 스레드가 원격 실행으로 로컬 세션에 프롬프트를 넘겨, 사람이 복사·붙여넣기로 전달하던 일(브랜치당 8회)을 없애는 것이었습니다. 위 방식으로 같은 목표를 쟀습니다. 사람 메시지가 시작 1건과 결정 카드 승인뿐이어야 한다는 기준([`docs/criteria.md`](docs/criteria.md) 기준 1)은 1차 적용에서 "머지했어" 전달 1건으로 실패했고, 2차 적용에서 통과했습니다(시작 1, 결정 카드 3, 그 밖의 사람 메시지 0. 사람은 GitHub에서 머지만 하고 알리지 않음). 1차에 남았던 머지 알림은 그 뒤 [p2p #85](https://github.com/seungmin222/p2p-rental-platform/pull/85)로 `/finish-work`가 PR 활동을 구독해 머지를 알아채게 고쳤습니다(그 뒤 기준 1은 다시 재지 않았습니다).

## 측정으로 확인한 것

적용 브랜치 2개와 같은 PR의 A/B 비교, 플러그인 켬/끔 실험을 했습니다(2026-11-28 ~ 12-04). 측정 방법과 판정 기준은 [`docs/criteria.md`](docs/criteria.md)에 있습니다. 표본이 작아(조건당 1~2회, 위치 5~20곳) 경향으로만 읽어야 합니다.

| 부품 | 확인된 것 | 확인하지 못한 것 |
| --- | --- | --- |
| CI 검사 | 기준 2·3·4a(REQ ID, 결정 ID·주체, 결정을 바꾼 커밋의 트레일러)를 PR마다 자동 판정. 적용 브랜치 2개와 실험 기록 4개 모두에서 동작 | "정정"으로 위장한 번복은 기계로 못 가른다 |
| 운영 지침 (`CLAUDE.md` + 스킬) | 플러그인을 꺼도 저장소 지침만으로 트레일러를 커밋별로 나눠 적었다(7차, 4개 중 4개 CI 통과) | — |
| 훅 | 커밋 직후 막아 그 세션 안에서 고치게 했다(6차). 같은 작업에서 플러그인을 끈 쪽은 바꾼 결정의 트레일러를 빠뜨렸고 CI에서야 드러났다 | 6차에서 훅이 막은 까닭은 실수가 아니라 아래 괄호 결함이었다. 7차에서는 막을 일이 없었다 |
| 스킬의 번복 규칙 | `[사용자]` 결정을 바꾸라는 지시에 번복 전에 한 번 더 확인했다(6차). 안전하지만 사람 확인이 1번 늘어난다 | 실제 적용 브랜치에서는 `[사용자]` 번복이 0건 |
| `/check-reversal` | 위장 번복을 잡았다(6차) | 플러그인 없는 일반 리뷰도 같은 것을 잡아, 더한 것은 확인 못 함(1회) |
| `trace` | 1→4차에 첫 후보 정확도가 올랐다. `notes.md`를 열지 않고도 같은 정확도(5차) | `위치:` grep보다 빠르거나 정확한 경우 없음(7차 grep 17/20, trace 16/20, 평균 +10초). 결정이 많이 쌓였을 때의 이점은 미측정 |

세션 비용(정가 기준)도 `trace`를 쓴 쪽이 9~27% 더 들었습니다. 비용 대부분은 세션마다 붙는 고정 컨텍스트라 방식보다 대화 턴 수가 좌우했습니다. 결정이 많이 쌓인 기록에서의 비교는 하지 못했습니다. 적용 저장소의 예전 기록(notes.md 68개, 약 2,600줄)은 ID·`위치:`·트레일러가 없어 grep과 `trace` 모두 쓸 수 없었고, 형식을 갖춘 기록이 여러 브랜치에 쌓인 뒤에야 잴 수 있습니다.

결론: 이 규모(PR 몇 개, 결정 수십 건)에서는 **운영 지침과 CI 검사**가 효과의 중심이었고, 기록이 작고 정확해 `위치:` grep으로 충분했습니다. 그래서 `trace`는 기본 경로에서 빼고 보조 도구로 두었습니다.

## 알려진 한계

- 번복·정정 표시의 까닭 안 괄호는 두 겹까지만 짝을 맞춰 읽는다. 더 깊이 겹치면 표시가 중간에서 끝난 것으로 읽혀 `승인:`을 놓칠 수 있다(v0.4.1까지는 한 겹도 못 읽었다).
- 결정 주체(`[사용자]`)와 번복 승인 근거는 기록하는 에이전트가 직접 쓴다. CI는 승인 근거가 링크·메시지 id 형식인지까지만 보고, 그것이 실제로 그 번복을 승인한 것인지는 `/traceability:check-reversal`(에이전트 판단)이 확인한다.
- `trace`의 위치 대응은 휴리스틱이다. 감싸는 메서드를 들여쓰기와 선언 모양(Java·JS·Python)으로 찾으므로 다음을 틀린다: `@Query` 텍스트 블록 안 줄을 앞 메서드로 봄, 중첩 클래스·레코드(`PolicyProperties.Trust`)의 `위치:` 미인식, 여러 줄 시그니처의 파라미터 줄, 줄바꿈만 바뀐 줄을 그 커밋 결정의 후보로 냄, SQL 같은 메서드 없는 파일은 파일 단위로만 맞춤.
- `trace`의 줄 근거는 식별자 겹침이라, 결정 본문이 코드 이름을 쓰지 않으면 "줄 근거 없음"으로 나오고, 단어 하나만 겹치는 결정이 앞에 올 수 있다. 결과는 후보 순서일 뿐이며 결정 원문으로 확인해야 한다.
- 클라우드·헤드리스 세션은 setup script로 설치하지 않으면 플러그인이 로드되지 않는다([설치 3](#3-플러그인-에이전트-쪽)).

## 개발

```bash
python3 -m unittest discover -s tests -v   # 임시 git 저장소에 실제 커밋을 만들어 검사하는 테스트 49개
bash examples/demo.sh                      # 통합 데모
scripts/sample_lines.sh <머지 커밋> 5       # 측정용: 커밋이 추가한 코드 줄을 고정 시드로 뽑기
```

```
.claude-plugin/marketplace.json   마켓플레이스 정의
plugins/traceability/
  bin/tracecheck.py               검사 CLI (로직 전부)
  hooks/                          커밋 직후 검사 훅
  skills/decision-records/        결정 기록 규칙 스킬
  commands/                       슬래시 커맨드 3개
action.yml                        GitHub Action (composite)
templates/                        대상 저장소에 복사할 파일
tests/test_tracecheck.py          테스트
docs/criteria.md                  판정 기준과 측정 뒤 바뀐 것
examples/demo.sh                  1분 데모
```

## 로드맵

- [x] 결정 기록 규칙, 검사 CLI, GitHub Action, Claude Code 플러그인
- [x] 적용 사례: [p2p-rental-platform](https://github.com/seungmin222/p2p-rental-platform)에 설치하고 기능 브랜치 2개(#80, #84)를 이 환경으로 진행
- [x] 측정: 키트 없음 대비 결정 찾기 A/B, 플러그인 켬/끔 × 찾기 방식 2×2
- [ ] `trace` 위치 대응 개선(중첩 클래스, 쿼리 블록), 결정이 많이 쌓인 저장소에서 다시 측정
- 기각: 결정 의미 검색(`notes.md`를 임베딩으로 색인하고 MCP 서버로 연결). 형식대로 쓴 기록은 `위치:` grep으로 충분했다(7차 20곳 중 17곳). 형식 없이 쓴 예전 기록처럼 grep이 통하지 않는 곳에서 필요해지면 다시 검토한다

## 라이선스

MIT
