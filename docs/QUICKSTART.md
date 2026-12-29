# 5분 튜토리얼 — 처음부터 프롬프트 인계까지

이 문서는 `multi-ai-hub`를 처음 켜는 순간부터, 한도에 막힌 AI의 작업을 다른 AI로 인계하고 완료 표시하는 데까지를 실제 출력과 함께 따라갑니다.

> 준비물: Python 3.9 이상. `pip install` 같은 설치 과정은 없습니다.

---

## 1. 시작하기

```bash
git clone https://github.com/lasesed-hub/multi-ai-hub.git
cd multi-ai-hub
python3 multi_ai_hub.py --help
```

첫 실행 시 데이터 폴더(`~/.multi-ai-hub/`)가 자동으로 만들어지고, 기본 `providers.json`과 SQLite DB(`hub.db`)가 준비됩니다. 명시적으로 준비하려면:

```bash
python3 multi_ai_hub.py init
```

```text
초기화 완료 — /home/you/.multi-ai-hub
  · DB:        /home/you/.multi-ai-hub/hub.db
  · 프로바이더: /home/you/.multi-ai-hub/providers.json (기본값으로 새로 생성)
  다음: python3 multi_ai_hub.py add-task "첫 작업" --prompt "..."
```

등록된 AI와 한도 설정을 먼저 확인해 보세요.

```bash
python3 multi_ai_hub.py providers
```

```text
- chatgpt: ChatGPT  OpenAI  Plus (예시)
    · 3시간 창 (rolling_3h): 80 messages / rolling 3h
    · 주간 (weekly): 300 messages / rolling 168h
    공식 안내: https://openai.com/chatgpt/pricing
- claude: Claude  Anthropic  Pro (예시)
    · 5시간 창 (rolling_5h): 45 messages / rolling 5h
    · 주간 (weekly): 200 messages / rolling 168h
    공식 안내: https://support.anthropic.com/
- gemini: Gemini  Google  Google AI Pro (예시)
    · 일일 요청 (daily): 100 requests / daily
    공식 안내: https://support.google.com/gemini
- ollama: Ollama  로컬 실행  무제한 (내 PC 자원)
    한도: 없음 (무제한)
    공식 안내: https://ollama.com

레지스트리 파일: /home/you/.multi-ai-hub/providers.json
```

> 기본 한도는 **예시 값**입니다. 본인 플랜에 맞게 `~/.multi-ai-hub/providers.json`을 수정하세요 ([PROVIDERS.md](PROVIDERS.md)).

---

## 2. 작업 등록하기

여러 AI에게 나눠 맡길 작업을 제목과 **원래 프롬프트**와 함께 등록합니다. 프롬프트는 나중에 인계문에 그대로 실립니다.

```bash
python3 multi_ai_hub.py add-task "주간 보고서 초안 작성" \
  --prompt "아래 판매 수치를 표로 정리하고 3문단 요약을 써 줘.
- 1주차: 120
- 2주차: 150
- 3주차: 95" \
  --provider claude
```

```text
작업 #1 등록됨: 주간 보고서 초안 작성  (상태: 열림, AI: claude)
  → 사용량 기록: python3 multi_ai_hub.py log-usage claude 1 --task 1
```

- 긴 프롬프트는 파일로 넘겨도 됩니다: `--prompt-file ./prompt.txt`
- 시작 AI를 정하지 않아도 됩니다: `--provider` 생략 시 `미지정`
- 상태는 `open`(열림) · `active`(진행 중) · `blocked`(막힘) · `done`(완료)

---

## 3. 사용량 기록하기

AI에게 메시지를 보낼 때마다 얼마나 썼는지 기록합니다. **작업 번호(`--task`)를 붙이면** 그 작업이 자동으로 `진행 중`으로 바뀌고 담당 AI가 연결됩니다.

```bash
python3 multi_ai_hub.py log-usage claude 30 --task 1 --note "초안 1차 작성"
```

```text
기록됨: Claude · 30 messages · 작업 #1 · 메모 "초안 1차 작성"
  · 5시간 창: 30/45 messages (67%) · 남음 15 · 리셋 07:08 (5시간 후)
  · 주간: 30/200 messages (15%) · 남음 170 · 리셋 2027-01-06 02:08 (7일 후)
  ✅ 한도 여유 있음
```

조금 더 쓰다가 한도에 도달했다고 해 봅시다.

```bash
python3 multi_ai_hub.py log-usage claude 15 --task 1 --note "수치 검증 요청"
```

```text
기록됨: Claude · 15 messages · 작업 #1 · 메모 "수치 검증 요청"
  · 5시간 창: 45/45 messages (100%) · 남음 0 · 리셋 07:08 (5시간 후)
  · 주간: 45/200 messages (22%) · 남음 155 · 리셋 2027-01-06 02:08 (7일 후)
  ⛔ 한도 소진: Claude · 5시간 창 (45/45 messages)
  👉 여유 있는 다른 AI: ChatGPT (100% 여유), Gemini (100% 여유)
  인계: python3 multi_ai_hub.py handoff 1 --to chatgpt --summary "..." --next "..."
```

### 한도 판정 규칙

| 사용률 | 상태 | 표시 |
|---|---|---|
| 85% 미만 | `ok` | `[여유]` · `✅ 한도 여유 있음` |
| 85% 이상 100% 미만 | `warn` | `[임박]` · `⚠️ 한도 임박` |
| 100% 이상 | `full` | `[소진]` · `⛔ 한도 소진` |
| 한도 미설정(`limit: null`) / quota 없음 | `unlimited` | `[무제한]` |

- `rolling` 창은 **최근 N시간 안에 기록한 사용량**만 셉니다. 그래서 시간이 지나면 자동으로 자리가 납니다.
- `daily`는 로컬 자정, `monthly`는 다음 달 1일 00:00에 초기화됩니다.

---

## 4. 현황 한눈에 보기

```bash
python3 multi_ai_hub.py status
```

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

- `status --json`으로 같은 내용을 기계가 읽기 좋은 JSON으로 얻을 수 있습니다.
- 완료된 작업은 목록에서 접혀 보이고, 개수만 `완료 n`으로 표시됩니다.

---

## 5. 다음 AI로 인계하기

Claude가 한도에 걸렸습니다. ChatGPT로 넘겨 봅시다.

```bash
python3 multi_ai_hub.py handoff 1 --to chatgpt \
  --summary "판매 수치 표(3주차 포함)와 3문단 요약 초안까지 완성했습니다. 2주차 대비 3주차 감소 원인 설명 문단이 비어 있습니다." \
  --next "3주차 감소 원인을 추정해 한 문단 추가하고, 전체 분량을 800자 이내로 다듬어 주세요. 표는 마크다운 형식 그대로 유지해 주세요."
```

출력되는 Markdown을 그대로 복사해 ChatGPT 첫 메시지로 붙여넣으면 됩니다. (전체 예시: [`examples/handoff-ko.md`](examples/handoff-ko.md))

```markdown
# 🤝 AI 작업 인계 — #1 주간 보고서 초안 작성

> **받는 AI에게:** 너는 지금부터 아래 작업을 이어받는다. 이전 AI(Claude)가 남긴 맥락을 확인하고, **"3. 다음에 할 일"**부터 이어서 진행해 줘. ...

- **작업:** #1 · 주간 보고서 초안 작성
- **보낸 AI → 받는 AI:** Claude (`claude`) → ChatGPT (`chatgpt`)
- **작업 상태:** 진행 중
- **인계 시각:** 2026-12-30 02:09 (로컬 시간, 2026-12-30T02:09:19+09:00)

## 1. 여기까지 한 일
판매 수치 표(3주차 포함)와 3문단 요약 초안까지 완성했습니다. ...

## 2. 원래 요청 (프롬프트)
아래 판매 수치를 표로 정리하고 3문단 요약을 써 줘.
- 1주차: 120
- 2주차: 150
- 3주차: 95

## 3. 다음에 할 일
3주차 감소 원인을 추정해 한 문단 추가하고, ...

## 4. 참고 — 인계 시점의 남은 한도

| AI | 창 | 사용 / 한도 | 남음 | 리셋 |
|---|---|---|---|---|
| Claude | 5시간 창 | 45 / 45 messages | 0 | 07:08 (5시간 후) |
| Claude | 주간 | 45 / 200 messages | 155 | 2027-01-06 02:08 (7일 후) |
| ChatGPT | 3시간 창 | 0 / 80 messages | 80 | 사용 없음 |
| ChatGPT | 주간 | 0 / 300 messages | 300 | 사용 없음 |
```

`handoff`가 하는 일:

1. **stdout**에 Markdown 인계문 출력 (저장 안내는 stderr → 파이프로 클립보드 복사 가능)
2. 인계 이력을 DB(`handoffs`)에 저장
3. 작업 #1의 담당 AI를 `chatgpt`로, 상태를 `active`로 변경

유용한 옵션:

```bash
# 클립보드로 바로 복사 (macOS)
python3 multi_ai_hub.py handoff 1 --to chatgpt --summary "..." --next "..." | pbcopy

# 리눅스/WSL
python3 multi_ai_hub.py handoff 1 --to chatgpt --summary "..." --next "..." | xclip -selection clipboard

# 파일로 저장 (터미널 출력 없이 stderr 안내만)
python3 multi_ai_hub.py handoff 1 --to gemini --lang en --out ./handoff-1.md

# 미리보기만 (DB·작업 상태 변경 없음)
python3 multi_ai_hub.py handoff 1 --to gemini --lang en --dry-run
```

---

## 6. 이어서 기록하고 완료 표시하기

이제 ChatGPT에서 작업합니다.

```bash
python3 multi_ai_hub.py log-usage chatgpt 8 --task 1 --note "3주차 문단 추가, 800자 다듬기"
python3 multi_ai_hub.py update-task 1 --status done
```

```text
작업 #1 수정됨: [완료] 주간 보고서 초안 작성  ·  AI: chatgpt
```

---

## 7. 대시보드 열기

```bash
python3 multi_ai_hub.py dashboard
```

```text
🐙 multi-ai-hub 대시보드 실행 중: http://127.0.0.1:8787
   데이터: /home/you/.multi-ai-hub  ·  종료: Ctrl+C
```

브라우저에서 `http://127.0.0.1:8787`을 열면:

- 상단: 한도 임박/소진 **경고 배너**, 요약 통계(진행 중·열림·완료·소진·임박·프로바이더 수)
- 가운데: **프로바이더 카드** — 한도별 진행률 바, 남은 양, 리셋 카운트다운, 플랜 배지
- 아래: **작업 & 인계** — 작업별 상태 배지, 담당 AI, 펼치면 원래 프롬프트와 최근 인계 요약
- 우측 상단: `↻ 새로고침`, `🌗 자동/☀️ 라이트/🌙 다크` 테마 전환, 15초 자동 갱신 카운트다운

종료는 터미널에서 `Ctrl+C`.

---

## 8. 처음 상태로 되돌리기

- 특정 AI의 사용량 기록만 지우기: `python3 multi_ai_hub.py reset claude`
- 전체 사용량 기록 지우기: `python3 multi_ai_hub.py reset --all --yes`
- 한도 기본값으로 되돌리기: `python3 multi_ai_hub.py init --force` (⚠️ `~/.multi-ai-hub/providers.json` 덮어씀)
- 작업·인계 이력까지 완전히 새로 시작: `~/.multi-ai-hub/` 폴더를 백업 후 삭제

`reset`은 **사용량 이벤트만** 지웁니다. 작업과 인계 이력은 그대로 남습니다.

---

## 다음에 읽기

- [PROVIDERS.md](PROVIDERS.md) — 한도 창 설계, 커스텀 AI 추가, 검증 규칙
- [WORKFLOWS.md](WORKFLOWS.md) — 실전 시나리오 모음
- [DASHBOARD.md](DASHBOARD.md) — 대시보드와 `/api/state` JSON
