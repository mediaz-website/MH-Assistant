"""Automated tests for Phase 04 AI Intelligence & Multi-Agent System."""

from __future__ import annotations

from pathlib import Path

import pytest

from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import LocalActionEngine
from mh_agent.multi_agent import (
    EntitlementTier,
    MainAgentCoordinator,
    ObjectiveBrief,
    SubtaskSpec,
)


def _make_coordinator(tmp_path: Path, tier: EntitlementTier = EntitlementTier.PRO) -> MainAgentCoordinator:
    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    audit = AuditLogger(tmp_path / "audit.jsonl")
    router = CommandRouter(cfg, audit)
    eng = LocalActionEngine(router)
    return MainAgentCoordinator(eng, entitlement_tier=tier)


@pytest.mark.anyio
async def test_multi_agent_parallel_and_dependency_coordination(tmp_path: Path) -> None:
    coord = _make_coordinator(tmp_path, EntitlementTier.PRO)
    brief = ObjectiveBrief(goal="Inspect PC and create workspace folder")
    subtasks = [
        SubtaskSpec(
            subtask_id="t1",
            specialist="ComputerOperatorAgent",
            action="system_status",
            resource_keys=["sys"],
        ),
        SubtaskSpec(
            subtask_id="t2",
            specialist="FilesDocumentsAgent",
            action="create_folder",
            params={"path": str(tmp_path / "p4_dir")},
            resource_keys=["folder_p4"],
        ),
        SubtaskSpec(
            subtask_id="t3",
            specialist="FilesDocumentsAgent",
            action="file_list",
            params={"path": str(tmp_path / "p4_dir")},
            dependencies=["t1", "t2"],
            resource_keys=["folder_p4"],
        ),
    ]
    out = await coord.coordinate(brief, subtasks)
    assert out.status == "completed"
    assert out.verified is True
    assert set(out.specialists_used) == {"ComputerOperatorAgent", "FilesDocumentsAgent"}
    assert (tmp_path / "p4_dir").is_dir()


@pytest.mark.anyio
async def test_specialist_scope_enforcement_and_entitlement_limits(tmp_path: Path) -> None:
    # Free Trial blocks multi-agent orchestration
    free_coord = _make_coordinator(tmp_path, EntitlementTier.FREE_TRIAL)
    res_free = await free_coord.coordinate(
        ObjectiveBrief(goal="multi"),
        [
            SubtaskSpec(subtask_id="a", specialist="ComputerOperatorAgent", action="system_status"),
            SubtaskSpec(subtask_id="b", specialist="FilesDocumentsAgent", action="file_list", params={"path": str(tmp_path)}),
        ],
    )
    assert res_free.status == "failed"
    assert "Paid or Pro" in res_free.summary

    # Specialist cannot invoke a tool outside its allowed_tools
    pro_coord = _make_coordinator(tmp_path, EntitlementTier.PRO)
    res_scope = await pro_coord.coordinate(
        ObjectiveBrief(goal="wrong tool"),
        [SubtaskSpec(subtask_id="bad", specialist="MediaAgent", action="file_delete", params={"path": str(tmp_path / "x")})],
    )
    assert res_scope.status == "waiting_clarification"
    assert "outside MediaAgent scope" in res_scope.summary


@pytest.mark.anyio
async def test_token_budget_and_empty_clarification(tmp_path: Path) -> None:
    coord = _make_coordinator(tmp_path, EntitlementTier.FREE_TRIAL)
    empty = await coord.coordinate(ObjectiveBrief(goal="do work"), [])
    assert empty.status == "waiting_clarification"

    over_budget = await coord.coordinate(
        ObjectiveBrief(goal="heavy"),
        [SubtaskSpec(subtask_id="h1", specialist="ComputerOperatorAgent", action="system_status", estimated_tokens=5000)],
    )
    assert over_budget.status == "budget_exceeded"
