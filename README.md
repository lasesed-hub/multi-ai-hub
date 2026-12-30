# 🐙 multi-ai-hub

**여러 AI(ChatGPT · Claude · Gemini · Ollama)의 한도·작업 로그·프롬프트 인계를 한 곳에서 관리하는 무의존성 CLI + 로컬 대시보드**

*Zero-dependency CLI + local dashboard for tracking quota, task logs and prompt handoffs across multiple AIs (ChatGPT, Claude, Gemini, Ollama).*

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](#-기술-스택)
[![Dependencies: 0](https://img.shields.io/badge/dependencies-0-brightgreen.svg)](#-기술-스택)
[![Tests: 57 passing](https://img.shields.io/badge/tests-57%20passing-success.svg)](#-테스트)

**핵심 3줄 · Key features**
- AI별 한도 레지스트리(`providers.json`)와 창별(롤링·일일·월간) 사용량·리셋 시각 자동 계산
- 85% 임박·100% 소진 경고 + 다음 AI 추천, 원클릭 Markdown 프롬프트 인계(`handoff`)
- 작업 로그(SQLite) + `127.0.0.1:8787` 읽기 전용 로컬 대시보드 — 100% 로컬

**복붙 퀵스타트 · Quick start (30초)**
```bash
git clone https://github.com/lasesed-hub/multi-ai-hub.git && cd multi-ai-hub
python3 multi_ai_hub.py add-task "demo task" --prompt "Summarize 3 bullet points" --provider claude
python3 multi_ai_hub.py status        # 한도 현황 → dashboard 로 로컬 웹 대시보드
```

---

## 한눈에 보기 (한국어)

**multi-ai-hub**는 여러 AI 서비스를 번갈아 쓰는 사람을 위한 **단일 파일 CLI(`multi_ai_hub.py`) + 초경량 로컬 웹 대시보드**입니다.
Python 3.9+ 표준 라이브러리만으로 동작하며, 외부 의존성·설치·계정·서버가 **전혀 없습니다**.

- 🧮 **한도 레지스트리(`providers.json`)**: ChatGPT / Claude / Gemini / Ollama 등 AI별 일일·롤링·월간 한도를 JSON으로 관리
- 📈 **사용량 추적과 리셋 시각**: `log-usage`로 기록하면 창별 사용량·남은 양·리셋 시각을 자동 계산 (롤링 N시간 / 일일 자정 / 월간 1일)
- ⚠️ **한도 임박·소진 경고 + 다음 AI 추천**: 85% 이상이면 `⚠️ 임박`, 100%면 `⛔ 소진`, 이어서 여유 있는 AI를 추천
- 🤝 **원클릭 프롬프트 인계**: `handoff`가 다음 AI에 **그대로 복사해 붙여넣을 Markdown 인계문**(지금까지 한 일 + 원래 프롬프트 + 다음 할 일 + 남은 한도 표)을 생성
- 🗂️ **작업 로그(SQLite)**: 작업·프롬프트·상태·담당 AI·인계 이력을 로컬 SQLite 한 파일에 보관
- 🖥️ **로컬 웹 대시보드**: `http://127.0.0.1:8787` — 라이트/다크 자동 대응, 15초 자동 새로고침, 읽기 전용
- 🔒 **100% 로컬**: 네트워크 요청·텔레메트리·계정 없음. 모든 데이터는 `~/.multi-ai-hub/`에만 저장

### At a glance (English)

**multi-ai-hub** is a zero-dependency **single-file CLI (`multi_ai_hub.py`) plus a tiny local web dashboard** for people who juggle several AI assistants (ChatGPT, Claude, Gemini, Ollama, …). Track per-window quotas and reset times in a JSON registry (`providers.json`), log usage from the CLI, get warned at 85% / blocked at 100% with a suggestion for the next AI, and generate a ready-to-paste Markdown **handoff** prompt (progress + original prompt + next steps + remaining quota table). Task state lives in a local SQLite file under `~/.multi-ai-hub/`. Nothing leaves your machine, and the dashboard binds to `127.0.0.1` only.

---

## 🤔 왜 필요한가요?

ChatGPT로 시작해서 한도에 막히면 Claude로, Claude가 막히면 Gemini로 옮겨 가는 일은 흔합니다. 그런데 옮겨 갈 때마다 이런 것들이 사라집니다.

- "어느 AI를 **얼마나 썼고**, 한도가 **언제 리셋**되는가?"
- "이 작업을 **어디까지** 했고, 원래 **무엇을 요청**했는가?"
- "다음 AI에게 **무엇을 이어서 하라고** 해야 하는가?"

multi-ai-hub는 이 세 가지를 **한 줄 명령**으로 해결합니다. AI의 API를 호출하거나 계정에 로그인하지 않습니다 — 사용량은 사용자가 직접 기록하는 **로컬 원장(ledger)** 방식이라 어떤 AI 서비스와도 충돌하지 않습니다.

---

## 🚀 빠른 시작 (30초)

```bash
# 1) 받기 (설치 과정 없음 — Python 3.9+만 있으면 끝)
git clone https://github.com/lasesed-hub/multi-ai-hub.git
cd multi-ai-hub

# 2) 작업 등록 (프롬프트·맥락까지 저장)
python3 multi_ai_hub.py add-task "주간 보고서 초안 작성" \
  --prompt "아래 판매 수치를 표로 정리하고 3문단 요약을 써 줘.
- 1주차: 120
- 2주차: 150
- 3주차: 95" \
  --provider claude

# 3) 사용량 기록 (한도가 85% / 100%에 닿으면 경고하고 다음 AI를 추천)
python3 multi_ai_hub.py log-usage claude 30 --task 1 --note "초안 1차 작성"
python3 multi_ai_hub.py log-usage claude 15 --task 1 --note "수치 검증 요청"

# 4) 한도 현황 한눈에 보기
python3 multi_ai_hub.py status

# 5) 한도에 막혔을 때: 다음 AI로 그대로 붙여넣을 인계문 생성
python3 multi_ai_hub.py handoff 1 --to chatgpt \
  --summary "표와 3문단 요약 초안까지 완성. 3주차 감소 원인 문단이 비어 있음." \
  --next "3주차 감소 원인을 한 문단 추가하고 800자 이내로 다듬어 줘."

# 6) 로컬 웹 대시보드
python3 multi_ai_hub.py dashboard       # → http://127.0.0.1:8787
```

> 기본 데이터 폴더 `~/.multi-ai-hub/`와 `providers.json`, SQLite DB는 **첫 실행 시 자동으로 생성**됩니다. `init`을 따로 부를 필요가 없습니다.

### 실제 출력 예시

**`log-usage` — 한도 소진 시:**

```text
기록됨: Claude · 15 messages · 작업 #1 · 메모 "수치 검증 요청"
  · 5시간 창: 45/45 messages (100%) · 남음 0 · 리셋 07:08 (5시간 후)
  · 주간: 45/200 messages (22%) · 남음 155 · 리셋 2027-01-06 02:08 (7일 후)
  ⛔ 한도 소진: Claude · 5시간 창 (45/45 messages)
  👉 여유 있는 다른 AI: ChatGPT (100% 여유), Gemini (100% 여유)
  인계: python3 multi_ai_hub.py handoff 1 --to chatgpt --summary "..." --next "..."
```

**`status`:**

```text
🐙 multi-ai-hub v1.0.0 — AI 한도 & 작업 현황
기준 시각: 2026-12-30 02:08 (로컬 시간)
데이터: ~/.multi-ai-hub

ChatGPT  OpenAI  Plus (예시)  [여유]
  ● 3시간 창  ░░░░░░░░░░░░░░   0%  0/80 messages  ·  남음 80  ·  리셋: 사용 없음
  ● 주간  ░░░░░░░░░░░░░░   0%  0/300 messages  ·  남음 300  ·  리셋: 사용 없음

Claude  Anthropic  Pro (예시)  [소진]
  ● 5시간 창  ██████████████ 100%  45/45 messages  ·  남음 0  ·  리셋: 07:08 (4시간 59분 후)
  ● 주간  ███░░░░░░░░░░░  22.5%  45/200 messages  ·  남음 155  ·  리셋: 2027-01-06 02:08 (6일 23시간 후)

Gemini  Google  Google AI Pro (예시)  [임박]
  ● 일일 요청  ████████████░░  88%  88/100 requests  ·  남음 12  ·  리셋: 00:00 (21시간 51분 후)

Ollama  로컬 실행  무제한 (내 PC 자원)  [무제한]
  ● 한도 없음 — 무제한 (로컬 모델 등)

작업 — 진행 중 1 · 열림 1 · 막힘 0 · 완료 1
  #1  [진행 중]  주간 보고서 초안 작성  ·  ChatGPT  ·  02:08 갱신
  #2  [열림]  랜딩 페이지 카피 다듬기  ·  미지정  ·  02:08 갱신
```

**`handoff` (전체 예시: [`docs/examples/handoff-ko.md`](docs/examples/handoff-ko.md), 영어: [`docs/examples/handoff-en.md`](docs/examples/handoff-en.md)):**

```markdown
# 🤝 AI 작업 인계 — #1 주간 보고서 초안 작성

> **받는 AI에게:** 너는 지금부터 아래 작업을 이어받는다. 이전 AI(Claude)가 남긴 맥락을 확인하고, **"3. 다음에 할 일"**부터 이어서 진행해 줘. ...

- **작업:** #1 · 주간 보고서 초안 작성
- **보낸 AI → 받는 AI:** Claude (`claude`) → ChatGPT (`chatgpt`)
- **작업 상태:** 진행 중
- **인계 시각:** 2026-12-30 02:09 (로컬 시간, 2026-12-30T02:09:19+09:00)

## 1. 여기까지 한 일
...

## 2. 원래 요청 (프롬프트)
...

## 3. 다음에 할 일
...

## 4. 참고 — 인계 시점의 남은 한도

| AI | 창 | 사용 / 한도 | 남음 | 리셋 |
|---|---|---|---|---|
| Claude | 5시간 창 | 45 / 45 messages | 0 | 07:08 (5시간 후) |
| ChatGPT | 3시간 창 | 0 / 80 messages | 80 | 사용 없음 |
```

> Markdown만 **stdout**으로 나가고 저장 안내는 **stderr**로 나갑니다. 그래서 `python3 multi_ai_hub.py handoff 1 --to chatgpt | pbcopy` 처럼 파이프로 바로 클립보드에 복사할 수 있습니다.

---

## ✨ 주요 기능

| 구분 | 내용 |
|---|---|
| **프로바이더 레지스트리** | `providers.json` 한 파일에 AI별 이름·플랜·안내 링크·한도 창(quota)을 정의. 첫 실행 시 `~/.multi-ai-hub/providers.json`으로 복사되어 자유롭게 수정 가능 |
| **한도 계산** | `rolling`(최근 N시간 창), `daily`(매일 자정 리셋), `monthly`(매월 1일 리셋) 세 가지 창 유형과 `limit: null`(무제한) 지원. 사용 이벤트 시각 기준으로 정확히 합산 |
| **리셋 시각 추적** | 롤링 창은 창 안 가장 오래된 사용 시각 + N시간, 일일·월간은 다음 로컬 자정 / 다음 달 1일 00:00 |
| **경고와 추천** | 사용률 85% 이상 `임박`, 100% 이상 `소진`. `log-usage`가 즉시 경고하고 남은 비율이 가장 높은 다른 AI를 추천 |
| **작업 로그** | `add-task` / `list-tasks` / `update-task`로 제목·프롬프트·상태(`open` `active` `blocked` `done`)·담당 AI 관리. `log-usage --task` 시 자동으로 `active` 전환 |
| **프롬프트 인계** | `handoff`로 한국어/영어(`--lang ko|en`) 인계문 생성. 원본 프롬프트 + 진행 요약 + 다음 할 일 + 양쪽 AI 남은 한도 표 + 받는 AI용 지시문 포함. DB에 인계 이력 저장 + 작업 담당 AI 자동 변경 |
| **유연한 입력** | `--prompt-file`, `--summary`, `--next`, `--out FILE`, `--dry-run`, 완료된 작업 재인계 `--reopen` |
| **로컬 대시보드** | `dashboard` 명령으로 `http://127.0.0.1:8787` 서빙. 프로바이더 카드(진행률 바·리셋 카운트다운), 작업/인계 목록, 경고 배너. `prefers-color-scheme` 자동 라이트/다크 + 수동 테마 전환(자동→라이트→다크). 외부 CDN/폰트 없음 |
| **JSON 출력** | `status --json`, `providers --json`, `list-tasks --json`으로 스크립트·미니앱 연동 |
| **안전한 로컬 동작** | 대시보드는 GET만 허용(쓰기 API 없음, POST 405), 기본 바인딩 `127.0.0.1`, 요청 `Host` 헤더가 `127.0.0.1`·`localhost`·`[::1]`(이 대시보드 포트)가 아니면 HTTP 403(DNS rebinding 방어), `--all` 초기화는 `--yes` 확인 필요 |

---

## 🛠 명령어 레퍼런스

전역 옵션은 명령 앞뒤 어디에나 쓸 수 있습니다.

| 전역 옵션 | 설명 |
|---|---|
| `--data-dir PATH` | 데이터 폴더 지정 (기본: `~/.multi-ai-hub`, 환경변수 `MULTI_AI_HUB_HOME`) |
| `--providers PATH` | 다른 `providers.json` 직접 지정 (데이터 폴더에 복사하지 않음) |
| `--no-color` | ANSI 색상 끄기 (`NO_COLOR` 환경변수도 지원) |
| `--version` | 버전 출력 |

| 명령 | 설명 | 주요 옵션 |
|---|---|---|
| `init` | 데이터 폴더·DB·providers.json 준비 (첫 실행 시 자동이므로 보통 불필요) | `--force` (providers.json을 기본값으로 덮어쓰기) |
| `providers` | 등록된 AI와 한도 설정 보기 | `--json` |
| `status` | 한도 현황 + 진행 중 작업 요약 | `--json` |
| `add-task TITLE` | 작업 등록 | `--prompt`, `--prompt-file`, `--provider`, `--status` |
| `list-tasks` | 작업 목록 | `--status all|open|active|blocked|done`, `--json` |
| `update-task ID` | 작업 수정 | `--title`, `--prompt`, `--prompt-file`, `--status`, `--provider`, `--clear-provider` |
| `log-usage PROVIDER AMOUNT` | 사용량 기록 + 한도 경고 + 다음 AI 추천 | `--unit`, `--task`, `--note` |
| `handoff TASK_ID --to PROVIDER` | 다음 AI로 붙여넣을 인계문(Markdown) 생성 | `--summary`, `--next`, `--lang ko|en`, `--out FILE`, `--dry-run`, `--reopen` |
| `reset [PROVIDER]` | 해당 AI의 사용량 기록 삭제(수동 카운터 초기화) | `--all` (전체, `--yes` 필요) |
| `dashboard` | 로컬 웹 대시보드 실행 | `--host`(기본 `127.0.0.1`), `--port`(기본 `8787`), `--open`, `--verbose` |

### 자주 쓰는 조합

```bash
# 프롬프트를 파일에서 읽어 작업 등록
python3 multi_ai_hub.py add-task "영문 문서 번역 검수" --prompt-file ./prompt.txt --provider gemini

# 작업을 완료로 표시
python3 multi_ai_hub.py update-task 3 --status done

# 추천대로 다음 AI에게 인계 + 파일로도 저장
python3 multi_ai_hub.py handoff 1 --to chatgpt --summary "표·초안 완성" --next "3주차 원인 문단 추가" \
  --out ./handoff-1.md

# 미리보기만 하고 상태는 바꾸지 않기
python3 multi_ai_hub.py handoff 1 --to gemini --lang en --dry-run

# 잘못 기록했을 때 그 AI 사용량만 초기화
python3 multi_ai_hub.py reset claude

# 전체 초기화 (실수 방지로 --yes 필요)
python3 multi_ai_hub.py reset --all --yes
```

종료 코드: 성공 `0`, 사용자 입력 오류(오류 메시지를 stderr로 출력) `2`, Ctrl+C `130`.

---

## 📋 providers.json 커스터마이징

첫 실행 시 저장소의 기본 `providers.json`이 `~/.multi-ai-hub/providers.json`으로 복사됩니다. 이 파일을 직접 편집하거나 `--providers`로 원하는 경로를 지정하세요.

```json
{
  "version": 1,
  "updated": "2026-12-30",
  "disclaimer": "아래 한도 수치는 ... 예시 기본값입니다.",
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
        { "id": "rolling_5h", "label": "5시간 창", "type": "rolling", "hours": 5, "limit": 45, "unit": "messages" },
        { "id": "weekly",     "label": "주간",       "type": "rolling", "hours": 168, "limit": 200, "unit": "messages" }
      ]
    }
  ]
}
```

| 필드 | 필수 | 설명 |
|---|---|---|
| `id` | ✅ | 영소문자·숫자·`-`·`_` (예: `chatgpt`, `claude`) |
| `name` | | 표시 이름 (없으면 `id`) |
| `quota[].type` | ✅ | `rolling` (최근 `hours`시간 창) · `daily` (매일 자정) · `monthly` (매월 1일) |
| `quota[].hours` | rolling만 | 롤링 창 길이(시간) |
| `quota[].limit` | | 한도 값. `null`이거나 `quota`가 비면 **무제한** |
| `quota[].unit` | | 집계 단위 (기본 `messages`). 같은 단위로 기록된 사용량만 합산 |
| `quota[].label` | | 표시 이름 (없으면 `id`) |

- 월간 한도 예시: `{ "id": "monthly", "label": "월간 요청", "type": "monthly", "limit": 1000, "unit": "requests" }`
- 무제한 로컬 모델: `"quota": []` (Ollama처럼 한도 없음) 또는 `"limit": null`
- 단위를 나눠 쓰고 싶으면 예: `"unit": "tokens"` 한도를 추가하고 `log-usage chatgpt 1500 --unit tokens`로 기록

자세한 설명과 예제: [`docs/PROVIDERS.md`](docs/PROVIDERS.md)

> ⚠️ **중요:** 기본 `providers.json`의 숫자(80 messages / 3h, 45 messages / 5h, 100 requests/day 등)는 각 플랜의 구조를 본뜬 **예시 기본값**입니다. AI 서비스의 한도는 플랜·모델·시점마다 자주 바뀌고 공식 수치가 고정 공개되지 않는 경우도 많으므로, 실제 사용 전 각 서비스 공식 안내를 확인하고 본인 플랜에 맞게 수정하세요.

---

## 🖥️ 로컬 웹 대시보드

```bash
python3 multi_ai_hub.py dashboard          # http://127.0.0.1:8787
python3 multi_ai_hub.py dashboard --open   # 기본 브라우저로 바로 열기
python3 multi_ai_hub.py dashboard --port 9000
```

- **한 화면 구성**: 경고 배너(임박·소진) → 요약 통계 카드 → 프로바이더별 한도 카드(진행률 바 + 남음 + 리셋 카운트다운) → 작업 & 인계 목록
- **테마**: OS 설정(`prefers-color-scheme`)에 따라 라이트/다크 **자동 전환**. 우측 상단 버튼으로 `자동 → 라이트 → 다크` 수동 전환(선택은 브라우저에만 저장)
- **자동 새로고침**: 15초마다 `/api/state` 갱신 (우측 상단에 카운트다운 표시, `↻ 새로고침` 버튼으로 즉시 갱신)
- **읽기 전용**: 쓰기 API 없음. 모든 변경은 CLI로 수행 (`POST` 요청은 `405`, `PUT`/`DELETE`/`PATCH`/`OPTIONS`는 `501`)
- **Host 헤더 검증**: `Host`가 `127.0.0.1`·`localhost`·`[::1]`(+ 현재 포트)가 아니면 `403` — DNS rebinding으로 `/api/state`를 읽어가는 것을 막습니다
- **무외부 자산**: HTML·CSS·JS 전부 서버 코드에 내장. CDN·외부 폰트·추적 없음
- **기본 바인딩**: `127.0.0.1`(로컬 전용). `--host 0.0.0.0`은 경고를 출력

| 엔드포인트 | 응답 |
|---|---|
| `GET /` | 대시보드 HTML |
| `GET /api/state` | 전체 상태 JSON (프로바이더 한도·작업·인계·카운트·경고) |
| `GET /api/health` | `{"ok": true, "app": "multi-ai-hub", "version": "..."}` |

`/api/state` 응답 예시: [`docs/examples/state.json`](docs/examples/state.json) · 자세한 설명: [`docs/DASHBOARD.md`](docs/DASHBOARD.md)

---

## 🔒 데이터 & 프라이버시

- **모든 것이 로컬**: 기본 저장 위치는 `~/.multi-ai-hub/` 한 폴더입니다.
  - `hub.db` — SQLite (작업·사용량 이벤트·인계 이력)
  - `providers.json` — 한도 레지스트리 (편집 가능한 복사본)
- **네트워크 없음**: 실행 중 외부로 나가는 요청은 0건입니다 (AI 서비스 API 호출·로그인·업로드 없음). 대시보드는 내 PC의 브라우저와 `127.0.0.1`에서만 통신하며, `Host` 헤더가 로컬 루프백(`127.0.0.1`/`localhost`/`[::1]`)이 아니면 403으로 거절합니다.
- **계정·키 없음**: API 키나 토큰을 요구하거나 저장하지 않습니다.
- **데이터 위치 변경**: `MULTI_AI_HUB_HOME=/path/to/dir` 또는 `--data-dir /path/to/dir`
- **백업**: `~/.multi-ai-hub/` 폴더를 통째로 복사하면 작업·사용량·인계 이력이 모두 백업됩니다 (SQLite 파일 하나).
- **주의**: 작업 프롬프트와 진행 요약은 DB에 그대로 저장됩니다. 대시보드 화면이나 `handoff` 출력을 다른 사람과 공유할 때는 포함된 내용을 확인하세요.

---

## 🧪 테스트

```bash
python3 -m unittest discover -s tests -v
# 또는
python3 tests/test_hub.py
```

- **57개 테스트, 외부 패키지 0개**, 약 2초 내 실행
- 검증 범위: `providers.json` 검증(중복 id, 잘못된 type, 롤링 hours 누락, null 한도 등), 작업 CRUD·검증, 사용량 합산, 롤링/일일/월간 윈도 경계와 리셋 시각 계산, 85%/100% 임박·소진 판정, 단위 불일치 무시, 무제한 프로바이더, `reset` 범위·검증, `handoff` Markdown/상태 전이/dry-run/영어/완료 작업 재인계, CLI 서브프로세스 종단 흐름·종료 코드·stdout/stderr 분리, 대시보드 HTTP(`/`, `/api/state`, `/api/health`, 404, POST 405, HEAD, 비루프백 Host 403·루프백 Host 허용)

---

## 🧱 기술 스택

- **Python 3.9+** 표준 라이브러리만 사용 (`sqlite3`, `http.server`, `argparse`, `json`, `datetime`)
- **저장**: SQLite (`hub.db`) + JSON (`providers.json`)
- **대시보드**: `http.server` + 인라인 HTML/CSS/JS (빌드 도구 0, 외부 라이브러리 0)
- **테스트**: `unittest`

---

## 📁 프로젝트 구조

```text
multi-ai-hub/
├── multi_ai_hub.py        # CLI + 로컬 웹 대시보드 (단일 파일, 표준 라이브러리만)
├── providers.json         # 기본 AI 프로바이더·한도 레지스트리 (예시 기본값)
├── tests/
│   └── test_hub.py        # 자동 검증 테스트 57개 (unittest)
├── docs/
│   ├── QUICKSTART.md      # 5분 튜토리얼
│   ├── PROVIDERS.md       # providers.json 레퍼런스
│   ├── DASHBOARD.md       # 대시보드 & HTTP API
│   ├── WORKFLOWS.md       # 실전 활용 시나리오
│   └── examples/          # 실제 실행 출력 예시 (status, handoff ko/en, state.json)
├── README.md
├── LICENSE                # MIT
└── .gitignore
```

---

## 📚 문서

- [빠른 시작 가이드](docs/QUICKSTART.md) — 처음부터 인계까지 따라 하기
- [providers.json 레퍼런스](docs/PROVIDERS.md) — 한도 창 유형, 커스텀 AI 추가, 동작 규칙
- [대시보드 & HTTP API](docs/DASHBOARD.md) — 화면 구성, `/api/state` 스키마, 보안
- [실전 워크플로](docs/WORKFLOWS.md) — 한도 소진 시 인계, 로컬 모델 폴백, 일일 루틴 등

---

## ⚠️ 참고 및 면책

- `providers.json`의 한도 수치는 **예시 기본값**이며 각 서비스의 실제 한도와 다를 수 있습니다. 실제 한도·리셋 규칙은 각 서비스의 공식 안내를 확인하세요.
- 사용량은 **수동 기록 방식**입니다. 서비스 사용량을 자동으로 읽어 오지 않으며, 각 서비스의 이용약관을 준수하는 선에서 사용하세요.
- 이 도구는 어떤 AI 서비스와도 제휴하지 않은 독립 오픈소스 프로젝트입니다.

---

# English

**multi-ai-hub** is a zero-dependency **single-file CLI + local web dashboard** (Python 3.9+ standard library only) for managing multiple AI assistants side by side.

### Features

- **Provider & quota registry (`providers.json`)** — define each AI's quotas as `rolling` (last N hours), `daily` (resets at local midnight), or `monthly` (resets on the 1st), with `limit: null` / empty `quota` for unlimited (e.g. local Ollama).
- **Usage ledger** — `log-usage PROVIDER AMOUNT [--task ID] [--note ...]` records usage events in SQLite and computes used / remaining / reset time for every window, plus warns at 85% (`warn`) and 100% (`full`) and suggests the AI with the most headroom.
- **Task log** — `add-task`, `list-tasks`, `update-task` manage title, prompt, status (`open`/`active`/`blocked`/`done`) and current provider.
- **Prompt handoff** — `handoff TASK_ID --to PROVIDER [--summary ...] [--next ...] [--lang ko|en]` prints a ready-to-paste Markdown block (progress, original prompt, next steps, remaining-quota table) to stdout, saves the handoff record, and switches the task's provider. Pipe it straight to your clipboard: `python3 multi_ai_hub.py handoff 1 --to chatgpt | pbcopy`.
- **Local dashboard** — `python3 multi_ai_hub.py dashboard` serves `http://127.0.0.1:8787`: alert banner, summary stats, provider quota cards with progress bars and reset countdowns, task & handoff list. Auto light/dark via `prefers-color-scheme` plus a manual toggle, 15-second auto refresh, read-only (`POST` → 405), rejects non-loopback `Host` headers with 403 (DNS rebinding defense), no external assets.
- **100% local** — no network calls, no telemetry, no accounts, no API keys. Data lives in `~/.multi-ai-hub/` (`hub.db` + `providers.json`). Override with `--data-dir` or `MULTI_AI_HUB_HOME`.

### Quick start

```bash
git clone https://github.com/lasesed-hub/multi-ai-hub.git
cd multi-ai-hub

python3 multi_ai_hub.py add-task "Draft weekly report" --prompt "Summarize the numbers..." --provider claude
python3 multi_ai_hub.py log-usage claude 30 --task 1 --note "first draft"
python3 multi_ai_hub.py status
python3 multi_ai_hub.py log-usage claude 15 --task 1        # 45/45 → ⛔ full + next-AI suggestion
python3 multi_ai_hub.py handoff 1 --to chatgpt --summary "Draft done" --next "Polish the intro" --lang en
python3 multi_ai_hub.py dashboard                            # http://127.0.0.1:8787
```

### Commands

| Command | Purpose |
|---|---|
| `init [--force]` | Prepare data dir / DB / providers copy (auto on first run) |
| `providers [--json]` | Show the registry |
| `status [--json]` | Quota snapshot + active tasks |
| `add-task TITLE [--prompt ...] [--prompt-file ...] [--provider ID] [--status ...]` | Create a task |
| `list-tasks [--status ...] [--json]` | List tasks |
| `update-task ID [--title ...] [--prompt ...] [--status ...] [--provider ...] [--clear-provider]` | Edit a task |
| `log-usage PROVIDER AMOUNT [--unit U] [--task ID] [--note ...]` | Record usage; warns & recommends next AI |
| `handoff TASK_ID --to PROVIDER [--summary ...] [--next ...] [--lang ko\|en] [--out FILE] [--dry-run] [--reopen]` | Generate a Markdown handoff prompt |
| `reset [PROVIDER] \| --all --yes` | Clear usage events (manual counter reset) |
| `dashboard [--host 127.0.0.1] [--port 8787] [--open]` | Run the local read-only web dashboard |

### Tests

```bash
python3 -m unittest discover -s tests -v   # 57 tests, zero dependencies, ~2s
```

### Notes & disclaimer

The numbers in the bundled `providers.json` are **illustrative defaults** modelled on common plan structures; real limits change frequently and are not always published. Check each service's official documentation and edit your `~/.multi-ai-hub/providers.json`. Usage is recorded manually — this tool never calls AI APIs or reads your accounts.

### License

[MIT](LICENSE) © multi-ai-hub contributors


---

## 🧰 More tools from @lasesed-hub

무의존성(MIT) AI 생산성 툴 시리즈입니다. 하나가 도움이 됐다면 다른 툴도 둘러보고 ⭐를 눌러 주세요 — 해외 사용자를 위해 모든 README는 영문 + 한국어입니다.

| Repo | What it does |
|---|---|
| [benefit-radar-kr](https://github.com/lasesed-hub/benefit-radar-kr) | Korean birthday perks, welfare programs & free contest deadlines in one PWA — [live demo](https://lasesed-hub.github.io/benefit-radar-kr/) |
| [multi-ai-hub](https://github.com/lasesed-hub/multi-ai-hub) **(this repo)** | Quota, task log & prompt handoff hub for ChatGPT / Claude / Gemini / Ollama (CLI + local dashboard) |
| [handoff-at-14](https://github.com/lasesed-hub/handoff-at-14) | Writes a ready-to-paste `HANDOFF.md` when your AI budget hits 14% (Claude Code skill + CLI) |
| [ai-quota-queue](https://github.com/lasesed-hub/ai-quota-queue) | Auto-pause → sequential queue scheduler that stops parallel AI calls from burning quota |
| [thermal-governor-ai](https://github.com/lasesed-hub/thermal-governor-ai) | CPU/GPU thermal guardian: warn → throttle → pause → auto-resume (dry-run by default) |
| [ps-agent-runner](https://github.com/lasesed-hub/ps-agent-runner) | Guarded PowerShell batch runner for isolated environments (dry-run by default) |
| [human-ai-desk](https://github.com/lasesed-hub/human-ai-desk) | Emergency input-lock killswitch + human desk ↔ AI workspace separation launcher & HUD |
| [hallu-guard-testbed](https://github.com/lasesed-hub/hallu-guard-testbed) | Hallucination taxonomy, zero-trust claim verifier, replay detection, rollback & freeze |
| [path-anchor-a](https://github.com/lasesed-hub/path-anchor-a) | Freezes project paths into `WORKSPACE_MAP.md` once so AI sessions stop hunting folders |

If one of these saves you time, a ⭐ on the repo helps others find it.
