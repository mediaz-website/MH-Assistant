"""Windows input injection (mouse, keyboard, scroll, zoom, session lock) (Phase 3)."""

import ctypes
from ctypes import wintypes
from typing import Protocol

from mh_protocol import InputEvent, InputEventType
from .screen_capture import _active_input_desktop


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


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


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
        w, h = self.screen_size()
        norm_x = max(0, min(65535, int(round(abs_x * 65535 / max(1, w - 1)))))
        norm_y = max(0, min(65535, int(round(abs_y * 65535 / max(1, h - 1)))))
        with _active_input_desktop():
            inp = _INPUT(
                type=0,
                union=_INPUT_UNION(
                    mi=_MOUSEINPUT(
                        dx=norm_x,
                        dy=norm_y,
                        mouseData=0,
                        dwFlags=0x0001 | 0x8000,  # MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE
                        time=0,
                        dwExtraInfo=0,
                    )
                ),
            )
            self._user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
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
            with _active_input_desktop():
                inp = _INPUT(
                    type=0,
                    union=_INPUT_UNION(
                        mi=_MOUSEINPUT(
                            dx=0, dy=0, mouseData=0, dwFlags=flag, time=0, dwExtraInfo=0
                        )
                    ),
                )
                self._user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))

    def mouse_scroll(self, delta_y: int) -> None:
        with _active_input_desktop():
            inp = _INPUT(
                type=0,
                union=_INPUT_UNION(
                    mi=_MOUSEINPUT(
                        dx=0,
                        dy=0,
                        mouseData=delta_y & 0xFFFFFFFF,
                        dwFlags=0x0800,
                        time=0,
                        dwExtraInfo=0,
                    )
                ),
            )
            self._user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))

    def key_event(self, vk_code: int, down: bool) -> None:
        flag = 0 if down else 0x0002
        with _active_input_desktop():
            inp = _INPUT(
                type=1,
                union=_INPUT_UNION(
                    ki=_KEYBDINPUT(
                        wVk=vk_code, wScan=0, dwFlags=flag, time=0, dwExtraInfo=0
                    )
                ),
            )
            self._user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))

    def _send_unicode_char(self, ch: str) -> None:
        code = ord(ch)
        down = _INPUT(
            type=1,
            union=_INPUT_UNION(
                ki=_KEYBDINPUT(wVk=0, wScan=code, dwFlags=0x0004, time=0, dwExtraInfo=0)
            ),
        )
        up = _INPUT(
            type=1,
            union=_INPUT_UNION(
                ki=_KEYBDINPUT(wVk=0, wScan=code, dwFlags=0x0004 | 0x0002, time=0, dwExtraInfo=0)
            ),
        )
        arr = (_INPUT * 2)(down, up)
        self._user32.SendInput(2, ctypes.byref(arr), ctypes.sizeof(_INPUT))

    def type_text(self, text: str) -> None:
        with _active_input_desktop():
            for ch in text:
                if ch == "\n":
                    self._user32.keybd_event(VK_MAP["enter"], 0, 0, 0)
                    self._user32.keybd_event(VK_MAP["enter"], 0, 0x0002, 0)
                elif ch == "\t":
                    self._user32.keybd_event(VK_MAP["tab"], 0, 0, 0)
                    self._user32.keybd_event(VK_MAP["tab"], 0, 0x0002, 0)
                else:
                    self._send_unicode_char(ch)

    def lock_session(self) -> None:
        with _active_input_desktop():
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
