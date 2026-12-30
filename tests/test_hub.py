#!/usr/bin/env python3
"""multi-ai-hub 자동 검증 테스트.

외부 의존성 없이 Python 표준 라이브러리(unittest)만으로 전체 기능을 검증합니다.

실행:
    python3 -m unittest discover -s tests -v
    python3 tests/test_hub.py
"""

from __future__ import annotations

import datetime as dt
import http.client
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import multi_ai_hub as mah  # noqa: E402


def local_ts(year: int, month: int, day: int, hour: int = 12, minute: int = 0, second: int = 0) -> float:
    """로컬 타임존 기준 1970-01-01 이후 초(timestamp)."""
    return dt.datetime(year, month, day, hour, minute, second).astimezone().timestamp()


class BaseTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="mah-test-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.data_dir = self.tmp / "data"
        self.app = mah.HubApp(data_dir=self.data_dir)

    def provider_snap(self, snap, pid: str):
        return next(p for p in snap["providers"] if p["id"] == pid)

    def quota_snap(self, snap, pid: str, qid: str):
        return next(q for q in self.provider_snap(snap, pid)["quotas"] if q["id"] == qid)


# ---------------------------------------------------------------------------
# 프로바이더 레지스트리
# ---------------------------------------------------------------------------

class ProviderRegistryTests(BaseTestCase):
    def test_init_copies_bundled_registry_and_creates_db(self):
        info = self.app.init()
        self.assertTrue(info["copied"])
        self.assertTrue((self.data_dir / "providers.json").is_file())
        self.assertTrue((self.data_dir / "hub.db").is_file())
        self.assertEqual(info["providers_path"], str(self.data_dir / "providers.json"))

    def test_init_is_idempotent_and_respects_user_edits(self):
        self.app.init()
        providers_path = self.data_dir / "providers.json"
        raw = json.loads(providers_path.read_text(encoding="utf-8"))
        raw["providers"][0]["name"] = "My Custom Name"
        providers_path.write_text(json.dumps(raw), encoding="utf-8")

        second = self.app.init()
        self.assertFalse(second["copied"])
        self.assertIn("My Custom Name", providers_path.read_text(encoding="utf-8"))

        forced = self.app.init(force=True)
        self.assertTrue(forced["copied"])
        self.assertNotIn("My Custom Name", providers_path.read_text(encoding="utf-8"))

    def test_bundled_registry_has_core_providers(self):
        providers = self.app.load_providers()
        ids = [p["id"] for p in providers]
        for expected in ("chatgpt", "claude", "gemini", "ollama"):
            self.assertIn(expected, ids)
        ollama = self.app.get_provider("ollama")
        self.assertEqual(ollama["quota"], [])
        chatgpt = self.app.get_provider("chatgpt")
        self.assertTrue(chatgpt["quota"])

    def test_get_provider_by_name_is_case_insensitive(self):
        self.assertEqual(self.app.get_provider("ChatGPT")["id"], "chatgpt")
        self.assertEqual(self.app.get_provider("  claude ")["id"], "claude")
        with self.assertRaises(mah.HubError):
            self.app.get_provider("does-not-exist")

    def test_validate_rejects_duplicate_provider_ids(self):
        raw = {"providers": [{"id": "a", "name": "A"}, {"id": "a", "name": "A2"}]}
        with self.assertRaises(mah.HubError):
            mah.validate_providers(raw)

    def test_validate_rejects_duplicate_quota_ids(self):
        raw = {"providers": [{
            "id": "a",
            "quota": [
                {"id": "d", "type": "daily", "limit": 10},
                {"id": "d", "type": "daily", "limit": 20},
            ],
        }]}
        with self.assertRaises(mah.HubError):
            mah.validate_providers(raw)

    def test_validate_rejects_bad_quota_type(self):
        raw = {"providers": [{"id": "a", "quota": [{"id": "x", "type": "hourly", "limit": 5}]}]}
        with self.assertRaises(mah.HubError):
            mah.validate_providers(raw)

    def test_validate_rejects_rolling_without_hours(self):
        raw = {"providers": [{"id": "a", "quota": [{"id": "x", "type": "rolling", "limit": 5}]}]}
        with self.assertRaises(mah.HubError):
            mah.validate_providers(raw)

    def test_validate_rejects_non_positive_limit(self):
        raw = {"providers": [{"id": "a", "quota": [{"id": "x", "type": "daily", "limit": 0}]}]}
        with self.assertRaises(mah.HubError):
            mah.validate_providers(raw)

    def test_validate_allows_null_limit_as_unlimited(self):
        raw = {"providers": [{"id": "a", "quota": [{"id": "x", "type": "daily", "limit": None}]}]}
        providers = mah.validate_providers(raw)
        self.assertIsNone(providers[0]["quota"][0]["limit"])

    def test_validate_rejects_empty_provider_list(self):
        with self.assertRaises(mah.HubError):
            mah.validate_providers({"providers": []})


# ---------------------------------------------------------------------------
# 작업(Task) 관리
# ---------------------------------------------------------------------------

class TaskTests(BaseTestCase):
    def test_add_task_defaults(self):
        task = self.app.add_task("보고서 초안 작성", prompt="다음 데이터로 초안을 작성해 줘")
        self.assertEqual(task["id"], 1)
        self.assertEqual(task["title"], "보고서 초안 작성")
        self.assertEqual(task["prompt"], "다음 데이터로 초안을 작성해 줘")
        self.assertEqual(task["status"], "open")
        self.assertIsNone(task["provider_id"])

    def test_add_task_with_provider_and_status(self):
        task = self.app.add_task("번역", provider="Claude", status="active")
        self.assertEqual(task["provider_id"], "claude")
        self.assertEqual(task["status"], "active")

    def test_add_task_validation(self):
        with self.assertRaises(mah.HubError):
            self.app.add_task("   ")
        with self.assertRaises(mah.HubError):
            self.app.add_task("x", provider="nope")
        with self.assertRaises(mah.HubError):
            self.app.add_task("x", status="weird")

    def test_get_task_accepts_hash_prefix(self):
        task = self.app.add_task("제목")
        self.assertEqual(self.app.get_task(f"#{task['id']}")["id"], task["id"])
        with self.assertRaises(mah.HubError):
            self.app.get_task(999)
        with self.assertRaises(mah.HubError):
            self.app.get_task("abc")

    def test_list_tasks_orders_done_last_and_filters(self):
        t1 = self.app.add_task("하나", now=100)
        t2 = self.app.add_task("둘", now=200)
        t3 = self.app.add_task("셋", now=300)
        self.app.update_task(t3["id"], status="done", now=400)
        all_tasks = self.app.list_tasks()
        self.assertEqual(all_tasks[-1]["id"], t3["id"])
        self.assertEqual({t["id"] for t in self.app.list_tasks("open")}, {t1["id"], t2["id"]})
        self.assertEqual([t["id"] for t in self.app.list_tasks("done")], [t3["id"]])

    def test_update_task_fields(self):
        task = self.app.add_task("원래 제목", prompt="원래 프롬프트")
        updated = self.app.update_task(
            task["id"], title="새 제목", prompt="새 프롬프트", status="blocked", provider="gemini", now=500
        )
        self.assertEqual(updated["title"], "새 제목")
        self.assertEqual(updated["prompt"], "새 프롬프트")
        self.assertEqual(updated["status"], "blocked")
        self.assertEqual(updated["provider_id"], "gemini")
        self.assertEqual(updated["updated_at"], 500)

        cleared = self.app.update_task(task["id"], clear_provider=True, now=600)
        self.assertIsNone(cleared["provider_id"])

        none_provider = self.app.update_task(task["id"], provider="none", now=700)
        self.assertIsNone(none_provider["provider_id"])

    def test_update_task_validation(self):
        task = self.app.add_task("제목")
        with self.assertRaises(mah.HubError):
            self.app.update_task(task["id"], status="bogus")
        with self.assertRaises(mah.HubError):
            self.app.update_task(task["id"], provider="bogus")
        with self.assertRaises(mah.HubError):
            self.app.update_task(task["id"], title="  ")


# ---------------------------------------------------------------------------
# 사용량 / 한도 계산
# ---------------------------------------------------------------------------

class UsageTests(BaseTestCase):
    def test_log_usage_accumulates_and_computes_remaining(self):
        ts = local_ts(2026, 12, 30, 12)
        self.app.log_usage("chatgpt", 12, at=ts)
        snap = self.app.snapshot(now=ts)
        q = self.quota_snap(snap, "chatgpt", "rolling_3h")
        self.assertEqual(q["used"], 12)
        self.assertEqual(q["limit"], 80)
        self.assertEqual(q["remaining"], 68)
        self.assertEqual(q["percent"], 15.0)
        self.assertEqual(q["state"], "ok")
        self.assertEqual(q["reset_at"], ts + 3 * 3600)

        self.app.log_usage("chatgpt", 10, at=ts + 60)
        snap = self.app.snapshot(now=ts + 60)
        q = self.quota_snap(snap, "chatgpt", "rolling_3h")
        self.assertEqual(q["used"], 22)
        self.assertEqual(q["remaining"], 58)

    def test_log_usage_links_task_and_activates_it(self):
        ts = local_ts(2026, 12, 30, 12)
        task = self.app.add_task("초안", prompt="...")
        res = self.app.log_usage("claude", 5, task_id=task["id"], note="초안 작성", at=ts)
        self.assertEqual(res["event"]["task_id"], task["id"])
        self.assertEqual(res["event"]["note"], "초안 작성")
        self.assertEqual(res["event"]["unit"], "messages")
        updated = self.app.get_task(task["id"])
        self.assertEqual(updated["provider_id"], "claude")
        self.assertEqual(updated["status"], "active")

    def test_log_usage_validation(self):
        for bad in (0, -3, "abc", float("nan"), float("inf")):
            with self.assertRaises(mah.HubError):
                self.app.log_usage("chatgpt", bad)
        with self.assertRaises(mah.HubError):
            self.app.log_usage("unknown-ai", 1)
        with self.assertRaises(mah.HubError):
            self.app.log_usage("chatgpt", 1, task_id=42)

    def test_rolling_window_ignores_old_events(self):
        now = local_ts(2026, 12, 30, 12)
        # 6시간 전(5시간 창 밖, 주간 창 안) + 1시간 전(둘 다 안)
        self.app.log_usage("claude", 30, at=now - 6 * 3600)
        self.app.log_usage("claude", 5, at=now - 3600)
        snap = self.app.snapshot(now=now)

        q5 = self.quota_snap(snap, "claude", "rolling_5h")
        self.assertEqual(q5["used"], 5)
        self.assertEqual(q5["remaining"], 40)
        self.assertEqual(q5["reset_at"], now - 3600 + 5 * 3600)
        self.assertEqual(q5["resets_in"], 4 * 3600)

        qweek = self.quota_snap(snap, "claude", "weekly")
        self.assertEqual(qweek["used"], 35)
        self.assertEqual(qweek["remaining"], 165)

    def test_rolling_quota_without_usage_has_no_reset(self):
        snap = self.app.snapshot(now=local_ts(2026, 12, 30, 12))
        q = self.quota_snap(snap, "chatgpt", "rolling_3h")
        self.assertEqual(q["used"], 0)
        self.assertEqual(q["remaining"], 80)
        self.assertIsNone(q["reset_at"])
        self.assertIsNone(q["resets_in"])
        self.assertEqual(q["state"], "ok")

    def test_daily_window_resets_at_local_midnight(self):
        now = local_ts(2026, 12, 30, 12)
        self.app.log_usage("gemini", 100, at=local_ts(2026, 12, 29, 12))  # 어제 → 제외
        self.app.log_usage("gemini", 40, at=local_ts(2026, 12, 30, 1))
        snap = self.app.snapshot(now=now)
        q = self.quota_snap(snap, "gemini", "daily")
        self.assertEqual(q["used"], 40)
        self.assertEqual(q["remaining"], 60)
        self.assertEqual(q["reset_at"], local_ts(2026, 12, 31, 0))
        self.assertEqual(q["resets_in"], 12 * 3600)
        self.assertEqual(q["state"], "ok")

    def test_monthly_window_resets_first_of_next_month(self):
        custom = self.tmp / "custom-providers.json"
        custom.write_text(json.dumps({
            "providers": [{
                "id": "studio",
                "name": "Studio API",
                "quota": [{
                    "id": "monthly",
                    "label": "월간 요청",
                    "type": "monthly",
                    "limit": 100,
                    "unit": "requests",
                }],
            }],
        }), encoding="utf-8")
        app = mah.HubApp(data_dir=self.tmp / "studio-data", providers_file=custom)
        now = local_ts(2026, 12, 30, 12)
        app.log_usage("studio", 70, at=local_ts(2026, 11, 30, 12))  # 지난달 → 제외
        app.log_usage("studio", 30, at=local_ts(2026, 12, 1, 0, 5))
        snap = app.snapshot(now=now)
        q = self.quota_snap(snap, "studio", "monthly")
        self.assertEqual(q["used"], 30)
        self.assertEqual(q["remaining"], 70)
        self.assertEqual(q["reset_at"], local_ts(2027, 1, 1, 0))
        self.assertEqual(q["type"], "monthly")

    def test_warn_and_full_thresholds(self):
        now = local_ts(2026, 12, 30, 12)
        self.app.log_usage("gemini", 84, at=now)
        snap = self.app.snapshot(now=now)
        q = self.quota_snap(snap, "gemini", "daily")
        self.assertEqual(q["state"], "ok")
        self.assertEqual(q["percent"], 84.0)
        self.assertEqual(snap["alerts"], [])

        self.app.log_usage("gemini", 1, at=now)  # 85% → 임박
        snap = self.app.snapshot(now=now)
        q = self.quota_snap(snap, "gemini", "daily")
        self.assertEqual(q["state"], "warn")
        self.assertEqual(self.provider_snap(snap, "gemini")["state"], "warn")
        self.assertEqual(len(snap["alerts"]), 1)
        self.assertEqual(snap["alerts"][0]["state"], "warn")

        self.app.log_usage("gemini", 20, at=now)  # 105% → 소진
        snap = self.app.snapshot(now=now)
        q = self.quota_snap(snap, "gemini", "daily")
        self.assertEqual(q["used"], 105)
        self.assertEqual(q["remaining"], 0)
        self.assertEqual(q["state"], "full")
        self.assertEqual(self.provider_snap(snap, "gemini")["state"], "full")
        self.assertEqual(snap["alerts"][0]["state"], "full")

    def test_events_after_now_are_ignored(self):
        now = local_ts(2026, 12, 30, 12)
        self.app.log_usage("gemini", 50, at=now + 3600)
        snap = self.app.snapshot(now=now)
        self.assertEqual(self.quota_snap(snap, "gemini", "daily")["used"], 0)

    def test_unit_mismatch_is_not_counted_against_quota(self):
        now = local_ts(2026, 12, 30, 12)
        self.app.log_usage("chatgpt", 500, unit="tokens", at=now)
        snap = self.app.snapshot(now=now)
        self.assertEqual(self.quota_snap(snap, "chatgpt", "rolling_3h")["used"], 0)

    def test_unlimited_provider(self):
        now = local_ts(2026, 12, 30, 12)
        res = self.app.log_usage("ollama", 3, at=now)
        self.assertEqual(res["event"]["unit"], "requests")
        self.assertEqual(res["warnings"], [])
        snap = self.app.snapshot(now=now)
        p = self.provider_snap(snap, "ollama")
        self.assertEqual(p["state"], "unlimited")
        self.assertEqual(p["quotas"], [])

    def test_snapshot_counts_and_structure(self):
        now = local_ts(2026, 12, 30, 12)
        self.app.add_task("a", now=now)
        self.app.add_task("b", now=now)
        b = self.app.add_task("c", now=now)
        self.app.update_task(b["id"], status="done", now=now)
        snap = self.app.snapshot(now=now)
        self.assertEqual(snap["app"], "multi-ai-hub")
        self.assertEqual(snap["counts"], {"total": 3, "open": 2, "active": 0, "blocked": 0, "done": 1})
        self.assertIn("providers", snap)
        self.assertIn("tasks", snap)
        json.dumps(snap, ensure_ascii=False)  # JSON 직렬화 가능해야 함


# ---------------------------------------------------------------------------
# reset
# ---------------------------------------------------------------------------

class ResetTests(BaseTestCase):
    def test_reset_single_provider_keeps_others(self):
        now = local_ts(2026, 12, 30, 12)
        self.app.log_usage("claude", 10, at=now)
        self.app.log_usage("claude", 5, at=now)
        self.app.log_usage("chatgpt", 7, at=now)
        res = self.app.reset_usage("claude")
        self.assertEqual(res, {"scope": "claude", "deleted": 2})
        snap = self.app.snapshot(now=now)
        self.assertEqual(self.quota_snap(snap, "claude", "rolling_5h")["used"], 0)
        self.assertEqual(self.quota_snap(snap, "chatgpt", "rolling_3h")["used"], 7)

    def test_reset_all_and_validation(self):
        now = local_ts(2026, 12, 30, 12)
        self.app.log_usage("claude", 10, at=now)
        self.app.log_usage("chatgpt", 7, at=now)
        with self.assertRaises(mah.HubError):
            self.app.reset_usage()
        with self.assertRaises(mah.HubError):
            self.app.reset_usage("claude", all_=True)
        with self.assertRaises(mah.HubError):
            self.app.reset_usage("unknown-ai")
        res = self.app.reset_usage(all_=True)
        self.assertEqual(res, {"scope": "all", "deleted": 2})
        snap = self.app.snapshot(now=now)
        self.assertEqual(self.quota_snap(snap, "claude", "rolling_5h")["used"], 0)
        self.assertEqual(self.quota_snap(snap, "chatgpt", "rolling_3h")["used"], 0)


# ---------------------------------------------------------------------------
# 인계(handoff)
# ---------------------------------------------------------------------------

class HandoffTests(BaseTestCase):
    def _prepare_task(self, now: float):
        task = self.app.add_task(
            "주간 보고서 초안 작성",
            prompt="아래 판매 수치를 표로 정리하고 3문단 요약을 써 줘.\n- 1주차: 120\n- 2주차: 150",
            provider="claude",
        )
        self.app.log_usage("claude", 30, task_id=task["id"], note="초안 1차 작성", at=now - 600)
        self.app.log_usage("claude", 15, task_id=task["id"], note="수치 검증", at=now - 60)  # 45/45 소진
        return task

    def test_handoff_markdown_and_state_update(self):
        now = local_ts(2026, 12, 30, 12)
        task = self._prepare_task(now)
        res = self.app.create_handoff(
            task["id"], "chatgpt",
            summary="1차 초안과 표 초안까지 완성했습니다. 2주차 수치 비교 문단이 남았습니다.",
            next_steps="2주차 비교 문단을 쓰고 전체를 3문단으로 다듬어 주세요.",
            now=now,
        )
        md = res["markdown"]
        self.assertIn("# 🤝 AI 작업 인계 — #1 주간 보고서 초안 작성", md)
        self.assertIn("Claude", md)
        self.assertIn("ChatGPT", md)
        self.assertIn("1차 초안과 표 초안까지 완성", md)
        self.assertIn("2주차 비교 문단을 쓰고", md)
        self.assertIn("1주차: 120", md)
        self.assertIn("45 / 45 messages", md)
        self.assertIn("| Claude | 5시간 창 | 45 / 45 messages | 0 |", md)
        self.assertIn("## 3. 다음에 할 일", md)

        self.assertIsNotNone(res["record"])
        updated = self.app.get_task(task["id"])
        self.assertEqual(updated["provider_id"], "chatgpt")
        self.assertEqual(updated["status"], "active")

        snap = self.app.snapshot(now=now)
        latest = next(t for t in snap["tasks"] if t["id"] == task["id"])["latest_handoff"]
        self.assertEqual(latest["from_provider"], "claude")
        self.assertEqual(latest["to_provider"], "chatgpt")
        self.assertEqual(latest["summary"], res["record"] and latest["summary"])
        self.assertEqual(len(snap["recent_handoffs"]), 1)

    def test_handoff_english(self):
        now = local_ts(2026, 12, 30, 12)
        task = self._prepare_task(now)
        res = self.app.create_handoff(task["id"], "gemini", summary="Draft done", next_steps="Polish it", lang="en", now=now)
        md = res["markdown"]
        self.assertIn("# 🤝 AI Task Handoff — #1", md)
        self.assertIn("## 3. Next steps", md)
        self.assertIn("From → To", md)
        self.assertIn("Gemini", md)
        self.assertIn("Draft done", md)

    def test_handoff_dry_run_does_not_persist(self):
        now = local_ts(2026, 12, 30, 12)
        task = self._prepare_task(now)
        res = self.app.create_handoff(task["id"], "chatgpt", summary="s", now=now, dry_run=True)
        self.assertIsNone(res["record"])
        self.assertTrue(res["dry_run"])
        self.assertEqual(self.app.get_task(task["id"])["provider_id"], "claude")
        snap = self.app.snapshot(now=now)
        self.assertEqual(snap["recent_handoffs"], [])
        self.assertIn("# 🤝 AI 작업 인계", res["markdown"])

    def test_handoff_done_task_requires_reopen(self):
        now = local_ts(2026, 12, 30, 12)
        task = self.app.add_task("완료된 작업")
        self.app.update_task(task["id"], status="done", now=now)
        with self.assertRaises(mah.HubError):
            self.app.create_handoff(task["id"], "chatgpt", now=now)
        res = self.app.create_handoff(task["id"], "chatgpt", now=now, reopen=True)
        self.assertIsNotNone(res["record"])
        self.assertEqual(self.app.get_task(task["id"])["status"], "active")

    def test_handoff_validation(self):
        task = self.app.add_task("작업")
        with self.assertRaises(mah.HubError):
            self.app.create_handoff(999, "chatgpt")
        with self.assertRaises(mah.HubError):
            self.app.create_handoff(task["id"], "unknown-ai")
        with self.assertRaises(mah.HubError):
            self.app.create_handoff(task["id"], "chatgpt", lang="fr")

    def test_handoff_defaults_and_unlimited_target(self):
        now = local_ts(2026, 12, 30, 12)
        task = self.app.add_task("제목만 있는 작업")
        res = self.app.create_handoff(task["id"], "ollama", now=now)
        md = res["markdown"]
        self.assertIn("(아직 요약이 없습니다", md)
        self.assertIn("(원래 요청이 기록되지 않았습니다", md)
        self.assertIn("한도 없음 (무제한)", md)
        self.assertIn("Ollama", md)

    def test_handoff_from_unspecified_provider(self):
        now = local_ts(2026, 12, 30, 12)
        task = self.app.add_task("AI 미지정 작업")
        res = self.app.create_handoff(task["id"], "chatgpt", now=now)
        self.assertIn("(미지정)", res["markdown"])

    def test_suggest_providers_prefers_most_headroom(self):
        now = local_ts(2026, 12, 30, 12)
        self.app.log_usage("claude", 45, at=now)  # 5시간 창 소진
        self.app.log_usage("chatgpt", 40, at=now)  # 3시간 창 50%
        self.app.log_usage("gemini", 10, at=now)  # 10%
        snap = self.app.snapshot(now=now)
        suggested = mah.suggest_providers(snap, exclude_id="claude")
        ids = [p["id"] for p, _ in suggested]
        self.assertEqual(set(ids), {"chatgpt", "gemini", "ollama"})
        # ollama(무제한) 또는 여유가 가장 큰 곳이 앞에 와야 한다
        self.assertGreaterEqual(suggested[0][1], 0.9)
        self.assertNotIn("claude", ids)

    def test_suggest_providers_excludes_exhausted_provider(self):
        # 6-C: 0% remaining (full) must not be offered as "여유 있는 다른 AI".
        now = local_ts(2026, 12, 30, 12)
        self.app.log_usage("claude", 45, at=now)  # 5시간 창 소진 (0% 남음)
        self.app.log_usage("gemini", 10, at=now)  # 90% 남음
        snap = self.app.snapshot(now=now)
        suggested = mah.suggest_providers(snap, exclude_id="chatgpt")
        ids = [p["id"] for p, _ in suggested]
        self.assertNotIn("claude", ids)
        self.assertEqual(set(ids), {"gemini", "ollama"})
        self.assertTrue(all(ratio > 0 for _, ratio in suggested))

    def test_suggest_providers_empty_when_all_exhausted(self):
        now = local_ts(2026, 12, 30, 12)
        self.app.log_usage("claude", 45, at=now)
        self.app.log_usage("chatgpt", 80, at=now)
        self.app.log_usage("gemini", 100, at=now)
        snap = self.app.snapshot(now=now)
        suggested = mah.suggest_providers(snap)
        self.assertEqual([p["id"] for p, _ in suggested], ["ollama"])


# ---------------------------------------------------------------------------
# CLI (subprocess 종단 테스트)
# ---------------------------------------------------------------------------

class CliTests(BaseTestCase):
    def run_cli(self, *args: str, data_dir: Path | None = None) -> subprocess.CompletedProcess:
        cmd = [
            sys.executable, str(ROOT / "multi_ai_hub.py"),
            "--data-dir", str(data_dir or self.data_dir),
            *args,
        ]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60)

    def test_version_and_help(self):
        r = subprocess.run([sys.executable, str(ROOT / "multi_ai_hub.py"), "--version"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0)
        self.assertIn("multi-ai-hub", r.stdout)
        r = subprocess.run([sys.executable, str(ROOT / "multi_ai_hub.py"), "--help"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0)
        for cmd_name in ("status", "add-task", "log-usage", "handoff", "reset", "dashboard"):
            self.assertIn(cmd_name, r.stdout)

    def test_end_to_end_cli_flow(self):
        r = self.run_cli(
            "add-task", "블로그 초안",
            "--prompt", "주제: 로컬 AI 활용법\n분량: 800자",
            "--provider", "claude",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("작업 #1 등록됨", r.stdout)

        r = self.run_cli("log-usage", "claude", "30", "--task", "1", "--note", "초안 작성")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("기록됨: Claude", r.stdout)
        self.assertIn("30/45 messages", r.stdout)
        self.assertNotIn("\x1b[", r.stdout)

        r = self.run_cli("log-usage", "claude", "15", "--task", "1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("한도 소진", r.stdout)
        self.assertIn("여유 있는 다른 AI", r.stdout)
        self.assertIn("handoff 1 --to", r.stdout)

        r = self.run_cli("status", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        snap = json.loads(r.stdout)
        q = self.quota_snap(snap, "claude", "rolling_5h")
        self.assertEqual(q["used"], 45)
        self.assertEqual(q["state"], "full")
        self.assertEqual(snap["tasks"][0]["provider_id"], "claude")
        self.assertEqual(snap["tasks"][0]["status"], "active")

        r = self.run_cli("status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("multi-ai-hub", r.stdout)
        self.assertIn("블로그 초안", r.stdout)
        self.assertIn("[소진]", r.stdout)
        self.assertIn("45/45 messages", r.stdout)

        r = self.run_cli(
            "handoff", "1", "--to", "chatgpt",
            "--summary", "초안 뼈대 완성", "--next", "도입부 다듬기",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("# 🤝 AI 작업 인계 — #1 블로그 초안"))
        self.assertIn("초안 뼈대 완성", r.stdout)
        self.assertIn("도입부 다듬기", r.stdout)
        self.assertIn("인계 기록 저장됨", r.stderr)

        r = self.run_cli("list-tasks", "--json")
        tasks = json.loads(r.stdout)
        self.assertEqual(tasks[0]["provider_id"], "chatgpt")
        self.assertEqual(tasks[0]["status"], "active")

        r = self.run_cli("update-task", "1", "--status", "done")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("완료", r.stdout)

        r = self.run_cli("reset", "claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("2건", r.stdout)

        r = self.run_cli("providers")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("chatgpt", r.stdout)
        self.assertIn("ollama", r.stdout)

    def test_handoff_out_file(self):
        self.run_cli("add-task", "파일 저장 테스트", "--prompt", "내용")
        out = self.tmp / "handoff.md"
        r = self.run_cli("handoff", "1", "--to", "gemini", "--out", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertTrue(out.is_file())
        self.assertIn("파일 저장 테스트", out.read_text(encoding="utf-8"))

    def test_global_flags_work_after_subcommand(self):
        r = subprocess.run(
            [sys.executable, str(ROOT / "multi_ai_hub.py"), "status", "--data-dir", str(self.data_dir), "--json"],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        json.loads(r.stdout)

    def test_error_exit_codes(self):
        r = self.run_cli("log-usage", "no-such-ai", "1")
        self.assertEqual(r.returncode, 2)
        self.assertIn("오류:", r.stderr)

        r = self.run_cli("reset", "--all")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--yes", r.stderr)

        r = self.run_cli("reset", "--all", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)

        r = self.run_cli("handoff", "999", "--to", "chatgpt")
        self.assertEqual(r.returncode, 2)
        self.assertIn("오류:", r.stderr)

        r = self.run_cli("add-task", "")
        self.assertEqual(r.returncode, 2)

    def test_prompt_file_input(self):
        prompt_file = self.tmp / "prompt.txt"
        prompt_file.write_text("파일에서 읽은 긴 프롬프트\n두 번째 줄", encoding="utf-8")
        r = self.run_cli("add-task", "파일 프롬프트", "--prompt-file", str(prompt_file))
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.run_cli("list-tasks", "--json")
        self.assertIn("파일에서 읽은 긴 프롬프트", json.loads(r.stdout)[0]["prompt"])


# ---------------------------------------------------------------------------
# 로컬 웹 대시보드
# ---------------------------------------------------------------------------

class DashboardTests(BaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.app.add_task("대시보드 테스트 작업", prompt="프롬프트 내용", provider="claude")
        self.app.log_usage("claude", 45, task_id=1)
        self.app.create_handoff(1, "chatgpt", summary="요약", next_steps="다음")

        self.server = mah.make_server(self.app, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join, 2)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.port}"

    def _get(self, path: str):
        return urllib.request.urlopen(self.base + path, timeout=10)

    def test_index_html_served(self):
        with self._get("/") as res:
            self.assertEqual(res.status, 200)
            self.assertIn("text/html", res.headers["Content-Type"])
            body = res.read().decode("utf-8")
        self.assertIn("<!doctype html>", body)
        self.assertIn("multi-ai-hub", body)
        self.assertIn("prefers-color-scheme: dark", body)
        self.assertIn("/api/state", body)
        self.assertIn("data-theme", body)
        self.assertEqual(res.headers["X-Content-Type-Options"], "nosniff")

    def test_api_state_json(self):
        with self._get("/api/state") as res:
            self.assertEqual(res.status, 200)
            self.assertIn("application/json", res.headers["Content-Type"])
            state = json.loads(res.read().decode("utf-8"))
        self.assertEqual(state["app"], "multi-ai-hub")
        self.assertEqual(len(state["providers"]), 4)
        claude = next(p for p in state["providers"] if p["id"] == "claude")
        self.assertEqual(claude["state"], "full")
        self.assertEqual(state["counts"]["total"], 1)
        self.assertEqual(state["counts"]["active"], 1)
        self.assertEqual(state["tasks"][0]["provider_id"], "chatgpt")
        self.assertEqual(state["tasks"][0]["latest_handoff"]["summary"], "요약")
        self.assertTrue(state["alerts"])

    def test_api_health(self):
        with self._get("/api/health") as res:
            payload = json.loads(res.read().decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["version"], mah.__version__)

    def test_unknown_path_returns_404(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._get("/does-not-exist")
        self.assertEqual(ctx.exception.code, 404)

    def test_post_is_rejected_read_only(self):
        req = urllib.request.Request(self.base + "/api/state", data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(ctx.exception.code, 405)

    def test_head_index(self):
        req = urllib.request.Request(self.base + "/", method="HEAD")
        with urllib.request.urlopen(req, timeout=10) as res:
            self.assertEqual(res.status, 200)
            self.assertEqual(res.read(), b"")

    def _raw_request(self, method: str, path: str, host_header: str):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, headers={"Host": host_header})
            resp = conn.getresponse()
            return resp.status, resp.read().decode("utf-8", errors="replace")
        finally:
            conn.close()

    def test_foreign_host_header_is_forbidden(self):
        # 6-A: DNS rebinding — a non-loopback Host must get 403 and leak nothing.
        for host in (
            "attacker.example:8787",
            f"attacker.example:{self.port}",
            f"127.0.0.1:{self.port + 1}",
            "evil.local",
            f"127.0.0.1.evil.example:{self.port}",
        ):
            status, body = self._raw_request("GET", "/api/state", host)
            self.assertEqual(status, 403, host)
            self.assertNotIn("프롬프트 내용", body, host)
        status, body = self._raw_request("GET", "/", "attacker.example:8787")
        self.assertEqual(status, 403)

    def test_loopback_host_headers_are_accepted(self):
        for host in (
            f"127.0.0.1:{self.port}",
            f"localhost:{self.port}",
            f"[::1]:{self.port}",
            "localhost",
        ):
            status, body = self._raw_request("GET", "/api/state", host)
            self.assertEqual(status, 200, host)
            self.assertIn("프롬프트 내용", body, host)

    def test_foreign_host_post_is_403_and_local_post_is_405(self):
        status, _ = self._raw_request("POST", "/api/state", "attacker.example:8787")
        self.assertEqual(status, 403)
        status, _ = self._raw_request("POST", "/api/state", f"127.0.0.1:{self.port}")
        self.assertEqual(status, 405)


if __name__ == "__main__":
    unittest.main(verbosity=2)
