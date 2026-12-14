"""Integration tests for Phase 4 Chat Progress Tracker, Live Events, Sub-Agent Sync & View/Correction."""

from __future__ import annotations

import gc
from pathlib import Path

import pytest

from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import LocalActionEngine, build_default_hybrid_engine
from mh_agent.multi_agent import MainAgentCoordinator
from mh_agent.task_lifecycle import CorrectionEngine, StructuredTaskResult, ViewActionHandler
from mh_agent.task_manager import TaskManager


@pytest.mark.anyio
async def test_live_events_subagents_and_chat_tracker_widget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from mh_agent.chat_widget import ChatSectionWidget

    app = QApplication.instance() or QApplication([])
    chat = ChatSectionWidget()

    cfg = AgentConfig(approved_directories=[str(tmp_path), str(Path.home() / "Desktop")])
    audit = AuditLogger(tmp_path / "audit.jsonl")
    router = CommandRouter(cfg, audit)
    tm = TaskManager()
    eng = build_default_hybrid_engine(router, audit, task_manager=tm)
    coord = MainAgentCoordinator(eng.local_engine, task_manager=tm)

    seen_events: list[dict] = []

    def _on_ev(ev: dict) -> None:
        seen_events.append(ev)
        chat.update_agent_activity(
            str(ev.get("stage") or ev.get("status") or "executing"),
            str(ev.get("detail") or ev.get("message") or ""),
            plan_steps=ev.get("plan_steps"),
            subagents=ev.get("subagents"),
        )
        chat.upsert_task_tracker(ev, task_name="Create folder and verify")

    tm.subscribe(_on_ev)
    try:
        subtasks = coord.decompose_goal("check pc status and list windows")
        assert len(subtasks) == 2
        deliv = await coord.execute_objective(
            "check pc status and list windows",
            task_id="p4-chat-1",
            subtasks=subtasks,
        )
    finally:
        tm.unsubscribe(_on_ev)

    assert deliv.verified is True
    assert len(seen_events) >= 3
    assert seen_events[0]["status"] == "pending"
    assert seen_events[-1]["status"] == "verified"

    # Sub-Agents label must NOT be Idle after specialist execution
    assert "Idle" not in chat._subagent_lbl.text()
    assert "ComputerOperatorAgent" in chat._subagent_lbl.text()
    assert "Verified" in chat._stage_pill.text()
    assert not chat._pause_task_btn.isVisible()

    # Inline tracker card exists in chat history with 2/2 subtasks
    tracker = chat._trackers.get("p4-chat-1")
    assert tracker is not None
    assert "2/2" in tracker.meta_lbl.text()

    # Attach real file result & verify View + Correction buttons + actions
    out_file = tmp_path / "notes.txt"
    out_file.write_text("phase 4 test", encoding="utf-8")
    corr = CorrectionEngine(router)
    art = StructuredTaskResult(
        task_id="p4-chat-1",
        command="check pc status and list windows",
        status="verified",
        summary=deliv.summary,
        files_created=[str(out_file)],
        verification_results={"verified": True, "specialists_used": deliv.specialists_used},
    )
    corr.register_task(art)
    chat.attach_task_result("p4-chat-1", art.to_dict())
    assert tracker.actions_row.count() >= 3  # View File, Open Folder, Correct / Modify

    # Verify ViewActionHandler & CorrectionEngine preserve original task context
    assert ViewActionHandler.execute_view("view_file", str(out_file), router, dry_run=True)["opened"] is True
    updated = corr.apply_correction("p4-chat-1", correction_request="Rename to UpdatedNotes.txt", new_name="UpdatedNotes.txt")
    assert (tmp_path / "UpdatedNotes.txt").exists()
    assert len(updated.correction_history) == 1

    chat.deleteLater()
    app.processEvents()
    del chat
    gc.collect()


@pytest.mark.anyio
async def test_siya_tracker_rendering_and_desktop_sidebar_screenshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from mh_agent.ai_agent import AutonomousAIAgent
    from mh_agent.desktop_ui import MHDesktopWindow

    app = QApplication.instance() or QApplication([])
    win = MHDesktopWindow(start_bridge_on_init=False, skip_os_hooks=True)
    win.resize(1280, 760)
    win._switch_page(1)  # AI Operator page

    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    audit = AuditLogger(tmp_path / "audit.jsonl")
    router = CommandRouter(cfg, audit)
    tm = TaskManager()

    # Subscribe desktop chat tracker to live TaskManager events
    def _on_ev(ev: dict) -> None:
        win.user_ai_chat.update_agent_activity(
            str(ev.get("stage") or ev.get("status") or "executing"),
            str(ev.get("detail") or ev.get("message") or ""),
            plan_steps=ev.get("plan_steps"),
            subagents=ev.get("subagents"),
        )
        win.user_ai_chat.upsert_task_tracker(ev, task_name="SIYA — Report Creation")

    tm.subscribe(_on_ev)
    try:
        # Simulate SIYA task start -> retry -> multi-specialist -> completion under ONE task_id
        siya_id = "siya-61562"
        tm.emit_event(
            task_id=siya_id,
            status="planning",
            current_action="planning",
            execution_method="siya_react",
            progress=20,
            message="Planning steps",
            subagents=["FilesDocumentsAgent", "QAAgent"],
            plan_steps=[
                {"subagent": "FilesDocumentsAgent", "action": "create_folder", "status": "running"},
                {"subagent": "FilesDocumentsAgent", "action": "file_write", "status": "pending"},
                {"subagent": "QAAgent", "action": "file_read", "status": "pending"},
            ],
            completed_count=0,
            total_count=3,
        )
        tm.emit_event(
            task_id=siya_id,
            status="debugging",
            current_action="retry:file_write",
            execution_method="siya_react",
            progress=50,
            message="Retry after timeout",
            error="Transient timeout; retrying",
            subagents=["FilesDocumentsAgent", "QAAgent"],
            plan_steps=[
                {"subagent": "FilesDocumentsAgent", "action": "create_folder", "status": "completed"},
                {"subagent": "FilesDocumentsAgent", "action": "file_write", "status": "running"},
                {"subagent": "QAAgent", "action": "file_read", "status": "pending"},
            ],
            completed_count=1,
            total_count=3,
        )
        out_file = tmp_path / "siya_report.txt"
        out_file.write_text("SIYA real report content", encoding="utf-8")
        tm.emit_event(
            task_id=siya_id,
            status="verified",
            current_action="complete",
            execution_method="siya_react",
            progress=100,
            message="Completed & Verified",
            subagents=["FilesDocumentsAgent", "QAAgent"],
            plan_steps=[
                {"subagent": "FilesDocumentsAgent", "action": "create_folder", "status": "completed"},
                {"subagent": "FilesDocumentsAgent", "action": "file_write", "status": "completed"},
                {"subagent": "QAAgent", "action": "file_read", "status": "completed"},
            ],
            completed_count=3,
            total_count=3,
        )
    finally:
        tm.unsubscribe(_on_ev)

    # No duplicate cards for same SIYA task_id; single visible card updated in place
    assert list(win.user_ai_chat._trackers.keys()) == [siya_id]
    card = win.user_ai_chat._trackers[siya_id]
    assert "3 / 3" in card.progress_lbl.text()
    assert "FilesDocumentsAgent, QAAgent" in card.meta_lbl.text()
    assert "Retry after timeout" in card.err_lbl.text() or "Transient timeout" in card.err_lbl.text()

    corr = CorrectionEngine(router)
    art = StructuredTaskResult(
        task_id=siya_id,
        command="Create SIYA report",
        status="verified",
        summary="Report created & verified",
        files_created=[str(out_file)],
        verification_results={"verified": True},
    )
    corr.register_task(art)
    win.user_ai_chat.attach_task_result(siya_id, art.to_dict())
    assert card.actions_row.count() >= 3

    # Compact robot + sidebar controls verified
    assert win.ai_robot.width() <= 100
    assert "Idle" not in win.user_ai_chat._subagent_lbl.text()

    win.show()
    app.processEvents()
    shot_path = Path(r"C:\Users\hp\.gemini\antigravity\brain\26321ea9-6ce0-464c-b102-3b01c71f9efb\scratch\phase4_inline_tracker_evidence.png")
    shot_path.parent.mkdir(parents=True, exist_ok=True)
    win.grab().save(str(shot_path))
    assert shot_path.exists() and shot_path.stat().st_size > 5000

    win.shutdown()
    win.hide()
    win.deleteLater()
    app.processEvents()
    del win
    gc.collect()
