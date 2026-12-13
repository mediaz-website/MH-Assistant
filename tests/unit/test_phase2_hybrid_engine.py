"""Automated tests for Phase 02 Core Hybrid Engine."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import pytest

from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import (
    APIUsageTracker,
    HybridExecutionEngine,
    HybridTaskState,
    LocalActionEngine,
    RouteKind,
    SmartCommandRouter,
)
from mh_protocol import ExecutionPlan, PlannedStep, RiskLevel


def _make_engine(
    tmp_path: Path,
    *,
    primary_provider=None,
    fallback_providers=None,
    max_requests: int = 20,
    step_timeout_sec: float = 5.0,
) -> HybridExecutionEngine:
    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    audit = AuditLogger(tmp_path / "audit.jsonl")
    cmd_router = CommandRouter(cfg, audit)
    local_engine = LocalActionEngine(cmd_router)
    return HybridExecutionEngine(
        local_engine,
        audit,
        primary_provider=primary_provider,
        fallback_providers=fallback_providers,
        usage=APIUsageTracker(max_requests_per_session=max_requests, cache_ttl_sec=60.0),
        step_timeout_sec=step_timeout_sec,
        max_step_retries=1,
    )


class _FailingProvider:
    name = "mh_api"

    async def plan(self, goal: str, context: dict) -> ExecutionPlan:
        raise RuntimeError("MH API temporarily unavailable")


class _MockFallbackProvider:
    name = "mock_fallback"

    def __init__(self, plan: ExecutionPlan) -> None:
        self._plan = plan
        self.calls = 0

    async def plan(self, goal: str, context: dict) -> ExecutionPlan:
        self.calls += 1
        return self._plan.model_copy(deep=True)


def test_smart_router_classification() -> None:
    router = SmartCommandRouter()
    d_local = router.classify("pc status")
    assert d_local.route == RouteKind.DIRECT_LOCAL
    assert d_local.confidence >= 0.80
    assert d_local.local_plan is not None

    d_ai = router.classify("analyze my downloads folder and create a summary report")
    assert d_ai.route == RouteKind.AI_PLAN

    d_clarify = router.classify("fix this")
    assert d_clarify.route == RouteKind.CLARIFY
    assert d_clarify.clarification_question


@pytest.mark.anyio
async def test_direct_local_zero_api_and_skill_execution(tmp_path: Path) -> None:
    engine = _make_engine(tmp_path)
    ctx = await engine.submit_and_run("pc status")
    assert ctx.state == HybridTaskState.COMPLETED
    assert ctx.route == RouteKind.DIRECT_LOCAL
    assert ctx.provider_used == "local_engine"
    assert engine.usage.api_calls == 0
    assert engine.usage.local_hits == 1

    # Reusable skill invocation
    skill_res = await engine.local_engine.execute_action("run_skill", {"skill": "pc_health_snapshot"})
    assert skill_res.status.value == "completed"
    assert "system" in skill_res.data and "windows" in skill_res.data


@pytest.mark.anyio
async def test_ai_fallback_cache_and_parallel_dag_steps(tmp_path: Path) -> None:
    plan = ExecutionPlan(
        plan_id="ai-dag-1",
        goal="check system and windows then create folder",
        expected_result="Status checked and folder created",
        verification_method="action_result_status",
        steps=[
            PlannedStep(
                step_id="s1",
                action="system_status",
                params={},
                can_parallel=True,
                risk_level=RiskLevel.L0_READ_ONLY,
            ),
            PlannedStep(
                step_id="s2",
                action="list_windows",
                params={},
                can_parallel=True,
                risk_level=RiskLevel.L0_READ_ONLY,
            ),
            PlannedStep(
                step_id="s3",
                action="create_folder",
                params={"path": str(tmp_path / "phase2_out")},
                dependencies=["s1", "s2"],
                risk_level=RiskLevel.L1_REVERSIBLE,
            ),
        ],
    )
    fallback = _MockFallbackProvider(plan)
    engine = _make_engine(
        tmp_path,
        primary_provider=_FailingProvider(),
        fallback_providers=[fallback],
    )

    goal = "check system and windows then create output folder"
    ctx1 = await engine.submit_and_run(goal)
    assert ctx1.state == HybridTaskState.COMPLETED
    assert ctx1.provider_used == "mock_fallback"
    assert (tmp_path / "phase2_out").is_dir()
    assert fallback.calls == 1

    # Second run of same goal hits TTL cache without another provider call
    ctx2 = await engine.submit_and_run(goal)
    assert ctx2.state == HybridTaskState.COMPLETED
    assert ctx2.provider_used == "cache"
    assert engine.usage.cache_hits == 1
    assert fallback.calls == 1


@pytest.mark.anyio
async def test_resume_from_failed_step_and_quota_limit(tmp_path: Path) -> None:
    bad_then_good_plan = ExecutionPlan(
        plan_id="ai-resume-1",
        goal="read status then write file",
        steps=[
            PlannedStep(step_id="s1", action="system_status", params={}),
            PlannedStep(
                step_id="s2",
                action="file_read",
                params={"path": str(tmp_path / "missing.txt")},
                dependencies=["s1"],
            ),
        ],
    )
    provider = _MockFallbackProvider(bad_then_good_plan)
    engine = _make_engine(tmp_path, primary_provider=provider, max_requests=1)

    ctx = await engine.submit_and_run("check system status and read missing file")
    assert ctx.state == HybridTaskState.FAILED
    assert ctx.failed_step_id == "s2"
    assert "s1" in ctx.completed_steps

    # Fix missing file and resume: s1 is not re-executed, s2 succeeds
    (tmp_path / "missing.txt").write_text("ok", encoding="utf-8")
    resumed = await engine.resume(ctx.task_id)
    assert resumed.state == HybridTaskState.COMPLETED
    assert "s2" in resumed.completed_steps

    # Quota limit blocks new uncached AI goal
    ctx_quota = await engine.submit_and_run("analyze logs and summarize errors")
    assert ctx_quota.state == HybridTaskState.FAILED
    assert "limit" in ctx_quota.error.lower()


@pytest.mark.anyio
async def test_cancel_task_prevents_execution(tmp_path: Path) -> None:
    engine = _make_engine(tmp_path)
    assert engine.cancel("nonexistent") is False

    ctx = await engine.submit_and_run("fix this")
    assert ctx.state == HybridTaskState.WAITING_CLARIFICATION
    # Pre-cancelled task id stays cancelled
    engine._cancel_flags.add("pre-cancel-1")
    ctx_c = await engine.submit_and_run("pc status", task_id="pre-cancel-1")
    assert ctx_c.state == HybridTaskState.CANCELLED
