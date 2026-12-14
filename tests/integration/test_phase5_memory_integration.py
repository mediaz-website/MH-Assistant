"""Practical Phase 5 integration tests: preference/workflow/error learning, isolation, API, UI & performance."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import (
    HybridExecutionEngine,
    HybridTaskState,
    LocalActionEngine,
)
from mh_agent.live_host import build_live_host_app
from mh_agent.memory_engine import LocalMemoryEngine
from mh_agent.multi_agent import MainAgentCoordinator, SubtaskSpec
from mh_agent.pairing import InMemorySecretBackend
from mh_agent.task_lifecycle import CorrectionEngine, StructuredTaskResult
from mh_agent.task_manager import TaskManager
from mh_protocol import ExecutionPlan, PlannedStep


class _RecordingAIProvider:
    name = "recording_test_provider"

    def __init__(self, target_dir: Path) -> None:
        self.target_dir = target_dir
        self.last_context: dict[str, Any] = {}

    async def plan(self, goal: str, context: dict[str, Any]) -> ExecutionPlan:
        self.last_context = dict(context)
        prefs = context.get("saved_preferences") or {}
        fmt = str(prefs.get("user_preferences.preferred_report_format") or "docx")
        out_path = self.target_dir / f"sales_report.{fmt}"
        skill = "create_xlsx" if fmt == "xlsx" else "create_docx"
        params = (
            {"skill": skill, "path": str(out_path), "title": "Sales", "rows": [["Item", "Val"], ["A", 10]]}
            if fmt == "xlsx"
            else {"skill": skill, "path": str(out_path), "title": "Sales", "paragraphs": ["Report body"]}
        )
        return ExecutionPlan(
            plan_id="plan-rep",
            goal=goal,
            spoken_reply=f"Created {out_path.name}",
            steps=[PlannedStep(step_id="s1", action="run_skill", params=params, rationale="Create report")],
        )


@pytest.mark.anyio
async def test_phase5_a_preference_learning_from_correction_and_reuse(tmp_path: Path) -> None:
    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    audit = AuditLogger(tmp_path / "audit.jsonl")
    router = CommandRouter(cfg, audit)
    mem = LocalMemoryEngine(tmp_path / "mem.db", user_id="cust_a")
    tm = TaskManager()

    # 1. Create initial docx report
    doc_path = tmp_path / "initial_report.docx"
    doc_path.write_text("placeholder", encoding="utf-8")
    corr = CorrectionEngine(router, memory_engine=mem)
    corr.register_task(
        StructuredTaskResult(
            task_id="rep-1",
            command="create monthly sales report",
            status="verified",
            files_created=[str(doc_path)],
        )
    )
    # 2. User corrects format to Excel (.xlsx)
    corr.apply_correction("rep-1", correction_request="Convert to Excel xlsx format", new_name="monthly_sales.xlsx")
    assert mem.get_entry("user_preferences", "preferred_report_format") == "xlsx"

    # 3. Ask HybridExecutionEngine for another similar report -> saved preference is applied
    from mh_agent.computer_operator import ComputerOperator, register_phase3_skills

    local = LocalActionEngine(router)
    register_phase3_skills(local.skills, ComputerOperator(router))
    ai_prov = _RecordingAIProvider(tmp_path)
    eng = HybridExecutionEngine(local, audit, primary_provider=ai_prov, task_manager=tm, memory_engine=mem)

    ctx = await eng.submit_and_run("generate quarterly sales report")
    mem.flush_background()
    mem.stop_background()

    assert ctx.state == HybridTaskState.COMPLETED
    assert (tmp_path / "sales_report.xlsx").exists()
    assert ai_prov.last_context.get("saved_preferences", {}).get("user_preferences.preferred_report_format") == "xlsx"
    events_msgs = [e.get("message", "") for e in tm.list_events(limit=20)]
    assert any("Checking previous workflow" in m for m in events_msgs)
    assert any("Found a matching saved preference" in m for m in events_msgs)


@pytest.mark.anyio
async def test_phase5_b_c_e_workflow_error_learning_and_specialist_scoping(tmp_path: Path) -> None:
    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    audit = AuditLogger(tmp_path / "audit.jsonl")
    router = CommandRouter(cfg, audit)
    mem = LocalMemoryEngine(tmp_path / "mem.db", user_id="cust_b")
    tm = TaskManager()
    local = LocalActionEngine(router)
    coord = MainAgentCoordinator(local, task_manager=tm, memory_engine=mem)

    # Seed scoped preferences for DataExcelAgent vs CodingAgent
    mem.set_preference("chart_style", "bar_dark", category="user_preferences", specialist_scope="DataExcelAgent")
    mem.set_preference("test_runner", "pytest", category="working_style", specialist_scope="CodingAgent")

    # E. Specialist scoping: DataExcelAgent must NOT receive CodingAgent's test_runner preference
    excel_hints = mem.get_context_for_specialist("create excel report", "DataExcelAgent")
    coding_hints = mem.get_context_for_specialist("run unit tests", "CodingAgent")
    assert any("chart_style" in h for h in excel_hints)
    assert not any("test_runner" in h for h in excel_hints)
    assert any("test_runner" in h for h in coding_hints)
    assert not any("chart_style" in h for h in coding_hints)

    # B. Repeatable multi-step workflow run twice -> promoted via background worker
    subtasks = [
        SubtaskSpec("s1", "ComputerOperatorAgent", "system_status", {}),
        SubtaskSpec("s2", "QAAgent", "file_list", {"path": str(tmp_path)}, dependencies=["s1"]),
    ]
    d1 = await coord.execute_objective("check status and list workspace", subtasks=subtasks)
    d2 = await coord.execute_objective("check status and list workspace", subtasks=subtasks)
    assert d1.verified and d2.verified
    mem.flush_background()

    snap = mem.inspect_memory()
    assert len(snap["workflows"]) == 1
    assert snap["workflows"][0]["success_count"] == 2

    # C. Failed/unverified run must NEVER be promoted as a successful workflow
    mem.enqueue_task_outcome(goal="broken workflow", steps=[{"action": "bad"}], status="failed", verified=False)
    mem.enqueue_task_outcome(goal="broken workflow", steps=[{"action": "bad"}], status="failed", verified=False)
    mem.flush_background()
    assert all(w["goal_pattern"] != "broken workflow" for w in mem.inspect_memory()["workflows"])

    # C2. Validated error recovery solution IS saved
    mem.record_error_fix("FileLockedError: report.xlsx", "Retry after 200ms or save copy", specialist="RecoveryAgent", verified=True)
    rec_hints = mem.get_context_for_specialist("report.xlsx locked", "RecoveryAgent")
    assert any("Retry after 200ms" in h for h in rec_hints)
    mem.stop_background()


def test_phase5_d_f_management_isolation_corruption_and_performance(tmp_path: Path) -> None:
    db_file = tmp_path / "shared_mem.db"

    # Performance baseline: init, search, enqueue
    t0 = time.perf_counter()
    alice = LocalMemoryEngine(db_file, user_id="alice")
    init_ms = (time.perf_counter() - t0) * 1000.0
    bob = LocalMemoryEngine(db_file, user_id="bob")

    alice.set_preference("report_dir", "D:/AliceReports", category="user_preferences")
    bob.set_preference("report_dir", "D:/BobReports", category="user_preferences")

    # User isolation
    assert alice.get_entry("user_preferences", "report_dir") == "D:/AliceReports"
    assert bob.get_entry("user_preferences", "report_dir") == "D:/BobReports"
    assert "D:/BobReports" not in alice.export_memory()

    # Export -> Edit -> Delete -> Restart persistence -> Import
    exported = alice.export_memory()
    alice.edit_entry("user_preferences", "report_dir", "D:/AliceUpdated")
    alice_restarted = LocalMemoryEngine(db_file, user_id="alice")
    assert alice_restarted.get_entry("user_preferences", "report_dir") == "D:/AliceUpdated"

    alice_restarted.clear_all()
    assert alice_restarted.inspect_memory()["entries"] == {}
    imp = alice_restarted.import_memory(exported)
    assert imp["imported_entries"] >= 1
    assert alice_restarted.get_entry("user_preferences", "report_dir") == "D:/AliceReports"

    t_search = time.perf_counter()
    res = alice_restarted.search_relevant_memories("create report in AliceReports")
    search_ms = (time.perf_counter() - t_search) * 1000.0
    assert "user_preferences.report_dir" in res["preferences"]
    assert init_ms < 500.0 and search_ms < 200.0

    # Corruption recovery
    corrupt_db = tmp_path / "corrupt.db"
    corrupt_db.write_bytes(b"NOT_A_VALID_SQLITE_HEADER_12345")
    recovered = LocalMemoryEngine(corrupt_db, user_id="alice")
    assert recovered.set_preference("ok", "yes") is True
    assert list(tmp_path.glob("corrupt.corrupt.*.bak"))

    # Authenticated /api/memory/* endpoints
    app, _pairing, _svc, qr_json = build_live_host_app(
        host_id="host-mem",
        port=8765,
        secret_backend=InMemorySecretBackend(),
    )
    code = json.loads(qr_json)["pairing_code"]
    headers = {"x-device-id": "dev-mem", "x-device-token": f"paired-{code}"}
    client = TestClient(app)

    assert client.get("/api/memory/inspect").status_code == 401
    assert client.get("/api/memory/inspect", headers=headers).status_code == 200
    assert client.post(
        "/api/memory/entry",
        json={"category": "user_preferences", "key": "api_key", "value": "AIzaSecret123456789012345"},
        headers=headers,
    ).status_code == 400
    assert client.post(
        "/api/memory/learning",
        json={"enabled": True},
        headers=headers,
    ).status_code == 200
    app.state.memory_engine.stop_background()
