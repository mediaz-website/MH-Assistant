"""Windows input injection (mouse, keyboard, scroll, zoom, session lock) (Phase 3)."""

import ctypes
from typing import Protocol

from mh_protocol import InputEvent, InputEventType


VK_MAP: dict[str, int] = {
    "enter": 0x0D,
    "return": 0x0D,
    "backspace": 0x08,
    "tab": 0x09,
    "escape": 0x1B,
    "esc": 0x1B,
    "space": 0x20,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "ctrl": 0x11,
    "shift": 0x10,
    "alt": 0x12,
    "win": 0x5B,
}


class InputBackend(Protocol):
    """Abstraction over OS input injection for safe unit testing."""

    def screen_size(self) -> tuple[int, int]: ...
    def move_mouse(self, abs_x: int, abs_y: int) -> None: ...
    def mouse_button(self, button: str, down: bool) -> None: ...
    def mouse_scroll(self, delta_y: int) -> None: ...
    def key_event(self, vk_code: int, down: bool) -> None: ...
    def type_text(self, text: str) -> None: ...
    def lock_session(self) -> None: ...


class WindowsInputBackend:
    """Native Windows user32 input injection backend."""

    def __init__(self) -> None:
        self._user32 = ctypes.windll.user32

    def screen_size(self) -> tuple[int, int]:
        return (
            self._user32.GetSystemMetrics(0),
            self._user32.GetSystemMetrics(1),
        )

    def move_mouse(self, abs_x: int, abs_y: int) -> None:
        self._user32.SetCursorPos(abs_x, abs_y)

    def mouse_button(self, button: str, down: bool) -> None:
        flags = {
            ("left", True): 0x0002,
            ("left", False): 0x0004,
            ("right", True): 0x0008,
            ("right", False): 0x0010,
            ("middle", True): 0x0020,
            ("middle", False): 0x0040,
        }
        flag = flags.get((button.lower(), down))
        if flag is not None:
            self._user32.mouse_event(flag, 0, 0, 0, 0)

    def mouse_scroll(self, delta_y: int) -> None:
        self._user32.mouse_event(0x0800, 0, 0, delta_y, 0)

    def key_event(self, vk_code: int, down: bool) -> None:
        flag = 0 if down else 0x0002
        self._user32.keybd_event(vk_code, 0, flag, 0)

    def type_text(self, text: str) -> None:
        for ch in text:
            vk = self._user32.VkKeyScanW(ord(ch))
            if vk == -1:
                continue
            code = vk & 0xFF
            shift = bool(vk & 0x0100)
            if shift:
                self.key_event(VK_MAP["shift"], True)
            self.key_event(code, True)
            self.key_event(code, False)
            if shift:
                self.key_event(VK_MAP["shift"], False)

    def lock_session(self) -> None:
        self._user32.LockWorkStation()


class InputController:
    """Translates normalized Android InputEvents into desktop actions."""

    def __init__(self, backend: InputBackend | None = None) -> None:
        self.backend = backend or WindowsInputBackend()
        self.zoom_scale: float = 1.0

    def _to_pixels(self, x: float, y: float) -> tuple[int, int]:
        w, h = self.backend.screen_size()
        px = max(0, min(w - 1, int(round(x * (w - 1)))))
        py = max(0, min(h - 1, int(round(y * (h - 1)))))
        return px, py

    def handle_event(self, event: InputEvent) -> dict[str, object]:
        """Apply an InputEvent and return a summary of what was executed."""
        et = event.event_type
        if et == InputEventType.POINTER_MOVE and event.x is not None and event.y is not None:
            px, py = self._to_pixels(event.x, event.y)
            self.backend.move_mouse(px, py)
            return {"moved": [px, py]}

        if et == InputEventType.MOUSE_DOWN:
            if event.x is not None and event.y is not None:
                px, py = self._to_pixels(event.x, event.y)
                self.backend.move_mouse(px, py)
            self.backend.mouse_button(event.button, True)
            return {"mouse_down": event.button}

        if et == InputEventType.MOUSE_UP:
            if event.x is not None and event.y is not None:
                px, py = self._to_pixels(event.x, event.y)
                self.backend.move_mouse(px, py)
            self.backend.mouse_button(event.button, False)
            return {"mouse_up": event.button}

        if et == InputEventType.MOUSE_CLICK:
            if event.x is not None and event.y is not None:
                px, py = self._to_pixels(event.x, event.y)
                self.backend.move_mouse(px, py)
            self.backend.mouse_button(event.button, True)
            self.backend.mouse_button(event.button, False)
            return {"clicked": event.button}

        if et == InputEventType.MOUSE_SCROLL:
            self.backend.mouse_scroll(event.delta_y)
            return {"scrolled": event.delta_y}

        if et == InputEventType.KEY_DOWN and event.key:
            vk = VK_MAP.get(event.key.lower())
            if vk is None and len(event.key) == 1:
                vk = ord(event.key.upper())
            if vk is not None:
                self.backend.key_event(vk, True)
            return {"key_down": event.key}

        if et == InputEventType.KEY_UP and event.key:
            vk = VK_MAP.get(event.key.lower())
            if vk is None and len(event.key) == 1:
                vk = ord(event.key.upper())
            if vk is not None:
                self.backend.key_event(vk, False)
            return {"key_up": event.key}

        if et == InputEventType.KEY_TEXT and event.text:
            self.backend.type_text(event.text)
            return {"typed_chars": len(event.text)}

        if et == InputEventType.ZOOM and event.zoom_scale is not None:
            self.zoom_scale = event.zoom_scale
            return {"zoom_scale": self.zoom_scale}

        if et == InputEventType.SESSION_LOCK:
            self.backend.lock_session()
            return {"session_locked": True}

        return {"ignored": et.value}
