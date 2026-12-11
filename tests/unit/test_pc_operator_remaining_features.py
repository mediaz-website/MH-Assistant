"""Tests for PC Operator remaining features: SQLite, OCR, Pause/Resume, Handoff, Specialist Skills, Benchmarks."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

import pytest
from PIL import Image

from mh_agent.audit_log import AuditLogger
from mh_agent.benchmarks import BenchmarkRunner
from mh_agent.browser_agent import check_domain_policy, detect_user_handoff
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.ocr_engine import extract_text_from_image
from mh_agent.persistence import OperatorDatabase
from mh_agent.specialist_skills import (
    browser_research_save,
    creative_project_workflow,
    image_resize_and_organize,
    spreadsheet_cleanup_report,
)
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode, ActionRequest, ActionStatus


def test_sqlite_persistence_and_task_pause_resume(tmp_path: Path) -> None:
    db = OperatorDatabase(tmp_path / "pc_operator.db")
    tm = TaskManager(db=db)
    rec = tm.start_task("Resize client photos", source="mobile")
    paused = tm.pause_task(rec.task_id, "Network lost")
    assert paused is not None and paused.status == "paused"
    resumed = tm.resume_task(rec.task_id)
    assert resumed is not None and resumed.status == "working"

    db.set_preference("reply_style", "hinglish")
    assert db.get_preferences()["reply_style"] == "hinglish"
    db.log_action("skill_run", task_id=rec.task_id, tool="run_skill", approval_status="auto", payload={"ok": True})
    assert len(db.list_tasks()) == 1
    assert len(db.list_action_logs()) == 1


def test_browser_handoff_and_domain_policy() -> None:
    assert check_domain_policy("https://example.com/docs")["allowed"] is True
    assert check_domain_policy("https://bit.ly/abc")["allowed"] is False
    assert check_domain_policy("javascript:alert(1)")["allowed"] is False

    otp = detect_user_handoff("Please enter OTP sent to your mobile", "https://accounts.example.com")
    assert otp["handoff_required"] is True
    cap = detect_user_handoff("Verify you are human before continuing", "https://site.example.com")
    assert cap["handoff_required"] is True
    clean = detect_user_handoff("Welcome to Python documentation", "https://docs.python.org")
    assert clean["handoff_required"] is False


def test_specialist_skills_and_command_router(tmp_path: Path) -> None:
    # 1. Image resize & organize
    photos = tmp_path / "photos"
    photos.mkdir()
    img = Image.new("RGB", (2400, 1600), color=(20, 120, 220))
    img.save(photos / "sample.jpg")
    res_img = image_resize_and_organize(str(photos), "Client Alpha", max_width=800, max_height=800)
    assert res_img["verified"] is True
    assert res_img["processed_count"] == 1
    assert res_img["files"][0]["width"] == 800

    # 2. Spreadsheet cleanup & report
    csv_path = tmp_path / "leads.csv"
    csv_path.write_text("name,email\n Alice , a@example.com \nAlice,a@example.com\n , \nBob,b@example.com\n", encoding="utf-8")
    res_csv = spreadsheet_cleanup_report(str(csv_path))
    assert res_csv["verified"] is True
    assert res_csv["clean_rows"] == 2
    assert res_csv["duplicates_removed"] == 1

    # 3. Creative project backup & export verification
    proj = tmp_path / "banner.psd"
    proj.write_bytes(b"PSD_DATA")
    export_file = tmp_path / "banner_final.png"
    export_file.write_bytes(b"PNG_EXPORT")
    res_creative = creative_project_workflow("Photoshop", str(proj), str(export_file))
    assert res_creative["verified"] is True
    assert res_creative["backup_created"] is True
    assert res_creative["export_verified"] is True

    # 4. Browser research save
    md_out = tmp_path / "research.md"
    res_web = browser_research_save(
        "FastAPI",
        [{"title": "Docs", "url": "https://fastapi.tiangolo.com", "summary": "Async web framework"}],
        str(md_out),
    )
    assert res_web["verified"] is True

    # 5. Router dispatch for run_skill
    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    router = CommandRouter(cfg, AuditLogger(tmp_path / "audit.jsonl"))
    router.access_mode = AccessMode.STANDARD
    act_res = asyncio.run(
        router.execute(
            ActionRequest(
                request_id="req-skill-1",
                action="run_skill",
                params={"skill": "spreadsheet_cleanup_report", "input_path": str(csv_path)},
            )
        )
    )
    assert act_res.status == ActionStatus.COMPLETED
    assert act_res.data["verified"] is True


def test_benchmark_runner_and_ocr_smoke(tmp_path: Path) -> None:
    db = OperatorDatabase(tmp_path / "bench.db")
    runner = BenchmarkRunner(db=db)
    summary = runner.run_workflow_trials(
        "mvp_file_organize",
        lambda i: {"verified": True, "recovered": i == 1, "api_calls": 1},
        trials=3,
    )
    assert summary["success_rate"] == 1.0
    assert summary["trials"] == 3
    assert len(db.list_benchmarks()) == 1

    buf = io.BytesIO()
    Image.new("RGB", (200, 80), color=(255, 255, 255)).save(buf, format="PNG")
    ocr_res = extract_text_from_image(buf.getvalue())
    assert "engine" in ocr_res


def test_fast_local_planner_zero_api_and_alternate_recovery(tmp_path: Path) -> None:
    import time
    from mh_agent.ai_agent import AutonomousAIAgent
    from mh_agent.ai_memory import PersistentAIMemory
    from mh_agent.fast_local_planner import try_fast_local_plan

    # 1. Simple tasks route locally in < 50ms with zero API calls
    t0 = time.perf_counter()
    p1 = try_fast_local_plan("chrome open karo")
    p2 = try_fast_local_plan("system status check karo")
    p3 = try_fast_local_plan("ClientWork folder banao")
    p_complex = try_fast_local_plan("Downloads ki photos resize karo aur report banao")
    dt_ms = (time.perf_counter() - t0) * 1000.0
    assert p1 is not None and p1.steps[0].action == "launch_app"
    assert p2 is not None and p2.steps[0].action == "system_status"
    assert p3 is not None and p3.steps[0].action == "create_folder"
    assert p_complex is None
    assert dt_ms < 50.0

    # 2. AutonomousAIAgent runs simple task with 0 LLM provider calls
    class CountingProvider:
        def __init__(self) -> None:
            self.plan_calls = 0
            self.summary_calls = 0

        async def generate_plan(self, *args, **kwargs):
            self.plan_calls += 1
            raise AssertionError("Should not call LLM for simple system_status")

        async def summarize_tool_results(self, *args, **kwargs):
            self.summary_calls += 1
            raise AssertionError("Should not call LLM summary for fast local task")

    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    router = CommandRouter(cfg, AuditLogger(tmp_path / "audit.jsonl"))
    router.access_mode = AccessMode.STANDARD
    prov = CountingProvider()
    agent = AutonomousAIAgent(
        router,
        AuditLogger(tmp_path / "agent_audit.jsonl"),
        provider=prov,
        memory=PersistentAIMemory(tmp_path / "mem.json"),
    )
    res = asyncio.run(agent.run("system status"))
    assert res.status == "complete"
    assert res.quality_verified is True
    assert prov.plan_calls == 0
    assert prov.summary_calls == 0
    assert "CPU" in res.spoken_reply or "RAM" in res.spoken_reply

    # 3. Alternate recovery when launch_app fails -> falls back to run_terminal without repeating launch_app
    router.access_mode = AccessMode.FULL_OWNER
    calls: list[str] = []
    orig_exec = router.execute

    async def fake_execute(req: ActionRequest):
        calls.append(req.action)
        if req.action == "launch_app":
            from mh_protocol import ActionResult
            return ActionResult(request_id=req.request_id, action=req.action, status=ActionStatus.FAILED, error="Not in allowlist")
        if req.action == "run_terminal":
            from mh_protocol import ActionResult
            return ActionResult(request_id=req.request_id, action=req.action, status=ActionStatus.COMPLETED, data={"stdout": "launched"})
        return await orig_exec(req)

    async def _approve(_step) -> bool:
        return True

    router.execute = fake_execute  # type: ignore[method-assign]
    res_rec = asyncio.run(agent.run("photoshop open karo", approval_callback=_approve))
    assert res_rec.status == "complete"
    assert calls == ["launch_app", "run_terminal"]
    assert prov.plan_calls == 0


def test_phase1_centralized_flow_task_events_and_json_migration(tmp_path: Path) -> None:
    import json
    from mh_agent.ai_agent import AutonomousAIAgent
    from mh_agent.ai_memory import PersistentAIMemory
    from mh_agent.fast_local_planner import resolve_local_plan

    # 1. Centralized local resolver handles greeting, site preset, and complex fallback
    g_plan = resolve_local_plan("hello siya")
    assert g_plan is not None and g_plan.steps == []
    s_plan = resolve_local_plan("youtube open karo")
    assert s_plan is not None and s_plan.steps[0].action == "browser_open"
    assert resolve_local_plan("photos resize karo aur report banao") is None

    # 2. Safe JSON -> SQLite migration preserves JSON file and is idempotent
    mem_json = tmp_path / "ai_memory.json"
    mem_json.write_text(
        json.dumps(
            {
                "preferences": {"lang": "hinglish"},
                "tasks": [{"ts": "2026-12-11 09:00:00", "goal": "Open Chrome", "status": "complete", "summary": "Opened"}],
            }
        ),
        encoding="utf-8",
    )
    db = OperatorDatabase(tmp_path / "pc_operator.db")
    migrated_1 = db.migrate_from_json_memory(mem_json)
    migrated_2 = db.migrate_from_json_memory(mem_json)
    assert migrated_1 >= 2
    assert migrated_2 >= 2
    assert mem_json.is_file()
    assert len(db.list_tasks()) == 1
    assert db.get_preferences()["lang"] == "hinglish"

    # 3. Common task event schema emitted & persisted via TaskManager
    tm = TaskManager(db=db)
    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    router = CommandRouter(cfg, AuditLogger(tmp_path / "audit.jsonl"))
    router.access_mode = AccessMode.STANDARD
    events_seen: list[dict] = []

    class DummyProv:
        async def generate_plan(self, *args, **kwargs):
            raise AssertionError("Should not invoke AI for system status")

        async def summarize_tool_results(self, *args, **kwargs):
            raise AssertionError("Should not invoke AI summary for fast local")

    agent = AutonomousAIAgent(
        router,
        AuditLogger(tmp_path / "agent_audit.jsonl"),
        provider=DummyProv(),
        memory=PersistentAIMemory(tmp_path / "mem2.json"),
        task_manager=tm,
    )

    async def _on_ev(ev: dict) -> None:
        events_seen.append(ev)

    res = asyncio.run(agent.run("system status", on_event=_on_ev))
    assert res.status == "complete"
    assert len(events_seen) >= 2
    for ev in events_seen:
        for req_key in (
            "task_id",
            "event_id",
            "status",
            "current_action",
            "execution_method",
            "progress",
            "message",
            "timestamp",
            "error",
            "result",
        ):
            assert req_key in ev
    assert len(tm.list_events()) >= 2
