"""Phase 05 Memory, Learning & Personalization: Local SQLite Store, Daily Learning & Encrypted Sync."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .ai_memory import redact_secrets


MEMORY_CATEGORIES = (
    "user_preferences",
    "working_style",
    "approved_workflows",
    "task_history",
    "project_context",
    "errors_and_fixes",
)

_SENSITIVE_KEY_WORDS = ("password", "passwd", "api_key", "apikey", "secret", "token", "private_key", "otp")

SPECIALIST_MEMORY_SCOPES: dict[str, set[str]] = {
    "ComputerOperatorAgent": {"all", "windows", "apps", "ComputerOperatorAgent"},
    "WindowsAgent": {"all", "windows", "apps", "ComputerOperatorAgent"},
    "BrowserResearchAgent": {"all", "browser", "research", "BrowserResearchAgent"},
    "BrowserAgent": {"all", "browser", "research", "BrowserResearchAgent"},
    "ResearchAgent": {"all", "browser", "research", "BrowserResearchAgent"},
    "DataExcelAgent": {"all", "office", "excel", "word", "pdf", "report", "DataExcelAgent", "OfficePdfAgent"},
    "OfficePdfAgent": {"all", "office", "excel", "word", "pdf", "report", "DataExcelAgent", "OfficePdfAgent"},
    "MediaAgent": {"all", "media", "MediaAgent"},
    "CodingAgent": {"all", "coding", "project", "CodingAgent"},
    "FilesDocumentsAgent": {"all", "files", "folders", "office", "report", "FilesDocumentsAgent"},
    "QAAgent": {"all", "qa", "verification", "QAAgent"},
    "RecoveryAgent": {"all", "errors", "recovery", "RecoveryAgent"},
}


def _active_os_user() -> str:
    raw = os.environ.get("USERNAME") or os.environ.get("USER") or "default"
    return re.sub(r"[^a-zA-Z0-9_.-]", "_", raw.strip()) or "default"


def default_memory_db_path(user_id: str | None = None) -> Path:
    scope = re.sub(r"[^a-zA-Z0-9_.-]", "_", (user_id or _active_os_user()).strip()) or "default"
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant" / "memory" / scope
    base.mkdir(parents=True, exist_ok=True)
    return base / "mh_memory.db"


def _contains_sensitive_secret(key: str, value: Any) -> bool:
    low_k = (key or "").lower()
    if any(w in low_k for w in _SENSITIVE_KEY_WORDS):
        return True
    raw = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    return redact_secrets(raw) != raw


def _derive_key(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000, dklen=32)


def _xor_stream(data: bytes, key: bytes, nonce: bytes) -> bytes:
    out = bytearray(len(data))
    counter = 0
    pos = 0
    while pos < len(data):
        block = hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
        take = min(len(block), len(data) - pos)
        for i in range(take):
            out[pos + i] = data[pos + i] ^ block[i]
        pos += take
        counter += 1
    return bytes(out)


@dataclass
class MemorySyncPackage:
    package_id: str
    source_device_id: str
    target_device_id: str
    categories: list[str]
    salt_b64: str
    nonce_b64: str
    ciphertext_b64: str
    mac_hex: str
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "package_id": self.package_id,
            "source_device_id": self.source_device_id,
            "target_device_id": self.target_device_id,
            "categories": self.categories,
            "salt_b64": self.salt_b64,
            "nonce_b64": self.nonce_b64,
            "ciphertext_b64": self.ciphertext_b64,
            "mac_hex": self.mac_hex,
            "created_at": self.created_at,
        }


class BackgroundMemoryWorker:
    """Lightweight bounded-queue daemon worker for non-blocking background learning."""

    def __init__(self, engine: LocalMemoryEngine, *, maxsize: int = 64) -> None:
        self.engine = engine
        self._q: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=maxsize)
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._run, name="mh-memory-learner", daemon=True)
        self._thread.start()

    def enqueue_task_outcome(
        self,
        *,
        goal: str,
        steps: list[dict[str, Any]],
        status: str,
        verified: bool,
        app_dependency: str = "",
        specialist: str = "",
        error: str = "",
        recovery_solution: str = "",
    ) -> bool:
        if not self.engine.enabled or self._stop_event.is_set():
            return False
        item = {
            "goal": goal,
            "steps": steps,
            "status": status,
            "verified": verified,
            "app_dependency": app_dependency,
            "specialist": specialist,
            "error": error,
            "recovery_solution": recovery_solution,
        }
        try:
            self._q.put_nowait(item)
            return True
        except queue.Full:
            return False

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                item = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                self._q.task_done()
                break
            try:
                self.engine.process_learning_event(item)
            except Exception:
                pass
            finally:
                self._q.task_done()

    def flush(self, timeout: float = 2.0) -> None:
        deadline = time.time() + timeout
        while self._q.unfinished_tasks > 0 and time.time() < deadline:
            time.sleep(0.01)

    def stop(self) -> None:
        self._stop_event.set()
        try:
            self._q.put_nowait(None)
        except queue.Full:
            pass
        if self._thread.is_alive():
            self._thread.join(timeout=1.5)


class LocalMemoryEngine:
    """Lightweight SQLite-backed learning memory with user isolation, privacy filtering, and encrypted sync."""

    def __init__(
        self,
        db_path: Path | None = None,
        *,
        local_only_mode: bool = False,
        user_id: str | None = None,
        start_background_worker: bool = False,
    ) -> None:
        self.user_id: str = re.sub(r"[^a-zA-Z0-9_.-]", "_", (user_id or _active_os_user()).strip()) or "default"
        self.db_path = db_path or default_memory_db_path(self.user_id)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.enabled: bool = True
        self.local_only_mode: bool = local_only_mode
        self.sync_enabled: bool = not local_only_mode
        self._init_db()
        self._bg_worker: BackgroundMemoryWorker | None = (
            BackgroundMemoryWorker(self) if start_background_worker else None
        )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, check_same_thread=False)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            return conn
        except Exception:
            conn.close()
            raise

    def _init_db(self) -> None:
        with self._lock:
            try:
                self._create_tables()
            except sqlite3.DatabaseError:
                if self.db_path.exists():
                    corrupt_backup = self.db_path.with_suffix(f".corrupt.{int(time.time())}.bak")
                    try:
                        self.db_path.replace(corrupt_backup)
                    except OSError:
                        self.db_path.unlink(missing_ok=True)
                self._create_tables()

    def _create_tables(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memory_entries (
                    user_id TEXT NOT NULL DEFAULT 'default',
                    category TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value_json TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'user',
                    specialist_scope TEXT NOT NULL DEFAULT 'all',
                    priority INTEGER NOT NULL DEFAULT 1,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (user_id, category, key)
                );
                CREATE TABLE IF NOT EXISTS workflows (
                    workflow_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    goal_pattern TEXT NOT NULL,
                    steps_json TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    last_used_at REAL NOT NULL,
                    success_count INTEGER NOT NULL DEFAULT 0,
                    failure_count INTEGER NOT NULL DEFAULT 0,
                    app_dependency TEXT NOT NULL DEFAULT '',
                    verification_rule TEXT NOT NULL DEFAULT 'action_result_status'
                );
                CREATE TABLE IF NOT EXISTS task_runs (
                    run_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    goal TEXT NOT NULL,
                    steps_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    verified INTEGER NOT NULL DEFAULT 0,
                    app_dependency TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS error_solutions (
                    solution_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    error_pattern TEXT NOT NULL,
                    solution TEXT NOT NULL,
                    specialist TEXT NOT NULL DEFAULT 'RecoveryAgent',
                    verified INTEGER NOT NULL DEFAULT 1,
                    hit_count INTEGER NOT NULL DEFAULT 1,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sync_devices (
                    device_id TEXT PRIMARY KEY,
                    device_name TEXT NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    registered_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS transfer_history (
                    transfer_id TEXT PRIMARY KEY,
                    direction TEXT NOT NULL,
                    peer_device_id TEXT NOT NULL,
                    categories_json TEXT NOT NULL,
                    conflicts_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_mem_user_cat ON memory_entries(user_id, category, updated_at);
                CREATE INDEX IF NOT EXISTS idx_wf_user_goal ON workflows(user_id, goal_pattern);
                CREATE INDEX IF NOT EXISTS idx_runs_user_status ON task_runs(user_id, status, verified, created_at);
                CREATE INDEX IF NOT EXISTS idx_err_user ON error_solutions(user_id, error_pattern);
                """
            )

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled

    def set_local_only_mode(self, local_only: bool) -> None:
        self.local_only_mode = local_only
        if local_only:
            self.sync_enabled = False

    def set_preference(
        self,
        key: str,
        value: Any,
        *,
        category: str = "user_preferences",
        source: str = "user",
        specialist_scope: str = "all",
        priority: int = 1,
    ) -> bool:
        if not self.enabled or category not in MEMORY_CATEGORIES:
            return False
        if _contains_sensitive_secret(key, value):
            raise ValueError(f"Sensitive credentials cannot be stored in general learning memory ('{key}').")
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memory_entries(user_id, category, key, value_json, source, specialist_scope, priority, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, category, key) DO UPDATE SET
                    value_json=excluded.value_json,
                    source=excluded.source,
                    specialist_scope=excluded.specialist_scope,
                    priority=MAX(memory_entries.priority, excluded.priority),
                    updated_at=excluded.updated_at
                """,
                (self.user_id, category, key, json.dumps(value), source, specialist_scope, int(priority), now),
            )
        return True

    def get_entry(self, category: str, key: str) -> Any | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT value_json FROM memory_entries WHERE user_id=? AND category=? AND key=?",
                (self.user_id, category, key),
            ).fetchone()
        return json.loads(row["value_json"]) if row else None

    def inspect_memory(self, category: str | None = None) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            if category:
                rows = conn.execute(
                    "SELECT category, key, value_json, source, specialist_scope, priority, updated_at FROM memory_entries WHERE user_id=? AND category=? ORDER BY priority DESC, updated_at DESC",
                    (self.user_id, category),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT category, key, value_json, source, specialist_scope, priority, updated_at FROM memory_entries WHERE user_id=? ORDER BY priority DESC, updated_at DESC",
                    (self.user_id,),
                ).fetchall()
            wf_rows = conn.execute(
                "SELECT * FROM workflows WHERE user_id=? ORDER BY last_used_at DESC",
                (self.user_id,),
            ).fetchall()
            err_rows = conn.execute(
                "SELECT * FROM error_solutions WHERE user_id=? ORDER BY updated_at DESC LIMIT 50",
                (self.user_id,),
            ).fetchall()
        entries: dict[str, dict[str, Any]] = {}
        for r in rows:
            entries.setdefault(r["category"], {})[r["key"]] = {
                "value": json.loads(r["value_json"]),
                "source": r["source"],
                "specialist_scope": r["specialist_scope"],
                "priority": r["priority"],
                "updated_at": r["updated_at"],
            }
        workflows = [
            {
                "workflow_id": w["workflow_id"],
                "goal_pattern": w["goal_pattern"],
                "steps": json.loads(w["steps_json"]),
                "version": w["version"],
                "last_used_at": w["last_used_at"],
                "success_count": w["success_count"],
                "failure_count": w["failure_count"],
                "success_rate": round(
                    w["success_count"] / max(1, w["success_count"] + w["failure_count"]), 3
                ),
                "app_dependency": w["app_dependency"],
                "verification_rule": w["verification_rule"],
            }
            for w in wf_rows
        ]
        error_solutions = [
            {
                "solution_id": e["solution_id"],
                "error_pattern": e["error_pattern"],
                "solution": e["solution"],
                "specialist": e["specialist"],
                "verified": bool(e["verified"]),
                "hit_count": e["hit_count"],
                "updated_at": e["updated_at"],
            }
            for e in err_rows
        ]
        return {
            "user_id": self.user_id,
            "learning_enabled": self.enabled,
            "entries": entries,
            "workflows": workflows,
            "error_solutions": error_solutions,
        }

    def edit_entry(self, category: str, key: str, new_value: Any) -> bool:
        return self.set_preference(key, new_value, category=category, source="user_edit")

    def delete_entry(self, category: str, key: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM memory_entries WHERE user_id=? AND category=? AND key=?",
                (self.user_id, category, key),
            )
            return cur.rowcount > 0

    def clear_all(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM memory_entries WHERE user_id=?", (self.user_id,))
            conn.execute("DELETE FROM workflows WHERE user_id=?", (self.user_id,))
            conn.execute("DELETE FROM task_runs WHERE user_id=?", (self.user_id,))
            conn.execute("DELETE FROM error_solutions WHERE user_id=?", (self.user_id,))

    def export_memory(self) -> str:
        return json.dumps(self.inspect_memory(), indent=2)

    def import_memory(self, raw_json: str) -> dict[str, int]:
        data = json.loads(raw_json)
        if not isinstance(data, dict):
            raise ValueError("Invalid memory export payload.")
        imported_entries = 0
        imported_workflows = 0
        was_enabled = self.enabled
        self.enabled = True
        try:
            for cat, items in (data.get("entries") or {}).items():
                if cat not in MEMORY_CATEGORIES or not isinstance(items, dict):
                    continue
                for k, meta in items.items():
                    val = meta.get("value") if isinstance(meta, dict) and "value" in meta else meta
                    if _contains_sensitive_secret(str(k), val):
                        continue
                    self.set_preference(
                        str(k),
                        val,
                        category=cat,
                        source=str(meta.get("source") or "import") if isinstance(meta, dict) else "import",
                        specialist_scope=str(meta.get("specialist_scope") or "all") if isinstance(meta, dict) else "all",
                        priority=int(meta.get("priority") or 1) if isinstance(meta, dict) else 1,
                    )
                    imported_entries += 1
            with self._lock, self._connect() as conn:
                for wf in data.get("workflows") or []:
                    if not isinstance(wf, dict) or not wf.get("goal_pattern"):
                        continue
                    norm_goal = re.sub(r"\s+", " ", str(wf["goal_pattern"]).strip().lower())
                    wf_id = f"wf-{hashlib.sha256(f'{self.user_id}:{norm_goal}'.encode('utf-8')).hexdigest()[:12]}"
                    conn.execute(
                        """
                        INSERT INTO workflows(
                            workflow_id, user_id, goal_pattern, steps_json, version, last_used_at,
                            success_count, failure_count, app_dependency, verification_rule
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(workflow_id) DO UPDATE SET
                            steps_json=excluded.steps_json,
                            version=MAX(workflows.version, excluded.version),
                            last_used_at=excluded.last_used_at
                        """,
                        (
                            wf_id,
                            self.user_id,
                            norm_goal,
                            redact_secrets(json.dumps(wf.get("steps") or [])),
                            int(wf.get("version") or 1),
                            float(wf.get("last_used_at") or time.time()),
                            int(wf.get("success_count") or 1),
                            int(wf.get("failure_count") or 0),
                            str(wf.get("app_dependency") or ""),
                            str(wf.get("verification_rule") or "action_result_status"),
                        ),
                    )
                    imported_workflows += 1
        finally:
            self.enabled = was_enabled
        return {"imported_entries": imported_entries, "imported_workflows": imported_workflows}

    def record_task_run(
        self,
        goal: str,
        steps: list[dict[str, Any]],
        *,
        status: str,
        verified: bool,
        app_dependency: str = "",
    ) -> str:
        if not self.enabled:
            return ""
        safe_goal = redact_secrets(goal)
        safe_steps = json.loads(redact_secrets(json.dumps(steps)))
        run_id = f"run-{uuid.uuid4().hex[:10]}"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO task_runs(run_id, user_id, goal, steps_json, status, verified, app_dependency, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, self.user_id, safe_goal, json.dumps(safe_steps), status, 1 if verified else 0, app_dependency, time.time()),
            )
        return run_id

    def record_error_fix(
        self,
        error_pattern: str,
        solution: str,
        *,
        specialist: str = "RecoveryAgent",
        verified: bool = True,
    ) -> str:
        if not self.enabled or not verified:
            return ""
        clean_err = redact_secrets(error_pattern).strip()[:200]
        clean_sol = redact_secrets(solution).strip()[:300]
        if not clean_err or not clean_sol:
            return ""
        sol_id = f"sol-{hashlib.sha256(f'{self.user_id}:{clean_err.lower()}'.encode('utf-8')).hexdigest()[:12]}"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO error_solutions(solution_id, user_id, error_pattern, solution, specialist, verified, hit_count, updated_at)
                VALUES (?, ?, ?, ?, ?, 1, 1, ?)
                ON CONFLICT(solution_id) DO UPDATE SET
                    solution=excluded.solution,
                    specialist=excluded.specialist,
                    hit_count=error_solutions.hit_count + 1,
                    updated_at=excluded.updated_at
                """,
                (sol_id, self.user_id, clean_err, clean_sol, specialist, time.time()),
            )
        self.set_preference(
            f"fix:{clean_err[:48]}",
            clean_sol,
            category="errors_and_fixes",
            source="verified_recovery",
            specialist_scope=specialist,
            priority=5,
        )
        return sol_id

    def record_correction(
        self,
        original_goal: str,
        correction_request: str,
        *,
        changed_files: list[str] | None = None,
        specialist: str = "FilesDocumentsAgent",
    ) -> None:
        if not self.enabled:
            return
        low_req = correction_request.lower()
        fmt = ""
        for ext in (".xlsx", ".docx", ".pptx", ".pdf", ".csv", ".txt", ".md"):
            if ext in low_req or any(str(f).lower().endswith(ext) for f in (changed_files or [])):
                fmt = ext.lstrip(".")
                break
        if any(k in low_req for k in ("excel", "xlsx", "spreadsheet")):
            fmt = "xlsx"
        elif any(k in low_req for k in ("word", "docx")):
            fmt = "docx"
        elif any(k in low_req for k in ("pdf",)):
            fmt = "pdf"
        if fmt and any(k in original_goal.lower() for k in ("report", "sheet", "doc", "summary", "file", "note")):
            self.set_preference(
                "preferred_report_format",
                fmt,
                category="user_preferences",
                source="user_correction",
                specialist_scope="DataExcelAgent",
                priority=10,
            )
        self.set_preference(
            f"correction:{hashlib.sha256(original_goal.strip().lower().encode('utf-8')).hexdigest()[:8]}",
            {
                "goal": redact_secrets(original_goal)[:160],
                "correction": redact_secrets(correction_request)[:240],
                "preferred_format": fmt,
            },
            category="working_style",
            source="user_correction",
            specialist_scope=specialist,
            priority=10,
        )

    def process_learning_event(self, item: dict[str, Any]) -> None:
        """Process one queued task outcome safely in the background."""
        goal = str(item.get("goal") or "")
        steps = list(item.get("steps") or [])
        status = str(item.get("status") or "")
        verified = bool(item.get("verified", False))
        app_dep = str(item.get("app_dependency") or "")
        specialist = str(item.get("specialist") or "")
        error = str(item.get("error") or "")
        recovery_sol = str(item.get("recovery_solution") or "")

        norm_status = "completed" if status in {"completed", "verified", "complete"} else status
        self.record_task_run(goal, steps, status=norm_status, verified=verified, app_dependency=app_dep)
        if error and recovery_sol and verified:
            self.record_error_fix(error, recovery_sol, specialist=specialist or "RecoveryAgent", verified=True)
        if norm_status == "completed" and verified:
            # Extract lightweight preference hints from verified execution
            for st in steps:
                params = st.get("params") if isinstance(st, dict) else None
                if isinstance(params, dict):
                    p = str(params.get("path") or "")
                    if p and "." in Path(p).name:
                        ext = Path(p).suffix.lstrip(".").lower()
                        if ext in {"xlsx", "docx", "pptx", "pdf"}:
                            # Do not overwrite higher-priority user_correction preference
                            with self._lock, self._connect() as conn:
                                row = conn.execute(
                                    "SELECT priority FROM memory_entries WHERE user_id=? AND category='user_preferences' AND key='preferred_report_format'",
                                    (self.user_id,),
                                ).fetchone()
                            if not row or int(row["priority"]) < 10:
                                self.set_preference(
                                    "preferred_report_format",
                                    ext,
                                    category="user_preferences",
                                    source="background_learning",
                                    specialist_scope="DataExcelAgent",
                                    priority=2,
                                )
            self.run_daily_learning_cycle(min_success_repeats=2)

    def enqueue_task_outcome(
        self,
        *,
        goal: str,
        steps: list[dict[str, Any]],
        status: str,
        verified: bool,
        app_dependency: str = "",
        specialist: str = "",
        error: str = "",
        recovery_solution: str = "",
    ) -> bool:
        if self._bg_worker is None:
            self._bg_worker = BackgroundMemoryWorker(self)
        return self._bg_worker.enqueue_task_outcome(
            goal=goal,
            steps=steps,
            status=status,
            verified=verified,
            app_dependency=app_dep if False else app_dependency,
            specialist=specialist,
            error=error,
            recovery_solution=recovery_sol if False else recovery_solution,
        )

    def flush_background(self, timeout: float = 2.0) -> None:
        if self._bg_worker is not None:
            self._bg_worker.flush(timeout=timeout)

    def stop_background(self) -> None:
        if self._bg_worker is not None:
            self._bg_worker.stop()
            self._bg_worker = None

    def search_relevant_memories(
        self,
        goal: str,
        *,
        specialist: str | None = None,
        limit: int = 5,
    ) -> dict[str, Any]:
        """Fast, bounded local memory retrieval with specialist scoping (0 AI calls)."""
        if not self.enabled:
            return {"workflows": [], "preferences": {}, "error_solutions": [], "hints": []}
        tokens = {t for t in re.findall(r"[a-z0-9_]+", (goal or "").lower()) if len(t) >= 2}
        allowed_scopes = SPECIALIST_MEMORY_SCOPES.get(specialist or "", None)

        with self._lock, self._connect() as conn:
            wf_rows = conn.execute(
                "SELECT * FROM workflows WHERE user_id=? ORDER BY last_used_at DESC LIMIT 40",
                (self.user_id,),
            ).fetchall()
            pref_rows = conn.execute(
                "SELECT category, key, value_json, source, specialist_scope, priority FROM memory_entries WHERE user_id=? ORDER BY priority DESC, updated_at DESC LIMIT 40",
                (self.user_id,),
            ).fetchall()
            err_rows = conn.execute(
                "SELECT error_pattern, solution, specialist FROM error_solutions WHERE user_id=? AND verified=1 ORDER BY hit_count DESC, updated_at DESC LIMIT 20",
                (self.user_id,),
            ).fetchall()

        matched_wfs: list[dict[str, Any]] = []
        for w in wf_rows:
            pat = str(w["goal_pattern"])
            pat_tokens = set(re.findall(r"[a-z0-9_]+", pat.lower()))
            overlap = len(tokens & pat_tokens)
            if pat in (goal or "").lower() or overlap >= 2 or (tokens and overlap / max(1, len(pat_tokens)) >= 0.5):
                matched_wfs.append(
                    {
                        "workflow_id": w["workflow_id"],
                        "goal_pattern": pat,
                        "steps": json.loads(w["steps_json"]),
                        "success_count": w["success_count"],
                        "app_dependency": w["app_dependency"],
                        "score": overlap + (5 if pat == (goal or "").strip().lower() else 0),
                    }
                )
        matched_wfs.sort(key=lambda x: x["score"], reverse=True)
        matched_wfs = matched_wfs[:limit]

        prefs: dict[str, Any] = {}
        hints: list[str] = []
        for r in pref_rows:
            scope = str(r["specialist_scope"] or "all")
            if allowed_scopes is not None and scope not in allowed_scopes:
                continue
            val = json.loads(r["value_json"])
            prefs[f"{r['category']}.{r['key']}"] = val
            if len(hints) < limit:
                hints.append(f"Preference ({r['source']}): {r['key']} = {val}")

        errs: list[dict[str, str]] = []
        for e in err_rows:
            if specialist and specialist not in {"RecoveryAgent", "QAAgent"} and e["specialist"] != specialist:
                continue
            err_tokens = set(re.findall(r"[a-z0-9_]+", str(e["error_pattern"]).lower()))
            if not tokens or (tokens & err_tokens) or specialist == "RecoveryAgent":
                errs.append({"error": e["error_pattern"], "solution": e["solution"]})
                if len(hints) < limit + 2:
                    hints.append(f"Known fix for '{e['error_pattern'][:40]}': {e['solution']}")

        for wf in matched_wfs[:2]:
            hints.append(f"Saved workflow ({wf['success_count']}x verified): {wf['goal_pattern']}")

        return {
            "workflows": matched_wfs,
            "preferences": prefs,
            "error_solutions": errs[:limit],
            "hints": hints[:limit],
        }

    def get_context_for_specialist(self, goal: str, specialist: str, *, limit: int = 4) -> list[str]:
        return self.search_relevant_memories(goal, specialist=specialist, limit=limit)["hints"]

    def run_daily_learning_cycle(self, *, min_success_repeats: int = 2) -> list[str]:
        """Analyze completed & verified tasks; promote repeated patterns into reusable workflows."""
        if not self.enabled:
            return []
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT goal, steps_json, status, verified, app_dependency FROM task_runs WHERE user_id=?",
                (self.user_id,),
            ).fetchall()

        grouped: dict[str, list[sqlite3.Row]] = {}
        for r in rows:
            # Never mark failed or unverified tasks as successful skills
            if r["status"] != "completed" or not r["verified"]:
                continue
            norm = re.sub(r"\s+", " ", r["goal"].strip().lower())
            grouped.setdefault(norm, []).append(r)

        promoted: list[str] = []
        now = time.time()
        with self._lock, self._connect() as conn:
            for norm_goal, items in grouped.items():
                if len(items) < min_success_repeats:
                    continue
                wf_id = f"wf-{hashlib.sha256(f'{self.user_id}:{norm_goal}'.encode('utf-8')).hexdigest()[:12]}"
                latest = items[-1]
                existing = conn.execute(
                    "SELECT version FROM workflows WHERE workflow_id=?", (wf_id,)
                ).fetchone()
                new_ver = (existing["version"] + 1) if existing else 1
                conn.execute(
                    """
                    INSERT INTO workflows(
                        workflow_id, user_id, goal_pattern, steps_json, version, last_used_at,
                        success_count, failure_count, app_dependency, verification_rule
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, 'action_result_status')
                    ON CONFLICT(workflow_id) DO UPDATE SET
                        steps_json=excluded.steps_json,
                        version=excluded.version,
                        last_used_at=excluded.last_used_at,
                        success_count=excluded.success_count,
                        app_dependency=excluded.app_dependency
                    """,
                    (
                        wf_id,
                        self.user_id,
                        norm_goal,
                        latest["steps_json"],
                        new_ver,
                        now,
                        len(items),
                        latest["app_dependency"],
                    ),
                )
                promoted.append(wf_id)
        return promoted

    # --- Optional Encrypted Multi-Device Sync (Password + OTP + Confirmation) ---

    def register_device(self, device_id: str, device_name: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_devices(device_id, device_name, revoked, registered_at)
                VALUES (?, ?, 0, ?)
                ON CONFLICT(device_id) DO UPDATE SET device_name=excluded.device_name, revoked=0
                """,
                (device_id, device_name, time.time()),
            )

    def revoke_device(self, device_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("UPDATE sync_devices SET revoked=1 WHERE device_id=?", (device_id,))
            return cur.rowcount > 0

    def is_device_authorized(self, device_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT revoked FROM sync_devices WHERE device_id=?", (device_id,)
            ).fetchone()
        return bool(row and row["revoked"] == 0)

    def create_encrypted_sync_bundle(
        self,
        *,
        source_device_id: str,
        target_device_id: str,
        categories: list[str],
        account_password: str,
        otp_code: str,
        expected_otp: str,
        source_confirmed: bool,
        destination_confirmed: bool,
    ) -> MemorySyncPackage:
        if self.local_only_mode or not self.sync_enabled:
            raise PermissionError("Sync is disabled (local-only mode active).")
        if not (source_confirmed and destination_confirmed):
            raise PermissionError("Both source and destination confirmation are required for sync.")
        if not account_password or not otp_code or otp_code != expected_otp:
            raise PermissionError("Invalid account password or OTP verification.")
        if not self.is_device_authorized(target_device_id):
            raise PermissionError(f"Target device '{target_device_id}' is not registered or was revoked.")

        snapshot = self.inspect_memory()
        filtered_entries = {
            cat: vals for cat, vals in snapshot["entries"].items() if cat in categories
        }
        payload_obj: dict[str, Any] = {"entries": filtered_entries}
        if "approved_workflows" in categories:
            payload_obj["workflows"] = snapshot["workflows"]

        plaintext = json.dumps(payload_obj).encode("utf-8")
        salt = secrets.token_bytes(16)
        nonce = secrets.token_bytes(16)
        key = _derive_key(f"{account_password}:{otp_code}", salt)
        ciphertext = _xor_stream(plaintext, key, nonce)
        mac_hex = hmac.new(key, nonce + ciphertext, hashlib.sha256).hexdigest()

        pkg = MemorySyncPackage(
            package_id=f"sync-{uuid.uuid4().hex[:10]}",
            source_device_id=source_device_id,
            target_device_id=target_device_id,
            categories=list(categories),
            salt_b64=base64.b64encode(salt).decode("ascii"),
            nonce_b64=base64.b64encode(nonce).decode("ascii"),
            ciphertext_b64=base64.b64encode(ciphertext).decode("ascii"),
            mac_hex=mac_hex,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO transfer_history(transfer_id, direction, peer_device_id, categories_json, conflicts_json, created_at)
                VALUES (?, 'export', ?, ?, '[]', ?)
                """,
                (pkg.package_id, target_device_id, json.dumps(categories), time.time()),
            )
        return pkg

    def apply_encrypted_sync_bundle(
        self,
        pkg: MemorySyncPackage,
        *,
        account_password: str,
        otp_code: str,
    ) -> dict[str, Any]:
        if self.local_only_mode or not self.sync_enabled:
            raise PermissionError("Sync is disabled (local-only mode active).")
        salt = base64.b64decode(pkg.salt_b64)
        nonce = base64.b64decode(pkg.nonce_b64)
        ciphertext = base64.b64decode(pkg.ciphertext_b64)
        key = _derive_key(f"{account_password}:{otp_code}", salt)
        expected_mac = hmac.new(key, nonce + ciphertext, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_mac, pkg.mac_hex):
            raise PermissionError("Sync bundle decryption/integrity check failed.")

        data = json.loads(_xor_stream(ciphertext, key, nonce).decode("utf-8"))
        conflicts: list[str] = []
        merged_count = 0

        with self._connect() as conn:
            for cat, items in (data.get("entries") or {}).items():
                for k, meta in items.items():
                    incoming_val = meta["value"]
                    incoming_ts = float(meta["updated_at"])
                    existing = conn.execute(
                        "SELECT value_json, updated_at FROM memory_entries WHERE user_id=? AND category=? AND key=?",
                        (self.user_id, cat, k),
                    ).fetchone()
                    if existing:
                        existing_val = json.loads(existing["value_json"])
                        if existing_val != incoming_val and float(existing["updated_at"]) >= incoming_ts:
                            # Conflict: keep newer local value & record conflict instead of silent overwrite
                            conflicts.append(f"{cat}.{k}")
                            continue
                    conn.execute(
                        """
                        INSERT INTO memory_entries(user_id, category, key, value_json, source, specialist_scope, priority, updated_at)
                        VALUES (?, ?, ?, ?, 'sync', 'all', 1, ?)
                        ON CONFLICT(user_id, category, key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at
                        """,
                        (self.user_id, cat, k, json.dumps(incoming_val), incoming_ts),
                    )
                    merged_count += 1

            conn.execute(
                """
                INSERT INTO transfer_history(transfer_id, direction, peer_device_id, categories_json, conflicts_json, created_at)
                VALUES (?, 'import', ?, ?, ?, ?)
                """,
                (pkg.package_id, pkg.source_device_id, json.dumps(pkg.categories), json.dumps(conflicts), time.time()),
            )
        return {"merged_count": merged_count, "conflicts": conflicts}

    def list_transfer_history(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM transfer_history ORDER BY created_at DESC").fetchall()
        return [
            {
                "transfer_id": r["transfer_id"],
                "direction": r["direction"],
                "peer_device_id": r["peer_device_id"],
                "categories": json.loads(r["categories_json"]),
                "conflicts": json.loads(r["conflicts_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]


_MEMORY_ENGINES: dict[str, LocalMemoryEngine] = {}
_MEMORY_LOCK = threading.Lock()


def get_memory_engine(user_id: str | None = None, *, start_background_worker: bool = True) -> LocalMemoryEngine:
    """Return a shared per-user LocalMemoryEngine instance."""
    scope = re.sub(r"[^a-zA-Z0-9_.-]", "_", (user_id or _active_os_user()).strip()) or "default"
    with _MEMORY_LOCK:
        eng = _MEMORY_ENGINES.get(scope)
        if eng is None:
            eng = LocalMemoryEngine(user_id=scope, start_background_worker=start_background_worker)
            _MEMORY_ENGINES[scope] = eng
        return eng
