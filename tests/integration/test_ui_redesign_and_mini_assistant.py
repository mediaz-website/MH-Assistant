from __future__ import annotations

import os
from pathlib import Path
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from mh_agent.agent_center_ui import AgentCenterView, TaskMonitorView
from mh_agent.agentic_controller import CentralAgenticController
from mh_agent.agents import AgentRegistry
from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.floating_mini_ui import (
    AgentSelectorWidget,
    FloatingMiniAssistant,
    WindowPositionManager,
)
from mh_agent.hybrid_engine import build_default_hybrid_engine
from mh_agent.memory_engine import LocalMemoryEngine
from mh_agent.multi_agent import MainAgentCoordinator
from mh_agent.persistence import OperatorDatabase
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode


def _ensure_qapp() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_agent_selector_and_unavailable_state(tmp_path: Path) -> None:
    _ensure_qapp()
    reg = AgentRegistry.build_default()
    reg.get("MediaAgent").availability = False  # type: ignore[union-attr]

    sel = AgentSelectorWidget(reg)
    # 1 Manager (auto) + 11 specialists = 12
    assert sel.count() == 12
    assert sel.selected_agent_id() == "auto"

    idx_media = sel.findData("MediaAgent")
    assert idx_media > 0
    assert "(Unavailable)" in sel.itemText(idx_media)

    sel.set_selected_agent_id("BrowserResearchAgent")
    assert sel.selected_agent_id() == "BrowserResearchAgent"


def test_floating_mini_assistant_collapse_expand_and_position(tmp_path: Path) -> None:
    _ensure_qapp()
    reg = AgentRegistry.build_default()
    mgr = WindowPositionManager(tmp_path / "mini_prefs.json")
    mini = FloatingMiniAssistant(agent_registry=reg, pos_manager=mgr)

    flags = mini.windowFlags()
    assert bool(flags & Qt.WindowType.FramelessWindowHint)
    assert bool(flags & Qt.WindowType.WindowStaysOnTopHint)

    # Collapsed by default
    assert mini._collapsed is True
    mini.set_collapsed(False)
    assert mini._collapsed is False
    assert mini.minimumWidth() >= 340 and mini.maximumWidth() <= 640

    # Screen context opt-in is off by default and persists when toggled
    assert mini.screen_ctx_chk.isChecked() is False
    mini.screen_ctx_chk.setChecked(True)
    assert mgr.data["use_current_screen"] is True

    # Synchronized messages and live status
    mini.add_message("user", "Notepad open karo")
    mini.update_live_status("executing", "ComputerOperatorAgent running...")
    assert "ComputerOperatorAgent" in mini._live_lbl.text()

    mini.set_collapsed(True)
    assert mini._collapsed is True
    mini.close()


def test_agent_center_and_task_monitor_views(tmp_path: Path) -> None:
    _ensure_qapp()
    reg = AgentRegistry.build_default()
    db = OperatorDatabase(tmp_path / "ui_views.db")
    db.upsert_chat_task_detail({
        "task_id": "t-ui-1",
        "chat_id": "c-1",
        "command": "Create report",
        "status": "verified",
        "summary": "Done",
        "started_at": 100.0,
        "ended_at": 101.0,
    })

    ac = AgentCenterView(reg, db)
    assert ac._grid.count() == 11

    tmv = TaskMonitorView(db)
    assert tmv._list.count() == 1


@pytest.mark.anyio
async def test_preferred_agent_routing_and_unavailable_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))
    db = OperatorDatabase(tmp_path / "pref_ag.db")
    mem = LocalMemoryEngine(db_path=tmp_path / "mem.db", start_background_worker=False)
    cfg = AgentConfig(approved_directories=[str(desk)])
    audit = AuditLogger(tmp_path / "audit.log")
    router = CommandRouter(cfg, audit)
    router.access_mode = AccessMode.FULL_OWNER
    hybrid = build_default_hybrid_engine(router, audit, task_manager=TaskManager(db=db), memory_engine=mem)
    coord = MainAgentCoordinator(hybrid.local_engine, task_manager=hybrid.task_manager, memory_engine=mem)
    ctrl = CentralAgenticController(coordinator=coord, hybrid_engine=hybrid, db=db)

    # Mark CodingAgent unavailable -> must block cleanly, never silently route elsewhere
    coord.agent_registry.get("CodingAgent").availability = False  # type: ignore[union-attr]
    res_blk = await ctrl.handle_objective("check system status", preferred_agent="CodingAgent", allow_web_research=False)
    assert res_blk.status == "blocked"
    assert res_blk.verified is False

    # Valid specialist selection -> routes and records selected specialist
    res_ok = await ctrl.handle_objective("check system status", preferred_agent="SystemAgent", allow_web_research=False)
    assert res_ok.verified is True
    assert "SystemAgent" in res_ok.specialists_used


def test_desktop_ui_default_chat_landing_and_mini_wiring() -> None:
    src = Path("apps/windows-agent/mh_agent/desktop_ui.py").read_text(encoding="utf-8")
    assert "self._switch_page(0)  # Open Dashboard after splash screen" in src
    assert "self.mini_assistant = FloatingMiniAssistant(" in src
    assert "self.agent_center_view = AgentCenterView(" in src
    assert "self.task_monitor_view = TaskMonitorView(" in src
    assert "self.home_agent_cards" in src
    assert 'QLabel("AI Agents")' in src
    assert 'QLabel("Live System Health")' not in src


def test_robot_wink_themes_short_names_and_chat_actions() -> None:
    from PySide6.QtWidgets import QApplication, QPushButton
    from mh_agent.chat_widget import ChatSectionWidget
    from mh_agent.desktop_ui import HelpChatbotDialog, MobileInstallDialog
    from mh_agent.figma_theme import (
        THEME_ORDER,
        get_agent_icon,
        get_short_agent_name,
        get_theme_qss,
        is_light_theme,
    )
    from mh_agent.floating_mini_ui import FloatingMiniAssistant
    from mh_agent.onboarding_ui import FullScreen3DRobotSplash
    from mh_agent.robot_widget import Robot3DWidget

    app = QApplication.instance() or QApplication([])
    assert app is not None

    # 1. Short agent names
    assert get_short_agent_name("BrowserResearchAgent") == "Browser"
    assert get_short_agent_name("FilesDocumentsAgent") == "Files & Docs"

    # 2. Multi-theme support (dark, black, light, midnight, emerald)
    assert set(THEME_ORDER) >= {"dark", "black", "light", "midnight", "emerald"}
    qss_set = {get_theme_qss(t) for t in THEME_ORDER}
    assert len(qss_set) == len(THEME_ORDER)

    # 3. Robot3DWidget wink & mini mode
    robot = Robot3DWidget(compact=True, mini=True)
    assert robot._wink_frames == 0
    robot.trigger_wink()
    assert robot._wink_frames > 0

    # 4. FloatingMiniAssistant has 3D robot & theme sync
    mini = FloatingMiniAssistant()
    assert isinstance(mini._pill_robot, Robot3DWidget)
    assert isinstance(mini._hdr_robot, Robot3DWidget)
    mini.apply_theme("light")
    mini.apply_theme("black")
    mini.close()

    # 5. ChatSectionWidget message actions: Copy, Reply, Edit
    chat = ChatSectionWidget()
    chat.add_message("user", "Hello")
    chat.add_message("assistant", "Hi there!")
    btns = [b.text() for b in chat.findChildren(QPushButton)]
    assert "📋 Copy" in btns
    assert "↩ Reply" in btns
    assert "✏ Edit" in btns

    chat._reply_to_message("Hi there!")
    assert chat.input_box.text().startswith('Reply to "Hi there!": ')
    chat._edit_message("Hello edited")
    assert chat.input_box.text() == "Hello edited"
    chat.apply_theme("light")
    chat.apply_theme("dark")
    chat.close()

    # 6. Agent icons, light-theme detection, Splash dancing robot & Help Chatbot
    assert get_agent_icon("BrowserResearchAgent") == "🌐"
    assert is_light_theme("light") is True
    assert is_light_theme("dark") is False

    splash = FullScreen3DRobotSplash(duration_ms=200)
    assert isinstance(splash.canvas, Robot3DWidget)
    assert splash.canvas._always_dance is False
    assert splash.canvas._splash_blink is True
    splash.canvas.stop()
    splash.close()

    help_dlg = HelpChatbotDialog()
    help_dlg._ask("Theme kaise change karein?")
    assert "Double-Click" in help_dlg._feed.toPlainText()
    help_dlg.close()

    # 7. MobileInstallDialog QR + Copyable/Clickable Link + Robot-only Mini Assistant hover
    mob_dlg = MobileInstallDialog()
    assert mob_dlg.qr_lbl.pixmap() is not None and not mob_dlg.qr_lbl.pixmap().isNull()
    assert "/api/app-update.apk" in mob_dlg.link_btn.text()
    mob_dlg._copy_link()
    assert app.clipboard().text() == mob_dlg._apk_url
    mob_dlg.close()

    mini2 = FloatingMiniAssistant()
    mini2.set_collapsed(True, save=False)
    assert mini2.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground) is True
    assert mini2._pill_lbl.isHidden() is True
    assert mini2._pill_open_btn.isHidden() is True
    assert mini2._pill_robot.isHidden() is False
    mini2.close()

    # 8. Stop button hidden when idle, visible when active, hidden again on stop
    from mh_agent.desktop_ui import MHDesktopWindow

    win = MHDesktopWindow(start_bridge_on_init=False, skip_os_hooks=True)
    try:
        assert win.user_stop_btn.isHidden() is True
        win._set_stop_button_visible(True)
        assert win.user_stop_btn.isHidden() is False
        win._stop_all_ai_activity()
        assert win.user_stop_btn.isHidden() is True
    finally:
        win.shutdown()
        win.close()
