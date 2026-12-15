"""SQLite persistence layer for MH Assistant PC Operator (tasks, audit logs, preferences, skills, benchmarks)."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


def default_db_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant"
    base.mkdir(parents=True, exist_ok=True)
    return base / "pc_operator.db"


class OperatorDatabase:
    """Thread-safe SQLite store for task history, audit events, preferences, skill metadata, and benchmarks."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    command TEXT NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    active_operation TEXT DEFAULT '',
                    progress INTEGER DEFAULT 0,
                    result_summary TEXT DEFAULT '',
                    error TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS action_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    task_id TEXT DEFAULT '',
                    event_type TEXT NOT NULL,
                    tool TEXT DEFAULT '',
                    approval_status TEXT DEFAULT '',
                    payload_json TEXT DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS preferences (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS skills_meta (
                    skill_name TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    runs INTEGER DEFAULT 0,
                    successes INTEGER DEFAULT 0,
                    last_used_at REAL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS benchmarks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    workflow_name TEXT NOT NULL,
                    trials INTEGER NOT NULL,
                    success_rate REAL NOT NULL,
                    recovery_rate REAL NOT NULL,
                    avg_duration_sec REAL NOT NULL,
                    api_calls INTEGER NOT NULL,
                    notes TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS chat_task_details (
                    task_id TEXT PRIMARY KEY,
                    chat_id TEXT NOT NULL,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    command TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    plan_json TEXT NOT NULL DEFAULT '[]',
                    subtasks_json TEXT NOT NULL DEFAULT '[]',
                    events_json TEXT NOT NULL DEFAULT '[]',
                    files_affected_json TEXT NOT NULL DEFAULT '[]',
                    errors_json TEXT NOT NULL DEFAULT '[]',
                    verification_json TEXT NOT NULL DEFAULT '{}',
                    summary TEXT NOT NULL DEFAULT '',
                    started_at REAL NOT NULL,
                    ended_at REAL DEFAULT 0,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chat_tasks_chat_user ON chat_task_details(chat_id, user_id, started_at);

                CREATE TABLE IF NOT EXISTS recovery_history (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    subtask_id TEXT NOT NULL,
                    error_category TEXT NOT NULL,
                    root_cause TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    recovered INTEGER NOT NULL DEFAULT 0,
                    attempt INTEGER NOT NULL DEFAULT 1,
                    detail_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_recovery_task ON recovery_history(task_id, created_at);
                """
            )

    def upsert_task(self, task: dict[str, Any]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tasks (task_id, command, source, status, active_operation, progress, result_summary, error, created_at, updated_at)
                VALUES (:task_id, :command, :source, :status, :active_operation, :progress, :result_summary, :error, :created_at, :updated_at)
                ON CONFLICT(task_id) DO UPDATE SET
                    status=excluded.status,
                    active_operation=excluded.active_operation,
                    progress=excluded.progress,
                    result_summary=excluded.result_summary,
                    error=excluded.error,
                    updated_at=excluded.updated_at
                """,
                {
                    "task_id": str(task.get("task_id") or ""),
                    "command": str(task.get("command") or "")[:500],
                    "source": str(task.get("source") or "desktop"),
                    "status": str(task.get("status") or "received"),
                    "active_operation": str(task.get("active_operation") or "")[:300],
                    "progress": int(task.get("progress") or 0),
                    "result_summary": str(task.get("result_summary") or "")[:1000],
                    "error": str(task.get("error") or "")[:500],
                    "created_at": float(task.get("created_at") or time.time()),
                    "updated_at": float(task.get("updated_at") or time.time()),
                },
            )

    def list_tasks(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tasks ORDER BY updated_at DESC LIMIT ?", (int(limit),)
            ).fetchall()
            return [dict(r) for r in rows]

    def log_action(
        self,
        event_type: str,
        *,
        task_id: str = "",
        tool: str = "",
        approval_status: str = "",
        payload: dict[str, Any] | None = None,
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO action_logs (ts, task_id, event_type, tool, approval_status, payload_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    time.time(),
                    task_id,
                    event_type,
                    tool,
                    approval_status,
                    json.dumps(payload or {}, ensure_ascii=False),
                ),
            )

    def list_action_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM action_logs ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
            return [dict(r) for r in rows]

    def set_preference(self, key: str, value: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO preferences (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key, value, time.time()),
            )

    def get_preferences(self) -> dict[str, str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM preferences").fetchall()
            return {str(r["key"]): str(r["value"]) for r in rows}

    def record_skill_run(self, skill_name: str, category: str, success: bool) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO skills_meta (skill_name, category, runs, successes, last_used_at)
                VALUES (?, ?, 1, ?, ?)
                ON CONFLICT(skill_name) DO UPDATE SET
                    runs = runs + 1,
                    successes = successes + excluded.successes,
                    last_used_at = excluded.last_used_at
                """,
                (skill_name, category, 1 if success else 0, time.time()),
            )

    def list_skills_meta(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM skills_meta ORDER BY runs DESC").fetchall()
            return [dict(r) for r in rows]

    def record_benchmark(
        self,
        *,
        workflow_name: str,
        trials: int,
        success_rate: float,
        recovery_rate: float,
        avg_duration_sec: float,
        api_calls: int,
        notes: str = "",
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO benchmarks (ts, workflow_name, trials, success_rate, recovery_rate, avg_duration_sec, api_calls, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    time.time(),
                    workflow_name,
                    int(trials),
                    float(success_rate),
                    float(recovery_rate),
                    float(avg_duration_sec),
                    int(api_calls),
                    notes,
                ),
            )

    def list_benchmarks(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM benchmarks ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
            return [dict(r) for r in rows]

    def migrate_from_json_memory(self, json_path: str | Path | None = None) -> int:
        """Safely import existing ai_memory.json tasks & preferences into SQLite without deleting JSON."""
        p = Path(json_path) if json_path else (default_db_path().parent / "ai_memory.json")
        if not p.is_file():
            return 0
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return 0
        if not isinstance(raw, dict):
            return 0
        imported = 0
        with self._lock, self._connect() as conn:
            prefs = raw.get("preferences") or {}
            if isinstance(prefs, dict):
                for k, v in prefs.items():
                    conn.execute(
                        "INSERT OR IGNORE INTO preferences (key, value, updated_at) VALUES (?, ?, ?)",
                        (str(k), str(v), time.time()),
                    )
                    imported += 1
            tasks = raw.get("tasks") or []
            if isinstance(tasks, list):
                for idx, t in enumerate(tasks):
                    if not isinstance(t, dict):
                        continue
                    goal = str(t.get("goal") or "")[:500]
                    if not goal:
                        continue
                    tid = f"json-mig-{abs(hash((goal, t.get('ts', idx)))) % 10000000}"
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO tasks
                        (task_id, command, source, status, active_operation, progress, result_summary, error, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            tid,
                            goal,
                            "migrated_json",
                            str(t.get("status") or "completed"),
                            "Migrated from ai_memory.json",
                            100 if t.get("status") in {"complete", "completed"} else 0,
                            str(t.get("summary") or "")[:1000],
                            "",
                            time.time(),
                            time.time(),
                        ),
                    )
                    imported += 1
        return imported

    def upsert_chat_task_detail(self, detail: dict[str, Any]) -> None:
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO chat_task_details (
                    task_id, chat_id, user_id, command, status,
                    plan_json, subtasks_json, events_json, files_affected_json,
                    errors_json, verification_json, summary, started_at, ended_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    status=excluded.status,
                    plan_json=CASE WHEN excluded.plan_json != '[]' THEN excluded.plan_json ELSE chat_task_details.plan_json END,
                    subtasks_json=CASE WHEN excluded.subtasks_json != '[]' THEN excluded.subtasks_json ELSE chat_task_details.subtasks_json END,
                    events_json=CASE WHEN excluded.events_json != '[]' THEN excluded.events_json ELSE chat_task_details.events_json END,
                    files_affected_json=CASE WHEN excluded.files_affected_json != '[]' THEN excluded.files_affected_json ELSE chat_task_details.files_affected_json END,
                    errors_json=CASE WHEN excluded.errors_json != '[]' THEN excluded.errors_json ELSE chat_task_details.errors_json END,
                    verification_json=CASE WHEN excluded.verification_json != '{}' THEN excluded.verification_json ELSE chat_task_details.verification_json END,
                    summary=CASE WHEN excluded.summary != '' THEN excluded.summary ELSE chat_task_details.summary END,
                    ended_at=CASE WHEN excluded.ended_at > 0 THEN excluded.ended_at ELSE chat_task_details.ended_at END,
                    updated_at=excluded.updated_at
                """,
                (
                    str(detail.get("task_id") or ""),
                    str(detail.get("chat_id") or "default"),
                    str(detail.get("user_id") or "default"),
                    str(detail.get("command") or "")[:1000],
                    str(detail.get("status") or "pending"),
                    json.dumps(detail.get("plan") or [], ensure_ascii=False),
                    json.dumps(detail.get("subtasks") or [], ensure_ascii=False),
                    json.dumps(detail.get("events") or [], ensure_ascii=False),
                    json.dumps(detail.get("files_affected") or [], ensure_ascii=False),
                    json.dumps(detail.get("errors") or [], ensure_ascii=False),
                    json.dumps(detail.get("verification") or {}, ensure_ascii=False),
                    str(detail.get("summary") or "")[:2000],
                    float(detail.get("started_at") or now),
                    float(detail.get("ended_at") or 0.0),
                    float(detail.get("updated_at") or now),
                ),
            )

    def _row_to_chat_task_detail(self, r: sqlite3.Row) -> dict[str, Any]:
        return {
            "task_id": r["task_id"],
            "chat_id": r["chat_id"],
            "user_id": r["user_id"],
            "command": r["command"],
            "status": r["status"],
            "plan": json.loads(r["plan_json"] or "[]"),
            "subtasks": json.loads(r["subtasks_json"] or "[]"),
            "events": json.loads(r["events_json"] or "[]"),
            "files_affected": json.loads(r["files_affected_json"] or "[]"),
            "errors": json.loads(r["errors_json"] or "[]"),
            "verification": json.loads(r["verification_json"] or "{}"),
            "summary": r["summary"],
            "started_at": r["started_at"],
            "ended_at": r["ended_at"],
            "updated_at": r["updated_at"],
        }

    def list_chat_task_details(self, chat_id: str, *, user_id: str = "default", limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM chat_task_details WHERE chat_id=? AND user_id=? ORDER BY started_at ASC LIMIT ?",
                (str(chat_id), str(user_id), int(limit)),
            ).fetchall()
        return [self._row_to_chat_task_detail(r) for r in rows]

    def get_chat_task_detail(self, task_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM chat_task_details WHERE task_id=?",
                (str(task_id),),
            ).fetchone()
        return self._row_to_chat_task_detail(row) if row else None

    def record_recovery_event(
        self,
        *,
        event_id: str,
        task_id: str,
        subtask_id: str,
        error_category: str,
        root_cause: str,
        strategy: str,
        recovered: bool,
        attempt: int = 1,
        detail: dict[str, Any] | None = None,
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO recovery_history
                    (id, task_id, subtask_id, error_category, root_cause, strategy, recovered, attempt, detail_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(event_id),
                    str(task_id),
                    str(subtask_id),
                    str(error_category),
                    str(root_cause)[:500],
                    str(strategy),
                    1 if recovered else 0,
                    int(attempt),
                    json.dumps(detail or {}, default=str),
                    time.time(),
                ),
            )

    def list_recovery_history(self, task_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if task_id:
                rows = conn.execute(
                    "SELECT * FROM recovery_history WHERE task_id=? ORDER BY created_at DESC LIMIT ?",
                    (str(task_id), int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM recovery_history ORDER BY created_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["detail"] = json.loads(d.pop("detail_json", "{}") or "{}")
            except Exception:
                d["detail"] = {}
            d["recovered"] = bool(d.get("recovered"))
            out.append(d)
        return out


_SHARED_DB: OperatorDatabase | None = None


def get_operator_db() -> OperatorDatabase:
    """Return a shared OperatorDatabase instance and perform one-time safe JSON migration."""
    global _SHARED_DB
    if _SHARED_DB is None:
        _SHARED_DB = OperatorDatabase()
        _SHARED_DB.migrate_from_json_memory()
    return _SHARED_DB
