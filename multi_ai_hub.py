#!/usr/bin/env python3
"""multi-ai-hub — 여러 AI의 한도·작업 로그·프롬프트 인계를 관리하는 초경량 CLI + 로컬 대시보드.

Python 3.9+ 표준 라이브러리만으로 동작합니다 (외부 의존성 0개).

주요 명령:
    init        데이터 폴더 초기화
    providers   프로바이더/한도 레지스트리 목록
    status      한도 현황 + 진행 중 작업 요약
    add-task    작업(프롬프트 포함) 등록
    list-tasks  작업 목록
    update-task 작업 상태/프로바이더/프롬프트 수정
    log-usage   사용량 기록 (한도 임박/소진 경고 + 다음 AI 추천)
    handoff     다음 AI로 붙여넣을 인계 프롬프트(Markdown) 생성
    reset       프로바이더 사용량 카운터 초기화
    dashboard   로컬 웹 대시보드 (http://127.0.0.1:8787)
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import math
import os
import re
import shutil
import sqlite3
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

__version__ = "1.0.0"
APP_NAME = "multi-ai-hub"
DEFAULT_PORT = 8787
DEFAULT_HOST = "127.0.0.1"

REPO_DIR = Path(__file__).resolve().parent
BUNDLED_PROVIDERS = REPO_DIR / "providers.json"

TASK_STATUSES = ("open", "active", "blocked", "done")
TASK_STATUS_KO = {"open": "열림", "active": "진행 중", "blocked": "막힘", "done": "완료"}
TASK_STATUS_EN = {"open": "open", "active": "in progress", "blocked": "blocked", "done": "done"}
STATE_KO = {"ok": "여유", "warn": "임박", "full": "소진", "unlimited": "무제한"}
STATE_SEVERITY = {"unlimited": 0, "ok": 1, "warn": 2, "full": 3}
WARN_THRESHOLD = 85.0  # 사용률(%) 이상이면 '임박'
QUOTA_TYPES = ("rolling", "daily", "monthly")

SCHEMA = """
CREATE TABLE IF NOT EXISTS usage_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT    NOT NULL,
    amount      REAL    NOT NULL,
    unit        TEXT    NOT NULL DEFAULT 'messages',
    task_id     INTEGER,
    note        TEXT,
    created_at  REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_usage_provider_time
    ON usage_events (provider_id, created_at);

CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    prompt      TEXT    NOT NULL DEFAULT '',
    status      TEXT    NOT NULL DEFAULT 'open',
    provider_id TEXT,
    created_at  REAL    NOT NULL,
    updated_at  REAL    NOT NULL
);

CREATE TABLE IF NOT EXISTS handoffs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id       INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    from_provider TEXT,
    to_provider   TEXT    NOT NULL,
    summary       TEXT    NOT NULL DEFAULT '',
    next_steps    TEXT    NOT NULL DEFAULT '',
    lang          TEXT    NOT NULL DEFAULT 'ko',
    created_at    REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_handoffs_task ON handoffs (task_id, created_at);
"""


# ---------------------------------------------------------------------------
# 작은 유틸리티
# ---------------------------------------------------------------------------

class HubError(Exception):
    """사용자에게 그대로 보여줄 오류."""


_COLOR_ENABLED = False
_ANSI = {
    "bold": "1",
    "dim": "2",
    "red": "31",
    "green": "32",
    "yellow": "33",
    "blue": "34",
    "magenta": "35",
    "cyan": "36",
}


def _c(text: str, style: str) -> str:
    if not _COLOR_ENABLED:
        return text
    code = _ANSI.get(style, style)
    return f"\033[{code}m{text}\033[0m"


def default_data_dir() -> Path:
    env = os.environ.get("MULTI_AI_HUB_HOME")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".multi-ai-hub"


def fmt_num(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:.2f}".rstrip("0").rstrip(".")
    return str(value)


def fmt_ts(ts: float, with_date: bool = True) -> str:
    d = dt.datetime.fromtimestamp(ts).astimezone()
    return d.strftime("%Y-%m-%d %H:%M" if with_date else "%H:%M")


def iso_local(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def fmt_duration(seconds: float, lang: str = "ko") -> str:
    sec = int(max(0, round(seconds)))
    ko = lang == "ko"
    if sec < 60:
        return "곧" if ko else "now"
    if sec < 3600:
        minutes = sec // 60
        return f"{minutes}분" if ko else f"{minutes} min"
    if sec < 86400:
        hours, minutes = divmod(sec // 60, 60)
        if ko:
            return f"{hours}시간" + (f" {minutes}분" if minutes else "")
        return f"{hours}h" + (f" {minutes}m" if minutes else "")
    days, rem = divmod(sec, 86400)
    hours = rem // 3600
    if ko:
        return f"{days}일" + (f" {hours}시간" if hours else "")
    return f"{days}d" + (f" {hours}h" if hours else "")


def _day_bounds(now_ts: float) -> Tuple[float, float]:
    d = dt.datetime.fromtimestamp(now_ts).astimezone()
    start_dt = d.replace(hour=0, minute=0, second=0, microsecond=0)
    next_dt = (start_dt + dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start_dt.timestamp(), next_dt.timestamp()


def _month_bounds(now_ts: float) -> Tuple[float, float]:
    d = dt.datetime.fromtimestamp(now_ts).astimezone()
    first_dt = d.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    next_dt = (first_dt + dt.timedelta(days=32)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return first_dt.timestamp(), next_dt.timestamp()


def _bar(percent: float, width: int = 14) -> str:
    pct = max(0.0, min(100.0, percent))
    filled = int(round(pct / 100.0 * width))
    return "█" * filled + "░" * (width - filled)


def _parse_task_id(raw: Any) -> int:
    text = str(raw).strip().lstrip("#")
    try:
        return int(text)
    except (TypeError, ValueError):
        raise HubError(f"작업 번호가 올바르지 않습니다: {raw!r}")


def _clean_optional(text: Optional[str]) -> Optional[str]:
    if text is None:
        return None
    text = text.strip()
    return text or None


# ---------------------------------------------------------------------------
# providers.json 검증
# ---------------------------------------------------------------------------

def validate_providers(raw: Any, source: str = "providers.json") -> List[Dict[str, Any]]:
    """providers.json 데이터를 검증하고 기본값을 채워 정규화된 리스트로 돌려준다."""
    if not isinstance(raw, dict):
        raise HubError(f"{source}: 최상위는 JSON 객체여야 합니다.")
    items = raw.get("providers")
    if not isinstance(items, list) or not items:
        raise HubError(f"{source}: 'providers' 배열이 비어 있거나 없습니다.")

    providers: List[Dict[str, Any]] = []
    seen_ids = set()

    for i, item in enumerate(items):
        where = f"{source} providers[{i}]"
        if not isinstance(item, dict):
            raise HubError(f"{where}: 각 프로바이더는 JSON 객체여야 합니다.")
        pid = str(item.get("id", "")).strip().lower()
        if not pid:
            raise HubError(f"{where}: 'id'가 필요합니다.")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", pid):
            raise HubError(f"{where}: id '{pid}'는 영소문자·숫자·'-'·'_'만 쓸 수 있습니다.")
        if pid in seen_ids:
            raise HubError(f"{where}: id '{pid}'가 중복되었습니다.")
        seen_ids.add(pid)

        quota_in = item.get("quota", [])
        if quota_in is None:
            quota_in = []
        if not isinstance(quota_in, list):
            raise HubError(f"{where} ({pid}): 'quota'는 배열이어야 합니다.")

        quotas: List[Dict[str, Any]] = []
        seen_qids = set()
        for j, q in enumerate(quota_in):
            qwhere = f"{where} ({pid}) quota[{j}]"
            if not isinstance(q, dict):
                raise HubError(f"{qwhere}: 각 한도 항목은 JSON 객체여야 합니다.")
            qid = str(q.get("id") or f"q{j + 1}").strip()
            if qid in seen_qids:
                raise HubError(f"{qwhere}: 한도 id '{qid}'가 중복되었습니다.")
            seen_qids.add(qid)

            qtype = str(q.get("type", "rolling")).strip().lower()
            if qtype not in QUOTA_TYPES:
                raise HubError(f"{qwhere}: type은 {', '.join(QUOTA_TYPES)} 중 하나여야 합니다 (현재: {qtype!r}).")

            limit = q.get("limit")
            if limit is not None:
                if isinstance(limit, bool) or not isinstance(limit, (int, float)) or limit <= 0:
                    raise HubError(f"{qwhere}: 'limit'은 0보다 큰 숫자 또는 null(무제한)이어야 합니다.")
                if isinstance(limit, float) and limit.is_integer():
                    limit = int(limit)

            hours = q.get("hours")
            if qtype == "rolling":
                if isinstance(hours, bool) or not isinstance(hours, (int, float)) or hours <= 0:
                    raise HubError(f"{qwhere}: rolling 타입에는 0보다 큰 'hours'(롤링 창 길이)가 필요합니다.")
                hours = float(hours)
            else:
                hours = None

            unit = str(q.get("unit") or "messages").strip() or "messages"
            label = str(q.get("label") or qid).strip() or qid

            quotas.append({
                "id": qid,
                "label": label,
                "type": qtype,
                "hours": hours,
                "limit": limit,
                "unit": unit,
            })

        providers.append({
            "id": pid,
            "name": str(item.get("name") or pid),
            "vendor": str(item.get("vendor") or ""),
            "plan": str(item.get("plan") or ""),
            "model_hint": str(item.get("model_hint") or ""),
            "color": str(item.get("color") or "#3b6ef6"),
            "docs_url": str(item.get("docs_url") or ""),
            "notes": str(item.get("notes") or ""),
            "quota": quotas,
        })

    return providers


# ---------------------------------------------------------------------------
# 핵심 앱 로직
# ---------------------------------------------------------------------------

class HubApp:
    """SQLite(작업·사용량·인계) + providers.json(한도 레지스트리) 관리자."""

    def __init__(self, data_dir: Optional[os.PathLike | str] = None,
                 providers_file: Optional[os.PathLike | str] = None):
        self.data_dir = Path(data_dir).expanduser() if data_dir else default_data_dir()
        self.db_path = self.data_dir / "hub.db"
        self._custom_providers = Path(providers_file).expanduser() if providers_file else None
        self.providers_path = self._custom_providers or (self.data_dir / "providers.json")
        self._providers: Optional[List[Dict[str, Any]]] = None
        self._provider_meta: Dict[str, Any] = {}
        self._ready = False

    # -- 초기화 / 연결 -----------------------------------------------------

    def _raw_connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(self._raw_connect()) as conn:
            conn.executescript(SCHEMA)
            conn.commit()

    def init(self, force: bool = False) -> Dict[str, Any]:
        """데이터 폴더와 DB를 준비한다. force=True면 providers.json을 기본값으로 덮어쓴다."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        copied = False
        if self._custom_providers is not None:
            if not self._custom_providers.exists():
                raise HubError(f"프로바이더 파일을 찾을 수 없습니다: {self._custom_providers}")
        else:
            if not BUNDLED_PROVIDERS.exists():
                raise HubError(f"기본 providers.json을 찾을 수 없습니다: {BUNDLED_PROVIDERS}")
            if force or not self.providers_path.exists():
                shutil.copyfile(BUNDLED_PROVIDERS, self.providers_path)
                copied = True
        self._init_db()
        self._ready = True
        self._providers = None
        return {
            "data_dir": str(self.data_dir),
            "db_path": str(self.db_path),
            "providers_path": str(self.providers_path),
            "copied": copied,
        }

    def ensure_ready(self) -> None:
        if not self._ready:
            self.init(force=False)

    def _connect(self) -> sqlite3.Connection:
        self.ensure_ready()
        return self._raw_connect()

    # -- 프로바이더 --------------------------------------------------------

    def load_providers(self, force: bool = False) -> List[Dict[str, Any]]:
        self.ensure_ready()
        if self._providers is None or force:
            try:
                raw_text = self.providers_path.read_text(encoding="utf-8")
            except OSError as exc:
                raise HubError(f"프로바이더 파일을 읽을 수 없습니다: {self.providers_path} ({exc})")
            try:
                raw = json.loads(raw_text)
            except json.JSONDecodeError as exc:
                raise HubError(f"{self.providers_path} JSON 파싱 실패: {exc}")
            self._providers = validate_providers(raw, str(self.providers_path))
            self._provider_meta = {
                "version": raw.get("version"),
                "updated": raw.get("updated"),
                "disclaimer": raw.get("disclaimer"),
            }
        return self._providers

    def get_provider(self, key: str) -> Dict[str, Any]:
        providers = self.load_providers()
        needle = str(key or "").strip().lower().lstrip("@")
        for p in providers:
            if p["id"] == needle or p["name"].lower() == needle:
                return p
        ids = ", ".join(p["id"] for p in providers)
        raise HubError(f"알 수 없는 AI 프로바이더: {key!r}. 사용 가능: {ids}")

    @staticmethod
    def _default_unit(provider: Dict[str, Any]) -> str:
        if provider["quota"]:
            return provider["quota"][0]["unit"]
        return "requests"

    # -- 작업 --------------------------------------------------------------

    def get_task(self, task_id: Any) -> Dict[str, Any]:
        tid = _parse_task_id(task_id)
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
        if row is None:
            raise HubError(f"작업 #{tid}을(를) 찾을 수 없습니다.")
        return dict(row)

    def add_task(self, title: str, prompt: str = "", provider: Optional[str] = None,
                 status: str = "open", now: Optional[float] = None) -> Dict[str, Any]:
        title = (title or "").strip()
        if not title:
            raise HubError("작업 제목이 비어 있습니다.")
        if status not in TASK_STATUSES:
            raise HubError(f"작업 상태는 {', '.join(TASK_STATUSES)} 중 하나여야 합니다.")
        provider_id = self.get_provider(provider)["id"] if provider else None
        ts = time.time() if now is None else float(now)
        with contextlib.closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "INSERT INTO tasks (title, prompt, status, provider_id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (title, prompt or "", status, provider_id, ts, ts),
            )
            tid = cur.lastrowid
        return self.get_task(tid)

    def list_tasks(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        with contextlib.closing(self._connect()) as conn:
            if status and status != "all":
                if status not in TASK_STATUSES:
                    raise HubError(f"작업 상태는 {', '.join(TASK_STATUSES)} 또는 all 이어야 합니다.")
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE status = ? "
                    "ORDER BY CASE WHEN status = 'done' THEN 1 ELSE 0 END, updated_at DESC, id DESC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks "
                    "ORDER BY CASE WHEN status = 'done' THEN 1 ELSE 0 END, updated_at DESC, id DESC"
                ).fetchall()
        return [dict(r) for r in rows]

    def update_task(self, task_id: Any, *, title: Optional[str] = None,
                    prompt: Optional[str] = None, status: Optional[str] = None,
                    provider: Any = ..., clear_provider: bool = False,
                    now: Optional[float] = None) -> Dict[str, Any]:
        task = self.get_task(task_id)
        fields: List[str] = []
        params: List[Any] = []

        if title is not None:
            title = title.strip()
            if not title:
                raise HubError("작업 제목은 비울 수 없습니다.")
            fields.append("title = ?")
            params.append(title)
        if prompt is not None:
            fields.append("prompt = ?")
            params.append(prompt)
        if status is not None:
            if status not in TASK_STATUSES:
                raise HubError(f"작업 상태는 {', '.join(TASK_STATUSES)} 중 하나여야 합니다.")
            fields.append("status = ?")
            params.append(status)
        if clear_provider:
            fields.append("provider_id = ?")
            params.append(None)
        elif provider is not ...:
            if provider is None or str(provider).strip().lower() in ("", "none", "-"):
                fields.append("provider_id = ?")
                params.append(None)
            else:
                fields.append("provider_id = ?")
                params.append(self.get_provider(str(provider))["id"])

        if not fields:
            return task

        ts = time.time() if now is None else float(now)
        fields.append("updated_at = ?")
        params.append(ts)
        params.append(task["id"])
        with contextlib.closing(self._connect()) as conn, conn:
            conn.execute(f"UPDATE tasks SET {', '.join(fields)} WHERE id = ?", params)
        return self.get_task(task["id"])

    # -- 사용량 ------------------------------------------------------------

    def log_usage(self, provider_key: str, amount: Any, unit: Optional[str] = None,
                  task_id: Any = None, note: Optional[str] = None,
                  at: Optional[float] = None) -> Dict[str, Any]:
        provider = self.get_provider(provider_key)
        try:
            value = float(amount)
        except (TypeError, ValueError):
            raise HubError("사용량은 숫자여야 합니다.")
        if not math.isfinite(value) or value <= 0:
            raise HubError("사용량은 0보다 큰 숫자여야 합니다.")
        if value.is_integer():
            value = int(value)

        unit = (unit or "").strip() or self._default_unit(provider)
        now = time.time() if at is None else float(at)
        note_clean = _clean_optional(note)

        task = None
        if task_id is not None:
            task = self.get_task(task_id)

        with contextlib.closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "INSERT INTO usage_events (provider_id, amount, unit, task_id, note, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (provider["id"], value, unit, task["id"] if task else None, note_clean, now),
            )
            event_id = cur.lastrowid
            if task is not None:
                new_status = "active" if task["status"] == "open" else task["status"]
                conn.execute(
                    "UPDATE tasks SET provider_id = ?, status = ?, updated_at = ? WHERE id = ?",
                    (provider["id"], new_status, now, task["id"]),
                )

        snap = self.snapshot(now=now)
        provider_snap = next(p for p in snap["providers"] if p["id"] == provider["id"])
        warnings = [q for q in provider_snap["quotas"] if q["state"] in ("warn", "full")]
        return {
            "event": {
                "id": event_id,
                "provider_id": provider["id"],
                "amount": value,
                "unit": unit,
                "task_id": task["id"] if task else None,
                "note": note_clean,
                "created_at": now,
            },
            "provider": provider_snap,
            "warnings": warnings,
            "snapshot": snap,
        }

    def reset_usage(self, provider_key: Optional[str] = None, all_: bool = False) -> Dict[str, Any]:
        if all_ and provider_key:
            raise HubError("프로바이더 하나 또는 --all 중 하나만 지정하세요.")
        if not all_ and not provider_key:
            raise HubError("초기화할 프로바이더 id를 지정하거나 --all 을 붙이세요.")
        with contextlib.closing(self._connect()) as conn, conn:
            if all_:
                cur = conn.execute("DELETE FROM usage_events")
                return {"scope": "all", "deleted": cur.rowcount}
            provider = self.get_provider(provider_key or "")
            cur = conn.execute("DELETE FROM usage_events WHERE provider_id = ?", (provider["id"],))
            return {"scope": provider["id"], "deleted": cur.rowcount}

    # -- 스냅샷 ------------------------------------------------------------

    def snapshot(self, now: Optional[float] = None) -> Dict[str, Any]:
        ts = time.time() if now is None else float(now)
        providers = self.load_providers()

        with contextlib.closing(self._connect()) as conn:
            usage_rows = conn.execute(
                "SELECT provider_id, amount, unit, created_at FROM usage_events WHERE created_at <= ?",
                (ts,),
            ).fetchall()
            task_rows = conn.execute(
                "SELECT * FROM tasks "
                "ORDER BY CASE WHEN status = 'done' THEN 1 ELSE 0 END, updated_at DESC, id DESC"
            ).fetchall()
            handoff_rows = conn.execute(
                "SELECT * FROM handoffs ORDER BY created_at DESC, id DESC"
            ).fetchall()

        events: Dict[Tuple[str, str], List[Tuple[float, float]]] = {}
        for row in usage_rows:
            key = (row["provider_id"], row["unit"])
            events.setdefault(key, []).append((float(row["created_at"]), float(row["amount"])))

        providers_out: List[Dict[str, Any]] = []
        alerts: List[Dict[str, Any]] = []
        for p in providers:
            quotas_out = []
            for q in p["quota"]:
                qs = _compute_quota(q, events.get((p["id"], q["unit"]), []), ts)
                quotas_out.append(qs)
                if qs["state"] in ("warn", "full"):
                    ko_label = "한도 소진" if qs["state"] == "full" else "한도 임박"
                    alerts.append({
                        "provider_id": p["id"],
                        "provider_name": p["name"],
                        "quota_id": qs["id"],
                        "label": qs["label"],
                        "state": qs["state"],
                        "used": qs["used"],
                        "limit": qs["limit"],
                        "unit": qs["unit"],
                        "message": f"{p['name']} · {qs['label']} {ko_label} "
                                   f"({fmt_num(qs['used'])}/{fmt_num(qs['limit'])} {qs['unit']})",
                    })
            if not quotas_out:
                pstate = "unlimited"
            else:
                pstate = max((q["state"] for q in quotas_out), key=lambda s: STATE_SEVERITY[s])
            providers_out.append({
                "id": p["id"],
                "name": p["name"],
                "vendor": p["vendor"],
                "plan": p["plan"],
                "model_hint": p["model_hint"],
                "color": p["color"],
                "docs_url": p["docs_url"],
                "notes": p["notes"],
                "state": pstate,
                "quotas": quotas_out,
            })

        pmap = {p["id"]: p["name"] for p in providers_out}
        pmap_raw = {p["id"]: p for p in providers}

        handoffs_by_task: Dict[int, Dict[str, Any]] = {}
        recent_handoffs: List[Dict[str, Any]] = []
        for row in handoff_rows:
            item = _handoff_dict(row, pmap)
            if row["task_id"] not in handoffs_by_task:
                handoffs_by_task[row["task_id"]] = item
            if len(recent_handoffs) < 8:
                recent_handoffs.append(item)

        tasks_out: List[Dict[str, Any]] = []
        counts = {"total": 0, "open": 0, "active": 0, "blocked": 0, "done": 0}
        for row in task_rows:
            t = dict(row)
            counts["total"] += 1
            counts[t["status"]] = counts.get(t["status"], 0) + 1
            pid = t.get("provider_id")
            raw_prov = pmap_raw.get(pid) if pid else None
            t["provider_name"] = pmap.get(pid) if pid else None
            t["provider_color"] = raw_prov["color"] if raw_prov else None
            t["created_at_iso"] = iso_local(t["created_at"])
            t["updated_at_iso"] = iso_local(t["updated_at"])
            t["latest_handoff"] = handoffs_by_task.get(t["id"])
            tasks_out.append(t)

        return {
            "app": APP_NAME,
            "version": __version__,
            "generated_at": ts,
            "generated_at_iso": iso_local(ts),
            "data_dir": str(self.data_dir),
            "providers_file": str(self.providers_path),
            "provider_meta": dict(self._provider_meta),
            "providers": providers_out,
            "tasks": tasks_out,
            "recent_handoffs": recent_handoffs,
            "counts": counts,
            "alerts": alerts,
        }

    # -- 인계 --------------------------------------------------------------

    def create_handoff(self, task_id: Any, to_provider: str, summary: str = "",
                       next_steps: str = "", lang: str = "ko", dry_run: bool = False,
                       reopen: bool = False, now: Optional[float] = None) -> Dict[str, Any]:
        if lang not in ("ko", "en"):
            raise HubError("--lang 은 ko 또는 en 만 지원합니다.")
        task = self.get_task(task_id)
        target = self.get_provider(to_provider)
        if task["status"] == "done" and not reopen:
            raise HubError(
                f"작업 #{task['id']}은(는) 이미 완료(done) 상태입니다. 다시 인계하려면 --reopen 을 붙이세요."
            )

        ts = time.time() if now is None else float(now)
        snap = self.snapshot(now=ts)
        summary_clean = (summary or "").strip()
        next_clean = (next_steps or "").strip()
        markdown = render_handoff(snap, task, target, summary_clean, next_clean, lang, ts)

        record = None
        if not dry_run:
            with contextlib.closing(self._connect()) as conn, conn:
                cur = conn.execute(
                    "INSERT INTO handoffs (task_id, from_provider, to_provider, summary, next_steps, lang, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (task["id"], task["provider_id"], target["id"], summary_clean, next_clean, lang, ts),
                )
                hid = cur.lastrowid
                conn.execute(
                    "UPDATE tasks SET provider_id = ?, status = ?, updated_at = ? WHERE id = ?",
                    (target["id"], "active", ts, task["id"]),
                )
            record = {
                "id": hid,
                "task_id": task["id"],
                "from_provider": task["provider_id"],
                "to_provider": target["id"],
                "created_at": ts,
            }

        return {
            "markdown": markdown,
            "record": record,
            "dry_run": dry_run,
            "task": task,
            "to": target,
            "from_provider": task["provider_id"],
        }


def _handoff_dict(row: sqlite3.Row, provider_names: Dict[str, str]) -> Dict[str, Any]:
    from_id = row["from_provider"]
    to_id = row["to_provider"]
    return {
        "id": row["id"],
        "task_id": row["task_id"],
        "from_provider": from_id,
        "from_name": provider_names.get(from_id) if from_id else None,
        "to_provider": to_id,
        "to_name": provider_names.get(to_id, to_id),
        "summary": row["summary"],
        "next_steps": row["next_steps"],
        "lang": row["lang"],
        "created_at": row["created_at"],
        "created_at_iso": iso_local(row["created_at"]),
    }


def _compute_quota(q: Dict[str, Any], events: Sequence[Tuple[float, float]], now: float) -> Dict[str, Any]:
    qtype = q["type"]
    if qtype == "rolling":
        start = now - q["hours"] * 3600.0
        fixed_reset = None
    elif qtype == "daily":
        start, fixed_reset = _day_bounds(now)
    else:  # monthly
        start, fixed_reset = _month_bounds(now)

    in_window = [(ts, amt) for ts, amt in events if start <= ts <= now]
    used = sum(amt for _, amt in in_window)
    limit = q["limit"]

    base = {
        "id": q["id"],
        "label": q["label"],
        "type": qtype,
        "hours": q["hours"],
        "unit": q["unit"],
        "used": fmt_amount_number(used),
        "limit": limit,
        "window_start": start,
    }

    if limit is None:
        reset_at = fixed_reset
        base.update({
            "remaining": None,
            "percent": None,
            "state": "unlimited",
            "reset_at": reset_at,
            "reset_at_iso": iso_local(reset_at) if reset_at else None,
            "resets_in": max(reset_at - now, 0.0) if reset_at else None,
        })
        return base

    remaining = max(limit - used, 0.0)
    percent = used / limit * 100.0
    if used >= limit:
        state = "full"
    elif percent >= WARN_THRESHOLD:
        state = "warn"
    else:
        state = "ok"

    if qtype == "rolling":
        reset_at = (min(ts for ts, _ in in_window) + q["hours"] * 3600.0) if in_window else None
    else:
        reset_at = fixed_reset

    base.update({
        "remaining": fmt_amount_number(remaining),
        "percent": round(percent, 1),
        "state": state,
        "reset_at": reset_at,
        "reset_at_iso": iso_local(reset_at) if reset_at else None,
        "resets_in": max(reset_at - now, 0.0) if reset_at is not None else None,
    })
    return base


def fmt_amount_number(value: float) -> Any:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return round(value, 4) if isinstance(value, float) else value


# ---------------------------------------------------------------------------
# 텍스트 렌더링 (status / handoff)
# ---------------------------------------------------------------------------

def _reset_text(q: Dict[str, Any], now: float, lang: str = "ko") -> str:
    if q.get("reset_at") is None:
        if q["type"] == "rolling":
            return "사용 없음" if lang == "ko" else "no usage"
        return "—"
    delta = max(q["reset_at"] - now, 0.0)
    abs_text = fmt_ts(q["reset_at"], with_date=(delta >= 86400))
    dur = fmt_duration(delta, lang)
    return f"{abs_text} ({dur}{' 후' if lang == 'ko' else ' left'})"


def render_status_text(snap: Dict[str, Any]) -> str:
    now = snap["generated_at"]
    lines: List[str] = []
    lines.append(f"{_c('🐙 multi-ai-hub', 'bold')} v{snap['version']} — AI 한도 & 작업 현황")
    lines.append(f"기준 시각: {fmt_ts(now)} (로컬 시간)")
    lines.append(f"데이터: {snap['data_dir']}")
    lines.append("")

    for p in snap["providers"]:
        state_color = {"ok": "green", "warn": "yellow", "full": "red", "unlimited": "cyan"}[p["state"]]
        state_txt = _c(f"[{STATE_KO[p['state']]}]", state_color)
        head_bits = [_c(p["name"], "bold")]
        if p["vendor"]:
            head_bits.append(p["vendor"])
        if p["plan"]:
            head_bits.append(p["plan"])
        lines.append("  ".join(head_bits) + f"  {state_txt}")

        if not p["quotas"]:
            lines.append("  " + _c("● 한도 없음 — 무제한 (로컬 모델 등)", "cyan"))
        for q in p["quotas"]:
            if q["limit"] is None:
                lines.append(f"  ● {q['label']}: 한도 미설정 · 사용 {fmt_num(q['used'])} {q['unit']}")
                continue
            qcolor = {"ok": "green", "warn": "yellow", "full": "red"}[q["state"]]
            bar = _bar(q["percent"])
            used_s = f"{fmt_num(q['used'])}/{fmt_num(q['limit'])} {q['unit']}"
            pct_s = _c(f"{q['percent']:5.1f}%".replace(".0%", "%"), qcolor)
            line = (
                f"  {_c('●', qcolor)} {q['label']}  {bar} {pct_s}  "
                f"{used_s}  ·  남음 {fmt_num(q['remaining'])}  ·  리셋: {_reset_text(q, now, 'ko')}"
            )
            lines.append(line)
        lines.append("")

    counts = snap["counts"]
    lines.append(
        f"작업 — 진행 중 {counts['active']} · 열림 {counts['open']} · "
        f"막힘 {counts['blocked']} · 완료 {counts['done']}"
    )
    shown = [t for t in snap["tasks"] if t["status"] != "done"][:12]
    if not shown:
        lines.append("  (진행 중인 작업이 없습니다. `multi_ai_hub.py add-task \"제목\" --prompt \"...\"` 로 추가하세요.)")
    for t in shown:
        st = TASK_STATUS_KO.get(t["status"], t["status"])
        pname = t.get("provider_name") or "미지정"
        lines.append(
            f"  #{t['id']}  [{st}]  {t['title']}  ·  {pname}  ·  "
            f"{fmt_ts(t['updated_at'], with_date=False)} 갱신"
        )
    lines.append("")
    lines.append(_c(
        "※ 한도 수치는 providers.json의 예시 기본값입니다. 실제 한도·리셋은 각 서비스 공식 안내를 확인하고 "
        "providers.json을 수정하세요.",
        "dim",
    ))
    return "\n".join(lines)


def _quota_table_lines(snap: Dict[str, Any], provider_ids: Iterable[str], now: float, lang: str) -> List[str]:
    ko = lang == "ko"
    lines = [
        "| AI | 창 | 사용 / 한도 | 남음 | 리셋 |" if ko else "| AI | Window | Used / Limit | Left | Reset |",
        "|---|---|---|---|---|",
    ]
    pmap = {p["id"]: p for p in snap["providers"]}
    seen = set()
    for pid in provider_ids:
        if not pid or pid in seen:
            continue
        seen.add(pid)
        p = pmap.get(pid)
        if p is None:
            continue
        if not p["quotas"]:
            lines.append(
                f"| {p['name']} | — | "
                + ("한도 없음 (무제한)" if ko else "no limit (unlimited)")
                + " | — | — |"
            )
            continue
        for q in p["quotas"]:
            if q["limit"] is None:
                used_s = ("한도 미설정 · " if ko else "no limit · ") + f"{fmt_num(q['used'])} {q['unit']}"
                lines.append(f"| {p['name']} | {q['label']} | {used_s} | — | — |")
            else:
                lines.append(
                    f"| {p['name']} | {q['label']} | "
                    f"{fmt_num(q['used'])} / {fmt_num(q['limit'])} {q['unit']} | "
                    f"{fmt_num(q['remaining'])} | {_reset_text(q, now, lang)} |"
                )
    return lines


def render_handoff(snap: Dict[str, Any], task: Dict[str, Any], target: Dict[str, Any],
                   summary: str, next_steps: str, lang: str, now: float) -> str:
    ko = lang == "ko"
    pmap = {p["id"]: p for p in snap["providers"]}
    from_id = task.get("provider_id")
    from_p = pmap.get(from_id) if from_id else None
    to_p = pmap.get(target["id"])
    from_name = from_p["name"] if from_p else None
    to_name = to_p["name"] if to_p else target["name"]
    tid = task["id"]
    title = task["title"]
    status_label = (TASK_STATUS_KO if ko else TASK_STATUS_EN).get(task["status"], task["status"])
    ts_text = f"{fmt_ts(now)} (로컬 시간, {iso_local(now)})" if ko else f"{fmt_ts(now)} (local time, {iso_local(now)})"

    if ko:
        from_disp = f"{from_name} (`{from_id}`)" if from_name else "(미지정)"
        header = f"# 🤝 AI 작업 인계 — #{tid} {title}"
        intro = (
            f"> **받는 AI에게:** 너는 지금부터 아래 작업을 이어받는다. 이전 AI({from_name or '미지정'})가 남긴 "
            "맥락을 확인하고, **\"3. 다음에 할 일\"**부터 이어서 진행해 줘. 더 이상 진행할 수 없거나 한도에 "
            "가까워지면, 무엇을 했고 무엇이 남았는지 간단히 요약해 다음 AI에게 다시 넘길 수 있게 정리해 줘."
        )
        meta = [
            f"- **작업:** #{tid} · {title}",
            f"- **보낸 AI → 받는 AI:** {from_disp} → {to_name} (`{target['id']}`)",
            f"- **작업 상태:** {status_label}",
            f"- **인계 시각:** {ts_text}",
        ]
        summary_text = summary or "(아직 요약이 없습니다. 이전 AI의 마지막 응답을 붙여넣거나 `--summary`로 다시 생성하세요.)"
        prompt_text = (task.get("prompt") or "").strip() or "(원래 요청이 기록되지 않았습니다. `update-task --prompt`로 추가할 수 있습니다.)"
        next_text = next_steps or (
            "- 이어서 작업을 완료하고 결과를 정리해 주세요.\n"
            f"- 완료되면 사용자에게 결과를 전달하고 `multi_ai_hub.py update-task {tid} --status done`으로 표시하세요."
        )
        table = _quota_table_lines(snap, [from_id, target["id"]], now, "ko")
    else:
        from_disp = f"{from_name} (`{from_id}`)" if from_name else "(unspecified)"
        header = f"# 🤝 AI Task Handoff — #{tid} {title}"
        intro = (
            f"> **To the receiving AI:** You are taking over the task below. Review the context left by the "
            f"previous AI ({from_name or 'unspecified'}), then continue from **\"3. Next steps\"**. If you can no "
            "longer proceed or are running low on quota, summarize what you did and what remains so the task can "
            "be handed to the next AI."
        )
        meta = [
            f"- **Task:** #{tid} · {title}",
            f"- **From → To:** {from_disp} → {to_name} (`{target['id']}`)",
            f"- **Status:** {status_label}",
            f"- **Handed off at:** {ts_text}",
        ]
        summary_text = summary or "(No summary yet. Paste the previous AI's final answer here, or regenerate with `--summary`.)"
        prompt_text = (task.get("prompt") or "").strip() or "(No original prompt was recorded. Add one with `update-task --prompt`.)"
        next_text = next_steps or (
            "- Continue the task and finish the remaining work.\n"
            f"- When done, deliver the result and mark it complete: `multi_ai_hub.py update-task {tid} --status done`."
        )
        table = _quota_table_lines(snap, [from_id, target["id"]], now, "en")

    sections = [
        [header],
        [intro],
        meta,
        ["## 1. 여기까지 한 일" if ko else "## 1. Progress so far"],
        [summary_text],
        ["## 2. 원래 요청 (프롬프트)" if ko else "## 2. Original request (prompt)"],
        [prompt_text],
        ["## 3. 다음에 할 일" if ko else "## 3. Next steps"],
        [next_text],
        ["## 4. 참고 — 인계 시점의 남은 한도" if ko else "## 4. Remaining quota at handoff time"],
        table,
        [
            "---",
            f"*Generated by {APP_NAME} v{__version__} · `multi_ai_hub.py handoff {tid} --to {target['id']}`*",
        ],
    ]
    return "\n\n".join("\n".join(block) for block in sections) + "\n"


def remaining_ratio(provider: Dict[str, Any]) -> float:
    """프로바이더의 창들 중 가장 빡빡한 창 기준 남은 비율(0~1). 한도 없음=1."""
    if not provider["quotas"]:
        return 1.0
    ratios = []
    for q in provider["quotas"]:
        if q["limit"] is None:
            ratios.append(1.0)
        else:
            ratios.append(max(q["limit"] - q["used"], 0.0) / q["limit"])
    return min(ratios) if ratios else 1.0


def suggest_providers(snap: Dict[str, Any], exclude_id: Optional[str] = None) -> List[Tuple[Dict[str, Any], float]]:
    candidates = [p for p in snap["providers"] if p["id"] != exclude_id]
    scored = [(p, remaining_ratio(p)) for p in candidates]
    # 이미 소진된 한도(남은 비율 0%)의 프로바이더는 "여유 있는 다른 AI"가 아니다.
    scored = [(p, ratio) for p, ratio in scored if ratio > 0]
    scored.sort(key=lambda pair: (-pair[1], pair[0]["id"]))
    return scored


def format_suggestion(p: Dict[str, Any], ratio: float) -> str:
    if not p["quotas"] or all(q["limit"] is None for q in p["quotas"]):
        return f"{p['name']} (무제한)"
    return f"{p['name']} ({int(round(ratio * 100))}% 여유)"


# ---------------------------------------------------------------------------
# 로컬 웹 대시보드
# ---------------------------------------------------------------------------

DASHBOARD_HTML = r"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>🐙 multi-ai-hub 대시보드</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='90'%3E%F0%9F%90%99%3C/text%3E%3C/svg%3E">
<style>
:root{
  --bg:#f4f6fb; --surface:#ffffff; --surface-2:#eef1f8; --border:#dfe4ef;
  --text:#172033; --muted:#5c6780; --accent:#3b6ef6; --accent-soft:#e6edff;
  --ok:#1a9e6b; --warn:#c27a00; --full:#d63c3c; --track:#e7ebf4;
  --shadow:0 1px 2px rgba(16,24,40,.06),0 6px 20px rgba(16,24,40,.06);
  --radius:14px;
}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]){
    --bg:#0e1118; --surface:#161b26; --surface-2:#1d2432; --border:#2a3345;
    --text:#e7ecf5; --muted:#98a3ba; --accent:#6c93ff; --accent-soft:#1c2a4d;
    --ok:#3ecf8e; --warn:#f0b23c; --full:#ff6b6b; --track:#242c3c;
    --shadow:0 1px 2px rgba(0,0,0,.4),0 8px 24px rgba(0,0,0,.35);
  }
}
:root[data-theme="dark"]{
  --bg:#0e1118; --surface:#161b26; --surface-2:#1d2432; --border:#2a3345;
  --text:#e7ecf5; --muted:#98a3ba; --accent:#6c93ff; --accent-soft:#1c2a4d;
  --ok:#3ecf8e; --warn:#f0b23c; --full:#ff6b6b; --track:#242c3c;
  --shadow:0 1px 2px rgba(0,0,0,.4),0 8px 24px rgba(0,0,0,.35);
}
*{box-sizing:border-box}
html,body{margin:0}
body{
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Apple SD Gothic Neo","Noto Sans KR","Malgun Gothic",sans-serif;
  background:var(--bg); color:var(--text); line-height:1.5; -webkit-font-smoothing:antialiased;
}
.top{
  display:flex; flex-wrap:wrap; gap:12px; justify-content:space-between; align-items:center;
  padding:18px 24px; border-bottom:1px solid var(--border); background:var(--surface);
  position:sticky; top:0; z-index:10;
}
.brand{display:flex; align-items:center; gap:12px}
.logo{font-size:34px; line-height:1}
h1{font-size:20px; margin:0; letter-spacing:-.02em}
.sub{margin:0; font-size:13px; color:var(--muted)}
.controls{display:flex; align-items:center; gap:8px; flex-wrap:wrap}
.btn{
  font:inherit; font-size:13px; padding:7px 12px; border-radius:9px; border:1px solid var(--border);
  background:var(--surface-2); color:var(--text); cursor:pointer;
}
.btn:hover{border-color:var(--accent); color:var(--accent)}
.muted{color:var(--muted); font-size:12.5px}
main{max-width:1180px; margin:0 auto; padding:22px 24px 8px}
h2{font-size:13px; margin:26px 0 12px; color:var(--muted); font-weight:650; letter-spacing:.06em; text-transform:uppercase}
#conn{display:none; margin-bottom:12px; padding:10px 14px; border-radius:11px; font-size:13.5px;
  background:color-mix(in srgb, var(--full) 12%, transparent);
  border:1px solid color-mix(in srgb, var(--full) 40%, transparent); color:var(--full)}
#conn.show{display:block}
.alert{display:flex; gap:8px; align-items:center; padding:9px 14px; border-radius:11px; font-size:13.5px; margin-bottom:8px; border:1px solid}
.alert.full{background:color-mix(in srgb, var(--full) 12%, transparent); border-color:color-mix(in srgb, var(--full) 38%, transparent); color:var(--full)}
.alert.warn{background:color-mix(in srgb, var(--warn) 12%, transparent); border-color:color-mix(in srgb, var(--warn) 38%, transparent); color:var(--warn)}
.stats{display:grid; grid-template-columns:repeat(auto-fit, minmax(140px, 1fr)); gap:12px}
.stat{background:var(--surface); border:1px solid var(--border); border-radius:var(--radius); padding:14px 16px; box-shadow:var(--shadow)}
.stat .num{font-size:26px; font-weight:700; letter-spacing:-.02em; line-height:1.2}
.stat .lbl{font-size:12.5px; color:var(--muted); margin-top:2px}
.stat.warn .num{color:var(--warn)}
.stat.full .num{color:var(--full)}
.grid{display:grid; grid-template-columns:repeat(auto-fill, minmax(min(340px, 100%), 1fr)); gap:16px}
.card{
  background:var(--surface); border:1px solid var(--border); border-radius:var(--radius); padding:18px;
  box-shadow:var(--shadow); border-top:4px solid var(--pcolor, var(--accent));
  display:flex; flex-direction:column; gap:14px;
}
.card-head{display:flex; justify-content:space-between; gap:10px; align-items:flex-start}
.card h3{margin:0; font-size:17px; letter-spacing:-.01em}
.vendor{font-weight:500; color:var(--muted); font-size:12.5px; margin-left:6px}
.chips{display:flex; gap:6px; flex-wrap:wrap; margin-top:6px}
.chip{font-size:11.5px; padding:2px 8px; border-radius:999px; background:var(--accent-soft); color:var(--accent); white-space:nowrap}
.chip.ghost{background:var(--surface-2); color:var(--muted)}
.pill{font-size:11.5px; font-weight:650; padding:3px 9px; border-radius:999px; white-space:nowrap}
.pill.ok{background:color-mix(in srgb, var(--ok) 16%, transparent); color:var(--ok)}
.pill.warn{background:color-mix(in srgb, var(--warn) 16%, transparent); color:var(--warn)}
.pill.full{background:color-mix(in srgb, var(--full) 16%, transparent); color:var(--full)}
.pill.unlimited{background:var(--accent-soft); color:var(--accent)}
.pill.open{background:var(--accent-soft); color:var(--accent)}
.pill.active{background:color-mix(in srgb, var(--ok) 16%, transparent); color:var(--ok)}
.pill.blocked{background:color-mix(in srgb, var(--warn) 16%, transparent); color:var(--warn)}
.pill.done{background:var(--surface-2); color:var(--muted)}
.q-row{display:flex; flex-direction:column; gap:6px}
.q-row + .q-row{margin-top:4px}
.q-top{display:flex; justify-content:space-between; gap:8px; font-size:13px}
.q-top b{font-weight:650}
.bar{height:9px; background:var(--track); border-radius:999px; overflow:hidden}
.fill{height:100%; border-radius:999px; background:var(--ok); transition:width .4s ease}
.fill.warn{background:var(--warn)}
.fill.full{background:var(--full)}
.fill.unlimited{background:var(--accent)}
.q-meta{display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap; font-size:12px; color:var(--muted)}
.card-foot{font-size:12px; color:var(--muted); border-top:1px dashed var(--border); padding-top:10px; display:flex; flex-direction:column; gap:4px}
.card-foot a{color:var(--accent); text-decoration:none}
.card-foot a:hover{text-decoration:underline}
.tasks{display:flex; flex-direction:column; gap:10px}
.task{background:var(--surface); border:1px solid var(--border); border-radius:var(--radius); padding:14px 16px; box-shadow:var(--shadow)}
.task-head{display:flex; align-items:center; gap:8px; flex-wrap:wrap}
.task-head h3{font-size:15px; margin:0; flex:1 1 200px; letter-spacing:-.01em}
.tid{font-family:ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; color:var(--muted); font-size:13px}
details{margin-top:10px}
summary{cursor:pointer; font-size:12.5px; color:var(--muted); user-select:none}
summary:hover{color:var(--accent)}
.prompt{white-space:pre-wrap; word-break:break-word; background:var(--surface-2); border-radius:9px; padding:10px 12px;
  font-size:13px; margin-top:8px; max-height:280px; overflow:auto; font-family:inherit}
.handoff{margin-top:8px; font-size:12.5px; color:var(--muted); background:var(--surface-2); border-radius:9px; padding:10px 12px}
.handoff b{color:var(--text)}
.handoff .next{margin-top:4px; white-space:pre-wrap}
.empty{color:var(--muted); font-size:13.5px; padding:20px; text-align:center; background:var(--surface); border:1px dashed var(--border); border-radius:var(--radius)}
footer{max-width:1180px; margin:0 auto; padding:20px 24px 28px; color:var(--muted); font-size:12px; text-align:center; line-height:1.7}
code{font-family:ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size:.95em; background:var(--surface-2); padding:1px 5px; border-radius:5px}
@media (max-width:640px){
  .top{padding:14px 16px}
  main{padding:16px 16px 8px}
  h1{font-size:18px}
}
</style>
</head>
<body>
<header class="top">
  <div class="brand">
    <span class="logo" aria-hidden="true">🐙</span>
    <div>
      <h1>multi-ai-hub</h1>
      <p class="sub">여러 AI의 한도·작업·인계를 한 화면에</p>
    </div>
  </div>
  <div class="controls">
    <span id="updated" class="muted">불러오는 중…</span>
    <span id="countdown" class="muted"></span>
    <button id="refreshBtn" class="btn" type="button" title="지금 새로고침">↻ 새로고침</button>
    <button id="themeBtn" class="btn" type="button" title="테마: 자동 → 라이트 → 다크">🌗 자동</button>
  </div>
</header>
<main>
  <div id="conn" role="alert"></div>
  <section id="alerts" aria-label="한도 경고"></section>
  <section class="stats" id="stats" aria-label="요약"></section>
  <section>
    <h2>프로바이더 한도</h2>
    <div id="providers" class="grid"></div>
  </section>
  <section>
    <h2>작업 &amp; 인계</h2>
    <div id="tasks" class="tasks"></div>
  </section>
  <noscript><p class="empty">이 대시보드는 JavaScript가 필요합니다.</p></noscript>
</main>
<footer>
  <div>읽기 전용 로컬 대시보드 · 15초마다 자동 새로고침 · 데이터는 이 컴퓨터의 <code id="dataDir">~/.multi-ai-hub</code>에만 저장됩니다.</div>
  <div>수정은 CLI에서: <code>multi_ai_hub.py add-task / log-usage / handoff / reset</code></div>
</footer>
<script>
(function () {
  'use strict';

  var STATE_URL = '/api/state';
  var AUTO_REFRESH_MS = 15000;
  var STATUS_KO = { open: '열림', active: '진행 중', blocked: '막힘', done: '완료' };
  var STATE_KO = { ok: '여유', warn: '임박', full: '소진', unlimited: '무제한' };
  var nextRefreshAt = 0;
  var loadInFlight = false;

  function $(id) { return document.getElementById(id); }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function safeColor(c) {
    return /^#[0-9a-fA-F]{3,8}$/.test(c || '') ? c : '#3b6ef6';
  }

  function fmtNum(n) {
    if (n === null || n === undefined) return '—';
    var v = Number(n);
    if (!isFinite(v)) return '—';
    if (Math.abs(v - Math.round(v)) < 1e-9) return Math.round(v).toLocaleString('ko-KR');
    return v.toFixed(2).replace(/\.?0+$/, '');
  }

  function fmtTime(ts) {
    return new Date(ts * 1000).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' });
  }

  function fmtDateTime(ts) {
    var d = new Date(ts * 1000);
    return (d.getMonth() + 1) + '월 ' + d.getDate() + '일 ' + fmtTime(ts);
  }

  function fmtIn(sec) {
    if (sec === null || sec === undefined) return '—';
    sec = Math.max(0, Math.round(sec));
    if (sec < 60) return '곧';
    if (sec < 3600) return Math.round(sec / 60) + '분';
    if (sec < 86400) {
      var h = Math.floor(sec / 3600);
      var m = Math.round((sec % 3600) / 60);
      return h + '시간' + (m ? ' ' + m + '분' : '');
    }
    var d = Math.floor(sec / 86400);
    var hh = Math.round((sec % 86400) / 3600);
    return d + '일' + (hh ? ' ' + hh + '시간' : '');
  }

  function resetText(q) {
    if (q.reset_at === null || q.reset_at === undefined) {
      return q.type === 'rolling' ? '사용 없음' : '—';
    }
    var abs = q.resets_in < 86400 ? fmtTime(q.reset_at) : fmtDateTime(q.reset_at);
    return fmtIn(q.resets_in) + ' 후 (' + abs + ')';
  }

  function renderAlerts(state) {
    var box = $('alerts');
    clear(box);
    var alerts = state.alerts || [];
    if (!alerts.length) return;
    alerts.slice(0, 6).forEach(function (a) {
      var icon = a.state === 'full' ? '⛔' : '⚠️';
      var div = el('div', 'alert ' + (a.state === 'full' ? 'full' : 'warn'));
      div.appendChild(el('span', null, icon));
      div.appendChild(el('span', null, a.message));
      box.appendChild(div);
    });
  }

  function renderStats(state) {
    var box = $('stats');
    clear(box);
    var c = state.counts || {};
    var attention = (state.alerts || []).filter(function (a) { return a.state === 'full'; }).length;
    var warnCount = (state.alerts || []).filter(function (a) { return a.state === 'warn'; }).length;
    var cards = [
      { num: c.active || 0, lbl: '진행 중 작업', cls: '' },
      { num: c.open || 0, lbl: '열림 작업', cls: '' },
      { num: c.done || 0, lbl: '완료 작업', cls: '' },
      { num: attention, lbl: '한도 소진', cls: attention ? 'full' : '' },
      { num: warnCount, lbl: '한도 임박', cls: warnCount ? 'warn' : '' },
      { num: (state.providers || []).length, lbl: '프로바이더', cls: '' }
    ];
    cards.forEach(function (card) {
      var div = el('div', 'stat' + (card.cls ? ' ' + card.cls : ''));
      div.appendChild(el('div', 'num', fmtNum(card.num)));
      div.appendChild(el('div', 'lbl', card.lbl));
      box.appendChild(div);
    });
  }

  function renderProviders(state) {
    var box = $('providers');
    clear(box);
    var providers = state.providers || [];
    if (!providers.length) {
      box.appendChild(el('div', 'empty', 'providers.json에 등록된 프로바이더가 없습니다.'));
      return;
    }
    providers.forEach(function (p) {
      var card = el('article', 'card');
      card.style.setProperty('--pcolor', safeColor(p.color));

      var head = el('div', 'card-head');
      var titleWrap = el('div');
      var h3 = el('h3', null, p.name);
      if (p.vendor) h3.appendChild(el('span', 'vendor', p.vendor));
      titleWrap.appendChild(h3);
      var chips = el('div', 'chips');
      if (p.plan) chips.appendChild(el('span', 'chip', p.plan));
      if (p.model_hint) chips.appendChild(el('span', 'chip ghost', p.model_hint));
      titleWrap.appendChild(chips);
      head.appendChild(titleWrap);
      head.appendChild(el('span', 'pill ' + p.state, STATE_KO[p.state] || p.state));
      card.appendChild(head);

      if (!p.quotas || !p.quotas.length) {
        var none = el('div', 'q-meta');
        none.appendChild(el('span', null, '한도 없음 — 무제한 (로컬 모델 등)'));
        card.appendChild(none);
      } else {
        p.quotas.forEach(function (q) {
          var row = el('div', 'q-row');
          var top = el('div', 'q-top');
          top.appendChild(el('span', null, q.label));
          var right = el('span');
          if (q.limit === null || q.limit === undefined) {
            right.appendChild(el('span', null, fmtNum(q.used) + ' ' + q.unit + ' · 한도 미설정'));
          } else {
            right.appendChild(el('b', null, fmtNum(q.used)));
            right.appendChild(document.createTextNode(' / ' + fmtNum(q.limit) + ' ' + q.unit));
          }
          top.appendChild(right);
          row.appendChild(top);

          var bar = el('div', 'bar');
          var fill = el('div', 'fill ' + (q.state === 'unlimited' ? 'unlimited' : q.state));
          var width = q.limit === null || q.limit === undefined ? 0 : Math.min(100, q.percent || 0);
          fill.style.width = width + '%';
          bar.appendChild(fill);
          row.appendChild(bar);

          var meta = el('div', 'q-meta');
          var left = el('span');
          if (q.limit === null || q.limit === undefined) {
            left.textContent = '한도 미설정';
          } else {
            left.textContent = '남음 ' + fmtNum(q.remaining) + ' · ' + (q.percent || 0) + '% 사용';
          }
          meta.appendChild(left);
          var resetTxt = q.limit === null || q.limit === undefined ? '—' : resetText(q);
          meta.appendChild(el('span', null, '리셋: ' + resetTxt));
          row.appendChild(meta);
          card.appendChild(row);
        });
      }

      if (p.notes || p.docs_url) {
        var foot = el('div', 'card-foot');
        if (p.notes) foot.appendChild(el('span', null, p.notes));
        if (p.docs_url && /^https?:\/\//.test(p.docs_url)) {
          var a = el('a', null, '공식 안내 ↗');
          a.href = p.docs_url;
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
          foot.appendChild(a);
        }
        card.appendChild(foot);
      }
      box.appendChild(card);
    });
  }

  function renderTasks(state) {
    var box = $('tasks');
    clear(box);
    var tasks = state.tasks || [];
    if (!tasks.length) {
      box.appendChild(el('div', 'empty', '아직 등록된 작업이 없습니다. CLI에서 multi_ai_hub.py add-task "제목" --prompt "..." 로 추가하세요.'));
      return;
    }
    tasks.forEach(function (t) {
      var card = el('article', 'task');
      var head = el('div', 'task-head');
      head.appendChild(el('span', 'tid', '#' + t.id));
      head.appendChild(el('span', 'pill ' + t.status, STATUS_KO[t.status] || t.status));
      head.appendChild(el('h3', null, t.title));
      if (t.provider_name) head.appendChild(el('span', 'chip', t.provider_name));
      else head.appendChild(el('span', 'chip ghost', 'AI 미지정'));
      head.appendChild(el('span', 'muted', fmtDateTime(t.updated_at) + ' 갱신'));
      card.appendChild(head);

      var hasPrompt = !!(t.prompt && String(t.prompt).trim());
      var h = t.latest_handoff;
      if (hasPrompt || h) {
        var det = document.createElement('details');
        var sum = document.createElement('summary');
        sum.textContent = (hasPrompt ? '프롬프트 보기' : '') + (hasPrompt && h ? ' · ' : '') + (h ? '최근 인계 보기' : '');
        det.appendChild(sum);
        if (hasPrompt) det.appendChild(el('pre', 'prompt', t.prompt));
        if (h) {
          var hd = el('div', 'handoff');
          var line = el('div');
          var fromName = h.from_name || '미지정';
          line.appendChild(el('b', null, '인계 #' + h.id + ' · ' + fromName + ' → ' + h.to_name));
          line.appendChild(document.createTextNode(' · ' + fmtDateTime(h.created_at)));
          hd.appendChild(line);
          if (h.summary) hd.appendChild(el('div', 'next', '요약: ' + h.summary));
          if (h.next_steps) hd.appendChild(el('div', 'next', '다음: ' + h.next_steps));
          det.appendChild(hd);
        }
        card.appendChild(det);
      }
      box.appendChild(card);
    });
  }

  function render(state) {
    renderAlerts(state);
    renderStats(state);
    renderProviders(state);
    renderTasks(state);
    if (state.data_dir) $('dataDir').textContent = state.data_dir;
  }

  function load() {
    if (loadInFlight) return;
    loadInFlight = true;
    fetch(STATE_URL, { cache: 'no-store' })
      .then(function (res) {
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
      })
      .then(function (state) {
        render(state);
        $('conn').classList.remove('show');
        $('updated').textContent = '갱신 ' + fmtTime(state.generated_at);
      })
      .catch(function () {
        var conn = $('conn');
        conn.textContent = '⚠️ 서버에 연결할 수 없습니다. 터미널에서 multi_ai_hub.py dashboard 가 실행 중인지 확인하세요.';
        conn.classList.add('show');
      })
      .finally(function () {
        loadInFlight = false;
        nextRefreshAt = Date.now() + AUTO_REFRESH_MS;
      });
  }

  // 테마: 자동 → 라이트 → 다크
  var THEMES = ['auto', 'light', 'dark'];
  var THEME_LABEL = { auto: '🌗 자동', light: '☀️ 라이트', dark: '🌙 다크' };
  var themeIdx = 0;
  try {
    var saved = parseInt(window.localStorage.getItem('mah-theme') || '0', 10);
    if (isFinite(saved) && saved >= 0 && saved < THEMES.length) themeIdx = saved;
  } catch (e) { /* localStorage 사용 불가 시 무시 */ }

  function applyTheme() {
    var theme = THEMES[themeIdx];
    if (theme === 'auto') document.documentElement.removeAttribute('data-theme');
    else document.documentElement.setAttribute('data-theme', theme);
    $('themeBtn').textContent = THEME_LABEL[theme];
  }

  $('themeBtn').addEventListener('click', function () {
    themeIdx = (themeIdx + 1) % THEMES.length;
    try { window.localStorage.setItem('mah-theme', String(themeIdx)); } catch (e) { /* ignore */ }
    applyTheme();
  });

  $('refreshBtn').addEventListener('click', load);

  setInterval(function () {
    var remain = Math.max(0, Math.ceil((nextRefreshAt - Date.now()) / 1000));
    $('countdown').textContent = remain > 0 ? remain + '초 후 갱신' : '';
  }, 1000);

  setInterval(load, AUTO_REFRESH_MS);

  applyTheme();
  load();
})();
</script>
</body>
</html>
"""


class HubRequestHandler(BaseHTTPRequestHandler):
    server_version = f"{APP_NAME}/{__version__}"
    # DNS rebinding 방어: 로컬 루프백 호스트명 + 이 대시보드가 바인딩한 포트만 허용.
    ALLOWED_HOSTNAMES = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})

    def _host_header_allowed(self) -> bool:
        """Host 헤더가 허용 목록(루프백 호스트 + 현재 포트)인지 검사한다."""
        host_header = self.headers.get("Host")
        if not host_header:
            return False
        raw = host_header.strip()
        if raw.startswith("["):
            end = raw.find("]")
            if end < 0:
                return False
            name = raw[: end + 1].lower()
            rest = raw[end + 1 :]
            if rest and not rest.startswith(":"):
                return False
            port_text = rest[1:] if rest else ""
        elif raw.count(":") == 1:
            name, port_text = raw.split(":", 1)
            name = name.lower()
        else:
            # 포트 없는 호스트명 또는 괄호 없는 IPv6 주소
            name, port_text = raw.lower(), ""
        if name not in self.ALLOWED_HOSTNAMES:
            return False
        if port_text:
            if not port_text.isdigit():
                return False
            try:
                allowed_port = int(self.server.server_address[1])  # type: ignore[attr-defined]
            except Exception:
                return False
            if int(port_text) != allowed_port:
                return False
        return True

    def _send_host_forbidden(self) -> None:
        self._send_json(
            403,
            {
                "error": "forbidden — Host 헤더는 127.0.0.1 · localhost · [::1] (이 대시보드의 포트)만 허용합니다"
            },
        )

    # ---- 응답 도우미 ----
    def _send(self, status: int, body: bytes, ctype: str, extra_headers: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except BrokenPipeError:
                pass

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802 (BaseHTTPRequestHandler API)
        if not self._host_header_allowed():
            self._send_host_forbidden()
            return
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path in ("/", "/index.html"):
            self._send(200, DASHBOARD_HTML.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/api/state":
            app: HubApp = self.server.app  # type: ignore[attr-defined]
            try:
                snap = app.snapshot()
            except HubError as exc:
                self._send_json(500, {"error": str(exc)})
                return
            self._send_json(200, snap)
            return
        if path == "/api/health":
            self._send_json(200, {"ok": True, "app": APP_NAME, "version": __version__})
            return
        if path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
            return
        self._send_json(404, {"error": "not found"})

    do_HEAD = do_GET

    def do_POST(self) -> None:  # noqa: N802
        if not self._host_header_allowed():
            self._send_host_forbidden()
            return
        self._send_json(405, {"error": "method not allowed — dashboard is read-only"})

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        if not getattr(self.server, "quiet", True):
            sys.stderr.write("[%s] %s\n" % (fmt_ts(time.time(), with_date=False), fmt % args))


class HubHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: Tuple[str, int], app: HubApp, quiet: bool = True):
        super().__init__(server_address, HubRequestHandler)
        self.app = app
        self.quiet = quiet


def make_server(app: HubApp, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                quiet: bool = True) -> HubHTTPServer:
    """테스트나 임베딩용: 앱에 연결된 HTTP 서버 객체를 만든다 (serve_forever는 호출한 쪽에서)."""
    return HubHTTPServer((host, port), app, quiet=quiet)


# ---------------------------------------------------------------------------
# CLI 명령 구현
# ---------------------------------------------------------------------------

def cmd_init(app: HubApp, args: argparse.Namespace) -> int:
    info = app.init(force=args.force)
    print(f"초기화 완료 — {info['data_dir']}")
    print(f"  · DB:        {info['db_path']}")
    print(f"  · 프로바이더: {info['providers_path']}" + (" (기본값으로 새로 생성)" if info["copied"] else ""))
    print("  다음: python3 multi_ai_hub.py add-task \"첫 작업\" --prompt \"...\"")
    return 0


def cmd_providers(app: HubApp, args: argparse.Namespace) -> int:
    providers = app.load_providers()
    if args.json:
        print(json.dumps(providers, ensure_ascii=False, indent=2))
        return 0
    for p in providers:
        head = "  ".join(x for x in [p["name"], p["vendor"], p["plan"]] if x)
        print(f"- {p['id']}: {head}")
        if not p["quota"]:
            print("    한도: 없음 (무제한)")
        for q in p["quota"]:
            if q["type"] == "rolling":
                win = f"rolling {fmt_num(q['hours'])}h"
            else:
                win = q["type"]
            if q["limit"] is None:
                lim = "한도 미설정"
            else:
                lim = f"{fmt_num(q['limit'])} {q['unit']} / {win}"
            print(f"    · {q['label']} ({q['id']}): {lim}")
        if p["docs_url"]:
            print(f"    공식 안내: {p['docs_url']}")
    print(f"\n레지스트리 파일: {app.providers_path}")
    return 0


def cmd_status(app: HubApp, args: argparse.Namespace) -> int:
    snap = app.snapshot()
    if args.json:
        print(json.dumps(snap, ensure_ascii=False, indent=2))
    else:
        print(render_status_text(snap))
    return 0


def cmd_add_task(app: HubApp, args: argparse.Namespace) -> int:
    prompt = args.prompt or ""
    if args.prompt_file:
        if args.prompt:
            raise HubError("--prompt 와 --prompt-file 은 함께 쓸 수 없습니다.")
        try:
            prompt = Path(args.prompt_file).expanduser().read_text(encoding="utf-8")
        except OSError as exc:
            raise HubError(f"프롬프트 파일을 읽을 수 없습니다: {args.prompt_file} ({exc})")
    task = app.add_task(args.title, prompt=prompt, provider=args.provider, status=args.status)
    prov = task["provider_id"] or "미지정"
    print(f"작업 #{task['id']} 등록됨: {task['title']}  (상태: {TASK_STATUS_KO[task['status']]}, AI: {prov})")
    print(f"  → 사용량 기록: python3 multi_ai_hub.py log-usage {prov if prov != '미지정' else '<ai>'} 1 --task {task['id']}")
    return 0


def cmd_list_tasks(app: HubApp, args: argparse.Namespace) -> int:
    tasks = app.list_tasks(args.status)
    if args.json:
        print(json.dumps(tasks, ensure_ascii=False, indent=2))
        return 0
    if not tasks:
        print("(작업이 없습니다)")
        return 0
    for t in tasks:
        st = TASK_STATUS_KO.get(t["status"], t["status"])
        prov = t["provider_id"] or "미지정"
        print(f"#{t['id']}  [{st}]  {t['title']}  ·  {prov}  ·  {fmt_ts(t['updated_at'])} 갱신")
    return 0


def cmd_update_task(app: HubApp, args: argparse.Namespace) -> int:
    prompt = args.prompt
    if args.prompt_file:
        if args.prompt is not None:
            raise HubError("--prompt 와 --prompt-file 은 함께 쓸 수 없습니다.")
        try:
            prompt = Path(args.prompt_file).expanduser().read_text(encoding="utf-8")
        except OSError as exc:
            raise HubError(f"프롬프트 파일을 읽을 수 없습니다: {args.prompt_file} ({exc})")
    provider_arg: Any = ...
    if getattr(args, "clear_provider", False):
        provider_arg = None
    elif args.provider is not None:
        provider_arg = args.provider
    task = app.update_task(
        args.task_id,
        title=args.title,
        prompt=prompt,
        status=args.status,
        provider=provider_arg,
    )
    st = TASK_STATUS_KO.get(task["status"], task["status"])
    prov = task["provider_id"] or "미지정"
    print(f"작업 #{task['id']} 수정됨: [{st}] {task['title']}  ·  AI: {prov}")
    return 0


def cmd_log_usage(app: HubApp, args: argparse.Namespace) -> int:
    res = app.log_usage(args.provider, args.amount, unit=args.unit, task_id=args.task, note=args.note)
    ev = res["event"]
    prov = res["provider"]
    task_txt = f" · 작업 #{ev['task_id']}" if ev["task_id"] else ""
    note_txt = f" · 메모 \"{ev['note']}\"" if ev["note"] else ""
    print(f"기록됨: {prov['name']} · {fmt_num(ev['amount'])} {ev['unit']}{task_txt}{note_txt}")
    for q in prov["quotas"]:
        if q["limit"] is None:
            print(f"  · {q['label']}: 사용 {fmt_num(q['used'])} {q['unit']} (한도 미설정)")
            continue
        print(
            f"  · {q['label']}: {fmt_num(q['used'])}/{fmt_num(q['limit'])} {q['unit']} "
            f"({q['percent']:.0f}%) · 남음 {fmt_num(q['remaining'])} · 리셋 {_reset_text(q, ev['created_at'], 'ko')}"
        )
    if not res["warnings"]:
        print("  ✅ 한도 여유 있음")
        return 0

    for q in res["warnings"]:
        if q["state"] == "full":
            print(_c(f"  ⛔ 한도 소진: {prov['name']} · {q['label']} ({fmt_num(q['used'])}/{fmt_num(q['limit'])} {q['unit']})", "red"))
        else:
            print(_c(f"  ⚠️ 한도 임박: {prov['name']} · {q['label']} {q['percent']:.0f}% 사용 (남음 {fmt_num(q['remaining'])})", "yellow"))

    others = suggest_providers(res["snapshot"], exclude_id=prov["id"])
    if others:
        picks = ", ".join(format_suggestion(p, r) for p, r in others[:2])
        print(f"  👉 여유 있는 다른 AI: {picks}")
    target = others[0][0]["id"] if others else "<다음AI>"
    if ev["task_id"]:
        print(f"  인계: python3 multi_ai_hub.py handoff {ev['task_id']} --to {target} --summary \"...\" --next \"...\"")
    else:
        print(f"  인계: python3 multi_ai_hub.py add-task \"제목\" --provider {target} --prompt \"...\"")
    return 0


def cmd_handoff(app: HubApp, args: argparse.Namespace) -> int:
    res = app.create_handoff(
        args.task_id,
        args.to,
        summary=args.summary or "",
        next_steps=args.next or "",
        lang=args.lang,
        dry_run=args.dry_run,
        reopen=args.reopen,
    )
    if args.out:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(res["markdown"], encoding="utf-8")
        print(f"인계 프롬프트 저장됨: {out_path}", file=sys.stderr)
    else:
        sys.stdout.write(res["markdown"])

    if res["dry_run"]:
        print("(dry-run) DB에 저장하지 않았습니다.", file=sys.stderr)
    else:
        rec = res["record"]
        from_id = res["from_provider"] or "미지정"
        print(
            f"인계 기록 저장됨: handoff #{rec['id']} · 작업 #{rec['task_id']} · {from_id} → {rec['to_provider']} "
            f"(작업 상태: 진행 중)",
            file=sys.stderr,
        )
    return 0


def cmd_reset(app: HubApp, args: argparse.Namespace) -> int:
    if args.all and not args.yes:
        raise HubError("모든 프로바이더의 사용량을 지우려면 --yes 를 함께 붙여야 실행합니다.")
    res = app.reset_usage(args.provider, all_=args.all)
    if res["scope"] == "all":
        print(f"전체 사용량 기록 {res['deleted']}건을 삭제했습니다.")
    else:
        print(f"{res['scope']} 사용량 기록 {res['deleted']}건을 삭제했습니다.")
    return 0


def cmd_dashboard(app: HubApp, args: argparse.Namespace) -> int:
    app.ensure_ready()
    try:
        server = make_server(app, host=args.host, port=args.port, quiet=not args.verbose)
    except OSError as exc:
        raise HubError(f"{args.host}:{args.port} 에서 서버를 열 수 없습니다 ({exc}). 다른 --port 를 써 보세요.")

    bound_port = server.server_address[1]
    host = args.host
    display_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    url = f"http://{display_host}:{bound_port}/"
    print(f"🐙 multi-ai-hub 대시보드 실행 중: {url}", file=sys.stderr)
    print(f"   데이터: {app.data_dir}  ·  종료: Ctrl+C", file=sys.stderr)
    if host not in ("127.0.0.1", "localhost", "::1"):
        print("   ⚠️ 127.0.0.1 이 아닌 주소에 바인딩했습니다. 로컬 대시보드는 127.0.0.1 사용을 권장합니다.", file=sys.stderr)

    if args.open:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001 — 브라우저가 없는 환경
            pass

    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\n대시보드를 종료했습니다.", file=sys.stderr)
    finally:
        server.server_close()
    return 0


# ---------------------------------------------------------------------------
# argparse
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", default=argparse.SUPPRESS,
                        help="데이터 폴더 (기본: ~/.multi-ai-hub 또는 $MULTI_AI_HUB_HOME)")
    common.add_argument("--providers", default=argparse.SUPPRESS,
                        help="providers.json 경로 직접 지정 (기본: <데이터폴더>/providers.json)")
    common.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS,
                        help="ANSI 색상 끄기")

    parser = argparse.ArgumentParser(
        prog="multi_ai_hub.py",
        description="🐙 multi-ai-hub — 여러 AI의 한도·작업 로그·프롬프트 인계를 한 곳에서 관리하는 CLI + 로컬 대시보드",
        parents=[common],
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="명령")

    p = sub.add_parser("init", parents=[common], help="데이터 폴더와 DB 초기화")
    p.add_argument("--force", action="store_true", help="providers.json을 기본값으로 덮어쓰기")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("providers", parents=[common], help="등록된 AI 프로바이더와 한도 설정 보기")
    p.add_argument("--json", action="store_true", help="JSON으로 출력")
    p.set_defaults(func=cmd_providers)

    p = sub.add_parser("status", parents=[common], help="한도 현황과 진행 중 작업 요약")
    p.add_argument("--json", action="store_true", help="JSON으로 출력")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("add-task", parents=[common], help="작업(프롬프트 포함) 등록")
    p.add_argument("title", help="작업 제목")
    p.add_argument("--prompt", help="작업 프롬프트/맥락 텍스트")
    p.add_argument("--prompt-file", help="프롬프트를 파일에서 읽기 (UTF-8)")
    p.add_argument("--provider", help="시작할 AI 프로바이더 id (예: claude)")
    p.add_argument("--status", default="open", choices=TASK_STATUSES, help="초기 상태 (기본: open)")
    p.set_defaults(func=cmd_add_task)

    p = sub.add_parser("list-tasks", parents=[common], help="작업 목록")
    p.add_argument("--status", default="all", choices=("all",) + TASK_STATUSES, help="상태 필터 (기본: all)")
    p.add_argument("--json", action="store_true", help="JSON으로 출력")
    p.set_defaults(func=cmd_list_tasks)

    p = sub.add_parser("update-task", parents=[common], help="작업의 상태·AI·프롬프트·제목 수정")
    p.add_argument("task_id", help="작업 번호 (# 없이 숫자)")
    p.add_argument("--title", help="새 제목")
    p.add_argument("--prompt", help="새 프롬프트")
    p.add_argument("--prompt-file", help="새 프롬프트를 파일에서 읽기 (UTF-8)")
    p.add_argument("--status", choices=TASK_STATUSES, help="새 상태")
    p.add_argument("--provider", help="현재 담당 AI 프로바이더 id (none 이면 미지정으로)")
    p.add_argument("--clear-provider", action="store_true", help="담당 AI 미지정으로 초기화")
    p.set_defaults(func=cmd_update_task)

    p = sub.add_parser("log-usage", parents=[common], help="AI 사용량 기록 (한도 초과 시 경고 + 다음 AI 추천)")
    p.add_argument("provider", help="프로바이더 id (예: chatgpt)")
    p.add_argument("amount", help="사용량 숫자 (예: 1, 12)")
    p.add_argument("--unit", help="단위 (기본: 프로바이더의 첫 한도 단위, messages/requests)")
    p.add_argument("--task", help="연결할 작업 번호")
    p.add_argument("--note", help="메모")
    p.set_defaults(func=cmd_log_usage)

    p = sub.add_parser("handoff", parents=[common], help="다음 AI로 붙여넣을 인계 프롬프트(Markdown) 생성")
    p.add_argument("task_id", help="작업 번호")
    p.add_argument("--to", required=True, help="인계받을 AI 프로바이더 id")
    p.add_argument("--summary", help="여기까지 진행한 내용 요약")
    p.add_argument("--next", dest="next", help="다음 AI가 이어서 할 일")
    p.add_argument("--lang", default="ko", choices=("ko", "en"), help="인계문 언어 (기본: ko)")
    p.add_argument("--out", help="Markdown을 파일로 저장")
    p.add_argument("--dry-run", action="store_true", help="출력만 하고 DB에 저장/작업 상태 변경 안 함")
    p.add_argument("--reopen", action="store_true", help="완료(done) 작업도 다시 인계")
    p.set_defaults(func=cmd_handoff)

    p = sub.add_parser("reset", parents=[common], help="프로바이더 사용량 카운터 초기화")
    p.add_argument("provider", nargs="?", help="초기화할 프로바이더 id")
    p.add_argument("--all", action="store_true", help="모든 프로바이더 초기화 (--yes 필요)")
    p.add_argument("--yes", action="store_true", help="--all 실행 확인")
    p.set_defaults(func=cmd_reset)

    p = sub.add_parser("dashboard", parents=[common], help=f"로컬 웹 대시보드 실행 (기본 http://127.0.0.1:{DEFAULT_PORT})")
    p.add_argument("--host", default=DEFAULT_HOST, help=f"바인딩 주소 (기본: {DEFAULT_HOST})")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"포트 (기본: {DEFAULT_PORT})")
    p.add_argument("--open", action="store_true", help="기본 브라우저로 자동 열기")
    p.add_argument("--verbose", action="store_true", help="HTTP 요청 로그 출력")
    p.set_defaults(func=cmd_dashboard)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    global _COLOR_ENABLED
    parser = build_parser()
    args = parser.parse_args(argv)

    if not getattr(args, "command", None):
        parser.print_help()
        return 0

    no_color = getattr(args, "no_color", False) or bool(os.environ.get("NO_COLOR"))
    _COLOR_ENABLED = sys.stdout.isatty() and not no_color

    app = HubApp(
        data_dir=getattr(args, "data_dir", None),
        providers_file=getattr(args, "providers", None),
    )

    try:
        return int(args.func(app, args) or 0)
    except HubError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:  # noqa: BLE001
            pass
        return 0
    except KeyboardInterrupt:
        print("\n중단되었습니다.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
