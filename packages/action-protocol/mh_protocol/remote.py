"""Remote screen streaming and input injection schemas (Phase 3)."""

from enum import Enum
from pydantic import BaseModel, Field


class StreamQualityProfile(BaseModel):
    """Adaptive streaming configuration based on network & background state."""

    width: int = Field(default=1280, ge=320, le=3840)
    height: int = Field(default=720, ge=240, le=2160)
    fps: int = Field(default=20, ge=1, le=60)
    jpeg_quality: int = Field(default=70, ge=20, le=95)
    monitor_index: int = Field(default=1, ge=1)
    paused: bool = False


class ScreenFrameMeta(BaseModel):
    """Metadata for a captured screen frame."""

    frame_id: int
    monitor_index: int
    width: int
    height: int
    original_width: int
    original_height: int
    format: str = "jpeg"
    byte_length: int
    captured_at_ms: int


class InputEventType(str, Enum):
    """Supported remote input and session control events."""

    POINTER_MOVE = "pointer_move"
    MOUSE_DOWN = "mouse_down"
    MOUSE_UP = "mouse_up"
    MOUSE_CLICK = "mouse_click"
    MOUSE_SCROLL = "mouse_scroll"
    KEY_DOWN = "key_down"
    KEY_UP = "key_up"
    KEY_TEXT = "key_text"
    ZOOM = "zoom"
    SESSION_LOCK = "session_lock"
    PRIVACY_BLACK_SCREEN = "privacy_black_screen"
    DISCONNECT = "disconnect"


class InputEvent(BaseModel):
    """Normalized remote input event from Android (coordinates normalized 0.0-1.0)."""

    event_type: InputEventType
    x: float | None = Field(default=None, ge=0.0, le=1.0)
    y: float | None = Field(default=None, ge=0.0, le=1.0)
    button: str = "left"
    delta_x: int = 0
    delta_y: int = 0
    key: str | None = None
    text: str | None = None
    zoom_scale: float | None = Field(default=None, gt=0.1, le=5.0)
    enabled: bool | None = None
