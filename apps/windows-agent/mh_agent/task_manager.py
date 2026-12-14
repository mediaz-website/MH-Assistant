"""Task lifecycle tracker, execution history, and duplicate-command guard (Phase 5/10)."""

from __future__ import annotations

import hashlib
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def build_task_event(
    *,
    task_id: str,
    status: str,
    current_action: str = "",
    execution_method: str = "local_fast",
    progress: int = 0,
    message: str = "",
    error: str | None = None,
    result: Any | None = None,
    subagents: list[str] | None = None,
    plan_steps: list[dict[str, Any]] | None = None,
    completed_count: int = 0,
    total_count: int = 0,
) -> dict[str, Any]:
    """Create a standardized task lifecycle event for Desktop, Mobile, and future live tracking."""
    return {
        "task_id": task_id,
        "event_id": f"evt-{uuid.uuid4().hex[:10]}",
        "status": status,
        "stage": status,
        "current_action": current_action,
        "execution_method": execution_method,
        "progress": max(0, min(100, int(progress))),
        "message": message,
        "detail": message,
        "subagents": list(subagents or []),
        "plan_steps": list(plan_steps or []),
        "completed_count": int(completed_count),
        "total_count": int(total_count),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "error": error,
        "result": result,
    }


@dataclass
class TaskRecord:
    """Tracks a single autonomous or manual PC operation."""

    task_id: str
    command: str
    source: str = "desktop"
    status: str = "received"  # received | understanding | working | verifying | waiting_approval | waiting_handoff | paused | completed | failed | cancelled
    active_operation: str = ""
    progress: int = 10
    result_summary: str = ""
    error: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "command": self.command,
            "source": self.source,
            "status": self.status,
            "active_operation": self.active_operation,
            "progress": self.progress,
            "result_summary": self.result_summary,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class TaskManager:
    """Tracks active tasks, history, and prevents accidental duplicate execution."""

    def __init__(self, dedup_window_sec: float = 2.5, db: Any = None) -> None:
        self.dedup_window_sec = dedup_window_sec
        self._tasks: list[TaskRecord] = []
        self._events: list[dict[str, Any]] = []
        self._recent_hashes: dict[str, float] = {}
        self._db = db
        self._listeners: list[Any] = []

    def subscribe(self, callback: Any) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def unsubscribe(self, callback: Any) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def emit_event(
        self,
        *,
        task_id: str,
        status: str,
        current_action: str = "",
        execution_method: str = "local_fast",
        progress: int = 0,
        message: str = "",
        error: str | None = None,
        result: Any | None = None,
        subagents: list[str] | None = None,
        plan_steps: list[dict[str, Any]] | None = None,
        completed_count: int = 0,
        total_count: int = 0,
    ) -> dict[str, Any]:
        ev = build_task_event(
            task_id=task_id,
            status=status,
            current_action=current_action,
            execution_method=execution_method,
            progress=progress,
            message=message,
            error=error,
            result=result,
            subagents=subagents,
            plan_steps=plan_steps,
            completed_count=completed_count,
            total_count=total_count,
        )
        self._events.append(ev)
        if len(self._events) > 500:
            self._events = self._events[-500:]
        for cb in list(self._listeners):
            try:
                cb(ev)
            except Exception:
                pass
        if self._db is not None:
            try:
                self._db.log_action(
                    "task_event",
                    task_id=task_id,
                    tool=current_action,
                    approval_status=execution_method,
                    payload=ev,
                )
            except Exception:
                pass
        return ev

    def list_events(self, task_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        items = self._events if not task_id else [e for e in self._events if e.get("task_id") == task_id]
        return list(reversed(items[-limit:]))

    def is_duplicate(self, command: str, source: str = "desktop") -> bool:
        """Return True if the exact same command arrived within dedup_window_sec."""
        norm = " ".join(command.strip().lower().split())
        if not norm:
            return False
        digest = hashlib.sha256(f"{source}:{norm}".encode("utf-8")).hexdigest()
        now = time.time()
        last = self._recent_hashes.get(digest)
        if last is not None and (now - last) < self.dedup_window_sec:
            return True
        self._recent_hashes[digest] = now
        return False

    def start_task(self, command: str, source: str = "desktop") -> TaskRecord:
        rec = TaskRecord(
            task_id=f"tsk-{uuid.uuid4().hex[:8]}",
            command=command,
            source=source,
            status="understanding",
            active_operation="Command received → Understanding",
            progress=20,
        )
        self._tasks.append(rec)
        if len(self._tasks) > 200:
            self._tasks = self._tasks[-200:]
        if self._db is not None:
            try:
                self._db.upsert_task(rec.to_dict())
            except Exception:
                pass
        return rec

    def update_task(
        self,
        task_id: str,
        *,
        status: str | None = None,
        active_operation: str | None = None,
        progress: int | None = None,
        result_summary: str | None = None,
        error: str | None = None,
    ) -> TaskRecord | None:
        for rec in reversed(self._tasks):
            if rec.task_id == task_id:
                if status is not None:
                    rec.status = status
                if active_operation is not None:
                    rec.active_operation = active_operation
                if progress is not None:
                    rec.progress = max(0, min(100, progress))
                if result_summary is not None:
                    rec.result_summary = result_summary
                if error is not None:
                    rec.error = error
                rec.updated_at = time.time()
                if self._db is not None:
                    try:
                        self._db.upsert_task(rec.to_dict())
                    except Exception:
                        pass
                return rec
        return None

    def pause_task(self, task_id: str, reason: str = "Paused by user or network") -> TaskRecord | None:
        return self.update_task(
            task_id,
            status="paused",
            active_operation=reason,
        )

    def resume_task(self, task_id: str) -> TaskRecord | None:
        return self.update_task(
            task_id,
            status="working",
            active_operation="Resumed execution",
        )

    def list_tasks(self, limit: int = 50) -> list[dict[str, Any]]:
        return [t.to_dict() for t in reversed(self._tasks[-limit:])]

    def active_tasks(self) -> list[dict[str, Any]]:
        active_states = {
            "received",
            "understanding",
            "working",
            "verifying",
            "waiting_approval",
            "waiting_handoff",
            "paused",
        }
        return [t.to_dict() for t in reversed(self._tasks) if t.status in active_states]
