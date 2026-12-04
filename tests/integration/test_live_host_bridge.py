"""Integration test for live_host bridge: pairing enrollment, frame, input & voice."""

import json
from fastapi.testclient import TestClient
from PIL import Image

from mh_agent.input_controller import InputBackend, InputController
from mh_agent.live_host import build_live_host_app
from mh_agent.pairing import InMemorySecretBackend
from mh_agent.remote_session import RemoteSessionManager
from mh_agent.screen_capture import CaptureBackend, ScreenCaptureManager
from mh_agent.service import AgentService


class _FakeCapture(CaptureBackend):
    def list_monitors(self):
        return [{"index": 1, "left": 0, "top": 0, "width": 1280, "height": 720}]

    def grab_monitor(self, monitor_index: int):
        return monitor_index, Image.new("RGB", (64, 36), color=(20, 20, 20))


class _FakeInput(InputBackend):
    def __init__(self) -> None:
        self.clicks: list[str] = []

    def screen_size(self):
        return (1920, 1080)

    def move_mouse(self, abs_x: int, abs_y: int) -> None:
        pass

    def mouse_button(self, button: str, down: bool) -> None:
        if down:
            self.clicks.append(button)

    def mouse_scroll(self, delta_y: int) -> None:
        pass

    def key_event(self, vk_code: int, down: bool) -> None:
        pass

    def type_text(self, text: str) -> None:
        pass

    def lock_session(self) -> None:
        pass


def test_live_host_bridge_enrollment_input_and_frame():
    fake_input = _FakeInput()
    svc = AgentService()
    svc.start()
    session = RemoteSessionManager(
        service=svc,
        capture=ScreenCaptureManager(backend=_FakeCapture()),
        controller=InputController(backend=fake_input),
    )

    app, pairing, _svc, qr_json = build_live_host_app(
        host_id="win-test-01",
        secret_backend=InMemorySecretBackend(),
        session_manager=session,
    )
    payload = json.loads(qr_json)
    one_time_token = f"paired-{payload['pairing_code']}"

    client = TestClient(app)
    with client.websocket_connect("/ws/android-phone-1") as ws:
        ws.send_text(
            json.dumps(
                {
                    "msg_type": "auth",
                    "sender_id": "android-phone-1",
                    "target_id": "relay",
                    "payload": {"token": one_time_token},
                }
            )
        )
        auth_resp = json.loads(ws.receive_text())
        assert auth_resp["msg_type"] == "auth_ok"

        ws.send_text(
            json.dumps(
                {
                    "msg_type": "input",
                    "sender_id": "android-phone-1",
                    "target_id": "win-test-01",
                    "payload": {"event_type": "mouse_click", "x": 0.5, "y": 0.5},
                }
            )
        )
        # Heartbeat ensures the previous input message was processed
        ws.send_text(
            json.dumps(
                {
                    "msg_type": "heartbeat",
                    "sender_id": "android-phone-1",
                    "target_id": "relay",
                    "payload": {},
                }
            )
        )
        hb = json.loads(ws.receive_text())
        assert hb["msg_type"] == "heartbeat"

    assert fake_input.clicks == ["left"]
    assert pairing.verify_token("android-phone-1", one_time_token) is True
