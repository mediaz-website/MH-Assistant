"""Phase 04 AI Intelligence & Multi-Agent System: Main Coordinator, Specialists, Resource Locks & Entitlements."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from mh_protocol import ActionResult, ActionStatus
from .hybrid_engine import LocalActionEngine


class EntitlementTier(str, Enum):
    FREE_TRIAL = "free_trial"
    PAID = "paid"
    PRO = "pro"


@dataclass(frozen=True)
class EntitlementPolicy:
    tier: EntitlementTier
    allow_multi_agent: bool
    max_parallel_agents: int
    token_budget: int
    max_loops: int


DEFAULT_ENTITLEMENTS: dict[EntitlementTier, EntitlementPolicy] = {
    EntitlementTier.FREE_TRIAL: EntitlementPolicy(
        tier=EntitlementTier.FREE_TRIAL,
        allow_multi_agent=False,
        max_parallel_agents=1,
        token_budget=2000,
        max_loops=3,
    ),
    EntitlementTier.PAID: EntitlementPolicy(
        tier=EntitlementTier.PAID,
        allow_multi_agent=True,
        max_parallel_agents=2,
        token_budget=8000,
        max_loops=6,
    ),
    EntitlementTier.PRO: EntitlementPolicy(
        tier=EntitlementTier.PRO,
        allow_multi_agent=True,
        max_parallel_agents=6,
        token_budget=25000,
        max_loops=12,
    ),
}


@dataclass(frozen=True)
class SpecialistProfile:
    name: str
    scope: str
    allowed_tools: tuple[str, ...]
    handoff_format: str = "HandoffResult(v1)"


SPECIALIST_PROFILES: dict[str, SpecialistProfile] = {
    "ComputerOperatorAgent": SpecialistProfile(
        name="ComputerOperatorAgent",
        scope="Windows apps, windows, processes, GUI input and system status",
        allowed_tools=("system_status", "list_windows", "launch_app", "close_app", "focus_window", "gui_input", "read_screen"),
    ),
    "BrowserResearchAgent": SpecialistProfile(
        name="BrowserResearchAgent",
        scope="Browser navigation, web fetch, downloads and research synthesis",
        allowed_tools=("browser_open", "browser_automate", "web_fetch"),
    ),
    "CodingAgent": SpecialistProfile(
        name="CodingAgent",
        scope="Code reading/writing, project summary, tests and log inspection",
        allowed_tools=("file_read", "file_write", "run_terminal", "run_skill"),
    ),
    "DataExcelAgent": SpecialistProfile(
        name="DataExcelAgent",
        scope="CSV/Excel analysis, clipboard and structured data formatting",
        allowed_tools=("file_read", "file_write", "clipboard_op", "run_skill"),
    ),
    "FilesDocumentsAgent": SpecialistProfile(
        name="FilesDocumentsAgent",
        scope="File/folder search, create, copy, move, rename, archive and safe delete",
        allowed_tools=("file_list", "search_files", "create_folder", "file_rename", "file_move", "file_delete", "run_skill"),
    ),
    "MediaAgent": SpecialistProfile(
        name="MediaAgent",
        scope="Image, audio and video inspection and organization",
        allowed_tools=("file_list", "run_skill", "launch_app"),
    ),
}


@dataclass
class ObjectiveBrief:
    goal: str
    context: dict[str, Any] = field(default_factory=dict)
    constraints: list[str] = field(default_factory=list)
    deadline_sec: float = 30.0
    expected_output: str = ""


@dataclass
class SubtaskSpec:
    subtask_id: str
    specialist: str
    action: str
    params: dict[str, Any] = field(default_factory=dict)
    dependencies: list[str] = field(default_factory=list)
    resource_keys: list[str] = field(default_factory=list)
    success_criteria: str = "status == completed"
    estimated_tokens: int = 150


@dataclass
class HandoffResult:
    subtask_id: str
    specialist: str
    status: str  # completed | failed | rejected_tool | conflict
    data: dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    error: str = ""
    tokens_used: int = 0


@dataclass
class CoordinatorDeliverable:
    task_id: str
    status: str  # completed | waiting_clarification | failed | budget_exceeded | timed_out
    summary: str
    specialists_used: list[str] = field(default_factory=list)
    handoffs: list[HandoffResult] = field(default_factory=list)
    tokens_used: int = 0
    clarification_question: str = ""
    verified: bool = False


class SpecialistWorker:
    """Executes an assigned SubtaskSpec strictly within the specialist's allowed_tools."""

    def __init__(self, profile: SpecialistProfile, local_engine: LocalActionEngine) -> None:
        self.profile = profile
        self.local_engine = local_engine

    async def execute(self, subtask: SubtaskSpec) -> HandoffResult:
        if subtask.action not in self.profile.allowed_tools:
            return HandoffResult(
                subtask_id=subtask.subtask_id,
                specialist=self.profile.name,
                status="rejected_tool",
                confidence=0.0,
                error=f"Tool '{subtask.action}' is outside {self.profile.name} scope.",
            )
        res: ActionResult = await self.local_engine.execute_action(
            subtask.action,
            subtask.params,
            source=self.profile.name,
            confirmed=True,
        )
        ok = res.status == ActionStatus.COMPLETED
        return HandoffResult(
            subtask_id=subtask.subtask_id,
            specialist=self.profile.name,
            status="completed" if ok else "failed",
            data=res.data,
            confidence=0.95 if ok else 0.2,
            error=res.error or "",
            tokens_used=subtask.estimated_tokens,
        )


class MainAgentCoordinator:
    """Single user-facing coordinator managing specialist planning, locks, budgets & verification."""

    def __init__(
        self,
        local_engine: LocalActionEngine,
        *,
        entitlement_tier: EntitlementTier = EntitlementTier.PRO,
        confidence_threshold: float = 0.55,
    ) -> None:
        self.local_engine = local_engine
        self.policy = DEFAULT_ENTITLEMENTS[entitlement_tier]
        self.confidence_threshold = confidence_threshold
        self.workers: dict[str, SpecialistWorker] = {
            name: SpecialistWorker(prof, local_engine)
            for name, prof in SPECIALIST_PROFILES.items()
        }

    def select_specialist(self, action: str, hint: str = "") -> str:
        low = hint.lower()
        if any(k in low for k in ("media", "image", "audio", "video")) and action in SPECIALIST_PROFILES["MediaAgent"].allowed_tools:
            return "MediaAgent"
        if any(k in low for k in ("csv", "excel", "data")) and action in SPECIALIST_PROFILES["DataExcelAgent"].allowed_tools:
            return "DataExcelAgent"
        if any(k in low for k in ("code", "test", "repo", "log")) and action in SPECIALIST_PROFILES["CodingAgent"].allowed_tools:
            return "CodingAgent"
        for name, prof in SPECIALIST_PROFILES.items():
            if action in prof.allowed_tools:
                return name
        return "ComputerOperatorAgent"

    @staticmethod
    def _has_resource_conflict(batch: list[SubtaskSpec], candidate: SubtaskSpec) -> bool:
        used = {rk for item in batch for rk in item.resource_keys}
        return any(rk in used for rk in candidate.resource_keys)

    async def coordinate(
        self,
        brief: ObjectiveBrief,
        subtasks: list[SubtaskSpec],
        *,
        task_id: str | None = None,
    ) -> CoordinatorDeliverable:
        tid = task_id or f"coord-{uuid.uuid4().hex[:10]}"
        if not subtasks:
            return CoordinatorDeliverable(
                task_id=tid,
                status="waiting_clarification",
                summary="Objective needs clearer steps.",
                clarification_question=f"'{brief.goal}' ke liye exact target ya steps specify karein.",
            )

        distinct_specialists = {s.specialist for s in subtasks}
        if len(distinct_specialists) > 1 and not self.policy.allow_multi_agent:
            return CoordinatorDeliverable(
                task_id=tid,
                status="failed",
                summary=f"Multi-agent orchestration requires Paid or Pro plan (current: {self.policy.tier.value}).",
            )

        started = time.monotonic()
        pending = {s.subtask_id: s for s in subtasks}
        completed_ids: set[str] = set()
        handoffs: list[HandoffResult] = []
        used_specialists: list[str] = []
        tokens_used = 0
        loops = 0

        while pending:
            loops += 1
            if loops > self.policy.max_loops:
                return CoordinatorDeliverable(
                    task_id=tid,
                    status="budget_exceeded",
                    summary=f"Stopped at max_loops={self.policy.max_loops}.",
                    specialists_used=used_specialists,
                    handoffs=handoffs,
                    tokens_used=tokens_used,
                )
            if (time.monotonic() - started) > brief.deadline_sec:
                return CoordinatorDeliverable(
                    task_id=tid,
                    status="timed_out",
                    summary=f"Coordinator exceeded deadline ({brief.deadline_sec}s).",
                    specialists_used=used_specialists,
                    handoffs=handoffs,
                    tokens_used=tokens_used,
                )

            ready = [
                s
                for s in pending.values()
                if all(dep in completed_ids for dep in s.dependencies)
            ]
            if not ready:
                return CoordinatorDeliverable(
                    task_id=tid,
                    status="failed",
                    summary="Unsatisfied or cyclic subtask dependencies.",
                    specialists_used=used_specialists,
                    handoffs=handoffs,
                    tokens_used=tokens_used,
                )

            # Build conflict-free parallel batch bounded by plan max_parallel_agents
            batch: list[SubtaskSpec] = []
            for cand in ready:
                if len(batch) >= self.policy.max_parallel_agents:
                    break
                if not self._has_resource_conflict(batch, cand):
                    batch.append(cand)
            if not batch:
                batch = [ready[0]]

            projected_tokens = tokens_used + sum(s.estimated_tokens for s in batch)
            if projected_tokens > self.policy.token_budget:
                return CoordinatorDeliverable(
                    task_id=tid,
                    status="budget_exceeded",
                    summary=f"Token budget ({self.policy.token_budget}) would be exceeded.",
                    specialists_used=used_specialists,
                    handoffs=handoffs,
                    tokens_used=tokens_used,
                )

            results = await asyncio.gather(
                *(self._dispatch_one(s) for s in batch)
            )
            for sub, res in zip(batch, results, strict=True):
                handoffs.append(res)
                tokens_used += res.tokens_used
                if res.specialist not in used_specialists:
                    used_specialists.append(res.specialist)
                if res.status != "completed":
                    if res.confidence < self.confidence_threshold and res.status == "rejected_tool":
                        return CoordinatorDeliverable(
                            task_id=tid,
                            status="waiting_clarification",
                            summary=res.error,
                            specialists_used=used_specialists,
                            handoffs=handoffs,
                            tokens_used=tokens_used,
                            clarification_question=f"Subtask '{sub.subtask_id}' ke liye tool/specialist confirm karein: {res.error}",
                        )
                    return CoordinatorDeliverable(
                        task_id=tid,
                        status="failed",
                        summary=res.error or f"Subtask '{sub.subtask_id}' failed.",
                        specialists_used=used_specialists,
                        handoffs=handoffs,
                        tokens_used=tokens_used,
                    )
                completed_ids.add(sub.subtask_id)
                pending.pop(sub.subtask_id, None)

        return CoordinatorDeliverable(
            task_id=tid,
            status="completed",
            summary=f"Completed {len(handoffs)} subtasks across {', '.join(used_specialists)}.",
            specialists_used=used_specialists,
            handoffs=handoffs,
            tokens_used=tokens_used,
            verified=True,
        )

    async def _dispatch_one(self, subtask: SubtaskSpec) -> HandoffResult:
        worker = self.workers.get(subtask.specialist)
        if worker is None:
            return HandoffResult(
                subtask_id=subtask.subtask_id,
                specialist=subtask.specialist,
                status="failed",
                confidence=0.0,
                error=f"Unknown specialist '{subtask.specialist}'.",
            )
        return await worker.execute(subtask)
