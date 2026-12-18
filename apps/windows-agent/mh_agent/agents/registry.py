"""Central Agent Registry & Capability-Based Routing Engine."""

from __future__ import annotations

from typing import Any

from .base import AgentTaskRequest, BaseAgent
from .screen_observer import ScreenObserverAgent
from .specialists import (
    APIIntegrationAgent,
    BrowserResearchAgent,
    CodingAgent,
    ComputerOperatorAgent,
    DataExcelAgent,
    FilesDocumentsAgent,
    KnowledgeManagementAgent,
    MediaAgent,
    QAAgent,
    RecoveryAgent,
    SystemAgent,
)


class AgentRegistry:
    """Single central registry managing all specialist agents, availability, and capability routing."""

    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent: BaseAgent) -> None:
        aid = (agent.agent_id or "").strip()
        if not aid:
            raise ValueError("Agent must define a non-empty agent_id.")
        if aid in self._agents:
            raise ValueError(f"Duplicate agent registration blocked: '{aid}'")
        self._agents[aid] = agent

    def get(self, agent_id: str) -> BaseAgent | None:
        return self._agents.get(agent_id)

    def list_agents(self) -> list[dict[str, Any]]:
        return [ag.get_status() for ag in self._agents.values()]

    def available_agents(self) -> list[BaseAgent]:
        return [ag for ag in self._agents.values() if ag.availability and ag.health_status != "offline"]

    def select_best_agent(
        self,
        task: AgentTaskRequest | dict[str, Any],
        *,
        exclude: set[str] | None = None,
    ) -> BaseAgent | None:
        excluded = exclude or set()
        action = task.action if isinstance(task, AgentTaskRequest) else str(task.get("action") or "")
        obj = (task.objective if isinstance(task, AgentTaskRequest) else str(task.get("objective") or "")).lower()

        scored: list[tuple[int, BaseAgent]] = []
        for ag in self.available_agents():
            if ag.agent_id in excluded:
                continue
            score = 0
            if action and action in ag.allowed_permissions:
                score += 10
            if action and action in ag.required_tools:
                score += 5
            score += sum(3 for kw in ag.supported_tasks if kw in obj)
            score += sum(2 for cap in ag.capabilities if cap in obj)
            if score > 0:
                scored.append((score, ag))
        if not scored:
            return self._agents.get("ComputerOperatorAgent")
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return scored[0][1]

    def select_agents_for_objective(self, objective: str) -> list[str]:
        low = (objective or "").lower()
        selected: list[str] = []
        for ag in self.available_agents():
            if any(kw in low for kw in ag.supported_tasks):
                selected.append(ag.agent_id)
        return selected or ["ComputerOperatorAgent"]

    @classmethod
    def build_default(
        cls,
        local_engine: Any = None,
        *,
        kb: Any = None,
        memory_engine: Any = None,
        model_router: Any = None,
        capability_registry: Any = None,
    ) -> "AgentRegistry":
        reg = cls()
        for ag in (
            BrowserResearchAgent(local_engine),
            ComputerOperatorAgent(local_engine),
            FilesDocumentsAgent(local_engine),
            DataExcelAgent(local_engine),
            MediaAgent(local_engine),
            CodingAgent(local_engine),
            SystemAgent(local_engine),
            KnowledgeManagementAgent(local_engine, kb=kb, memory_engine=memory_engine),
            QAAgent(local_engine),
            RecoveryAgent(local_engine),
            APIIntegrationAgent(local_engine, model_router=model_router, capability_registry=capability_registry),
            ScreenObserverAgent(local_engine),
        ):
            reg.register(ag)
        return reg
