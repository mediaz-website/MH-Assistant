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

                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS knowledge_bases (
                    kb_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'general',
                    description TEXT NOT NULL DEFAULT '',
                    user_id TEXT NOT NULL DEFAULT 'default',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS knowledge_documents (
                    doc_id TEXT PRIMARY KEY,
                    kb_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    source_ref TEXT NOT NULL,
                    mime_type TEXT NOT NULL DEFAULT '',
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'indexed',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_kb_docs_kb ON knowledge_documents(kb_id, updated_at);

                CREATE TABLE IF NOT EXISTS knowledge_chunks (
                    chunk_id TEXT PRIMARY KEY,
                    doc_id TEXT NOT NULL,
                    kb_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    source_ref TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_kb_chunks_kb ON knowledge_chunks(kb_id, doc_id);

                CREATE TABLE IF NOT EXISTS model_usage_logs (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    completion_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
                    success INTEGER NOT NULL DEFAULT 1,
                    latency_ms REAL NOT NULL DEFAULT 0.0,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_model_usage_task ON model_usage_logs(task_id, created_at);

                CREATE TABLE IF NOT EXISTS approvals_history (
                    approval_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    risk_level TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    decided_by TEXT NOT NULL DEFAULT 'user',
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agentic_decisions (
                    task_id TEXT PRIMARY KEY,
                    command TEXT NOT NULL,
                    intent_type TEXT NOT NULL,
                    research_used INTEGER NOT NULL DEFAULT 0,
                    research_sources_json TEXT NOT NULL DEFAULT '[]',
                    model_provider TEXT NOT NULL DEFAULT '',
                    model_id TEXT NOT NULL DEFAULT '',
                    model_tier TEXT NOT NULL DEFAULT '',
                    selected_tools_json TEXT NOT NULL DEFAULT '[]',
                    assigned_agents_json TEXT NOT NULL DEFAULT '[]',
                    verification_status TEXT NOT NULL DEFAULT 'pending',
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    sender_agent TEXT NOT NULL,
                    receiver_agent TEXT NOT NULL,
                    message_type TEXT NOT NULL,
                    input_json TEXT NOT NULL DEFAULT '{}',
                    output_json TEXT NOT NULL DEFAULT '{}',
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'sent',
                    error TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_messages_task ON agent_messages(task_id, created_at);

                CREATE TABLE IF NOT EXISTS agent_performance (
                    agent_id TEXT PRIMARY KEY,
                    runs INTEGER NOT NULL DEFAULT 0,
                    successes INTEGER NOT NULL DEFAULT 0,
                    failures INTEGER NOT NULL DEFAULT 0,
                    avg_duration_ms REAL NOT NULL DEFAULT 0.0,
                    last_error TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS skill_evaluations (
                    skill_id TEXT PRIMARY KEY,
                    agent_id TEXT NOT NULL,
                    runs INTEGER NOT NULL DEFAULT 0,
                    successes INTEGER NOT NULL DEFAULT 0,
                    failures INTEGER NOT NULL DEFAULT 0,
                    avg_duration_ms REAL NOT NULL DEFAULT 0.0,
                    production_ready INTEGER NOT NULL DEFAULT 1,
                    last_failure_type TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS conversation_sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS conversation_messages (
                    message_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    user_id TEXT NOT NULL DEFAULT 'owner',
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS pending_approvals_v3 (
                    approval_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    task_id TEXT NOT NULL,
                    action_description TEXT NOT NULL,
                    category TEXT NOT NULL,
                    target TEXT NOT NULL DEFAULT '',
                    consequence TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    resolved_at REAL
                );

                CREATE TABLE IF NOT EXISTS pending_task_checkpoints (
                    task_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    original_goal TEXT NOT NULL,
                    execution_state TEXT NOT NULL,
                    checkpoint_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, name, applied_at) VALUES (1, 'ultimate_agentic_v1', ?)",
                (time.time(),),
            )
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, name, applied_at) VALUES (2, 'modular_multi_agent_v2', ?)",
                (time.time(),),
            )
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, name, applied_at) VALUES (3, 'conversation_and_checkpoints_v3', ?)",
                (time.time(),),
            )

    # ---------- Migration v3: Persistent Conversations, Approvals & Task Checkpoints ----------

    def append_conversation_message(
        self,
        *,
        session_id: str,
        role: str,
        content: str,
        user_id: str = "owner",
        tenant_id: str = "default",
        message_id: str = "",
    ) -> str:
        import uuid as _uuid

        now = time.time()
        mid = message_id or f"msg-{_uuid.uuid4().hex[:10]}"
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO conversation_sessions (session_id, user_id, tenant_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET updated_at=excluded.updated_at""",
                (session_id, user_id, tenant_id, now, now),
            )
            conn.execute(
                """INSERT OR IGNORE INTO conversation_messages (message_id, session_id, user_id, tenant_id, role, content, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (mid, session_id, user_id, tenant_id, role, (content or "")[:2000], now),
            )
        return mid

    def list_conversation_messages(
        self,
        session_id: str,
        *,
        user_id: str = "owner",
        tenant_id: str = "default",
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """SELECT message_id, role, content, created_at FROM conversation_messages
                WHERE session_id = ? AND user_id = ? AND tenant_id = ?
                ORDER BY created_at DESC LIMIT ?""",
                (session_id, user_id, tenant_id, max(1, min(int(limit), 50))),
            ).fetchall()
        return [
            {"message_id": r["message_id"], "role": r["role"], "text": r["content"], "created_at": r["created_at"]}
            for r in reversed(rows)
        ]

    def save_pending_approval_v3(self, approval: dict[str, Any]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO pending_approvals_v3
                (approval_id, session_id, user_id, tenant_id, task_id, action_description, category, target, consequence, payload_json, status, created_at, expires_at, resolved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(approval["approval_id"]),
                    str(approval["session_id"]),
                    str(approval.get("user_id") or "owner"),
                    str(approval.get("tenant_id") or "default"),
                    str(approval["task_id"]),
                    str(approval["action_description"]),
                    str(approval["category"]),
                    str(approval.get("target") or ""),
                    str(approval.get("consequence") or ""),
                    json.dumps(approval.get("payload") or {}),
                    str(approval.get("status") or "pending"),
                    float(approval.get("created_at") or time.time()),
                    float(approval["expires_at"]),
                    approval.get("resolved_at"),
                ),
            )

    def get_active_approval_v3(
        self,
        session_id: str,
        *,
        user_id: str = "owner",
        tenant_id: str = "default",
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """SELECT * FROM pending_approvals_v3
                WHERE session_id = ? AND user_id = ? AND tenant_id = ? AND status = 'pending'
                ORDER BY created_at DESC LIMIT 1""",
                (session_id, user_id, tenant_id),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        try:
            d["payload"] = json.loads(d.pop("payload_json", "{}") or "{}")
        except Exception:
            d["payload"] = {}
        return d

    def get_approval_by_id_v3(self, approval_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM pending_approvals_v3 WHERE approval_id = ?",
                (approval_id,),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        try:
            d["payload"] = json.loads(d.pop("payload_json", "{}") or "{}")
        except Exception:
            d["payload"] = {}
        return d

    def transition_approval_atomic_v3(
        self,
        *,
        approval_id: str,
        session_id: str,
        user_id: str,
        tenant_id: str = "default",
        new_status: str,
        now: float | None = None,
    ) -> bool:
        """Atomically transition pending -> approved/rejected only for matching owner, session, tenant & non-expired."""
        ts = float(now if now is not None else time.time())
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """UPDATE pending_approvals_v3
                SET status = ?, resolved_at = ?
                WHERE approval_id = ? AND session_id = ? AND user_id = ? AND tenant_id = ?
                  AND status = 'pending' AND expires_at > ?""",
                (new_status, ts, approval_id, session_id, user_id, tenant_id, ts),
            )
            return cur.rowcount == 1

    def save_task_checkpoint_v3(
        self,
        *,
        task_id: str,
        session_id: str,
        user_id: str,
        original_goal: str,
        execution_state: str,
        checkpoint: dict[str, Any],
        tenant_id: str = "default",
    ) -> None:
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO pending_task_checkpoints
                (task_id, session_id, user_id, tenant_id, original_goal, execution_state, checkpoint_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    execution_state=excluded.execution_state,
                    checkpoint_json=excluded.checkpoint_json,
                    updated_at=excluded.updated_at""",
                (task_id, session_id, user_id, tenant_id, original_goal, execution_state, json.dumps(checkpoint), now, now),
            )

    def get_pending_clarification_v3(
        self,
        session_id: str,
        *,
        user_id: str = "owner",
        tenant_id: str = "default",
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """SELECT * FROM pending_task_checkpoints
                WHERE session_id = ? AND user_id = ? AND tenant_id = ? AND execution_state = 'waiting_clarification'
                ORDER BY updated_at DESC LIMIT 1""",
                (session_id, user_id, tenant_id),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        try:
            d["checkpoint"] = json.loads(d.pop("checkpoint_json", "{}") or "{}")
        except Exception:
            d["checkpoint"] = {}
        return d

    def list_interrupted_tasks_v3(
        self,
        *,
        user_id: str | None = None,
        tenant_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Detect tasks left in non-terminal states across an application restart."""
        sql = "SELECT * FROM pending_task_checkpoints WHERE execution_state IN ('executing', 'waiting_clarification', 'resumed')"
        params: list[Any] = []
        if user_id is not None:
            sql += " AND user_id = ?"
            params.append(user_id)
        if tenant_id is not None:
            sql += " AND tenant_id = ?"
            params.append(tenant_id)
        sql += " ORDER BY updated_at DESC"
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            d = dict(row)
            try:
                d["checkpoint"] = json.loads(d.pop("checkpoint_json", "{}") or "{}")
            except Exception:
                d["checkpoint"] = {}
            out.append(d)
        return out

    def update_approval_status_v3(self, approval_id: str, new_status: str) -> None:
        """Persist lifecycle progression (approved -> executing -> completed/failed)."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE pending_approvals_v3 SET status = ?, resolved_at = ? WHERE approval_id = ?",
                (new_status, time.time(), approval_id),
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

    def list_chat_task_details(self, chat_id: str | None = None, *, user_id: str = "default", limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if chat_id:
                rows = conn.execute(
                    "SELECT * FROM chat_task_details WHERE chat_id=? AND user_id=? ORDER BY started_at ASC LIMIT ?",
                    (str(chat_id), str(user_id), int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM chat_task_details ORDER BY started_at DESC LIMIT ?",
                    (int(limit),),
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

    # ---------------- Knowledge Base & Model Usage Persistence ----------------
    def create_kb(
        self,
        *,
        kb_id: str,
        name: str,
        category: str = "general",
        description: str = "",
        user_id: str = "default",
        enabled: bool = True,
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO knowledge_bases (kb_id, name, category, description, user_id, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (kb_id, name, category, description, user_id, 1 if enabled else 0, time.time()),
            )

    def list_kbs(self, *, user_id: str = "default") -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM knowledge_bases WHERE user_id=? ORDER BY created_at ASC",
                (user_id,),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["enabled"] = bool(d.get("enabled"))
            out.append(d)
        return out

    def toggle_kb(self, kb_id: str, enabled: bool) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE knowledge_bases SET enabled=? WHERE kb_id=?", (1 if enabled else 0, kb_id))

    def upsert_kb_document(
        self,
        *,
        doc_id: str,
        kb_id: str,
        title: str,
        source_type: str,
        source_ref: str,
        mime_type: str = "",
        size_bytes: int = 0,
        status: str = "indexed",
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO knowledge_documents
                    (doc_id, kb_id, title, source_type, source_ref, mime_type, size_bytes, status, tags_json, metadata_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(doc_id) DO UPDATE SET
                    title=excluded.title, status=excluded.status, tags_json=excluded.tags_json,
                    metadata_json=excluded.metadata_json, updated_at=excluded.updated_at
                """,
                (
                    doc_id, kb_id, title, source_type, source_ref, mime_type, int(size_bytes),
                    status, json.dumps(tags or []), json.dumps(metadata or {}, default=str), now, now,
                ),
            )

    def list_kb_documents(self, kb_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if kb_id:
                rows = conn.execute(
                    "SELECT * FROM knowledge_documents WHERE kb_id=? ORDER BY updated_at DESC",
                    (kb_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM knowledge_documents ORDER BY updated_at DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
            d["metadata"] = json.loads(d.pop("metadata_json", "{}") or "{}")
            out.append(d)
        return out

    def delete_kb_document(self, doc_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM knowledge_chunks WHERE doc_id=?", (doc_id,))
            conn.execute("DELETE FROM knowledge_documents WHERE doc_id=?", (doc_id,))

    def replace_kb_chunks(self, doc_id: str, kb_id: str, chunks: list[dict[str, Any]]) -> None:
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM knowledge_chunks WHERE doc_id=?", (doc_id,))
            for idx, ch in enumerate(chunks):
                conn.execute(
                    """
                    INSERT INTO knowledge_chunks (chunk_id, doc_id, kb_id, chunk_index, content, source_ref, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(ch.get("chunk_id") or f"{doc_id}-c{idx}"),
                        doc_id,
                        kb_id,
                        idx,
                        str(ch.get("content") or ""),
                        str(ch.get("source_ref") or ""),
                        now,
                    ),
                )

    def fetch_kb_chunks(self, kb_ids: list[str] | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if kb_ids:
                placeholders = ",".join("?" for _ in kb_ids)
                rows = conn.execute(
                    f"""
                    SELECT c.*, d.title, b.name AS kb_name
                    FROM knowledge_chunks c
                    JOIN knowledge_documents d ON c.doc_id = d.doc_id
                    JOIN knowledge_bases b ON c.kb_id = b.kb_id
                    WHERE b.enabled=1 AND c.kb_id IN ({placeholders})
                    """,
                    tuple(kb_ids),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT c.*, d.title, b.name AS kb_name
                    FROM knowledge_chunks c
                    JOIN knowledge_documents d ON c.doc_id = d.doc_id
                    JOIN knowledge_bases b ON c.kb_id = b.kb_id
                    WHERE b.enabled=1
                    """
                ).fetchall()
        return [dict(r) for r in rows]

    def record_model_usage(
        self,
        *,
        task_id: str,
        provider: str,
        model_id: str,
        tier: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        estimated_cost_usd: float,
        success: bool,
        latency_ms: float = 0.0,
        **_: Any,
    ) -> None:
        import uuid as _uuid

        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO model_usage_logs
                    (id, task_id, provider, model_id, tier, prompt_tokens, completion_tokens, total_tokens, estimated_cost_usd, success, latency_ms, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"mu-{_uuid.uuid4().hex[:10]}",
                    str(task_id),
                    str(provider),
                    str(model_id),
                    str(tier),
                    int(prompt_tokens),
                    int(completion_tokens),
                    int(total_tokens),
                    float(estimated_cost_usd),
                    1 if success else 0,
                    float(latency_ms),
                    time.time(),
                ),
            )

    def list_model_usage(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM model_usage_logs ORDER BY created_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    def record_approval_decision(
        self,
        *,
        approval_id: str,
        task_id: str,
        action: str,
        reason: str,
        risk_level: str,
        decision: str,
        decided_by: str = "user",
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO approvals_history
                    (approval_id, task_id, action, reason, risk_level, decision, decided_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (approval_id, task_id, action, reason, risk_level, decision, decided_by, time.time()),
            )

    def record_agentic_decision(
        self,
        *,
        task_id: str,
        command: str,
        intent_type: str,
        research_used: bool = False,
        research_sources: list[str] | None = None,
        model_provider: str = "",
        model_id: str = "",
        model_tier: str = "",
        selected_tools: list[str] | None = None,
        assigned_agents: list[str] | None = None,
        verification_status: str = "pending",
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO agentic_decisions
                    (task_id, command, intent_type, research_used, research_sources_json, model_provider, model_id, model_tier, selected_tools_json, assigned_agents_json, verification_status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(task_id),
                    str(command)[:500],
                    str(intent_type),
                    1 if research_used else 0,
                    json.dumps(research_sources or []),
                    str(model_provider),
                    str(model_id),
                    str(model_tier),
                    json.dumps(selected_tools or []),
                    json.dumps(assigned_agents or []),
                    str(verification_status),
                    time.time(),
                ),
            )

    def list_agentic_decisions(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agentic_decisions ORDER BY created_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["research_used"] = bool(d.get("research_used"))
            d["research_sources"] = json.loads(d.pop("research_sources_json", "[]") or "[]")
            d["selected_tools"] = json.loads(d.pop("selected_tools_json", "[]") or "[]")
            d["assigned_agents"] = json.loads(d.pop("assigned_agents_json", "[]") or "[]")
            out.append(d)
        return out

    def record_agent_message(
        self,
        *,
        task_id: str,
        sender_agent: str,
        receiver_agent: str,
        message_type: str,
        input_data: dict[str, Any] | None = None,
        output_data: dict[str, Any] | None = None,
        evidence_refs: list[str] | None = None,
        status: str = "sent",
        error: str = "",
        created_at: float | None = None,
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_messages (task_id, sender_agent, receiver_agent, message_type, input_json, output_json, evidence_json, status, error, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(task_id),
                    str(sender_agent),
                    str(receiver_agent),
                    str(message_type),
                    json.dumps(input_data or {}, default=str),
                    json.dumps(output_data or {}, default=str),
                    json.dumps(evidence_refs or [], default=str),
                    str(status),
                    str(error),
                    float(created_at or time.time()),
                ),
            )

    def list_agent_messages(self, task_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_messages WHERE task_id = ? ORDER BY created_at ASC, id ASC",
                (str(task_id),),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["input_data"] = json.loads(d.pop("input_json", "{}") or "{}")
            d["output_data"] = json.loads(d.pop("output_json", "{}") or "{}")
            d["evidence_refs"] = json.loads(d.pop("evidence_json", "[]") or "[]")
            out.append(d)
        return out

    def record_agent_performance(
        self,
        *,
        agent_id: str,
        success: bool,
        duration_ms: float = 0.0,
        last_error: str = "",
    ) -> None:
        now = time.time()
        with self._lock, self._connect() as conn:
            cur = conn.execute("SELECT runs, successes, failures, avg_duration_ms FROM agent_performance WHERE agent_id = ?", (agent_id,)).fetchone()
            runs = (cur["runs"] if cur else 0) + 1
            succ = (cur["successes"] if cur else 0) + (1 if success else 0)
            fail = (cur["failures"] if cur else 0) + (0 if success else 1)
            prev_avg = float(cur["avg_duration_ms"] if cur else 0.0)
            avg_ms = round(((prev_avg * (runs - 1)) + max(0.0, duration_ms)) / runs, 2)
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_performance (agent_id, runs, successes, failures, avg_duration_ms, last_error, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (agent_id, runs, succ, fail, avg_ms, str(last_error)[:300], now),
            )

    def list_agent_performance(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM agent_performance ORDER BY agent_id ASC").fetchall()
        return [dict(r) for r in rows]

    def record_skill_evaluation(
        self,
        *,
        skill_id: str,
        agent_id: str,
        runs: int,
        successes: int,
        failures: int,
        avg_duration_ms: float,
        production_ready: bool,
        last_failure_type: str = "",
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO skill_evaluations (skill_id, agent_id, runs, successes, failures, avg_duration_ms, production_ready, last_failure_type, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (skill_id, agent_id, runs, successes, failures, avg_duration_ms, 1 if production_ready else 0, last_failure_type, time.time()),
            )

    def list_skill_evaluations(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM skill_evaluations ORDER BY skill_id ASC").fetchall()
        return [{**dict(r), "production_ready": bool(r["production_ready"])} for r in rows]


_SHARED_DB: OperatorDatabase | None = None


def get_operator_db() -> OperatorDatabase:
    """Return a shared OperatorDatabase instance and perform one-time safe JSON migration."""
    global _SHARED_DB
    if _SHARED_DB is None:
        _SHARED_DB = OperatorDatabase()
        _SHARED_DB.migrate_from_json_memory()
    return _SHARED_DB
