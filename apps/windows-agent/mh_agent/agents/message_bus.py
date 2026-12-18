"""Structured, coordinator-traced Agent-to-Agent Communication Bus."""

from __future__ import annotations

from typing import Any

from .base import AgentMessage


class AgentMessageBus:
    """Centralized message log and handoff bus for traceable Agent-to-Agent communication."""

    def __init__(self, db: Any = None) -> None:
        self.db = db
        self._messages: list[AgentMessage] = []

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
