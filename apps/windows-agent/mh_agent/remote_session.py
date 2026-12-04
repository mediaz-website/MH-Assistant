"""Remote desktop session coordinator combining screen capture, input, and privacy."""

import base64
from mh_protocol import InputEvent, InputEventType, SignalingEnvelope
from .input_controller import InputController
from .screen_capture import ScreenCaptureManager
from .service import AgentService


class RemoteSessionManager:
    """Handles an active remote desktop session on the Windows host."""

    def __init__(
        self,
        service: AgentService,
        capture: ScreenCaptureManager | None = None,
        controller: InputController | None = None,
    ) -> None:
        self.service = service
        self.capture = capture or ScreenCaptureManager()
        self.controller = controller or InputController()

    def start_session(self, device_name: str) -> None:
        self.service.set_remote_session(device_name)

    def end_session(self) -> None:
        self.service.privacy_black_screen = False
        self.service.set_remote_session(None)

    def process_control_event(self, event: InputEvent) -> dict[str, object]:
        """Process a remote input or session-privacy control event."""
        if event.event_type == InputEventType.PRIVACY_BLACK_SCREEN:
            self.service.privacy_black_screen = bool(event.enabled)
            return {"privacy_black_screen": self.service.privacy_black_screen}
        if event.event_type == InputEventType.DISCONNECT:
            self.end_session()
            return {"disconnected": True}
        return self.controller.handle_event(event)

    def build_frame_envelope(self, target_device_id: str) -> SignalingEnvelope | None:
        """Capture a frame and wrap it in a SignalingEnvelope for relay/WebRTC."""
        captured = self.capture.capture_frame()
        if captured is None:
            return None
        meta, raw_bytes = captured
        return SignalingEnvelope(
            msg_type="frame",
            sender_id=self.service.config.host_name,
            target_id=target_device_id,
            payload={
                "meta": meta.model_dump(mode="json"),
                "data_b64": base64.b64encode(raw_bytes).decode("ascii"),
            },
        )
