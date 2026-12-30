# 로컬 웹 대시보드 & HTTP API

```bash
python3 multi_ai_hub.py dashboard                 # http://127.0.0.1:8787
python3 multi_ai_hub.py dashboard --open          # 브라우저 자동 열기
python3 multi_ai_hub.py dashboard --port 9000     # 다른 포트
python3 multi_ai_hub.py dashboard --host 0.0.0.0  # (권장하지 않음 — 경고 출력)
python3 multi_ai_hub.py dashboard --verbose       # HTTP 요청 로그를 stderr로
```

- Python 표준 라이브러리 `http.server`(`ThreadingHTTPServer`)만 사용합니다.
- 기본 바인딩은 **`127.0.0.1`** — 같은 컴퓨터에서만 접속됩니다.
- 화면·스타일·스크립트가 모두 서버 코드에 인라인으로 들어 있어 **외부 요청(CDN·폰트·이미지)이 0건**입니다.
- 읽기 전용입니다. 상태를 바꾸는 일은 모두 CLI(`multi_ai_hub.py add-task / log-usage / handoff / reset ...`)에서 합니다.

종료는 터미널에서 `Ctrl+C`.

---

## 화면 구성

1. **헤더**
   - `🐙 multi-ai-hub` 로고 / 현재 갱신 시각 / 15초 자동 갱신 카운트다운
   - `↻ 새로고침` — 즉시 `/api/state` 다시 불러오기
   - `🌗 자동 / ☀️ 라이트 / 🌙 다크` — 테마 전환. `자동`은 OS의 `prefers-color-scheme`을 따르고, 선택값은 브라우저 `localStorage`에만 저장됩니다.
2. **경고 배너** — `warn`(85% 이상)은 노란색 `⚠️`, `full`(100% 이상)은 빨간색 `⛔`로 표시
3. **요약 통계 카드** — 진행 중 작업 / 열림 작업 / 완료 작업 / 한도 소진 / 한도 임박 / 프로바이더 수
4. **프로바이더 한도** — AI별 카드
   - 카드 상단 색 = `providers.json`의 `color`
   - 플랜·모델 배지, 대표 상태 배지(`여유` `임박` `소진` `무제한`)
   - 한도 창별 진행률 바(`ok` 초록 / `warn` 노랑 / `full` 빨강), `사용 / 한도 단위`, `남음 · % 사용`, `리셋: 1시간 25분 후 (03:40)`
   - 하단 메모와 `공식 안내 ↗` 링크(`docs_url`, `http(s)`만)
5. **작업 & 인계** — 작업 카드
   - `#번호`, 상태 배지(`열림` `진행 중` `막힘` `완료`), 제목, 담당 AI 칩(없으면 `AI 미지정`), 갱신 시각
   - 펼치면(`details`) 원래 프롬프트와 최근 인계(보낸 AI → 받는 AI, 시각, 요약, 다음 할 일) 표시
6. **푸터** — 데이터 폴더 경로와 CLI 안내

### 라이트 / 다크

```css
:root { --bg: #f4f6fb; --surface: #ffffff; ... }                 /* 기본: 라이트 */
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { ... } }
:root[data-theme="dark"] { ... }
```

- OS가 다크 모드면 자동으로 다크 토큰이 적용됩니다.
- 수동 전환 버튼으로 `자동 → 라이트 → 다크 → 자동 …` 순환. `data-theme` 속성으로 제어합니다.

### 자동 새로고침

- `fetch('/api/state', { cache: 'no-store' })`를 **15초마다** 호출하며, 응답의 `generated_at`으로 갱신 시각을 표시합니다.
- 서버가 꺼지면 상단에 빨간 연결 오류 배너가 뜨고, 다시 켜지면 다음 주기에 자동 복구됩니다.

---

## HTTP 엔드포인트

| 메서드 | 경로 | 설명 |
|---|---|---|
| `GET` / `HEAD` | `/` | 대시보드 HTML |
| `GET` | `/api/state` | 전체 상태 JSON (아래 스키마) |
| `GET` | `/api/health` | `{"ok": true, "app": "multi-ai-hub", "version": "1.0.0"}` |
| `GET` | `/favicon.ico` | `204 No Content` |
| 그 외 경로 | | `404 {"error": "not found"}` |
| `POST` 등 | 모든 경로 | `405 {"error": "method not allowed — dashboard is read-only"}` |

공통 응답 헤더: `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.

---

## `/api/state` 응답 스키마

실제 예시: [`examples/state.json`](examples/state.json)

```json
{
  "app": "multi-ai-hub",
  "version": "1.0.0",
  "generated_at": 1798564159.28,
  "generated_at_iso": "2026-12-30T02:09:19+09:00",
  "data_dir": "/home/you/.multi-ai-hub",
  "providers_file": "/home/you/.multi-ai-hub/providers.json",
  "provider_meta": { "version": 1, "updated": "2026-12-30", "disclaimer": "..." },
  "providers": [
    {
      "id": "claude",
      "name": "Claude",
      "vendor": "Anthropic",
      "plan": "Pro (예시)",
      "model_hint": "Sonnet / Opus",
      "color": "#d97757",
      "docs_url": "https://support.anthropic.com/",
      "notes": "...",
      "state": "full",
      "quotas": [
        {
          "id": "rolling_5h",
          "label": "5시간 창",
          "type": "rolling",
          "hours": 5.0,
          "unit": "messages",
          "used": 45,
          "limit": 45,
          "window_start": 1798546159.28,
          "remaining": 0,
          "percent": 100.0,
          "state": "full",
          "reset_at": 1798550580.0,
          "reset_at_iso": "2026-12-30T07:08:00+09:00",
          "resets_in": 6420.7
        }
      ]
    }
  ],
  "tasks": [
    {
      "id": 1,
      "title": "주간 보고서 초안 작성",
      "prompt": "...",
      "status": "active",
      "provider_id": "chatgpt",
      "provider_name": "ChatGPT",
      "provider_color": "#10a37f",
      "created_at": 1798564140.0,
      "updated_at": 1798564159.0,
      "created_at_iso": "...",
      "updated_at_iso": "...",
      "latest_handoff": {
        "id": 1,
        "task_id": 1,
        "from_provider": "claude",
        "from_name": "Claude",
        "to_provider": "chatgpt",
        "to_name": "ChatGPT",
        "summary": "...",
        "next_steps": "...",
        "lang": "ko",
        "created_at": 1798564159.0,
        "created_at_iso": "..."
      }
    }
  ],
  "recent_handoffs": [ "…최신 8건 (위와 동일한 형태)…" ],
  "counts": { "total": 3, "open": 1, "active": 1, "blocked": 0, "done": 1 },
  "alerts": [
    {
      "provider_id": "gemini",
      "provider_name": "Gemini",
      "quota_id": "daily",
      "label": "일일 요청",
      "state": "warn",
      "used": 88,
      "limit": 100,
      "unit": "requests",
      "message": "Gemini · 일일 요청 한도 임박 (88/100 requests)"
    }
  ]
}
```

### 필드 의미

- **`providers[].state`** — 소속 한도 중 가장 심각한 상태 (`unlimited` < `ok` < `warn` < `full`)
- **`quotas[].used / remaining / percent / limit`** — 현재 창(window_start ~ now) 안의 사용량 합계 기준
- **`quotas[].reset_at` / `resets_in`** — 리셋 예정 시각(epoch 초)과 남은 초.
  - `rolling`: 창 안 가장 오래된 사용 시각 + `hours` (사용 이력이 없으면 `null`)
  - `daily` / `monthly`: 다음 로컬 자정 / 다음 달 1일 00:00 (`limit: null`인 창에도 표시됨)
- **`quotas[].window_start`** — 현재 창의 시작 시각(epoch 초)
- **`tasks[].latest_handoff`** — 해당 작업의 가장 최근 인계 기록(없으면 `null`)
- **`tasks[].provider_name` / `provider_color`** — `providers.json`에서 조회한 표시용 값
- **`alerts`** — `warn`·`full` 상태인 한도 목록 (화면 상단 배너와 통계 카드의 데이터)
- **`counts`** — 상태별 작업 수 (`total`, `open`, `active`, `blocked`, `done`)

### `status --json`과의 관계

`python3 multi_ai_hub.py status --json`은 대시보드 `/api/state`와 **같은 `snapshot()` 결과**를 출력합니다. 다른 프로그램이나 미니앱, 스크립트에서 그대로 소비할 수 있습니다.

```bash
curl -s http://127.0.0.1:8787/api/state | python3 -m json.tool | less
python3 multi_ai_hub.py status --json | jq '.alerts'
```

---

## 보안 · 프라이버시 메모

- **로컬 전용 바인딩**: 기본값 `127.0.0.1`. `--host 0.0.0.0`으로 열면 같은 네트워크의 다른 기기에서 접근할 수 있고, 작업 프롬프트·요약이 그대로 보이므로 권장하지 않습니다(실행 시 경고를 출력합니다).
- **Host 헤더 검증 (DNS rebinding 방어)**: 요청의 `Host` 헤더가 `127.0.0.1` · `localhost` · `[::1]` 이면서 이 대시보드가 바인딩한 포트(생략 시 허용)가 아니면 모든 경로에 HTTP `403`을 돌려줍니다. 공격자 도메인을 127.0.0.1로 풀어도 브라우저가 보내는 `Host: attacker.example` 는 거부됩니다.
- **읽기 전용**: 상태 변경 API가 없습니다. `POST`는 `405 Method Not Allowed`로 거절하고, 그 밖의 메서드(`PUT`·`DELETE`·`PATCH`·`OPTIONS`)는 Python `BaseHTTPRequestHandler` 기본 동작대로 `501 Unsupported method` 로 거절합니다(어떤 메서드든 상태를 바꿀 수 없습니다). CSRF로 상태가 바뀔 표면이 없습니다.
- **인증 없음**: 로컬 전용 전제이므로 로그인 기능이 없습니다. 외부에 노출하지 마세요.
- **렌더링 안전성**: 작업 제목·프롬프트·요약 등 사용자 데이터는 DOM에 `textContent`로만 넣고(`innerHTML` 미사용), `providers.json`의 색상은 `#rrggbb` 형식만 허용하고 `docs_url`은 `http(s)://`만 링크로 만듭니다.
- **데이터 위치**: 서버는 실행 시점의 데이터 폴더(기본 `~/.multi-ai-hub`)를 읽습니다. `--data-dir`로 대시보드가 보는 폴더를 바꿀 수 있습니다.

---

## 문제 해결

| 증상 | 해결 |
|---|---|
| `오류: 127.0.0.1:8787 에서 서버를 열 수 없습니다` | 다른 프로그램이 포트를 쓰는 중입니다. `--port 8788`처럼 다른 포트를 지정하세요. |
| 화면이 비어 있음 | 터미널에 출력된 주소(`http://127.0.0.1:8787/`)를 직접 열어 보세요. 브라우저 확장이 `/api/state`를 막고 있지 않은지 확인하세요. |
| `⚠️ 서버에 연결할 수 없습니다` 배너 | 터미널의 `dashboard` 프로세스가 종료되었습니다. 다시 실행하면 15초 안에 자동 복구됩니다. |
| 스타일이 깨져 보임 | 아주 오래된 브라우저는 `color-mix()`가 지원되지 않을 수 있습니다. 최신 Chrome/Edge/Firefox/Safari를 사용하세요. |
