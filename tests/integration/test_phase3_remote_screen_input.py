"""Phase 3 integration tests: screen capture, adaptive quality, input injection, privacy."""

from pathlib import Path
from PIL import Image

from mh_agent import AgentConfig, AgentService
from mh_agent.input_controller import InputController
from mh_agent.remote_session import RemoteSessionManager
from mh_agent.screen_capture import ScreenCaptureManager
from mh_protocol import InputEvent, InputEventType


class MockCaptureBackend:
    """Deterministic desktop capture backend for headless/CI environments."""

    def list_monitors(self) -> list[dict[str, int]]:
        return [{"index": 1, "left": 0, "top": 0, "width": 1920, "height": 1080}]

    def grab_monitor(self, monitor_index: int) -> tuple[int, Image.Image]:
        return monitor_index, Image.new("RGB", (1920, 1080), color=(24, 24, 24))


class MockInputBackend:
    """Records input calls without disturbing the real Windows desktop."""

    def __init__(self) -> None:
        self.events: list[tuple[str, object]] = []

    def screen_size(self) -> tuple[int, int]:
        return (1920, 1080)

    def move_mouse(self, abs_x: int, abs_y: int) -> None:
        self.events.append(("move", (abs_x, abs_y)))

    def mouse_button(self, button: str, down: bool) -> None:
        self.events.append(("button", (button, down)))

    def mouse_scroll(self, delta_y: int) -> None:
        self.events.append(("scroll", delta_y))

    def key_event(self, vk_code: int, down: bool) -> None:
        self.events.append(("key", (vk_code, down)))

    def type_text(self, text: str) -> None:
        self.events.append(("text", text))

    def lock_session(self) -> None:
        self.events.append(("lock", True))


def test_screen_capture_and_adaptive_quality() -> None:
    mgr = ScreenCaptureManager(backend=MockCaptureBackend())
    monitors = mgr.list_monitors()
    assert len(monitors) >= 1

    # Good network -> 1080p @ 30fps
    prof = mgr.adapt_to_network(rtt_ms=50, packet_loss=0.0)
    assert prof.width == 1920 and prof.fps == 30

    # Weak network -> 480p @ 10fps
    prof_weak = mgr.adapt_to_network(rtt_ms=500, packet_loss=0.1)
    assert prof_weak.width == 854 and prof_weak.fps == 10

    captured = mgr.capture_frame()
    assert captured is not None
    meta, raw = captured
    assert meta.width == 854
    assert meta.height == 480
    assert raw[:2] == b"\xff\xd8"  # Valid JPEG header

    # Backgrounded -> paused
    mgr.set_backgrounded(True)
    assert mgr.capture_frame() is None


def test_input_controller_and_remote_session_privacy(tmp_path: Path) -> None:
    backend = MockInputBackend()
    ctrl = InputController(backend=backend)
    svc = AgentService(
        AgentConfig(
            host_name="Test-PC",
            approved_directories=[str(tmp_path)],
            log_file=str(tmp_path / "audit.jsonl"),
        )
    )
    svc.start()

    session = RemoteSessionManager(
        service=svc,
        capture=ScreenCaptureManager(backend=MockCaptureBackend()),
        controller=ctrl,
    )
    session.start_session("Pixel-8")
    assert svc.status()["active_remote_device"] == "Pixel-8"

    session.process_control_event(
        InputEvent(event_type=InputEventType.MOUSE_CLICK, x=0.5, y=0.5, button="left")
    )
    session.process_control_event(
        InputEvent(event_type=InputEventType.KEY_TEXT, text="hello")
    )
    session.process_control_event(
        InputEvent(event_type=InputEventType.ZOOM, zoom_scale=1.5)
    )
    session.process_control_event(
        InputEvent(event_type=InputEventType.PRIVACY_BLACK_SCREEN, enabled=True)
    )
    assert svc.privacy_black_screen is True
    assert ("text", "hello") in backend.events
    assert any(ev[0] == "move" for ev in backend.events)

    env = session.build_frame_envelope("phone-1")
    assert env is not None
    assert env.msg_type == "frame"

    session.process_control_event(InputEvent(event_type=InputEventType.DISCONNECT))
    assert svc.status()["active_remote_device"] is None
    assert svc.privacy_black_screen is False
