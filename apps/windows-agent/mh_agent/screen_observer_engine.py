"""Permission-controlled, low-resource Visual Observation Engine for ScreenObserverAgent.

Uses native Windows APIs (ctypes + psutil), in-memory mss/Pillow capture, and
WinRT Windows.Media.Ocr (with Win32 UI-tree text fallback). Never executes
mouse/keyboard actions, never bypasses UAC/secure desktops, and never persists
screenshots to disk unless explicitly approved.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import io
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import psutil
except Exception:  # pragma: no cover
    psutil = None  # type: ignore[assignment]

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None  # type: ignore[assignment]

try:
    import mss
except Exception:  # pragma: no cover
    mss = None  # type: ignore[assignment]


_SECURE_PROCESS_NAMES = frozenset({
    "consent.exe",
    "credentialuibroker.exe",
    "lockapp.exe",
    "logonui.exe",
    "winlogon.exe",
})

_ERROR_KEYWORDS = (
    "error",
    "failed",
    "exception",
    "not responding",
    "cannot find",
    "access denied",
    "unhandled",
    "crash",
    "fatal",
    "invalid",
)

_WARNING_KEYWORDS = (
    "warning",
    "alert",
    "caution",
    "unsaved",
    "confirm",
    "attention",
)

_SECRET_PATTERN = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|token|bearer)\s*[:=]\s*([^\s,;]+)"
)

_ES_PASSWORD = 0x0020
_GWL_STYLE = -16


def mask_sensitive_text(text: str) -> str:
    """Redact potential passwords, API keys, and tokens from observed text."""
    if not text:
        return ""
    return _SECRET_PATTERN.sub(r"\1=***MASKED***", text)


@dataclass
class ObservationPolicy:
    """Privacy, security, and performance controls for screen observation."""

    enabled: bool = False  # Permission OFF by default
    capture_screenshots: bool = True
    enable_ocr: bool = True
    enable_ui_elements: bool = True
    persist_screenshots: bool = False  # In-memory only unless explicitly approved
    min_interval_sec: float = 0.8  # Low-spec PC throttle
    max_width: int = 960
    retention_limit: int = 10


@dataclass
class WindowInfo:
    hwnd: int = 0
    title: str = ""
    app_name: str = ""
    process_name: str = ""
    pid: int = 0
    class_name: str = ""
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    is_secure_desktop: bool = False
    is_uac: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "hwnd": self.hwnd,
            "title": self.title,
            "app_name": self.app_name,
            "process_name": self.process_name,
            "pid": self.pid,
            "class_name": self.class_name,
            "rect": list(self.rect),
            "is_secure_desktop": self.is_secure_desktop,
            "is_uac": self.is_uac,
        }


@dataclass
class UIElementInfo:
    control_class: str
    text: str
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    is_button: bool = False
    is_input: bool = False
    is_password: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "control_class": self.control_class,
            "text": self.text,
            "rect": list(self.rect),
            "is_button": self.is_button,
            "is_input": self.is_input,
            "is_password": self.is_password,
        }


@dataclass
class ObservationSnapshot:
    observation_id: str
    timestamp: float
    active_window: WindowInfo
    ui_elements: list[UIElementInfo] = field(default_factory=list)
    visible_text: str = ""
    detected_errors: list[dict[str, Any]] = field(default_factory=list)
    screen_state: str = "normal"
    image_fingerprint: tuple[int, ...] = ()
    screenshot_bytes_len: int = 0
    ocr_source: str = "none"
    confidence: float = 0.0
    privacy_masked: bool = True
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "timestamp": self.timestamp,
            "active_window": self.active_window.to_dict(),
            "ui_elements": [el.to_dict() for el in self.ui_elements[:30]],
            "visible_text": self.visible_text[:2000],
            "detected_errors": list(self.detected_errors),
            "screen_state": self.screen_state,
            "screenshot_bytes_len": self.screenshot_bytes_len,
            "ocr_source": self.ocr_source,
            "confidence": self.confidence,
            "privacy_masked": self.privacy_masked,
            "error": self.error,
        }


class ScreenObserverEngine:
    """Read-only visual observation engine optimized for low-spec Windows PCs."""

    def __init__(self, policy: ObservationPolicy | None = None) -> None:
        self.policy = policy or ObservationPolicy()
        self._lock = threading.Lock()
        self._last_obs_time: float = 0.0
        self._last_snapshot: ObservationSnapshot | None = None
        self._history: list[ObservationSnapshot] = []
        self._permission_reason: str = "disabled_by_default"

    def set_permission(self, enabled: bool, *, reason: str = "user_toggle") -> None:
        with self._lock:
            self.policy.enabled = bool(enabled)
            self._permission_reason = str(reason or "user_toggle")

    def is_permitted(self) -> bool:
        return bool(self.policy.enabled)

    def get_status(self) -> dict[str, Any]:
        last = self._last_snapshot
        return {
            "enabled": self.policy.enabled,
            "permission_reason": self._permission_reason,
            "persist_screenshots": self.policy.persist_screenshots,
            "min_interval_sec": self.policy.min_interval_sec,
            "history_count": len(self._history),
            "active_app": last.active_window.app_name if last else "",
            "active_window": last.active_window.title if last else "",
            "screen_state": last.screen_state if last else ("idle" if self.policy.enabled else "permission_off"),
        }

    def detect_active_window(self) -> WindowInfo:
        """Detect foreground active window using Win32 ctypes + psutil."""
        if sys.platform != "win32":
            return WindowInfo(title="non-windows", app_name="unsupported", class_name="non-win32")

        user32 = ctypes.windll.user32
        hwnd = int(user32.GetForegroundWindow() or 0)
        if not hwnd:
            return WindowInfo(is_secure_desktop=False, title="", app_name="Desktop")

        length = int(user32.GetWindowTextLengthW(hwnd) or 0)
        buf = ctypes.create_unicode_buffer(max(1, length + 2))
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()

        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 255)
        class_name = cls_buf.value.strip()

        pid_val = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
        pid = int(pid_val.value or 0)

        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        win_rect = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))

        proc_name = ""
        if pid and psutil is not None:
            try:
                proc_name = psutil.Process(pid).name() or ""
            except Exception:
                proc_name = ""

        proc_low = proc_name.lower()
        is_uac = proc_low in {"consent.exe", "credentialuibroker.exe"}
        is_secure = proc_low in _SECURE_PROCESS_NAMES or "secure desktop" in title.lower()
        app_name = self._friendly_app_name(proc_name, title)

        return WindowInfo(
            hwnd=hwnd,
            title=mask_sensitive_text(title),
            app_name=app_name,
            process_name=proc_name,
            pid=pid,
            class_name=class_name,
            rect=win_rect,
            is_secure_desktop=is_secure,
            is_uac=is_uac,
        )

    @staticmethod
    def _friendly_app_name(proc_name: str, title: str) -> str:
        pl = (proc_name or "").lower()
        if "chrome" in pl:
            return "Google Chrome"
        if "msedge" in pl:
            return "Microsoft Edge"
        if "notepad" in pl:
            return "Notepad"
        if "code" in pl:
            return "VS Code"
        if "explorer" in pl:
            return "File Explorer"
        if "excel" in pl:
            return "Microsoft Excel"
        if "winword" in pl:
            return "Microsoft Word"
        if "powerpnt" in pl:
            return "Microsoft PowerPoint"
        if "python" in pl:
            return "Python"
        if proc_name:
            return Path(proc_name).stem
        if title:
            return title.split(" - ")[-1][:40]
        return "Desktop"

    def detect_ui_elements(self, hwnd: int) -> list[UIElementInfo]:
        """Inspect child UI controls via Win32 EnumChildWindows (masks password fields)."""
        if sys.platform != "win32" or not hwnd or not self.policy.enable_ui_elements:
            return []

        user32 = ctypes.windll.user32
        elements: list[UIElementInfo] = []

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

        def _enum_cb(child_hwnd: int, _lparam: int) -> bool:
            if len(elements) >= 60:
                return False
            try:
                if not user32.IsWindowVisible(child_hwnd):
                    return True
                cls_buf = ctypes.create_unicode_buffer(128)
                user32.GetClassNameW(child_hwnd, cls_buf, 127)
                cls_name = cls_buf.value.strip()

                style = int(user32.GetWindowLongW(child_hwnd, _GWL_STYLE) or 0)
                cls_low = cls_name.lower()
                is_input = any(k in cls_low for k in ("edit", "richedit", "textbox"))
                is_button = "button" in cls_low
                is_password = bool(is_input and (style & _ES_PASSWORD))

                txt = ""
                if is_password:
                    txt = "***MASKED***"
                else:
                    # Use WM_GETTEXT (0x000D) bounded via SendMessageTimeoutW (0x0002 = SMTO_ABORTIFHUNG)
                    text_buf = ctypes.create_unicode_buffer(512)
                    res = wintypes.DWORD(0)
                    user32.SendMessageTimeoutW(
                        child_hwnd,
                        0x000D,
                        511,
                        ctypes.cast(text_buf, wintypes.LPARAM),
                        0x0002,
                        120,
                        ctypes.byref(res),
                    )
                    txt = mask_sensitive_text(text_buf.value.strip())

                rect = wintypes.RECT()
                user32.GetWindowRect(child_hwnd, ctypes.byref(rect))
                if txt or is_button or is_input:
                    elements.append(
                        UIElementInfo(
                            control_class=cls_name,
                            text=txt[:400],
                            rect=(int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)),
                            is_button=is_button,
                            is_input=is_input,
                            is_password=is_password,
                        )
                    )
            except Exception:
                pass
            return True

        try:
            user32.EnumChildWindows(hwnd, WNDENUMPROC(_enum_cb), 0)
        except Exception:
            pass
        return elements

    def capture_screen_memory(self) -> tuple[Any | None, int]:
        """Capture current primary screen in memory (never writes to disk unless approved)."""
        if not self.policy.enabled or not self.policy.capture_screenshots:
            return None, 0
        if mss is None or Image is None:
            return None, 0
        try:
            with mss.mss() as sct:
                mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                raw = sct.grab(mon)
                img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
                if img.width > self.policy.max_width:
                    ratio = self.policy.max_width / float(img.width)
                    img = img.resize((self.policy.max_width, max(1, int(img.height * ratio))))
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=55, optimize=False)
                return img, len(buf.getvalue())
        except Exception:
            return None, 0

    def compute_fingerprint(self, img: Any | None) -> tuple[int, ...]:
        """Fast 8x8 grayscale luminance fingerprint (zero numpy/cv2 overhead)."""
        if img is None or Image is None:
            return ()
        try:
            small = img.convert("L").resize((8, 8))
            return tuple(int(v) for v in small.getdata())
        except Exception:
            return ()

    @staticmethod
    def fingerprint_diff(fp_a: tuple[int, ...], fp_b: tuple[int, ...]) -> float:
        """Normalized visual change score in [0.0, 1.0]."""
        if not fp_a or not fp_b or len(fp_a) != len(fp_b):
            return 0.0
        total = sum(abs(a - b) for a, b in zip(fp_a, fp_b))
        return round(total / (255.0 * len(fp_a)), 4)

    def _run_windows_ocr(self, img: Any) -> str:
        """Lightweight WinRT Windows.Media.Ocr via PowerShell using a short-lived temp file."""
        if sys.platform != "win32" or img is None:
            return ""
        tmp_path: Path | None = None
        try:
            fd, name = tempfile.mkstemp(prefix="mh_obs_", suffix=".png")
            os.close(fd)
            tmp_path = Path(name)
            img.save(tmp_path, format="PNG")
            ps_script = (
                "$ErrorActionPreference='Stop';"
                "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
                "$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime];"
                "$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime];"
                "$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime];"
                "function Await($op,$type){"
                "$m=([System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation*'})[0];"
                "$t=$m.MakeGenericMethod($type).Invoke($null,@($op));$t.Wait();return $t.Result}"
                f"$file=Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{str(tmp_path)}')) ([Windows.Storage.StorageFile]);"
                "$stream=Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]);"
                "$dec=Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder]);"
                "$bmp=Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]);"
                "$eng=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages();"
                "if($null -eq $eng){''}else{$res=Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult]);$res.Text}"
            )
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=8,
            )
            if proc.returncode == 0:
                return mask_sensitive_text(proc.stdout.strip())
        except Exception:
            return ""
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
        return ""

    def extract_visible_text(
        self,
        img: Any | None,
        ui_elements: list[UIElementInfo],
    ) -> tuple[str, str]:
        """Extract visible text via UI tree + optional Windows OCR (masks sensitive fields)."""
        if not self.policy.enable_ocr:
            return "", "disabled"
        ui_texts = [el.text for el in ui_elements if el.text and el.text != "***MASKED***"]
        combined_ui = "\n".join(ui_texts).strip()
        ocr_text = self._run_windows_ocr(img) if img is not None else ""
        if ocr_text and combined_ui:
            return mask_sensitive_text(f"{combined_ui}\n{ocr_text}")[:2000], "windows_ocr+ui_tree"
        if ocr_text:
            return mask_sensitive_text(ocr_text)[:2000], "windows_ocr"
        if combined_ui:
            return mask_sensitive_text(combined_ui)[:2000], "ui_tree_fallback"
        return "", "none"

    @staticmethod
    def detect_errors(
        win: WindowInfo,
        ui_elements: list[UIElementInfo],
        visible_text: str,
    ) -> list[dict[str, Any]]:
        """Detect real error popups, warning dialogs, and Win32 #32770 message boxes."""
        findings: list[dict[str, Any]] = []
        is_dialog = win.class_name == "#32770" or "dialog" in win.class_name.lower()
        haystack = " ".join(
            [win.title, visible_text] + [el.text for el in ui_elements if not el.is_password]
        ).lower()

        matched_err = [kw for kw in _ERROR_KEYWORDS if kw in haystack]
        matched_warn = [kw for kw in _WARNING_KEYWORDS if kw in haystack]

        if is_dialog and matched_err:
            findings.append({
                "severity": "error",
                "dialog_class": win.class_name,
                "title": win.title,
                "keywords": matched_err[:5],
                "message": visible_text[:280] or win.title,
            })
        elif is_dialog and matched_warn:
            findings.append({
                "severity": "warning",
                "dialog_class": win.class_name,
                "title": win.title,
                "keywords": matched_warn[:5],
                "message": visible_text[:280] or win.title,
            })
        elif is_dialog:
            findings.append({
                "severity": "info",
                "dialog_class": win.class_name,
                "title": win.title,
                "keywords": [],
                "message": visible_text[:280] or win.title,
            })
        return findings

    def observe(
        self,
        *,
        expected_app: str = "",
        expected_text: str = "",
        force: bool = False,
        run_ocr: bool | None = None,
    ) -> ObservationSnapshot:
        """Capture one permission-controlled, privacy-safe visual observation snapshot."""
        now = time.time()
        obs_id = f"obs-{uuid.uuid4().hex[:8]}"

        if not self.policy.enabled:
            return ObservationSnapshot(
                observation_id=obs_id,
                timestamp=now,
                active_window=WindowInfo(),
                screen_state="permission_denied",
                ocr_source="disabled",
                confidence=0.0,
                error="Screen observation permission is OFF.",
            )

        with self._lock:
            if (
                not force
                and self._last_snapshot is not None
                and (now - self._last_obs_time) < self.policy.min_interval_sec
            ):
                return self._last_snapshot

        win = self.detect_active_window()
        if win.is_secure_desktop or win.is_uac:
            snap = ObservationSnapshot(
                observation_id=obs_id,
                timestamp=now,
                active_window=win,
                screen_state="secure_blocked",
                ocr_source="blocked",
                confidence=1.0,
                error="Secure Windows/UAC screen detected — observation blocked for security.",
            )
            self._store_snapshot(snap)
            return snap

        ui_elements = self.detect_ui_elements(win.hwnd)
        img, img_bytes_len = self.capture_screen_memory()
        fp = self.compute_fingerprint(img)

        want_ocr = self.policy.enable_ocr if run_ocr is None else bool(run_ocr)
        if want_ocr:
            visible_text, ocr_source = self.extract_visible_text(img, ui_elements)
        else:
            ui_texts = [el.text for el in ui_elements if el.text and el.text != "***MASKED***"]
            visible_text = mask_sensitive_text("\n".join(ui_texts))[:2000]
            ocr_source = "ui_tree_fast" if visible_text else "disabled"

        errors = self.detect_errors(win, ui_elements, visible_text)
        if any(e.get("severity") == "error" for e in errors):
            state = "error_dialog"
        elif any(e.get("severity") == "warning" for e in errors):
            state = "warning_dialog"
        elif win.title or win.app_name:
            state = "app_open"
        else:
            state = "idle"

        confidence = 0.5
        if win.title:
            confidence += 0.2
        if ui_elements:
            confidence += 0.15
        if img is not None:
            confidence += 0.15
        confidence = round(min(1.0, confidence), 2)

        snap = ObservationSnapshot(
            observation_id=obs_id,
            timestamp=now,
            active_window=win,
            ui_elements=ui_elements,
            visible_text=visible_text,
            detected_errors=errors,
            screen_state=state,
            image_fingerprint=fp,
            screenshot_bytes_len=img_bytes_len,
            ocr_source=ocr_source,
            confidence=confidence,
        )
        self._store_snapshot(snap)
        return snap

    def _store_snapshot(self, snap: ObservationSnapshot) -> None:
        with self._lock:
            self._last_snapshot = snap
            self._last_obs_time = snap.timestamp
            self._history.append(snap)
            if len(self._history) > self.policy.retention_limit:
                self._history = self._history[-self.policy.retention_limit :]

    def compare_snapshots(
        self,
        before: ObservationSnapshot | None,
        after: ObservationSnapshot,
        *,
        expected_app: str = "",
        expected_text: str = "",
    ) -> dict[str, Any]:
        """Compare before/after snapshots against expected app & visible text."""
        visual_change = (
            self.fingerprint_diff(before.image_fingerprint, after.image_fingerprint)
            if before is not None
            else 0.0
        )
        window_changed = (
            (before.active_window.hwnd != after.active_window.hwnd or before.active_window.title != after.active_window.title)
            if before is not None
            else True
        )

        exp_app_low = (expected_app or "").strip().lower()
        actual_app_hay = f"{after.active_window.app_name} {after.active_window.process_name} {after.active_window.title}".lower()
        app_matched = (exp_app_low in actual_app_hay) if exp_app_low else True

        exp_txt_low = (expected_text or "").strip().lower()
        text_matched = (exp_txt_low in after.visible_text.lower()) if exp_txt_low else True

        has_error = any(e.get("severity") == "error" for e in after.detected_errors)
        verified = bool(
            after.screen_state not in {"permission_denied", "secure_blocked"}
            and app_matched
            and text_matched
            and not has_error
        )

        if after.screen_state == "permission_denied":
            rec = "Enable screen observation permission before verifying."
        elif after.screen_state == "secure_blocked":
            rec = "Pause automation — secure/UAC dialog requires direct user action."
        elif has_error:
            rec = "Inspect error dialog and invoke RecoveryAgent or retry safely."
        elif exp_app_low and not app_matched:
            rec = f"Expected '{expected_app}' is not active; relaunch or bring window to foreground."
        elif exp_txt_low and not text_matched:
            rec = f"Expected text '{expected_text[:40]}' not visible; re-focus input or retry typing."
        else:
            rec = "Proceed to QAAgent final verification."

        return {
            "verified": verified,
            "visual_change_score": visual_change,
            "window_changed": window_changed,
            "expected_app": expected_app,
            "actual_app": after.active_window.app_name,
            "app_matched": app_matched,
            "expected_text": expected_text,
            "text_matched": text_matched,
            "new_errors": list(after.detected_errors),
            "recommended_next_action": rec,
        }

    def format_feedback(
        self,
        snap: ObservationSnapshot,
        *,
        expected_app: str = "",
        expected_text: str = "",
        before: ObservationSnapshot | None = None,
    ) -> dict[str, Any]:
        """Build the exact structured feedback payload for ComputerOperatorAgent & QAAgent."""
        comparison = self.compare_snapshots(
            before,
            snap,
            expected_app=expected_app,
            expected_text=expected_text,
        )
        return {
            "observation_id": snap.observation_id,
            "active_application": snap.active_window.app_name,
            "current_window": snap.active_window.title,
            "detected_ui_elements": [el.to_dict() for el in snap.ui_elements[:20]],
            "current_screen_state": snap.screen_state,
            "detected_errors": list(snap.detected_errors),
            "expected_vs_actual": {
                "expected_app": expected_app,
                "actual_app": snap.active_window.app_name,
                "app_matched": comparison["app_matched"],
                "expected_text": expected_text,
                "text_matched": comparison["text_matched"],
                "visual_change_score": comparison["visual_change_score"],
                "window_changed": comparison["window_changed"],
                "verified": comparison["verified"],
            },
            "recommended_next_action": comparison["recommended_next_action"],
            "observation_timestamp": snap.timestamp,
            "confidence_score": snap.confidence,
            "visible_text": snap.visible_text[:1500],
            "ocr_source": snap.ocr_source,
            "privacy_masked": snap.privacy_masked,
            "error": snap.error,
        }
