"""Desktop screen capture with adaptive quality, multi-monitor, and background throttle (Phase 3)."""

import contextlib
import ctypes
from ctypes import wintypes
import io
import os
import threading
import time
from typing import Any, Protocol

import mss
from PIL import Image, ImageDraw, ImageGrab

from mh_protocol import ScreenFrameMeta, StreamQualityProfile


class CaptureBackend(Protocol):
    """Abstraction over desktop screen capture for testability and fallback."""

    def list_monitors(self) -> list[dict[str, Any]]: ...
    def grab_monitor(self, monitor_index: int) -> tuple[int, Image.Image]: ...


_LAST_DESKTOP_ACCESS_DENIED = False


def _wake_display() -> None:
    """Wake the Windows display from sleep/standby (e.g. after AC power-on or Wake-on-LAN)."""
    if os.name != "nt":
        return
    try:
        kernel32 = ctypes.windll.kernel32
        user32 = ctypes.windll.user32
        # ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
        kernel32.SetThreadExecutionState(0x80000003)
        # WM_SYSCOMMAND (0x0112), SC_MONITORPOWER (0xF170), -1 = Power On
        user32.SendMessageTimeoutW(0xFFFF, 0x0112, 0xF170, -1, 0x0002, 250, None)
        # 0-delta mouse move wakes display without moving cursor
        user32.mouse_event(0x0001, 0, 0, 0, 0)
    except Exception:
        pass


@contextlib.contextmanager
def _active_input_desktop():
    """Attach current worker thread to the active Windows input desktop (handles Lock/Unlock & background launch)."""
    global _LAST_DESKTOP_ACCESS_DENIED
    if os.name != "nt":
        yield
        return
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    kernel32.GetLastError.restype = wintypes.DWORD
    user32.GetThreadDesktop.argtypes = [wintypes.DWORD]
    user32.GetThreadDesktop.restype = wintypes.HANDLE
    user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user32.OpenInputDesktop.restype = wintypes.HANDLE
    user32.OpenDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user32.OpenDesktopW.restype = wintypes.HANDLE
    user32.SetThreadDesktop.argtypes = [wintypes.HANDLE]
    user32.SetThreadDesktop.restype = wintypes.BOOL
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    user32.CloseDesktop.restype = wintypes.BOOL

    prev_desk = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
    hdesk = user32.OpenInputDesktop(0, False, 0x01FF)
    if not hdesk:
        err = kernel32.GetLastError()
        # Retry with minimal read/switch rights
        hdesk = user32.OpenInputDesktop(0, False, 0x0101)
        if not hdesk:
            hdesk = user32.OpenDesktopW("Winlogon", 0, False, 0x01FF)
        if not hdesk and err == 5:
            _LAST_DESKTOP_ACCESS_DENIED = True
    if hdesk:
        _LAST_DESKTOP_ACCESS_DENIED = False
        switched = bool(user32.SetThreadDesktop(hdesk))
        try:
            yield switched
        finally:
            if switched and prev_desk:
                user32.SetThreadDesktop(prev_desk)
            user32.CloseDesktop(hdesk)
    else:
        yield False


class MssCaptureBackend:
    """Windows desktop capture using thread-local mss.MSS with active-desktop fallback."""

    def __init__(self) -> None:
        self._tls = threading.local()

    def _get_sct(self) -> mss.mss:
        sct = getattr(self._tls, "sct", None)
        if sct is None:
            sct = mss.MSS()
            self._tls.sct = sct
        return sct

    def list_monitors(self) -> list[dict[str, Any]]:
        with _active_input_desktop(), mss.MSS() as sct:
            return [
                {
                    "index": idx,
                    "left": mon["left"],
                    "top": mon["top"],
                    "width": mon["width"],
                    "height": mon["height"],
                }
                for idx, mon in enumerate(sct.monitors[1:], start=1)
            ]

    def _grab_once(self, monitor_index: int) -> tuple[int, Image.Image]:
        # Fast path: reuse thread-local MSS without Win32 SetThreadDesktop overhead
        try:
            sct = self._get_sct()
            monitors = sct.monitors
            idx = monitor_index if monitor_index < len(monitors) else 1
            mon = monitors[idx]
            raw = sct.grab(mon)
            return idx, Image.frombytes("RGB", raw.size, raw.rgb)
        except Exception:
            self._tls.sct = None
        # Fallback path: attach to active input desktop (handles UAC / Lock screen)
        with _active_input_desktop():
            try:
                with mss.MSS() as sct:
                    monitors = sct.monitors
                    idx = monitor_index if monitor_index < len(monitors) else 1
                    mon = monitors[idx]
                    raw = sct.grab(mon)
                    return idx, Image.frombytes("RGB", raw.size, raw.rgb)
            except Exception:
                img = ImageGrab.grab(all_screens=False)
                return 1, img.convert("RGB")

    def grab_monitor(self, monitor_index: int) -> tuple[int, Image.Image]:
        try:
            return self._grab_once(monitor_index)
        except Exception:
            # Wake display (AC / WoL) and retry on a fresh thread so SetThreadDesktop
            # cannot fail with ERROR_BUSY from reused ThreadPoolExecutor GDI state.
            _wake_display()
            result: list[tuple[int, Image.Image]] = []

            def _fresh_thread_grab() -> None:
                try:
                    result.append(self._grab_once(monitor_index))
                except Exception:
                    pass

            t = threading.Thread(target=_fresh_thread_grab, daemon=True)
            t.start()
            t.join(timeout=2.5)
            if result:
                return result[0]

            placeholder = Image.new("RGB", (1280, 720), color=(14, 14, 16))
            draw = ImageDraw.Draw(placeholder)
            if _LAST_DESKTOP_ACCESS_DENIED:
                msg = (
                    "Windows Lock Screen active (Pre-Login Service required).\n"
                    "Open MH-Assistant on PC and allow Admin Pre-Login Service\n"
                    "to view & unlock the lock screen remotely."
                )
            else:
                msg = (
                    "Windows screen locked or display asleep.\n"
                    "Unlock PC to view live desktop."
                )
            draw.text((280, 320), msg, fill=(235, 235, 240))
            return 1, placeholder


class ScreenCaptureManager:
    """Captures Windows desktop frames with adaptive resolution, FPS, and quality."""

    def __init__(
        self,
        profile: StreamQualityProfile | None = None,
        backend: CaptureBackend | None = None,
    ) -> None:
        self.profile = profile or StreamQualityProfile()
        self.backend: CaptureBackend = backend or MssCaptureBackend()
        self._frame_counter = 0
        self._backgrounded = False

    def list_monitors(self) -> list[dict[str, Any]]:
        """Return available monitors (1-indexed, excluding virtual all-in-one at index 0)."""
        return self.backend.list_monitors()

    def set_backgrounded(self, backgrounded: bool) -> None:
        """Pause or throttle stream when the client app is backgrounded."""
        self._backgrounded = backgrounded
        self.profile.paused = backgrounded

    def adapt_to_network(self, rtt_ms: float, packet_loss: float = 0.0) -> StreamQualityProfile:
        """Adjust resolution, FPS, and JPEG quality based on network conditions."""
        if self._backgrounded:
            self.profile.paused = True
            return self.profile

        self.profile.paused = False
        if rtt_ms > 400 or packet_loss > 0.08:
            self.profile.width = 854
            self.profile.height = 480
            self.profile.fps = 10
            self.profile.jpeg_quality = 45
        elif rtt_ms > 200 or packet_loss > 0.03:
            self.profile.width = 1280
            self.profile.height = 720
            self.profile.fps = 15
            self.profile.jpeg_quality = 60
        else:
            self.profile.width = 1920
            self.profile.height = 1080
            self.profile.fps = 30
            self.profile.jpeg_quality = 75
        return self.profile

    def capture_frame(self) -> tuple[ScreenFrameMeta, bytes] | None:
        """Capture a single scaled JPEG frame from the selected monitor."""
        if self.profile.paused:
            return None

        idx, img = self.backend.grab_monitor(self.profile.monitor_index)

        orig_w, orig_h = img.size
        target_size = (self.profile.width, self.profile.height)
        if img.size != target_size:
            img = img.resize(target_size, Image.Resampling.BILINEAR)

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=min(60, self.profile.jpeg_quality), optimize=False)
        payload = buf.getvalue()

        self._frame_counter += 1
        meta = ScreenFrameMeta(
            frame_id=self._frame_counter,
            monitor_index=idx,
            width=img.width,
            height=img.height,
            original_width=orig_w,
            original_height=orig_h,
            format="jpeg",
            byte_length=len(payload),
            captured_at_ms=int(time.time() * 1000),
        )
        return meta, payload
