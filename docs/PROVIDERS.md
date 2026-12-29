# providers.json 레퍼런스

`providers.json`은 "어떤 AI가 어떤 한도를 어떤 규칙으로 갖는지" 적어 두는 **한도 레지스트리**입니다.

- 저장소 루트의 `providers.json` = **기본 템플릿(예시 기본값)**
- 첫 실행 시 `~/.multi-ai-hub/providers.json`으로 복사되며, 이후로는 **이 사본**을 읽습니다.
- 다른 파일을 쓰고 싶으면: `python3 multi_ai_hub.py --providers /path/to/providers.json status`
  (이 경우 데이터 폴더로 복사하지 않고 해당 파일을 직접 읽습니다.)
- 데이터 폴더 자체를 바꾸려면: `--data-dir PATH` 또는 환경변수 `MULTI_AI_HUB_HOME`

> ⚠️ 기본 파일의 숫자는 각 서비스 플랜의 구조를 본뜬 **예시 기본값**입니다. 실제 한도는 모델·플랜·시점에 따라 달라지고 공식 수치가 늘 공개되는 것도 아닙니다. 실제 사용 전 각 서비스의 공식 안내를 확인하고 본인 플랜에 맞게 수정하세요.

---

## 파일 구조

```json
{
  "version": 1,
  "updated": "2026-12-30",
  "disclaimer": "선택: 자유 메모",
  "providers": [
    {
      "id": "claude",
      "name": "Claude",
      "vendor": "Anthropic",
      "plan": "Pro (예시)",
      "model_hint": "Sonnet / Opus",
      "color": "#d97757",
      "docs_url": "https://support.anthropic.com/",
      "notes": "Pro 플랜 기준 예시값입니다.",
      "quota": [
        {
          "id": "rolling_5h",
          "label": "5시간 창",
          "type": "rolling",
          "hours": 5,
          "limit": 45,
          "unit": "messages"
        },
        {
          "id": "weekly",
          "label": "주간",
          "type": "rolling",
          "hours": 168,
          "limit": 200,
          "unit": "messages"
        }
      ]
    }
  ]
}
```

### 프로바이더 필드

| 필드 | 필수 | 설명 |
|---|---|---|
| `id` | ✅ | 고유 식별자. 영소문자로 시작, 영소문자·숫자·`-`·`_`만 허용. CLI에서 `log-usage claude`, `--to claude`처럼 사용 |
| `name` | | 표시 이름 (생략 시 `id`). CLI·대시보드·인계문에 표시되며 대소문자 구분 없이 `id` 대신 쓸 수도 있음 |
| `vendor` | | 제공사 표시 (예: `OpenAI`) |
| `plan` | | 플랜 배지 (예: `Plus (예시)`) |
| `model_hint` | | 참고 모델명 (대시보드의 회색 칩) |
| `color` | | 대시보드 카드 상단 색 (`#rrggbb`). 잘못된 값은 기본색으로 대체 |
| `docs_url` | | 공식 안내 링크. `http(s)://`만 대시보드에 링크로 표시 |
| `notes` | | 카드 하단에 표시할 짧은 메모 |
| `quota` | | 한도 창 배열. **비어 있거나 생략하면 "한도 없음(무제한)"** |

### 한도(quota) 필드

| 필드 | 필수 | 설명 |
|---|---|---|
| `id` | | 한도 고유 id (생략 시 `q1`, `q2`, …). 프로바이더 안에서 중복 불가 |
| `label` | | 표시 이름 (생략 시 `id`) |
| `type` | ✅ | `rolling` · `daily` · `monthly` |
| `hours` | `rolling`만 ✅ | 롤링 창 길이(시간). 소수도 가능 (`0.5` = 30분) |
| `limit` | | 한도 수치. **`null`이면 이 창은 무제한으로 표시** |
| `unit` | | 집계 단위 (기본 `messages`). 같은 프로바이더라도 단위가 다르면 서로 합산하지 않음 |

---

## 한도 창 세 가지 유형

### 1) `rolling` — 최근 N시간 창

- **계산 범위**: `now - hours` ~ `now` 사이에 기록된 사용량의 합
- **리셋 시각**: 창 안에서 **가장 오래된 사용 이벤트 시각 + `hours`** (그 사용분이 창 밖으로 빠지는 시각)
- **사용 이력이 없으면**: 리셋 시각 없음 (`사용 없음`)
- 용도: "3시간에 80개", "5시간에 45개"처럼 최근 구간 기준으로 제한되는 서비스

```json
{ "id": "rolling_3h", "label": "3시간 창", "type": "rolling", "hours": 3, "limit": 80, "unit": "messages" }
```

> 참고: 이벤트가 여러 개면 리셋 시각은 **첫 사용분이 만료되는 시점**입니다. 그때 사용량이 한 번에 0이 되는 것이 아니라 오래된 이벤트부터 하나씩 빠지므로, 실제 남은 양은 `status`의 `남음` 수치로 확인하세요.

### 2) `daily` — 매일 자정 리셋

- **계산 범위**: 오늘 로컬 00:00 ~ 지금
- **리셋 시각**: 내일 로컬 00:00
- 용도: "하루 100회" 같은 일일 캡

```json
{ "id": "daily", "label": "일일 요청", "type": "daily", "limit": 100, "unit": "requests" }
```

### 3) `monthly` — 매월 1일 리셋

- **계산 범위**: 이번 달 1일 로컬 00:00 ~ 지금
- **리셋 시각**: 다음 달 1일 로컬 00:00
- 용도: "월 1,000회" 같은 월간 캡

```json
{ "id": "monthly", "label": "월간 요청", "type": "monthly", "limit": 1000, "unit": "requests" }
```

> 모든 시간 경계는 **실행 중인 컴퓨터의 로컬 타임존** 기준입니다.

---

## 자주 쓰는 커스터마이징 예시

### 무제한 로컬 모델 (Ollama 등)

```json
{
  "id": "ollama",
  "name": "Ollama",
  "vendor": "로컬 실행",
  "color": "#7c3aed",
  "quota": []
}
```

`quota`가 비면 `status`·대시보드에서 `[무제한] · 한도 없음`으로 표시되고, 경고·추천 계산에서도 "여유 100%"로 취급됩니다. 그래도 `log-usage ollama 1`로 호출 수를 기록해 둘 수는 있습니다.

같은 프로바이더에 "한도 없는 창"을 두고 싶다면 `"limit": null`을 쓰면 됩니다.

### 토큰 단위 한도 추가

```json
{
  "id": "chatgpt",
  "name": "ChatGPT",
  "quota": [
    { "id": "rolling_3h", "label": "3시간 창", "type": "rolling", "hours": 3, "limit": 80, "unit": "messages" },
    { "id": "daily_tokens", "label": "일일 토큰", "type": "daily", "limit": 200000, "unit": "tokens" }
  ]
}
```

```bash
python3 multi_ai_hub.py log-usage chatgpt 1500 --unit tokens --note "긴 문서 요약"
```

`--unit`을 생략하면 프로바이더의 **첫 번째 한도에 적힌 단위**를 사용합니다. 단위가 다르면 그 한도에는 집계되지 않습니다.

### 새 AI 서비스 추가 (예: Perplexity)

`~/.multi-ai-hub/providers.json`의 `providers` 배열에 항목을 추가합니다.

```json
{
  "id": "perplexity",
  "name": "Perplexity",
  "vendor": "Perplexity AI",
  "plan": "Pro (예시)",
  "color": "#20808d",
  "docs_url": "https://www.perplexity.ai/",
  "notes": "예시: 하루 600회 Pro 검색 기준으로 설정",
  "quota": [
    { "id": "daily_pro", "label": "일일 Pro 검색", "type": "daily", "limit": 600, "unit": "searches" }
  ]
}
```

저장 후:

```bash
python3 multi_ai_hub.py providers
python3 multi_ai_hub.py log-usage perplexity 1 --unit searches
```

### 기본값으로 되돌리기

```bash
python3 multi_ai_hub.py init --force   # ~/.multi-ai-hub/providers.json 을 저장소 기본값으로 덮어씀
```

> `init --force`는 사용자가 수정한 내용을 모두 지웁니다. 먼저 백업해 두세요.

---

## 검증 규칙 (오류가 나면)

`providers.json`은 사용 전에 아래 규칙으로 검증됩니다. 어기면 `오류: ...` 메시지와 종료 코드 `2`로 멈추고, 어느 항목이 문제인지 알려 줍니다.

- 최상위는 JSON 객체이고 `providers`는 비어 있지 않은 배열
- 프로바이더 `id`: 필수·고유·`[a-z0-9][a-z0-9_-]*`
- `quota`는 배열 (또는 생략/`null`)
- 한도 `id`: 프로바이더 안에서 고유
- 한도 `type`: `rolling` · `daily` · `monthly` 중 하나
- `limit`: `null` 또는 0보다 큰 숫자 (문자열·0·음수 불가)
- `rolling` 타입은 0보다 큰 `hours` 필수
- `quota[].unit`: 문자열 (비우면 `messages`)

예시 오류 메시지:

```text
오류: /home/you/.multi-ai-hub/providers.json providers[1] (claude) quota[0]: rolling 타입에는 0보다 큰 'hours'(롤링 창 길이)가 필요합니다.
```

---

## 계산 규칙 요약

| 상태 | 조건 |
|---|---|
| `unlimited` | `quota` 없음, 또는 `limit: null` |
| `ok` | 사용률 < 85% |
| `warn` | 85% ≤ 사용률 < 100% |
| `full` | 사용량 ≥ 한도 |

- 프로바이더의 대표 상태 = 소속 한도들 중 **가장 심각한 상태** (`full` > `warn` > `ok` > `unlimited`)
- `percent` = `used / limit × 100` (소수 첫째 자리 반올림)
- `remaining` = `max(limit - used, 0)` (한도를 초과해 기록해도 음수가 되지 않음)
- 다음 AI 추천 = 다른 프로바이더들의 **창별 남은 비율 중 최솟값**이 큰 순서. 한도 없는 프로바이더는 100%로 취급
- 사용량 이벤트는 `log-usage`로 기록한 시각(`created_at`) 기준. 미래 시각 이벤트는 스냅샷에서 제외

---

## 참고: 기본 providers.json 값

| id | name | quota | 비고 |
|---|---|---|---|
| `chatgpt` | ChatGPT | 3시간 창 80 messages (rolling 3h) · 주간 300 messages (rolling 168h) | Plus 예시 |
| `claude` | Claude | 5시간 창 45 messages (rolling 5h) · 주간 200 messages (rolling 168h) | Pro 예시 |
| `gemini` | Gemini | 일일 100 requests (daily) | Google AI Pro 예시 |
| `ollama` | Ollama | 없음 (무제한) | 로컬 실행 |

모두 **예시 기본값**입니다. 실제 서비스 한도와 다를 수 있으니 반드시 본인 플랜 기준으로 확인·수정하세요.
