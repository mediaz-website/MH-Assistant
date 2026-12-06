"""Desktop screen capture with adaptive quality, multi-monitor, and background throttle (Phase 3)."""

import contextlib
import ctypes
import io
import os
import time
from typing import Any, Protocol

import mss
from PIL import Image, ImageDraw, ImageGrab

from mh_protocol import ScreenFrameMeta, StreamQualityProfile


class CaptureBackend(Protocol):
    """Abstraction over desktop screen capture for testability and fallback."""

    def list_monitors(self) -> list[dict[str, Any]]: ...
    def grab_monitor(self, monitor_index: int) -> tuple[int, Image.Image]: ...


@contextlib.contextmanager
def _active_input_desktop():
    """Attach current worker thread to the active Windows input desktop (handles Lock/Unlock & background launch)."""
    if os.name != "nt":
        yield
        return
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    prev_desk = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
    hdesk = user32.OpenInputDesktop(0, False, 0x01FF)
    if hdesk:
        try:
            user32.SetThreadDesktop(hdesk)
            yield
        finally:
            if prev_desk:
                user32.SetThreadDesktop(prev_desk)
            user32.CloseDesktop(hdesk)
    else:
        yield


class MssCaptureBackend:
    """Windows desktop capture using mss.MSS with active-desktop binding and ImageGrab fallback."""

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

    def grab_monitor(self, monitor_index: int) -> tuple[int, Image.Image]:
        with _active_input_desktop():
            try:
                with mss.MSS() as sct:
                    monitors = sct.monitors
                    idx = monitor_index if monitor_index < len(monitors) else 1
                    mon = monitors[idx]
                    raw = sct.grab(mon)
                    return idx, Image.frombytes("RGB", raw.size, raw.rgb)
            except Exception:
                try:
                    img = ImageGrab.grab(all_screens=False)
                    return 1, img.convert("RGB")
                except Exception:
                    # Fallback status frame only when Windows is locked, on UAC, or display is asleep
                    placeholder = Image.new("RGB", (1280, 720), color=(14, 14, 16))
                    draw = ImageDraw.Draw(placeholder)
                    draw.text(
                        (340, 330),
                        "Windows screen locked or display asleep.\nUnlock PC to view live desktop.",
                        fill=(235, 235, 240),
                    )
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
        img.save(buf, format="JPEG", quality=self.profile.jpeg_quality, optimize=True)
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
