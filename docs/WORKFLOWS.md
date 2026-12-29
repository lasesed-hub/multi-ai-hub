# 실전 워크플로 모음

`multi-ai-hub`를 실제로 쓰는 상황별 레시피입니다. 명령은 모두 저장소 폴더에서 실행한다고 가정합니다.
(`alias mah='python3 /path/to/multi-ai-hub/multi_ai_hub.py'`처럼 별칭을 만들어 두면 편합니다.)

---

## 1. 한도 소진 → 다음 AI로 인계 → 완료 (기본 흐름)

가장 기본이 되는 루프입니다.

```bash
# ① 작업 시작 (원래 프롬프트를 반드시 저장)
mah add-task "주간 보고서 초안 작성" --prompt-file ./prompt.txt --provider claude

# ② AI를 쓸 때마다 사용량 기록 (--task를 붙이면 작업이 '진행 중'으로 바뀜)
mah log-usage claude 30 --task 1 --note "초안 1차 작성"
mah log-usage claude 15 --task 1 --note "수치 검증"
#   → ⛔ 한도 소진: Claude · 5시간 창 (45/45 messages)
#   → 👉 여유 있는 다른 AI: ChatGPT (100% 여유), Gemini (100% 여유)
#   → 인계: python3 multi_ai_hub.py handoff 1 --to chatgpt --summary "..." --next "..."

# ③ 인계문 생성 → 클립보드로 복사
mah handoff 1 --to chatgpt \
  --summary "표와 3문단 초안 완성. 3주차 감소 원인 문단이 비어 있음." \
  --next "3주차 원인 문단을 추가하고 800자 이내로 다듬어 줘." | pbcopy
#   (Linux/WSL: | xclip -selection clipboard)

# ④ ChatGPT 첫 메시지에 붙여넣기 → 이어서 진행 → 사용량 기록
mah log-usage chatgpt 8 --task 1 --note "3주차 문단 추가"

# ⑤ 완료 표시
mah update-task 1 --status done
```

### 왜 "원래 프롬프트"를 작업에 저장하나요?

인계문의 `## 2. 원래 요청 (프롬프트)` 칸은 `add-task --prompt`에 넣은 내용입니다. 다음 AI가 **처음부터 맥락을 다시 설명받지 않아도** 되도록, 작업을 등록할 때 원래 요청을 통째로 넣어 두는 것이 좋습니다.

- 여러 줄 프롬프트는 `--prompt-file prompt.txt`로 파일에서 읽는 게 편합니다.
- 빠뜨렸다면 나중에 `mah update-task 1 --prompt-file prompt.txt`로 채울 수 있습니다.

### 인계 이력은 어디에 남나요?

- `handoff`를 실행할 때마다 `handoffs` 테이블에 기록됩니다(보낸 AI, 받는 AI, 요약, 다음 할 일, 언어, 시각).
- 작업의 담당 AI가 자동으로 `--to` AI로 바뀌고 상태가 `진행 중`이 됩니다.
- 대시보드 작업 카드에서 펼치면 가장 최근 인계를 볼 수 있고, `status --json`의 `tasks[].latest_handoff`에도 들어 있습니다.
- 연달아 인계하면(Claude → ChatGPT → Gemini) 각각 별도 기록으로 남습니다.

---

## 2. 이미 완료한 작업을 다시 열어 인계하기

잘못 완료 처리했거나, 납품 후 수정 요청이 왔을 때:

```bash
mah handoff 5 --to claude --reopen \
  --summary "1차 납품 완료. 고객이 3번 항목 수정 요청." \
  --next "3번 항목만 고쳐서 다시 정리해 줘."
```

`--reopen` 없이 `done` 상태 작업을 인계하면 오류로 멈춥니다(실수 방지).

---

## 3. 미리보기만 하고 싶을 때 (상태를 바꾸지 않음)

```bash
mah handoff 1 --to gemini --lang en --dry-run
```

- stdout으로 인계문만 출력하고, DB 저장·담당 AI 변경을 하지 않습니다.
- 다른 AI에게 주면 어떻게 보일지 미리 확인하거나, 지금 당장은 넘기지 않고 문구만 뽑아 둘 때 유용합니다.

---

## 4. 영어로 인계하기

```bash
mah handoff 1 --to chatgpt --lang en \
  --summary "Table and first draft are done." \
  --next "Add a paragraph explaining the week-3 drop."
```

- 지시문·섹션 제목·한도 표 헤더가 영어로 바뀝니다(전체 예시: [`examples/handoff-en.md`](examples/handoff-en.md)).
- 한도 창의 `label`은 `providers.json`에 적힌 그대로 나오므로, 영어 인계문이 깔끔하려면 레지스트리의 `label`을 영어로 바꾸거나 두 파일을 나눠 `--providers`로 골라 쓰세요.

```bash
mah --providers ./providers.en.json handoff 1 --to chatgpt --lang en
```

---

## 5. 로컬 모델(Ollama)을 안전망으로 쓰기

클라우드 AI가 모두 임박/소진일 때 무료·무제한인 로컬 모델로 넘기는 패턴입니다.

```bash
# Ollama는 quota가 비어 있어 [무제한]으로 표시되고 추천에서도 여유 100%로 취급됩니다
mah log-usage ollama 3 --task 1 --note "로컬 모델로 초안 수정"
mah handoff 1 --to ollama --summary "초안 완성" --next "문장 다듬기만 로컬에서 진행"
```

`providers.json`에서 Ollama에 일일 호출 한도를 직접 넣고 싶다면:

```json
{
  "id": "ollama",
  "name": "Ollama",
  "quota": [
    { "id": "daily", "label": "일일 호출", "type": "daily", "limit": 200, "unit": "requests" }
  ]
}
```

---

## 6. 여러 AI를 나란히 써서 결과 비교하기

같은 질문을 ChatGPT와 Claude에 동시에 던지는 경우, 작업을 하나로 두고 사용량만 양쪽에 기록하면 한도 관리가 깔끔해집니다.

```bash
mah add-task "블로그 제목 10개 뽑기" --prompt "주제: 로컬 AI 활용법. 제목 10개, 20자 이내." --provider chatgpt
mah log-usage chatgpt 1 --task 4 --note "제목 10개 생성"
mah log-usage claude 1 --task 4 --note "제목 10개 생성 (비교용)"
```

- `log-usage ... --task 4`는 작업의 담당 AI를 마지막에 기록한 AI로 바꿉니다. 최종 채택한 AI로 놓고 이어 가면 됩니다.
- 어느 쪽이 한도에 닿아도 `status`에서 바로 보입니다.

---

## 7. 프로젝트별로 데이터 분리하기

회사·개인 작업을 섞지 않고 싶다면 데이터 폴더를 나눕니다.

```bash
mah --data-dir ~/.multi-ai-hub-work add-task "업무 보고서" --prompt "..."
mah --data-dir ~/.multi-ai-hub-work status
mah --data-dir ~/.multi-ai-hub-work dashboard --port 8788

# 환경변수로 고정할 수도 있습니다
export MULTI_AI_HUB_HOME=~/.multi-ai-hub-work
mah status
```

각 폴더는 독립된 `hub.db`와 `providers.json`을 갖습니다.

---

## 8. 실제 한도에 맞춰 레지스트리 손보기

`status`에서 "이 AI는 원래 이만큼 못 쓴다/더 쓸 수 있다"는 생각이 들면 `~/.multi-ai-hub/providers.json`의 `limit`·`hours`를 수정하면 즉시 다음 실행부터 반영됩니다.

```bash
python3 - <<'PY'
import json, pathlib
p = pathlib.Path.home() / ".multi-ai-hub" / "providers.json"
data = json.loads(p.read_text(encoding="utf-8"))
for prov in data["providers"]:
    if prov["id"] == "claude":
        prov["quota"][0]["limit"] = 40      # 예: 내 플랜에서 체감한 5시간 창 한도
p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
PY
mah status
```

한도를 새로 측정했거나 플랜을 바꿨다면 이렇게 바로 반영하세요. 자세한 스키마는 [PROVIDERS.md](PROVIDERS.md).

---

## 9. 잘못 기록했을 때 되돌리기

```bash
# 특정 AI의 사용량 기록만 전부 삭제
mah reset claude

# 모든 AI의 사용량 기록 삭제 (실수 방지로 --yes 필요)
mah reset --all --yes
```

- 삭제 대상은 **사용량 이벤트(`usage_events`)**뿐입니다. 작업·프롬프트·인계 이력은 남습니다.
- 이벤트는 SQLite `~/.multi-ai-hub/hub.db`에 있으므로, 아예 백업하려면 폴더째 복사하세요.

---

## 10. 대시보드를 항상 띄워 두기

```bash
# 백그라운드로 실행 (로그는 파일로)
nohup python3 multi_ai_hub.py dashboard --port 8787 > ~/.multi-ai-hub/dashboard.log 2>&1 &
```

- 브라우저 탭을 열어 두면 15초마다 자동 갱신됩니다.
- 작업을 기록하면(`log-usage`) 다음 갱신 주기 안에 대시보드에 반영됩니다.
- 종료: `pkill -f "multi_ai_hub.py dashboard"` (또는 실행한 터미널에서 `Ctrl+C`)

---

## 11. JSON으로 다른 도구와 연동하기

```bash
# 오늘 한도 임박/소진 목록만 뽑기
mah status --json | python3 -c "import json,sys; d=json.load(sys.stdin); print('\n'.join(a['message'] for a in d['alerts']) or '경고 없음')"

# 진행 중 작업의 제목만
mah list-tasks --status active --json | python3 -c "import json,sys; print('\n'.join(t['title'] for t in json.load(sys.stdin)))"

# 대시보드 API에서 직접
curl -s http://127.0.0.1:8787/api/state | python3 -m json.tool | head -40
```

- `status --json`과 `/api/state`는 같은 스냅샷 구조입니다 ([DASHBOARD.md](DASHBOARD.md#apistate-응답-스키마)).
- 종료 코드가 필요하면: 성공 `0`, 입력 오류 `2`, `Ctrl+C` `130`.
