"""Structured, coordinator-traced Agent-to-Agent Communication Bus."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from .base import AgentMessage


@dataclass
class AssistanceRequest:
    task_id: str
    requesting_agent: str
    target_capability: str
    required_information: str
    target_agent: str = ""
    current_url: str = ""
    failure_reason: str = ""
    context: dict[str, Any] = field(default_factory=dict)
    permission_requirements: list[str] = field(default_factory=list)
    expected_output: str = ""
    depth: int = 0
    request_id: str = field(default_factory=lambda: f"req-{uuid.uuid4().hex[:10]}")
    created_at: float = field(default_factory=time.time)

    def dedup_key(self) -> tuple[str, str, str, str]:
        return (
            self.task_id,
            self.requesting_agent,
            self.target_capability.lower().strip(),
            self.required_information.lower().strip()[:120],
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AssistanceResponse:
    request_id: str
    task_id: str
    agent_id: str
    action_performed: str
    status: str  # completed | blocked | rejected | failed | cancelled | duplicate | depth_exceeded
    result: dict[str, Any] = field(default_factory=dict)
    source_evidence: list[str] = field(default_factory=list)
    error: str = ""
    verification_status: str = "unverified"  # verified | partial | uncertain | unverified
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AgentMessageBus:
    """Centralized message log, shared context, app locks & A2A collaboration bus."""

    def __init__(self, db: Any = None) -> None:
        self.db = db
        self._lock = threading.RLock()
        self._messages: list[AgentMessage] = []
        self._shared_context: dict[str, dict[str, Any]] = {}
        self._seen_requests: set[tuple[str, str, str, str]] = set()
        self._cancelled_tasks: set[str] = set()
        self._app_locks: dict[str, str] = {}
        self._observation_cache: dict[str, dict[str, Any]] = {}

    # ---------- Shared Task Context ----------
    def update_shared_context(self, task_id: str, key: str, value: Any) -> None:
        with self._lock:
            ctx = self._shared_context.setdefault(task_id, {})
            ctx[key] = value

    def get_shared_context(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            return dict(self._shared_context.get(task_id, {}))

    # ---------- Cancellation ----------
    def cancel_task(self, task_id: str) -> None:
        with self._lock:
            self._cancelled_tasks.add(task_id)

    def is_cancelled(self, task_id: str) -> bool:
        with self._lock:
            return task_id in self._cancelled_tasks

    # ---------- Duplicate Request Guard ----------
    def mark_request_seen(self, req: AssistanceRequest) -> bool:
        """Return True if newly recorded, False if duplicate request for same task."""
        with self._lock:
            k = req.dedup_key()
            if k in self._seen_requests:
                return False
            self._seen_requests.add(k)
            return True

    # ---------- App-Level Concurrency Locks ----------
    def acquire_app_lock(self, app_name: str, agent_id: str) -> bool:
        key = (app_name or "").strip().lower()
        if not key:
            return True
        with self._lock:
            owner = self._app_locks.get(key)
            if owner is None or owner == agent_id:
                self._app_locks[key] = agent_id
                return True
            return False

    def release_app_lock(self, app_name: str, agent_id: str) -> bool:
        key = (app_name or "").strip().lower()
        with self._lock:
            if self._app_locks.get(key) == agent_id:
                del self._app_locks[key]
                return True
            return False

    # ---------- Observation Cache & Invalidation ----------
    def cache_observation(self, task_id: str, key: str, observation: dict[str, Any]) -> None:
        with self._lock:
            self._observation_cache.setdefault(task_id, {})[key] = dict(observation)

    def get_cached_observation(self, task_id: str, key: str) -> dict[str, Any] | None:
        with self._lock:
            obs = self._observation_cache.get(task_id, {}).get(key)
            return dict(obs) if obs is not None else None

    def invalidate_observations(self, task_id: str) -> None:
        with self._lock:
            self._observation_cache.pop(task_id, None)

    def post(self, msg: AgentMessage) -> AgentMessage:
        self._messages.append(msg)
        if len(self._messages) > 500:
            self._messages = self._messages[-500:]
        if self.db is not None and hasattr(self.db, "record_agent_message"):
            try:
                self.db.record_agent_message(
                    task_id=msg.task_id,
                    sender_agent=msg.sender_agent,
                    receiver_agent=msg.receiver_agent,
                    message_type=msg.message_type,
                    input_data=msg.input_data,
                    output_data=msg.output_data,
                    evidence_refs=msg.evidence_refs,
                    status=msg.status,
                    error=msg.error,
                    created_at=msg.timestamp,
                )
            except Exception:
                pass
        return msg

    def list_for_task(self, task_id: str) -> list[dict[str, Any]]:
        if self.db is not None and hasattr(self.db, "list_agent_messages"):
            try:
                rows = self.db.list_agent_messages(task_id)
                if rows:
                    return rows
            except Exception:
                pass
        return [
            {
                "task_id": m.task_id,
                "sender_agent": m.sender_agent,
                "receiver_agent": m.receiver_agent,
                "message_type": m.message_type,
                "input_data": m.input_data,
                "output_data": m.output_data,
                "evidence_refs": m.evidence_refs,
                "status": m.status,
                "error": m.error,
                "created_at": m.timestamp,
            }
            for m in self._messages
            if m.task_id == task_id
        ]
