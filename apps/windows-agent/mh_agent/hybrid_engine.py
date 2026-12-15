"""Phase 02 Core Hybrid Engine: Smart Router, Local Engine, MH-Primary AI Provider & DAG Runner."""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol

import httpx

from mh_protocol import (
    ActionRequest,
    ActionResult,
    ActionStatus,
    ExecutionPlan,
    PlannedStep,
    RiskLevel,
)
from .audit_log import AuditLogger
from .command_router import CommandRouter
from .fast_local_planner import try_fast_local_plan
from .task_manager import TaskManager


class RouteKind(str, Enum):
    DIRECT_LOCAL = "direct_local"
    AI_PLAN = "ai_plan"
    CLARIFY = "clarify"


class HybridTaskState(str, Enum):
    QUEUED = "queued"
    ROUTING = "routing"
    RUNNING = "running"
    WAITING_CLARIFICATION = "waiting_clarification"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class RouteDecision:
    route: RouteKind
    confidence: float
    reason: str
    local_plan: ExecutionPlan | None = None
    clarification_question: str = ""


_AMBIGUOUS_PHRASES = (
    "fix this",
    "do that",
    "handle it",
    "make it better",
    "ise theek karo",
    "ye kar do",
    "kuch karo",
    "help me",
)

_COMPLEX_INDICATORS = (
    " and ",
    " aur ",
    " then ",
    " phir ",
    " uske baad ",
    " after that ",
    " analyze ",
    " compare ",
    " summarize ",
    " report ",
    " debug ",
    " automate ",
    " workflow ",
    " research ",
)


class SmartCommandRouter:
    """Classifies user commands into direct_local (0 AI), ai_plan, or clarify."""

    def __init__(self, local_threshold: float = 0.80, clarify_threshold: float = 0.45) -> None:
        self.local_threshold = local_threshold
        self.clarify_threshold = clarify_threshold

    def classify(self, command: str, language_mode: str = "Auto") -> RouteDecision:
        raw = (command or "").strip()
        if not raw or len(raw) < 2:
            return RouteDecision(
                route=RouteKind.CLARIFY,
                confidence=0.1,
                reason="empty_command",
                clarification_question="Aap kya kaam karwana chahte hain? Thoda clear command dein.",
            )

        low = re.sub(r"\s+", " ", raw.lower()).strip()

        # Explicit ambiguous / underspecified requests need clarification first
        if low in _AMBIGUOUS_PHRASES or len(low.split()) == 1 and low not in {
            "status", "battery", "cpu", "ram", "windows",
        }:
            return RouteDecision(
                route=RouteKind.CLARIFY,
                confidence=0.3,
                reason="ambiguous_short_command",
                clarification_question=f"'{raw}' ke liye kaunsa app, file ya exact action chalana hai?",
            )

        # Deterministic zero-API fast local route
        local_plan = try_fast_local_plan(raw, language_mode=language_mode)
        if local_plan is not None:
            for step in local_plan.steps:
                if not step.expected_result:
                    step.expected_result = f"{step.action} completes with success status"
                if not step.verification_method:
                    step.verification_method = "action_result_status"
            local_plan.confidence = 0.95
            local_plan.expected_result = local_plan.spoken_reply or "Task completed locally"
            local_plan.verification_method = "action_result_status"
            return RouteDecision(
                route=RouteKind.DIRECT_LOCAL,
                confidence=0.95,
                reason="deterministic_local_match",
                local_plan=local_plan,
            )

        # Multi-step or reasoning-heavy tasks go to AI Engine
        padded = f" {low} "
        if any(tok in padded for tok in _COMPLEX_INDICATORS) or len(low.split()) >= 5:
            return RouteDecision(
                route=RouteKind.AI_PLAN,
                confidence=0.82,
                reason="complex_or_multistep_goal",
            )

        # Mid-confidence fallback: ask clarification if below clarify_threshold, else AI plan
        confidence = 0.60
        if confidence < self.clarify_threshold:
            return RouteDecision(
                route=RouteKind.CLARIFY,
                confidence=confidence,
                reason="low_confidence",
                clarification_question="Command clear nahi hai; kripya target app/file aur action specify karein.",
            )
        return RouteDecision(
            route=RouteKind.AI_PLAN,
            confidence=confidence,
            reason="non_deterministic_goal",
        )


SkillHandler = Callable[[dict[str, Any], "LocalActionEngine"], Awaitable[ActionResult]]


class SkillRegistry:
    """Tested reusable local skills/actions registry."""

    def __init__(self) -> None:
        self._skills: dict[str, SkillHandler] = {}

    def register(self, name: str, handler: SkillHandler) -> None:
        self._skills[name.strip().lower()] = handler

    def has(self, name: str) -> bool:
        return name.strip().lower() in self._skills

    def list_skills(self) -> list[str]:
        return sorted(self._skills.keys())

    async def invoke(
        self, name: str, params: dict[str, Any], engine: LocalActionEngine
    ) -> ActionResult:
        handler = self._skills.get(name.strip().lower())
        if handler is None:
            key = name.strip().lower()
            if key in {
                "create_xlsx",
                "create_docx",
                "create_pptx",
                "create_pdf",
                "verify_office_pdf",
                "verify_cross_format",
                "image_resize_and_organize",
                "spreadsheet_cleanup_report",
                "creative_project_workflow",
                "browser_research_save",
                "web_business_research",
            }:
                return await engine.router.execute(
                    ActionRequest(
                        request_id=f"skill-{uuid.uuid4().hex[:8]}",
                        action="run_skill",
                        params={"skill": key, **params},
                        approved=True,
                    )
                )
            return ActionResult(
                request_id=f"skill-{uuid.uuid4().hex[:8]}",
                action="run_skill",
                status=ActionStatus.FAILED,
                error=f"Unknown reusable skill: {name}",
            )
        return await handler(params, engine)


class LocalActionEngine:
    """Common local execution interface (allowlisted actions, skills, PowerShell/CMD/Python/WinAPI)."""

    def __init__(self, router: CommandRouter, skills: SkillRegistry | None = None) -> None:
        self.router = router
        self.skills = skills or self._default_skills()

    @staticmethod
    def _default_skills() -> SkillRegistry:
        reg = SkillRegistry()

        async def _health_snapshot(params: dict[str, Any], eng: LocalActionEngine) -> ActionResult:
            sys_res = await eng.execute_action("system_status", {})
            win_res = await eng.execute_action("list_windows", {})
            ok = sys_res.status == ActionStatus.COMPLETED and win_res.status == ActionStatus.COMPLETED
            return ActionResult(
                request_id=f"skill-{uuid.uuid4().hex[:8]}",
                action="run_skill",
                status=ActionStatus.COMPLETED if ok else ActionStatus.FAILED,
                data={
                    "system": sys_res.data,
                    "windows": win_res.data,
                },
                error=sys_res.error or win_res.error,
            )

        reg.register("pc_health_snapshot", _health_snapshot)
        return reg

    async def execute_action(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        *,
        source: str = "hybrid_engine",
        confirmed: bool = False,
        timeout_sec: float = 20.0,
    ) -> ActionResult:
        payload = dict(params or {})
        if action == "run_skill":
            skill_name = str(payload.get("skill") or payload.get("name") or "").strip()
            return await self.skills.invoke(skill_name, payload, self)

        req = ActionRequest(
            request_id=f"req-{uuid.uuid4().hex[:8]}",
            action=action,
            params=payload,
            approved=confirmed,
            timeout_sec=float(max(1.0, min(120.0, timeout_sec))),
        )
        return await asyncio.wait_for(self.router.execute(req), timeout=timeout_sec)


class AIProvider(Protocol):
    """Provider abstraction with MH API primary and pluggable future providers."""

    name: str

    async def plan(self, goal: str, context: dict[str, Any]) -> ExecutionPlan: ...


class MHAPIProvider:
    """Primary MH API planner provider using structured JSON plans."""

    name = "mh_api"

    def __init__(
        self,
        api_url: str | None = None,
        api_key: str | None = None,
        timeout_sec: float = 25.0,
    ) -> None:
        self.api_url = (api_url or os.environ.get("MH_API_URL", "")).strip()
        self.api_key = (api_key or os.environ.get("MH_API_KEY", "")).strip()
        self.timeout_sec = timeout_sec

    def is_configured(self) -> bool:
        return bool(self.api_url and self.api_key)

    async def plan(self, goal: str, context: dict[str, Any]) -> ExecutionPlan:
        if not self.is_configured():
            raise RuntimeError("MH API provider is not configured (set MH_API_URL and MH_API_KEY).")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body = {"goal": goal, "context": context}
        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            resp = await client.post(f"{self.api_url.rstrip('/')}/v1/plan", json=body, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        return ExecutionPlan.model_validate(data)


class APIUsageTracker:
    """Tracks AI API calls, enforces request limits, and caches plans with TTL."""

    def __init__(self, max_requests_per_session: int = 100, cache_ttl_sec: float = 300.0) -> None:
        self.max_requests_per_session = max_requests_per_session
        self.cache_ttl_sec = cache_ttl_sec
        self.api_calls: int = 0
        self.cache_hits: int = 0
        self.local_hits: int = 0
        self.fallback_calls: int = 0
        self._cache: dict[str, tuple[float, ExecutionPlan]] = {}

    @staticmethod
    def _cache_key(goal: str, context_key: str = "") -> str:
        raw = f"{goal.strip().lower()}::{context_key}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def get_cached_plan(self, goal: str, context_key: str = "") -> ExecutionPlan | None:
        key = self._cache_key(goal, context_key)
        entry = self._cache.get(key)
        if not entry:
            return None
        ts, plan = entry
        if (time.monotonic() - ts) > self.cache_ttl_sec:
            self._cache.pop(key, None)
            return None
        self.cache_hits += 1
        return plan.model_copy(deep=True)

    def put_cached_plan(self, goal: str, plan: ExecutionPlan, context_key: str = "") -> None:
        key = self._cache_key(goal, context_key)
        self._cache[key] = (time.monotonic(), plan.model_copy(deep=True))

    def can_call_api(self) -> bool:
        return self.api_calls < self.max_requests_per_session

    def record_api_call(self, *, is_fallback: bool = False) -> None:
        self.api_calls += 1
        if is_fallback:
            self.fallback_calls += 1

    def record_local_hit(self) -> None:
        self.local_hits += 1

    def snapshot(self) -> dict[str, int]:
        return {
            "api_calls": self.api_calls,
            "cache_hits": self.cache_hits,
            "local_hits": self.local_hits,
            "fallback_calls": self.fallback_calls,
            "remaining_quota": max(0, self.max_requests_per_session - self.api_calls),
        }


@dataclass
class TaskExecutionContext:
    """Structured task context, checkpoints, and outputs for queue/resume."""

    task_id: str
    command: str
    state: HybridTaskState = HybridTaskState.QUEUED
    route: RouteKind | None = None
    plan: ExecutionPlan | None = None
    completed_steps: dict[str, ActionResult] = field(default_factory=dict)
    failed_step_id: str = ""
    error: str = ""
    clarification_question: str = ""
    provider_used: str = "local_engine"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "command": self.command,
            "state": self.state.value,
            "route": self.route.value if self.route else None,
            "provider_used": self.provider_used,
            "completed_step_ids": list(self.completed_steps.keys()),
            "failed_step_id": self.failed_step_id,
            "error": self.error,
            "clarification_question": self.clarification_question,
            "results": {
                sid: res.model_dump(mode="json") for sid, res in self.completed_steps.items()
            },
        }


class HybridExecutionEngine:
    """Coordinates routing, queued execution, DAG parallelism, retries, timeouts, and resume."""

    def __init__(
        self,
        local_engine: LocalActionEngine,
        audit: AuditLogger,
        *,
        router: SmartCommandRouter | None = None,
        primary_provider: AIProvider | None = None,
        fallback_providers: list[AIProvider] | None = None,
        usage: APIUsageTracker | None = None,
        task_manager: TaskManager | None = None,
        memory_engine: Any = None,
        step_timeout_sec: float = 20.0,
        max_step_retries: int = 1,
    ) -> None:
        self.local_engine = local_engine
        self.audit = audit
        self.router = router or SmartCommandRouter()
        self.primary_provider = primary_provider or MHAPIProvider()
        self.fallback_providers = list(fallback_providers or [])
        self.usage = usage or APIUsageTracker()
        self.task_manager = task_manager or TaskManager()
        self.memory_engine = memory_engine
        self.step_timeout_sec = step_timeout_sec
        self.max_step_retries = max_step_retries
        self.contexts: dict[str, TaskExecutionContext] = {}
        self._cancel_flags: set[str] = set()

    def cancel(self, task_id: str) -> bool:
        if task_id not in self.contexts:
            return False
        self._cancel_flags.add(task_id)
        ctx = self.contexts[task_id]
        if ctx.state in {HybridTaskState.QUEUED, HybridTaskState.ROUTING, HybridTaskState.RUNNING, HybridTaskState.PAUSED}:
            ctx.state = HybridTaskState.CANCELLED
            ctx.updated_at = time.time()
        return True

    async def submit_and_run(
        self,
        command: str,
        *,
        task_id: str | None = None,
        language_mode: str = "Auto",
        context_data: dict[str, Any] | None = None,
    ) -> TaskExecutionContext:
        tid = task_id or f"hyb-{uuid.uuid4().hex[:10]}"
        ctx = TaskExecutionContext(task_id=tid, command=command)
        self.contexts[tid] = ctx

        if tid in self._cancel_flags:
            ctx.state = HybridTaskState.CANCELLED
            return ctx

        ctx.state = HybridTaskState.ROUTING
        mem_ctx: dict[str, Any] = {"workflows": [], "preferences": {}, "error_solutions": [], "hints": []}
        if self.memory_engine is not None and getattr(self.memory_engine, "enabled", False):
            self.task_manager.emit_event(
                task_id=tid,
                status="executing",
                current_action="memory_lookup",
                progress=10,
                message="Checking previous workflow...",
                subagents=["MemoryEngine"],
            )
            mem_ctx = self.memory_engine.search_relevant_memories(command)
            if mem_ctx.get("hints"):
                self.task_manager.emit_event(
                    task_id=tid,
                    status="executing",
                    current_action="memory_apply",
                    progress=15,
                    message="Found a matching saved preference. Applying your saved settings...",
                    subagents=["MemoryEngine"],
                )

        decision = self.router.classify(command, language_mode=language_mode)
        ctx.route = decision.route

        if decision.route == RouteKind.CLARIFY:
            ctx.state = HybridTaskState.WAITING_CLARIFICATION
            ctx.clarification_question = decision.clarification_question
            ctx.updated_at = time.time()
            return ctx

        if decision.route == RouteKind.DIRECT_LOCAL and decision.local_plan is not None:
            self.usage.record_local_hit()
            ctx.plan = decision.local_plan
            ctx.provider_used = "local_engine"
            res_ctx = await self._execute_plan(ctx)
            self._record_learning_async(res_ctx)
            return res_ctx

        # AI Route (cache -> primary MH API -> fallback providers)
        merged_ctx = dict(context_data or {})
        if mem_ctx.get("hints"):
            merged_ctx["memory_hints"] = mem_ctx["hints"]
        if mem_ctx.get("preferences"):
            merged_ctx["saved_preferences"] = mem_ctx["preferences"]
        plan, provider_name, err = await self._obtain_ai_plan(command, merged_ctx)
        if plan is None:
            ctx.state = HybridTaskState.FAILED
            ctx.error = err or "AI planning failed"
            ctx.updated_at = time.time()
            self._record_learning_async(ctx)
            return ctx

        ctx.plan = plan
        ctx.provider_used = provider_name
        res_ctx = await self._execute_plan(ctx)
        self._record_learning_async(res_ctx)
        return res_ctx

    def _record_learning_async(self, ctx: TaskExecutionContext) -> None:
        if self.memory_engine is None or not getattr(self.memory_engine, "enabled", False):
            return
        steps_data = (
            [{"step_id": s.step_id, "action": s.action, "params": s.params} for s in ctx.plan.steps]
            if ctx.plan is not None
            else []
        )
        ok = ctx.state == HybridTaskState.COMPLETED
        if ok:
            self.task_manager.emit_event(
                task_id=ctx.task_id,
                status="executing",
                current_action="memory_save",
                progress=96,
                message="Saving verified workflow...",
                subagents=["MemoryEngine"],
            )
        self.memory_engine.enqueue_task_outcome(
            goal=ctx.command,
            steps=steps_data,
            status="completed" if ok else "failed",
            verified=ok,
            app_dependency=ctx.provider_used or "local_engine",
            error=ctx.error or "",
        )
        if ok:
            self.task_manager.emit_event(
                task_id=ctx.task_id,
                status="executing",
                current_action="memory_updated",
                progress=98,
                message="Memory updated.",
                subagents=["MemoryEngine"],
            )

    async def resume(self, task_id: str) -> TaskExecutionContext:
        ctx = self.contexts[task_id]
        if ctx.plan is None:
            raise ValueError(f"Task '{task_id}' has no plan to resume.")
        self._cancel_flags.discard(task_id)
        ctx.error = ""
        ctx.failed_step_id = ""
        return await self._execute_plan(ctx)

    async def _obtain_ai_plan(
        self, goal: str, context_data: dict[str, Any]
    ) -> tuple[ExecutionPlan | None, str, str]:
        cached = self.usage.get_cached_plan(goal)
        if cached is not None:
            return cached, "cache", ""

        if not self.usage.can_call_api():
            return None, "quota_exceeded", "API request limit reached for current session."

        providers: list[tuple[AIProvider, bool]] = [(self.primary_provider, False)]
        providers.extend((p, True) for p in self.fallback_providers)

        errors: list[str] = []
        for provider, is_fallback in providers:
            try:
                self.usage.record_api_call(is_fallback=is_fallback)
                plan = await provider.plan(goal, context_data)
                self.usage.put_cached_plan(goal, plan)
                return plan, getattr(provider, "name", "unknown"), ""
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{getattr(provider, 'name', 'provider')}: {exc}")
                continue
        return None, "none", "; ".join(errors)

    async def _execute_plan(self, ctx: TaskExecutionContext) -> TaskExecutionContext:
        assert ctx.plan is not None
        ctx.state = HybridTaskState.RUNNING
        ctx.updated_at = time.time()

        pending = {s.step_id: s for s in ctx.plan.steps if s.step_id not in ctx.completed_steps}
        while pending:
            if ctx.task_id in self._cancel_flags:
                ctx.state = HybridTaskState.CANCELLED
                ctx.updated_at = time.time()
                return ctx

            ready = [
                step
                for step in pending.values()
                if all(dep in ctx.completed_steps for dep in step.dependencies)
            ]
            if not ready:
                ctx.state = HybridTaskState.FAILED
                ctx.error = "Cyclic or unsatisfied step dependencies in plan."
                ctx.updated_at = time.time()
                return ctx

            # Run independent safe steps in parallel; unsafe/non-parallel steps sequentially
            parallel_batch = [
                s
                for s in ready
                if s.can_parallel and s.risk_level in {RiskLevel.L0_READ_ONLY, RiskLevel.L1_REVERSIBLE}
            ]
            batch = parallel_batch if len(parallel_batch) > 1 else [ready[0]]

            results = await asyncio.gather(
                *(self._run_step_with_retry(ctx.task_id, s) for s in batch)
            )
            for step, res in zip(batch, results, strict=True):
                if ctx.task_id in self._cancel_flags:
                    ctx.state = HybridTaskState.CANCELLED
                    ctx.updated_at = time.time()
                    return ctx
                if res.status != ActionStatus.COMPLETED:
                    ctx.state = HybridTaskState.FAILED
                    ctx.failed_step_id = step.step_id
                    ctx.error = res.error or f"Step '{step.step_id}' failed"
                    ctx.updated_at = time.time()
                    return ctx
                ctx.completed_steps[step.step_id] = res
                pending.pop(step.step_id, None)

        ctx.state = HybridTaskState.COMPLETED
        ctx.updated_at = time.time()
        self.audit.log(
            "hybrid_task_completed",
            task_id=ctx.task_id,
            route=ctx.route.value if ctx.route else "unknown",
            provider=ctx.provider_used,
            steps=len(ctx.completed_steps),
        )
        return ctx

    async def _run_step_with_retry(self, task_id: str, step: PlannedStep) -> ActionResult:
        last_res: ActionResult | None = None
        for attempt in range(self.max_step_retries + 1):
            if task_id in self._cancel_flags:
                return ActionResult(
                    request_id=step.step_id,
                    action=step.action,
                    status=ActionStatus.CANCELLED,
                    error="Cancelled by user",
                )
            try:
                res = await asyncio.wait_for(
                    self.local_engine.execute_action(
                        step.action,
                        step.params,
                        source="hybrid_engine",
                        confirmed=not step.requires_approval,
                        timeout_sec=self.step_timeout_sec,
                    ),
                    timeout=self.step_timeout_sec,
                )
                if res.status == ActionStatus.COMPLETED:
                    return res
                last_res = res
            except asyncio.TimeoutError:
                last_res = ActionResult(
                    request_id=step.step_id,
                    action=step.action,
                    status=ActionStatus.FAILED,
                    error=f"Step '{step.step_id}' timed out after {self.step_timeout_sec}s",
                )
            except Exception as exc:  # noqa: BLE001
                last_res = ActionResult(
                    request_id=step.step_id,
                    action=step.action,
                    status=ActionStatus.FAILED,
                    error=str(exc),
                )
            if attempt < self.max_step_retries:
                await asyncio.sleep(0.02)
        assert last_res is not None
        return last_res


class LegacyCloudPlannerAdapter:
    """Bridges existing CloudLLMPlannerProvider (Groq/Gemini) as an AIProvider fallback."""

    name = "cloud_llm_fallback"

    def __init__(self, model: str = "openai/gpt-oss-120b", provider_pref: str = "auto") -> None:
        self.model = model
        self.provider_pref = provider_pref

    async def plan(self, goal: str, context: dict[str, Any]) -> ExecutionPlan:
        from .ai_planner import CloudLLMPlannerProvider

        provider = CloudLLMPlannerProvider(model=self.model, provider_pref=self.provider_pref)
        safe_ctx = str(context.get("pc_context") or "")
        return await provider.generate_plan(goal, safe_ctx)


def build_default_hybrid_engine(
    router: CommandRouter,
    audit: AuditLogger,
    *,
    model: str = "openai/gpt-oss-120b",
    provider_pref: str = "auto",
    task_manager: TaskManager | None = None,
    memory_engine: Any = None,
) -> HybridExecutionEngine:
    """Construct a wired HybridExecutionEngine with Phase 03 skills and MH-primary + Cloud fallback."""
    from .computer_operator import ComputerOperator, register_phase3_skills
    from .memory_engine import get_memory_engine

    local = LocalActionEngine(router)
    register_phase3_skills(local.skills, ComputerOperator(router))
    return HybridExecutionEngine(
        local,
        audit,
        primary_provider=MHAPIProvider(),
        fallback_providers=[LegacyCloudPlannerAdapter(model=model, provider_pref=provider_pref)],
        task_manager=task_manager,
        memory_engine=memory_engine or get_memory_engine(),
    )
