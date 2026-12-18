"""Unit & integration tests for ScreenObserverAgent & ScreenObserverEngine."""

from __future__ import annotations

import time
import pytest

from mh_agent.agents import (
    AgentMessageBus,
    AgentRegistry,
    AgentTaskRequest,
    ScreenObserverAgent,
)
from mh_agent.screen_observer_engine import (
    ObservationPolicy,
    ObservationSnapshot,
    ScreenObserverEngine,
    UIElementInfo,
    WindowInfo,
    mask_sensitive_text,
)


def test_registry_registers_screen_observer_and_all_12_agents() -> None:
    reg = AgentRegistry.build_default()
    ids = {a["agent_id"] for a in reg.list_agents()}
    assert len(ids) == 12
    assert "ScreenObserverAgent" in ids
    obs = reg.get("ScreenObserverAgent")
    assert isinstance(obs, ScreenObserverAgent)
    assert obs.is_permitted() is False  # Permission OFF by default


@pytest.mark.anyio
async def test_permission_off_blocks_observation_and_readonly_enforced() -> None:
    agent = ScreenObserverAgent()
    res = await agent.execute(
        AgentTaskRequest(
            task_id="obs-perm-1",
            parent_task_id="parent-1",
            agent_id="ScreenObserverAgent",
            objective="observe screen",
            action="observe_screen",
        )
    )
    assert res.status == "blocked"
    assert "permission" in res.error.lower()

    # Even with permission ON, mouse/keyboard execution actions must be blocked
    agent.set_permission(True, reason="unit_test")
    res_exec = await agent.execute(
        AgentTaskRequest(
            task_id="obs-ro-1",
            parent_task_id="parent-1",
            agent_id="ScreenObserverAgent",
            objective="click button",
            action="mouse_click",
        )
    )
    assert res_exec.status == "blocked"
    assert "read-only" in res_exec.error.lower()


def test_active_window_detection_and_friendly_names() -> None:
    eng = ScreenObserverEngine(ObservationPolicy(enabled=True))
    win = eng.detect_active_window()
    assert isinstance(win, WindowInfo)
    assert eng._friendly_app_name("chrome.exe", "Google - Google Chrome") == "Google Chrome"
    assert eng._friendly_app_name("notepad.exe", "Untitled - Notepad") == "Notepad"
    assert eng._friendly_app_name("consent.exe", "User Account Control") == "consent"


def test_privacy_masking_and_error_dialog_detection() -> None:
    raw = "user=admin password=SuperSecret123 api_key: sk-999999 ok"
    masked = mask_sensitive_text(raw)
    assert "SuperSecret123" not in masked
    assert "sk-999999" not in masked
    assert "***MASKED***" in masked

    eng = ScreenObserverEngine(ObservationPolicy(enabled=True))
    err_win = WindowInfo(hwnd=123, title="Error", app_name="Notepad", class_name="#32770")
    ui = [
        UIElementInfo(control_class="Static", text="Cannot find the file specified."),
        UIElementInfo(control_class="Button", text="OK", is_button=True),
        UIElementInfo(control_class="Edit", text="***MASKED***", is_input=True, is_password=True),
    ]
    findings = eng.detect_errors(err_win, ui, "Cannot find the file specified.")
    assert len(findings) == 1
    assert findings[0]["severity"] == "error"

    warn_win = WindowInfo(hwnd=124, title="Warning", app_name="App", class_name="#32770")
    warn_ui = [
        UIElementInfo(control_class="Static", text="Unsaved changes warning"),
        UIElementInfo(control_class="Button", text="OK", is_button=True),
    ]
    warn_findings = eng.detect_errors(warn_win, warn_ui, "Unsaved changes warning")
    assert len(warn_findings) == 1
    assert warn_findings[0]["severity"] == "warning"


def test_before_after_comparison_chrome_and_notepad() -> None:
    eng = ScreenObserverEngine(ObservationPolicy(enabled=True))
    before = ObservationSnapshot(
        observation_id="obs-before",
        timestamp=time.time(),
        active_window=WindowInfo(hwnd=1, title="Desktop", app_name="Desktop", process_name="explorer.exe"),
        image_fingerprint=(10,) * 64,
        screen_state="app_open",
        confidence=0.9,
    )
    after_chrome = ObservationSnapshot(
        observation_id="obs-after-chrome",
        timestamp=time.time(),
        active_window=WindowInfo(hwnd=2, title="New Tab - Google Chrome", app_name="Google Chrome", process_name="chrome.exe"),
        visible_text="Search Google or type a URL",
        image_fingerprint=(180,) * 64,
        screen_state="app_open",
        confidence=0.95,
    )
    cmp_ok = eng.compare_snapshots(before, after_chrome, expected_app="Chrome")
    assert cmp_ok["verified"] is True
    assert cmp_ok["window_changed"] is True
    assert cmp_ok["visual_change_score"] > 0.5
    assert cmp_ok["app_matched"] is True

    cmp_fail = eng.compare_snapshots(before, after_chrome, expected_app="Notepad", expected_text="Hello Test")
    assert cmp_fail["verified"] is False
    assert cmp_fail["app_matched"] is False
    assert cmp_fail["text_matched"] is False


def test_message_bus_feedback_operator_qa_and_dedupe() -> None:
    bus = AgentMessageBus()
    agent = ScreenObserverAgent()
    agent.set_permission(True, reason="unit_test")

    snap = ObservationSnapshot(
        observation_id="obs-msg-1",
        timestamp=time.time(),
        active_window=WindowInfo(hwnd=10, title="Test.txt - Notepad", app_name="Notepad", process_name="notepad.exe"),
        visible_text="MH Observer Test Successful",
        screen_state="app_open",
        confidence=0.95,
    )
    fb = agent.observer_engine.format_feedback(snap, expected_app="Notepad", expected_text="MH Observer Test Successful")
    m1 = agent.send_feedback_to_operator(bus, "task-obs-1", fb, receiver_agent="ComputerOperatorAgent")
    m2_dup = agent.send_feedback_to_operator(bus, "task-obs-1", fb, receiver_agent="ComputerOperatorAgent")
    m_qa = agent.send_feedback_to_operator(bus, "task-obs-1", fb, receiver_agent="QAAgent", message_type="task_handoff")

    assert m1 is not None
    assert m2_dup is None  # Duplicate suppressed!
    assert m_qa is not None
    msgs = bus.list_for_task("task-obs-1")
    receivers = {m["receiver_agent"] for m in msgs}
    assert receivers == {"ComputerOperatorAgent", "QAAgent"}


def test_low_resource_throttling_and_mini_assistant_sync() -> None:
    eng = ScreenObserverEngine(ObservationPolicy(enabled=True, min_interval_sec=0.8, capture_screenshots=False, enable_ocr=False))
    t0 = time.perf_counter()
    s1 = eng.observe(force=True, run_ocr=False)
    s2 = eng.observe(force=False, run_ocr=False)  # Throttled -> returns cached s1
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert s2.observation_id == s1.observation_id
    assert elapsed_ms < 1000.0

    # Mini Assistant permission toggle & status sync
    from PySide6.QtWidgets import QApplication
    from mh_agent.floating_mini_ui import FloatingMiniAssistant

    app = QApplication.instance() or QApplication([])
    assert app is not None
    mini = FloatingMiniAssistant()
    assert mini.observer_chk.isChecked() is False
    assert "OFF" in mini._observer_status_lbl.text()
    mini.update_observer_status(enabled=True, active_app="Google Chrome", state="app_open")
    assert "Observing" in mini._observer_status_lbl.text()
    assert "Chrome" in mini._observer_app_lbl.text()
    mini.update_observer_status(enabled=True, active_app="Notepad", state="error_dialog", error_text="Test Error")
    assert "Error" in mini._observer_status_lbl.text()
    mini.close()
