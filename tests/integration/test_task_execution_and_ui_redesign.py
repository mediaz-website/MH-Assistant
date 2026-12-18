"""Mandatory acceptance tests for 3-file planning fix, Task Details, Chat DB persistence, and ChatGPT-style UI."""

from __future__ import annotations

import gc
import time
from pathlib import Path

import pytest

from mh_agent.audit_log import AuditLogger
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import LocalActionEngine
from mh_agent.multi_agent import MainAgentCoordinator
from mh_agent.persistence import OperatorDatabase
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode


@pytest.mark.anyio
async def test_3file_goal_decomposition_execution_and_partial_gate(tmp_path: Path) -> None:
    cfg = AgentConfig(approved_directories=[str(tmp_path), str(Path.home() / "Desktop")])
    audit = AuditLogger(tmp_path / "audit.jsonl")
    local = LocalActionEngine(
        __import__("mh_agent.command_router", fromlist=["CommandRouter"]).CommandRouter(cfg, audit)
    )
    local.router.access_mode = AccessMode.FULL_OWNER
    tm = TaskManager()
    coord = MainAgentCoordinator(local, task_manager=tm)

    goal = "Create a folder and 3 files, write relevant content, read all files and verify them"
    subtasks = coord.decompose_goal(goal)

    actions = [s.action for s in subtasks]
    assert "system_status" not in actions
    assert actions.count("create_folder") == 1
    assert actions.count("file_write") == 3
    assert actions.count("file_read") == 3
    assert actions.count("file_list") == 1
    assert len(subtasks) == 8

    # Redirect folder/files into tmp_path for clean isolated execution
    folder = tmp_path / "ExamFolder"
    for s in subtasks:
        if "path" in s.params:
            p = str(s.params["path"])
            if p.startswith("Desktop/MH_Folder_1"):
                s.params["path"] = str(folder) + p[len("Desktop/MH_Folder_1"):]

    deliv = await coord.execute_objective(goal, task_id="t-3files-1", subtasks=subtasks)
    assert deliv.verified is True
    assert deliv.status == "completed"
    assert (folder / "file_1.txt").is_file()
    assert (folder / "file_2.txt").is_file()
    assert (folder / "file_3.txt").is_file()
    assert "Relevant" in (folder / "file_2.txt").read_text(encoding="utf-8")

    # Missing output must NEVER be marked completed: delete file_3 after write -> partial
    orig_exec = local.execute_action

    async def _drop_third(action, params, *, source="test", confirmed=False):
        res = await orig_exec(action, params, source=source, confirmed=confirmed)
        if action == "file_write" and str(params.get("path", "")).endswith("file_3.txt"):
            Path(params["path"]).unlink(missing_ok=True)
        return res

    local.execute_action = _drop_third
    try:
        sub3 = coord.decompose_goal("Create a folder and 3 files")
        folder3 = tmp_path / "ExamFolderMissing"
        for s in sub3:
            if "path" in s.params:
                p = str(s.params["path"])
                if p.startswith("Desktop/MH_Folder_1"):
                    s.params["path"] = str(folder3) + p[len("Desktop/MH_Folder_1"):]
        deliv_miss = await coord.execute_objective("Create a folder and 3 files", task_id="t-miss-1", subtasks=sub3)
        assert deliv_miss.verified is False
        assert deliv_miss.status == "partial"
    finally:
        local.execute_action = orig_exec


def test_chat_linked_task_details_persistence_and_isolation(tmp_path: Path) -> None:
    db_path = tmp_path / "op_test.db"
    db1 = OperatorDatabase(db_path)
    db1.upsert_chat_task_detail({
        "task_id": "task-a1",
        "chat_id": "chat-A",
        "user_id": "user1",
        "command": "Create 3 files",
        "status": "verified",
        "subtasks": [{"subagent": "FilesDocumentsAgent", "action": "file_write", "status": "completed"}],
        "files_affected": [str(tmp_path / "a.txt")],
        "verification": {"verified": True},
        "summary": "All 3 files verified",
        "started_at": time.time(),
        "ended_at": time.time(),
    })
    db1.upsert_chat_task_detail({
        "task_id": "task-b1",
        "chat_id": "chat-B",
        "user_id": "user1",
        "command": "Run pytest",
        "status": "failed",
        "errors": ["Exit code 1"],
        "started_at": time.time(),
    })

    # Simulate app restart with fresh OperatorDatabase
    db2 = OperatorDatabase(db_path)
    a_list = db2.list_chat_task_details("chat-A", user_id="user1")
    b_list = db2.list_chat_task_details("chat-B", user_id="user1")
    other_user = db2.list_chat_task_details("chat-A", user_id="user2")

    assert len(a_list) == 1 and a_list[0]["task_id"] == "task-a1"
    assert len(b_list) == 1 and b_list[0]["task_id"] == "task-b1"
    assert other_user == []


def test_chatgpt_layout_sidebar_operator_panel_and_task_details_ui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from mh_agent.desktop_ui import MHDesktopWindow

    app = QApplication.instance() or QApplication([])
    win = MHDesktopWindow(start_bridge_on_init=False)
    try:
        # Fresh launch opens Dashboard (index 0) with chat sidebar hidden & new empty chat
        assert win.nav_stack.currentIndex() == 0
        assert win._user_chat_history == []
        assert win.left_sidebar.isHidden() is True

        # Switch to AI Chat Workspace (index 1) -> Sidebar & AI Operator panel visible on the left (index 0)
        win._menu_actions["🤖  AI Operator"].trigger()
        assert win.nav_stack.currentIndex() == 1
        assert win.left_sidebar.isHidden() is False
        assert win.ai_operator_panel.isHidden() is False
        assert win.ai_splitter.indexOf(win.ai_operator_panel) == 0

        # Hide/Show toggles work
        win.toggle_sidebar_btn.click()
        assert win.left_sidebar.isHidden() is True

        # Top-bar Menu button exists & Dashboard is intact & accessible via Menu, independent from AI Operator
        assert hasattr(win, "top_menu_btn")
        assert "🏠  Dashboard" in win._menu_actions
        win._menu_actions["🏠  Dashboard"].trigger()
        assert win.nav_stack.currentIndex() == 0
        assert hasattr(win, "code_lbl") and hasattr(win, "dash_code_input")
        win._menu_actions["🤖  AI Operator"].trigger()
        assert win.nav_stack.currentIndex() == 1

        win.toggle_sidebar_btn.click()
        assert win.left_sidebar.isHidden() is False

        win.toggle_operator_btn.click()
        assert win.ai_operator_panel.isHidden() is True
        win.toggle_operator_btn.click()
        assert win.ai_operator_panel.isHidden() is False

        # Renamed button + clear microphone icon
        assert "Task Details" in win.user_ai_chat._plan_toggle_btn.text()
        assert win.user_ai_chat.mic_btn.text() == "🎤"

        # Task Details card defaults to collapsed and toggles independently
        win.user_ai_chat.load_task_detail_record({
            "task_id": "ui-td-1",
            "command": "Create a folder and 3 files",
            "status": "verified",
            "subtasks": [
                {"subagent": "FilesDocumentsAgent", "action": "create_folder", "status": "completed"},
                {"subagent": "FilesDocumentsAgent", "action": "file_write", "status": "completed"},
            ],
            "files_affected": [],
            "verification": {"verified": True},
        })
        card = win.user_ai_chat._trackers["ui-td-1"]
        assert card._expanded is False
        assert card.body_widget.isHidden() is True
        assert "▸ Task Details" in card.toggle_btn.text()
        card.toggle_btn.click()
        assert card._expanded is True
        assert card.body_widget.isHidden() is False
        assert "▾ Task Details" in card.toggle_btn.text()
        assert "FilesDocumentsAgent" in card.steps_lbl.text()

        # Universal text selection + File/Text copy buttons
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QPushButton

        assert bool(win.user_code_lbl.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse)
        assert bool(win.top_mode_pill.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse)
        assert bool(card.steps_lbl.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse)

        sample_f = tmp_path / "copy_me.txt"
        sample_f.write_text("copyable file content", encoding="utf-8")
        card.attach_result({
            "task_id": "ui-td-1",
            "status": "verified",
            "files_created": [str(sample_f)],
            "view_actions": [],
        })
        btns = {
            card.actions_row.itemAt(i).widget().text(): card.actions_row.itemAt(i).widget()
            for i in range(card.actions_row.count())
            if isinstance(card.actions_row.itemAt(i).widget(), QPushButton)
        }
        assert "📄 Copy File(s)" in btns
        assert "📋 Copy Text" in btns
        btns["📄 Copy File(s)"].click()
        mime = app.clipboard().mimeData()
        assert mime.hasUrls() and Path(mime.urls()[0].toLocalFile()) == sample_f
        btns["📋 Copy Text"].click()
        assert "ui-td-1" in app.clipboard().text()
    finally:
        win.shutdown()
        win.hide()
        win.deleteLater()
        app.processEvents()
        del win
        gc.collect()


@pytest.mark.anyio
async def test_exact_live_hinglish_multiline_3file_prompt_pipeline(tmp_path: Path) -> None:
    prompt = (
        "Mere Desktop par MH_Live_Test folder banao.\n"
        "Iske andar 3 files banao:\n"
        "1. Project.txt\n"
        "2. Features.txt\n"
        "3. Status.txt\n\n"
        "Har file mein relevant information likho.\n"
        "Teeno files ko dobara read karke verify karo.\n\n"
        "Task Details mein har actual execution step, agent activity aur result save hona chahiye.\n\n"
        "Task complete hone par teeno files ke View actions aur folder ka Open action dikhao.\n"
        "Kisi file ko create ya verify kiye bina Completed mat dikhana."
    )
    cfg = AgentConfig(approved_directories=[str(tmp_path), str(Path.home() / "Desktop")])
    audit = AuditLogger(tmp_path / "audit.jsonl")
    local = LocalActionEngine(
        __import__("mh_agent.command_router", fromlist=["CommandRouter"]).CommandRouter(cfg, audit)
    )
    local.router.access_mode = AccessMode.FULL_OWNER
    tm = TaskManager()
    coord = MainAgentCoordinator(local, task_manager=tm)

    subtasks = coord.decompose_goal(prompt)
    actions = [s.action for s in subtasks]
    assert "system_status" not in actions
    assert actions == [
        "create_folder",
        "file_write",
        "file_write",
        "file_write",
        "file_read",
        "file_read",
        "file_read",
        "file_list",
    ]
    assert subtasks[0].params["path"] == "Desktop/MH_Live_Test"

    # Redirect into tmp_path for clean test isolation and execute end-to-end
    for s in subtasks:
        if "path" in s.params:
            s.params["path"] = str(tmp_path / str(s.params["path"]))

    deliv = await coord.execute_objective(prompt, task_id="live-repro-1", subtasks=subtasks)
    assert deliv.verified is True
    assert deliv.status == "completed"
    base = tmp_path / "Desktop" / "MH_Live_Test"
    for fn in ("Project.txt", "Features.txt", "Status.txt"):
        fp = base / fn
        assert fp.is_file()
        assert "MH_Live_Test" in fp.read_text(encoding="utf-8")
