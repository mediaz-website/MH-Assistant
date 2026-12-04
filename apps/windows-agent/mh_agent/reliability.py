"""Heartbeat, bounded retries, idempotency protection, and redacted diagnostics (Phase 7)."""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from mh_protocol import TaskLifecycleState, TaskProgressEvent
from .audit_log import AuditLogger, redact_dict

T = TypeVar("T")


class ReliabilityManager:
    """Provides heartbeat tracking, bounded retries, duplicate-action guard, and diagnostics."""

    def __init__(self, audit: AuditLogger, heartbeat_timeout_sec: float = 30.0) -> None:
        self.audit = audit
        self.heartbeat_timeout_sec = heartbeat_timeout_sec
        self._last_heartbeat: float = time.monotonic()
        self._completed_idempotency_keys: dict[str, Any] = {}
        self.progress_history: list[TaskProgressEvent] = []

    def record_heartbeat(self) -> None:
        self._last_heartbeat = time.monotonic()

    def is_connection_stale(self) -> bool:
        return (time.monotonic() - self._last_heartbeat) > self.heartbeat_timeout_sec

    def emit_progress(
        self,
        task_id: str,
        state: TaskLifecycleState,
        message: str,
        step_index: int = 0,
        total_steps: int = 0,
    ) -> TaskProgressEvent:
        evt = TaskProgressEvent(
            task_id=task_id,
            state=state,
            step_index=step_index,
            total_steps=total_steps,
            message=message,
        )
        self.progress_history.append(evt)
        return evt

    async def run_with_retry(
        self,
        idempotency_key: str,
        op: Callable[[], Awaitable[T]],
        max_attempts: int = 3,
        base_delay_sec: float = 0.05,
    ) -> T:
        """Execute an async operation with bounded retries and duplicate-action protection."""
        if idempotency_key in self._completed_idempotency_keys:
            return self._completed_idempotency_keys[idempotency_key]

        last_exc: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                result = await op()
                self._completed_idempotency_keys[idempotency_key] = result
                return result
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                self.audit.log(
                    "retry_attempt",
                    idempotency_key=idempotency_key,
                    attempt=attempt,
                    error=str(exc),
                )
                if attempt < max_attempts:
                    await asyncio.sleep(base_delay_sec * (2 ** (attempt - 1)))

        assert last_exc is not None
        raise last_exc

    def export_redacted_diagnostics(self, status_snapshot: dict[str, Any]) -> str:
        """Export a JSON diagnostics bundle with all secrets and tokens redacted."""
        bundle = {
            "status": redact_dict(status_snapshot),
            "heartbeat_stale": self.is_connection_stale(),
            "recent_progress": [
                e.model_dump(mode="json") for e in self.progress_history[-20:]
            ],
            "recent_audit": self.audit.tail(50),
        }
        return json.dumps(bundle, indent=2)
