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
