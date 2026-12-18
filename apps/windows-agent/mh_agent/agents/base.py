"""Common Agent interface and structured Agent-to-Agent communication models."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class AgentTaskRequest:
    task_id: str
    parent_task_id: str
    agent_id: str
    objective: str
    action: str
    inputs: dict[str, Any] = field(default_factory=dict)
    expected_outputs: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    permissions: list[str] = field(default_factory=list)
    timeout_sec: float = 60.0
    max_retries: int = 2
    context: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentTaskResponse:
    task_id: str
    agent_id: str
    status: str  # completed | failed | blocked | waiting_for_user
    output_data: dict[str, Any] = field(default_factory=dict)
    evidence_refs: list[str] = field(default_factory=list)
    observation: dict[str, Any] = field(default_factory=dict)
    verification: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    duration_ms: float = 0.0


@dataclass
class AgentMessage:
    task_id: str
    sender_agent: str
    receiver_agent: str
    message_type: str  # task_assignment | task_handoff | result_delivery | clarification_request | failure_notification | recovery_request | qa_rejection | completion_notification
    input_data: dict[str, Any] = field(default_factory=dict)
    output_data: dict[str, Any] = field(default_factory=dict)
    evidence_refs: list[str] = field(default_factory=list)
    status: str = "sent"
    timestamp: float = field(default_factory=time.time)
    error: str = ""


class BaseAgent(ABC):
    """Common modular interface implemented by every MH Assistant specialist agent."""

    agent_id: str = ""
    agent_name: str = ""
    description: str = ""
    capabilities: tuple[str, ...] = ()
    supported_tasks: tuple[str, ...] = ()
    required_tools: tuple[str, ...] = ()
    allowed_permissions: tuple[str, ...] = ()
    role_instructions: str = ""
    input_schema: dict[str, Any] = {}
    output_schema: dict[str, Any] = {}
    version: str = "1.0.0"

    def __init__(self, local_engine: Any = None) -> None:
        self.local_engine = local_engine
        self.health_status: str = "healthy"
        self.availability: bool = True
        self._initialized: bool = False
        self._active_tasks: int = 0
        self._last_error: str = ""

    def initialize(self) -> None:
        self._initialized = True
        self.availability = True

    def can_handle(self, task: AgentTaskRequest | dict[str, Any]) -> bool:
        action = task.action if isinstance(task, AgentTaskRequest) else str(task.get("action") or "")
        obj = (task.objective if isinstance(task, AgentTaskRequest) else str(task.get("objective") or "")).lower()
        if action and action in self.allowed_permissions:
            return True
        return any(k in obj for k in self.supported_tasks)

    def plan(self, task: AgentTaskRequest) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "task_id": task.task_id,
            "action": task.action,
            "inputs": dict(task.inputs),
            "acceptance_criteria": list(task.acceptance_criteria),
        }

    @abstractmethod
    async def execute(self, task: AgentTaskRequest) -> AgentTaskResponse:
        ...

    def observe(self, task: AgentTaskRequest, response: AgentTaskResponse) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "task_id": task.task_id,
            "status": response.status,
            "evidence_count": len(response.evidence_refs),
        }

    def verify(self, task: AgentTaskRequest, response: AgentTaskResponse) -> dict[str, Any]:
        ok = response.status == "completed" and not response.error
        return {"verified": ok, "status": "PASS" if ok else "FAIL", "evidence": list(response.evidence_refs)}

    async def recover(self, task: AgentTaskRequest, error: str) -> AgentTaskResponse:
        return AgentTaskResponse(
            task_id=task.task_id,
            agent_id=self.agent_id,
            status="failed",
            error=error,
        )

    def get_status(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "agent_name": self.agent_name,
            "description": self.description,
            "capabilities": list(self.capabilities),
            "supported_tasks": list(self.supported_tasks),
            "required_tools": list(self.required_tools),
            "allowed_permissions": list(self.allowed_permissions),
            "health_status": self.health_status,
            "availability": self.availability,
            "initialized": self._initialized,
            "active_tasks": self._active_tasks,
            "last_error": self._last_error,
            "version": self.version,
        }

    def shutdown(self) -> None:
        self._initialized = False
        self._active_tasks = 0
