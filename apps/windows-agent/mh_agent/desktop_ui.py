"""Mediazz Hub monochrome 3D-style Desktop UI + Live Host Bridge (PySide6)."""

import asyncio
import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import qrcode
import uvicorn
from PySide6.QtCore import QByteArray, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QSystemTrayIcon,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
import psutil

from .onboarding_ui import (
    FullScreen3DRobotSplash,
    OnboardingWizardDialog,
    load_saved_customer_session,
)
from .customer_platform import AutonomyMode
from .apps_discovery import discover_installed_apps
from .auth_roles import DesktopAccountStore
from .bluetooth_audio import (
    list_windows_bluetooth_devices,
    open_windows_bluetooth_settings,
    toggle_windows_bluetooth_device,
)
from .live_host import (
    DEFAULT_CLOUDFLARE_RELAY,
    build_live_host_app,
    cloudflare_outbound_loop,
    get_lan_ip,
    stream_loop,
)
from .win_service import (
    install_prelogin_service,
    is_prelogin_service_installed,
    is_prelogin_service_running,
    load_prelogin_status,
    save_prelogin_config,
    uninstall_prelogin_service,
)
from .chat_widget import ChatSectionWidget
from .figma_theme import (
    FIGMA_DARK_QSS,
    THEME_LABELS,
    THEME_ORDER,
    get_agent_icon,
    get_short_agent_name,
    get_theme_qss,
    is_light_theme,
)
from .pc_remote_dialog import RemotePcControlDialog
from .robot_widget import Robot3DWidget
from .dashboard_widgets import (
    AIToolsDialog,
    AnimatedCardButton,
    ApprovalCenterDialog,
    BrowserControlDialog,
    CredentialsManagerDialog,
    FileManagerDialog,
    LogsReportDialog,
    MCPServerDialog,
    PairingHistoryDialog,
    SystemHealthDialog,
    TasksAndHistoryDialog,
    attach_logo_pulse,
)


_RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_REG_NAME = "MHComputerAssistant"


def _startup_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    launcher = Path(__file__).resolve().parents[1] / "launch_desktop.py"
    return f'"{sys.executable}" "{launcher}" --minimized'


def is_windows_autostart_enabled() -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, _RUN_REG_NAME)
            return bool(str(val).strip())
    except OSError:
        return False


def set_windows_autostart(enabled: bool) -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _RUN_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(key, _RUN_REG_NAME, 0, winreg.REG_SZ, _startup_command())
            else:
                with contextlib.suppress(FileNotFoundError):
                    winreg.DeleteValue(key, _RUN_REG_NAME)
        return is_windows_autostart_enabled()
    except OSError:
        return False


def _resolve_logo_path() -> Path | None:
    """Locate mh_logo.png (or fallback mh_logo.svg) in source tree and PyInstaller bundle."""
    candidates: list[Path] = []
    for fname in ("mh_logo.png", "mh_logo.svg"):
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            candidates.append(Path(sys._MEIPASS) / "assets" / "brand" / fname)
        here = Path(__file__).resolve()
        candidates.append(here.parents[3] / "assets" / "brand" / fname)
    for p in candidates:
        if p.exists():
            return p
    return None


def _create_tray_icon() -> QIcon:
    logo = _resolve_logo_path()
    if logo is not None and logo.suffix.lower() == ".png":
        return QIcon(str(logo))
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor("#0E0E10"))
    painter = QPainter(pixmap)
    painter.setPen(QColor("#FFFFFF"))
    font = painter.font()
    font.setBold(True)
    font.setPointSize(20)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), int(Qt.AlignmentFlag.AlignCenter), "MH")
    painter.end()
    return QIcon(pixmap)


def _apply_3d_card_shadow(widget: QWidget) -> None:
    """Apply restrained monochrome 3D depth shadow to a card."""
    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(26)
    shadow.setOffset(0, 8)
    shadow.setColor(QColor(0, 0, 0, 170))
    widget.setGraphicsEffect(shadow)


from .config import APP_VERSION

DESKTOP_VERSION = APP_VERSION


def _is_newer_version(remote_ver: str, local_ver: str) -> bool:
    def _parts(v: str) -> tuple[int, ...]:
        out: list[int] = []
        for tok in v.strip().lstrip("vV").split("."):
            digits = "".join(ch for ch in tok if ch.isdigit())
            out.append(int(digits) if digits else 0)
        return tuple(out)
    return _parts(remote_ver) > _parts(local_ver)


class _DesktopUpdateWorker(QThread):
    status_ready = Signal(str, bool)  # message, update_available
    progress_changed = Signal(int)  # 0..100
    install_ready = Signal(str)  # cmd_script_path
    error_occurred = Signal(str)

    def __init__(self, mode: str, base_url: str) -> None:
        super().__init__()
        self.mode = mode
        self.base_url = base_url.strip().rstrip("/")

    def _candidate_urls(self) -> list[str]:
        urls = [self.base_url] if self.base_url else []
        cf = "https://relay.mediazhub.com"
        if cf not in urls:
            urls.insert(0, cf)
        return urls

    def _fetch_version_info(self) -> tuple[str, dict[str, Any]] | None:
        for base in self._candidate_urls():
            try:
                req = urllib.request.Request(f"{base}/api/desktop-version", headers={"User-Agent": f"MH-Assistant/{DESKTOP_VERSION}"})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                if isinstance(data, dict) and data.get("available"):
                    return base, data
            except Exception:
                continue
        return None

    def run(self) -> None:
        try:
            if self.mode == "check":
                found = self._fetch_version_info()
                if not found:
                    self.status_ready.emit(f"Already Updated (v{DESKTOP_VERSION})", False)
                    return
                _base, data = found
                remote_ver = str(data.get("version") or "")
                size_mb = float(data.get("size_bytes") or 0) / (1024 * 1024)
                if remote_ver and _is_newer_version(remote_ver, DESKTOP_VERSION):
                    self.status_ready.emit(
                        f"New Update Available: v{remote_ver} ({size_mb:.1f} MB)", True
                    )
                else:
                    self.status_ready.emit(
                        f"Already Updated (v{DESKTOP_VERSION})", False
                    )
            elif self.mode == "install":
                found = self._fetch_version_info()
                if not found:
                    self.status_ready.emit(f"Already Updated (v{DESKTOP_VERSION})", False)
                    return
                base, data = found
                remote_ver = str(data.get("version") or "")
                if remote_ver and not _is_newer_version(remote_ver, DESKTOP_VERSION):
                    self.status_ready.emit(f"Already Updated (v{DESKTOP_VERSION})", False)
                    return
                dl_url = str(data.get("exe_url") or f"{base}/api/desktop-update.exe")
                tmp_dir = Path(tempfile.gettempdir())
                tmp_exe = tmp_dir / "MH-Assistant-Setup-update.exe"
                req = urllib.request.Request(dl_url, headers={"User-Agent": f"MH-Assistant/{DESKTOP_VERSION}"})
                with urllib.request.urlopen(req, timeout=180) as resp, open(tmp_exe, "wb") as out:
                    total = int(resp.headers.get("Content-Length") or 0)
                    received = 0
                    last_pct = -1
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        out.write(chunk)
                        received += len(chunk)
                        if total > 0:
                            pct = min(99, int(received * 100 / total))
                            if pct != last_pct:
                                last_pct = pct
                                self.progress_changed.emit(pct)
                if not tmp_exe.exists() or tmp_exe.stat().st_size < 1_000_000:
                    raise RuntimeError("Downloaded file is too small to be a valid EXE.")
                with open(tmp_exe, "rb") as f:
                    if f.read(2) != b"MZ":
                        raise RuntimeError("Downloaded file is not a valid Windows executable.")
                cmd_path = tmp_dir / "mh_desktop_self_update.cmd"
                cmd_path.write_text(
                    "@echo off\r\n"
                    "timeout /t 1 /nobreak >nul\r\n"
                    "taskkill /F /IM MH-Assistant.exe >nul 2>&1\r\n"
                    "timeout /t 1 /nobreak >nul\r\n"
                    "set _PYI_PARENT_PROCESS_LEVEL=\r\n"
                    "set _PYI_ARCHIVE_FILE=\r\n"
                    "set _PYI_APPLICATION_HOME_DIR=\r\n"
                    f'"{tmp_exe}" --auto-update\r\n'
                    f'del /f /q "{tmp_exe}" >nul 2>&1\r\n',
                    encoding="utf-8",
                )
                self.progress_changed.emit(100)
                self.install_ready.emit(str(cmd_path))
        except Exception as exc:  # noqa: BLE001
            self.error_occurred.emit(str(exc))


class _CodeLookupWorker(QThread):
    resolved = Signal(str, str, str, str)  # host_id, host_name, relay_url, token
    failed = Signal(str)

    def __init__(self, code: str, relay_url: str = DEFAULT_CLOUDFLARE_RELAY) -> None:
        super().__init__()
        self.code = code.strip().upper()
        self.relay_url = relay_url.rstrip("/")

    def run(self) -> None:
        try:
            asyncio.run(self._lookup())
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))

    async def _lookup(self) -> None:
        import secrets
        import websockets

        sender = f"pair-{secrets.token_hex(4)}"
        target = f"code-{self.code.lower()}"
        ws_uri = f"{self.relay_url}/ws/{sender}"
        async with websockets.connect(ws_uri, ping_interval=20, ping_timeout=20) as ws:
            await ws.send(
                json.dumps(
                    {
                        "msg_type": "auth",
                        "sender_id": sender,
                        "target_id": "relay",
                        "payload": {"token": sender},
                    }
                )
            )
            ack = json.loads(await ws.recv())
            if ack.get("msg_type") != "auth_ok":
                self.failed.emit("Relay auth failed.")
                return
            await ws.send(
                json.dumps(
                    {
                        "msg_type": "pair_lookup",
                        "sender_id": sender,
                        "target_id": target,
                        "payload": {"code": self.code},
                    }
                )
            )
            raw = await asyncio.wait_for(ws.recv(), timeout=8.0)
            msg = json.loads(raw)
            if msg.get("msg_type") == "pair_info":
                p = msg.get("payload") or {}
                hid = str(p.get("host_id") or "")
                hname = str(p.get("host_name") or hid)
                rurl = str(p.get("relay_url") or self.relay_url)
                tok = str(p.get("token") or "").strip()
                if hid and tok and not tok.startswith("paired-"):
                    self.resolved.emit(hid, hname, rurl, tok)
                    return
                if hid:
                    self.failed.emit("Host did not issue a valid authenticated device token.")
                    return
            self.failed.emit("Invalid or offline pairing code.")


class LiveBridgeThread(QThread):
    """Runs the FastAPI mh_relay + screen stream loop in a background thread."""

    bridge_ready = Signal(str, str, str, str, bytes)
    bridge_stopped = Signal()
    bridge_error = Signal(str)

    def __init__(self, port: int = 8765) -> None:
        super().__init__()
        self.port = port
        self._server: uvicorn.Server | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self.app = None
        self.service = None
        self.pairing = None

    def run(self) -> None:
        try:
            asyncio.run(self._serve())
        except Exception as exc:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            print(f"[bridge] error: {exc}", flush=True)
            self.bridge_error.emit(str(exc))
        finally:
            self.bridge_stopped.emit()

    async def _serve(self) -> None:
        self._loop = asyncio.get_running_loop()
        if is_prelogin_service_running():
            st = load_prelogin_status()
            for _ in range(10):
                if st.get("running") and st.get("host_id"):
                    break
                await asyncio.sleep(0.5)
                st = load_prelogin_status()
            if st.get("running") and st.get("host_id"):
                qr_json = str(st.get("qr_json") or "")
                qr_png = _render_qr_bytes(qr_json) if qr_json else b""
                self.bridge_ready.emit(
                    str(st["host_id"]),
                    str(st.get("relay_url") or DEFAULT_CLOUDFLARE_RELAY),
                    str(st.get("pairing_code") or ""),
                    qr_json,
                    qr_png,
                )
                self._stop_event = asyncio.Event()
                await self._stop_event.wait()
                return

        app, pairing, service, qr_json = build_live_host_app(port=self.port)
        self.app = app
        self.service = service
        self.pairing = pairing
        relay_url = pairing.relay_url
        save_prelogin_config(pairing.host_id, pairing.host_name, relay_url)
        code = pairing._active_code.pairing_code if pairing._active_code else ""
        qr_png = pairing.render_qr_png(pairing._active_code) if pairing._active_code else b""
        self.bridge_ready.emit(pairing.host_id, relay_url, code, qr_json, qr_png)

        streamer = asyncio.create_task(stream_loop(app))
        cf_task = asyncio.create_task(cloudflare_outbound_loop(app, relay_url))
        config = uvicorn.Config(app, host="0.0.0.0", port=self.port, log_config=None)
        self._server = uvicorn.Server(config)
        try:
            await self._server.serve()
        finally:
            for task in (streamer, cf_task):
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            service.stop()

    def stop_bridge(self) -> None:
        if getattr(self, "_stop_event", None) is not None and self._loop is not None:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        if self._server is not None:
            self._server.should_exit = True


def _render_qr_bytes(text: str) -> bytes:
    """Render any URL or payload as a PNG QR code."""
    img = qrcode.make(text)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class MhQrDialog(QDialog):
    """Monochrome 3D-styled popup dialog displaying a QR code on demand."""

    def __init__(
        self,
        title: str,
        subtitle: str,
        qr_png: bytes,
        copy_text: str,
        copy_label: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setFixedSize(360, 430)
        self.setStyleSheet(
            """
            QDialog { background-color: #0E0E10; color: #FFFFFF; }
            QLabel { color: #FFFFFF; }
            QPushButton {
                background-color: #FFFFFF; color: #0A0A0B;
                border-radius: 10px; padding: 10px 16px; font-weight: 700;
            }
            QPushButton:hover { background-color: #E5E5EA; }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        t_lbl = QLabel(title)
        t_lbl.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        t_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(t_lbl)

        s_lbl = QLabel(subtitle)
        s_lbl.setWordWrap(True)
        s_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s_lbl.setStyleSheet("color: #8E8E93; font-size: 12px;")
        layout.addWidget(s_lbl)

        qr_box = QLabel()
        qr_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qr_box.setFixedSize(230, 230)
        qr_box.setStyleSheet("background-color: #FFFFFF; border-radius: 14px; padding: 8px;")
        if qr_png:
            pix = QPixmap()
            pix.loadFromData(QByteArray(qr_png), "PNG")
            qr_box.setPixmap(pix.scaled(214, 214, Qt.AspectRatioMode.KeepAspectRatio))
        layout.addWidget(qr_box, alignment=Qt.AlignmentFlag.AlignCenter)

        copy_btn = QPushButton(copy_label)

        def _copy() -> None:
            QApplication.clipboard().setText(copy_text)
            copy_btn.setText("Copied!")
            QTimer.singleShot(1400, lambda: copy_btn.setText(copy_label))

        copy_btn.clicked.connect(_copy)
        layout.addWidget(copy_btn)


class MhCard(QFrame):
    """Layered 3D-style monochrome panel."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MhCard")
        from PySide6.QtCore import QPropertyAnimation
        self._shadow = QGraphicsDropShadowEffect(self)
        self._shadow.setBlurRadius(24)
        self._shadow.setOffset(0, 6)
        self._shadow.setColor(QColor(0, 0, 0, 150))
        self.setGraphicsEffect(self._shadow)
        self._anim_blur = QPropertyAnimation(self._shadow, b"blurRadius", self)
        self._anim_blur.setDuration(180)

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._shadow.setColor(QColor(59, 130, 246, 175))
        self._anim_blur.stop()
        self._anim_blur.setStartValue(self._shadow.blurRadius())
        self._anim_blur.setEndValue(38)
        self._anim_blur.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._shadow.setColor(QColor(0, 0, 0, 150))
        self._anim_blur.stop()
        self._anim_blur.setStartValue(self._shadow.blurRadius())
        self._anim_blur.setEndValue(24)
        self._anim_blur.start()
        super().leaveEvent(event)


class VoiceOrbWidget(QWidget):
    """Animated 3D-look radial Voice Orb showing idle / listening / thinking / speaking states."""

    clicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(64, 64)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._state = "idle"
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(45)

    def set_state(self, state: str) -> None:
        self._state = state
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + (0.18 if self._state != "idle" else 0.05)) % 6.28318
        self.update()

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        self.clicked.emit()
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        import math
        from PySide6.QtGui import QColor, QPainter, QRadialGradient

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        pulse = math.sin(self._phase)
        if self._state == "listening":
            c1, c2 = QColor("#34D399"), QColor("#065F46")
            r = 24.0 + pulse * 4.0
        elif self._state == "thinking":
            c1, c2 = QColor("#60A5FA"), QColor("#1E3A8A")
            r = 23.0 + pulse * 3.0
        elif self._state == "speaking":
            c1, c2 = QColor("#38BDF8"), QColor("#6D28D9")
            r = 24.0 + pulse * 5.0
        else:
            c1, c2 = QColor("#94A3B8"), QColor("#1E293B")
            r = 21.0 + pulse * 1.5

        glow = QRadialGradient(cx, cy, r + 8.0)
        glow_c = QColor(c1)
        glow_c.setAlpha(95 if self._state != "idle" else 35)
        glow.setColorAt(0.0, glow_c)
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setBrush(glow)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(int(cx - r - 8), int(cy - r - 8), int((r + 8) * 2), int((r + 8) * 2))

        orb = QRadialGradient(cx - r * 0.25, cy - r * 0.25, r * 1.3)
        orb.setColorAt(0.0, c1.lighter(135))
        orb.setColorAt(0.65, c1)
        orb.setColorAt(1.0, c2)
        p.setBrush(orb)
        p.drawEllipse(int(cx - r), int(cy - r), int(r * 2), int(r * 2))


class MHDesktopWindow(QMainWindow):
    """MH Assistant Monochrome 3D-Style Desktop Dashboard."""

    def __init__(self, *, start_bridge_on_init: bool = True, skip_os_hooks: bool = False) -> None:
        super().__init__()
        _mode_tag = "PACKAGED EXE" if getattr(sys, "frozen", False) else "SOURCE DEV"
        self.setWindowTitle(f"MH Assistant — Intelligent Remote Control [{_mode_tag}]")
        self.setMinimumSize(900, 650)
        self.setWindowIcon(_create_tray_icon())

        self._qr_json = ""
        self._pair_qr_png = b""
        self._pair_link = ""
        self._download_url = f"http://{get_lan_ip()}:8765/api/app-update.apk"
        self._bridge_thread: LiveBridgeThread | None = None
        self._accounts = DesktopAccountStore()
        self._role = "user"
        self._logo_clicks = 0
        self._logo_last_click = 0.0
        self._admin_panel = None
        self._remote_dialogs: dict[str, RemotePcControlDialog] = {}
        self._connected_peers: dict[str, dict[str, str]] = {}
        self._saved_peers_path = (
            Path(os.environ.get("LOCALAPPDATA", ".")) / "MH-Assistant" / "saved_peers.json"
        )
        self._user_chat_history_path = (
            Path(os.environ.get("LOCALAPPDATA", ".")) / "MH-Assistant" / "voice_chat_history.json"
        )
        self._chat_sessions_path = (
            Path(os.environ.get("LOCALAPPDATA", ".")) / "MH-Assistant" / "chat_sessions.json"
        )
        self._current_chat_id: str = f"chat-{int(time.time())}"
        self._user_chat_history: list[dict[str, str]] = []
        self._tts_proc: subprocess.Popen[str] | None = None
        self._user_live_voice = False
        self._user_mic_muted = False
        self._user_tts_rate = 0
        self._seen_operator_ids: set[str] = set()
        if not skip_os_hooks:
            if not is_windows_autostart_enabled():
                set_windows_autostart(True)
            try:
                import ctypes as _ct

                if _ct.windll.shell32.IsUserAnAdmin() and not is_prelogin_service_running():
                    install_prelogin_service(start_now=True)
            except Exception:
                pass

        self._setup_styles()
        self._build_ui()
        if not skip_os_hooks:
            self._setup_tray()
            self._setup_activation_server()

        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self._refresh_status)
        self._status_timer.start(1500)

        if start_bridge_on_init:
            self.start_bridge()

    def _setup_styles(self) -> None:
        self._current_theme = "dark"
        self.setStyleSheet(FIGMA_DARK_QSS)

    def _build_ui(self) -> None:
        from datetime import datetime
        from mh_protocol import ACCESS_MODE_LABELS, AccessMode
        from .command_router import load_access_mode

        root = QWidget()
        root.setObjectName("RootCanvas")
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # ---------------- LEFT SIDEBAR (ChatGPT-Style, Hidden by Default) ----------------
        sidebar = QFrame()
        self.left_sidebar = sidebar
        sidebar.setObjectName("SidebarFrame")
        sidebar.setFixedWidth(246)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(14, 16, 14, 16)
        sb_layout.setSpacing(10)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        self.sidebar_robot = Robot3DWidget(compact=True, mini=True, parent=sidebar)
        self.sidebar_robot.setFixedSize(42, 42)
        self.sidebar_robot.double_clicked.connect(self.cycle_theme)
        self.sidebar_robot.clicked.connect(lambda: self._on_logo_clicked(None))
        brand_row.addWidget(self.sidebar_robot)

        cms_cfg = {"app_title": "MH ASSISTANT"}
        brand_col = QVBoxLayout()
        brand_col.setSpacing(1)
        self.title_lbl = QLabel(str(cms_cfg.get("app_title") or "MH ASSISTANT").upper())
        self.title_lbl.setStyleSheet("font-size: 13px; font-weight: 800; color: #F8FAFC; letter-spacing: 0.6px;")
        self.sub_lbl = QLabel("by Mediazz Hub")
        self.sub_lbl.setStyleSheet("font-size: 11px; color: #64748B;")
        brand_col.addWidget(self.title_lbl)
        brand_col.addWidget(self.sub_lbl)
        brand_row.addLayout(brand_col, 1)
        sb_layout.addLayout(brand_row)

        self._sb_new_chat_btn = QPushButton("＋  New Chat")
        self._sb_new_chat_btn.setObjectName("PrimaryBtn")
        self._sb_new_chat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sb_new_chat_btn.clicked.connect(lambda: (self._new_user_ai_chat(), self._switch_page(1)))
        sb_layout.addWidget(self._sb_new_chat_btn)

        sb_hdr = QLabel("RECENT CHATS")
        sb_hdr.setObjectName("SectionHeader")
        sb_hdr.setContentsMargins(6, 6, 0, 2)
        sb_layout.addWidget(sb_hdr)

        self.recent_chats_list = QListWidget()
        self.recent_chats_list.setStyleSheet(
            "QListWidget { background: rgba(15,23,42,0.55); border: 1px solid rgba(255,255,255,0.08); border-radius: 10px; color: #E2E8F0; font-size: 12px; padding: 4px; }"
            "QListWidget::item { padding: 7px 8px; border-radius: 6px; }"
            "QListWidget::item:selected { background: rgba(56,189,248,0.22); color: #FFFFFF; }"
            "QListWidget::item:hover { background: rgba(255,255,255,0.06); }"
        )
        self.recent_chats_list.itemClicked.connect(self._on_recent_chat_clicked)
        sb_layout.addWidget(self.recent_chats_list, 1)

        self._nav_buttons: list[QPushButton] = []
        self._secondary_nav_buttons: list[QPushButton] = []

        self._menu_btn = QPushButton("☰  Menu ▾")
        self._menu_btn.hide()  # Menu lives once at top-left (no duplicate bottom-left Menu)
        self._menu_btn.setObjectName("SidebarNavBtn")
        self._menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._menu_popup = QMenu(self)
        self._menu_popup.setStyleSheet(
            "QMenu { background: #0F172A; color: #F8FAFC; border: 1px solid rgba(56,189,248,0.35); border-radius: 8px; padding: 4px; }"
            "QMenu::item { padding: 7px 14px; border-radius: 5px; }"
            "QMenu::item:selected { background: rgba(56,189,248,0.22); }"
        )
        menu_items = [
            ("🏠  Dashboard", lambda: self._switch_page(0)),
            ("🤖  AI Operator", lambda: self._switch_page(1)),
            ("＋  New Chat", lambda: (self._new_user_ai_chat(), self._switch_page(1))),
            ("💬  Toggle Chats Sidebar", self._toggle_left_sidebar),
            ("🎛️  Toggle Operator Panel", self._toggle_operator_panel),
            ("🧠  Agent Center", lambda: self._switch_page(7)),
            ("📊  Tasks & Activity", lambda: self._switch_page(8)),
            ("🖥️  Remote & Files", lambda: self._switch_page(2)),
            ("🧩  Tools & Automation", lambda: self._switch_page(3)),
            ("🛡️  Activity & Security", lambda: self._switch_page(4)),
            ("⚙️  Settings", lambda: self._switch_page(5)),
            ("📚  Learning & Knowledge", lambda: self._switch_page(6)),
            ("✨  Toggle Mini Assistant", self._toggle_mini_assistant),
            ("🎨  Switch Theme", self.cycle_theme),
            ("📱  Install Mobile App", self._install_mobile_app),
            ("🧬  Memory & Learning", self._open_memory_dialog),
            ("💬  Help Chatbot", self._open_help_chatbot),
            ("❓  How to Use", self._open_how_to_use_dialog),
        ]
        self._menu_actions: dict[str, QAction] = {}
        for label, cb in menu_items:
            act = self._menu_popup.addAction(label)
            act.triggered.connect(cb)
            self._menu_actions[label] = act
        self._menu_btn.clicked.connect(lambda: self._menu_popup.exec(self._menu_btn.mapToGlobal(self._menu_btn.rect().topLeft())))
        sb_layout.addWidget(self._menu_btn)

        # Sidebar bottom Relay card
        sb_relay = QFrame()
        sb_relay.setObjectName("SubTile")
        sbr_l = QVBoxLayout(sb_relay)
        sbr_l.setContentsMargins(12, 10, 12, 10)
        sbr_l.setSpacing(2)
        self.sb_relay_title = QLabel("● Relay connected")
        self.sb_relay_title.setStyleSheet("color: #10B981; font-size: 12px; font-weight: 700;")
        self.sb_relay_sub = QLabel("Encrypted • Cloudflare WSS")
        self.sb_relay_sub.setStyleSheet("color: #64748B; font-size: 11px;")
        sbr_l.addWidget(self.sb_relay_title)
        sbr_l.addWidget(self.sb_relay_sub)
        sb_layout.addWidget(sb_relay)

        # Sidebar bottom Owner profile
        sb_user = QFrame()
        sb_user.setObjectName("SubTile")
        sbu_l = QHBoxLayout(sb_user)
        sbu_l.setContentsMargins(10, 8, 10, 8)
        sbu_l.setSpacing(10)
        av = QLabel("MH")
        av.setFixedSize(30, 30)
        av.setAlignment(Qt.AlignmentFlag.AlignCenter)
        av.setStyleSheet("background: #1D4ED8; color: #FFF; border-radius: 15px; font-weight: 700; font-size: 11px;")
        sbu_l.addWidget(av)
        ucol = QVBoxLayout()
        ucol.setSpacing(0)
        un = QLabel(os.environ.get("USERNAME", "Owner"))
        un.setStyleSheet("font-size: 12px; font-weight: 700; color: #F8FAFC;")
        self.sb_role_sub = QLabel("Owner • Full access")
        self.sb_role_sub.setStyleSheet("font-size: 10px; color: #64748B;")
        ucol.addWidget(un)
        ucol.addWidget(self.sb_role_sub)
        sbu_l.addLayout(ucol, 1)
        sb_layout.addWidget(sb_user)

        sidebar.show()
        shell.addWidget(sidebar)

        # ---------------- RIGHT MAIN AREA (TopBar + Stacked Pages) ----------------
        right_area = QWidget()
        right_layout = QVBoxLayout(right_area)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("TopBarFrame")
        topbar.setFixedHeight(54)
        tb = QHBoxLayout(topbar)
        tb.setContentsMargins(16, 8, 16, 8)
        tb.setSpacing(8)

        # TopBar: keep ONLY Menu + Notifications visible; everything else lives inside Menu
        self.top_menu_btn = QPushButton("☰ Menu ▾")
        self.top_menu_btn.setObjectName("SecondaryBtn")
        self.top_menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.top_menu_btn.clicked.connect(lambda: self._menu_popup.exec(self.top_menu_btn.mapToGlobal(self.top_menu_btn.rect().bottomLeft())))
        tb.addWidget(self.top_menu_btn)
        tb.addStretch(1)

        self.toggle_sidebar_btn = QPushButton("☰ Chats & Menu")
        self.toggle_sidebar_btn.hide()  # Permanently removed per UX request
        self.toggle_sidebar_btn.clicked.connect(self._toggle_left_sidebar)
        self.toggle_sidebar_btn.hide()
        self.toggle_operator_btn = QPushButton("🤖 Operator")
        self.toggle_operator_btn.clicked.connect(self._toggle_operator_panel)
        self.toggle_operator_btn.hide()
        self.new_chat_top_btn = QPushButton("＋ New Chat")
        self.new_chat_top_btn.hide()
        self.top_relay_pill = QLabel("● Relay connecting...")
        self.top_relay_pill.hide()
        self.top_latency_lbl = QLabel("Cloudflare WSS")
        self.top_latency_lbl.hide()
        self.top_agent_pill = QLabel("Agent: Agentic AI Manager")
        self.top_agent_pill.hide()
        self.top_mini_btn = QPushButton("✨ Mini: On")
        self.top_mini_btn.hide()
        self.top_settings_btn = QPushButton("⚙️")
        self.top_settings_btn.hide()
        cur_mode = load_access_mode()
        self.top_mode_pill = QLabel(f"🛡 Owner Access Mode: {cur_mode.value.upper()}", topbar)
        self.top_mode_pill.hide()
        _mode_tag = "PACKAGED EXE" if getattr(sys, "frozen", False) else "SOURCE DEV"
        self.installed_ver_lbl = QLabel(f"v{DESKTOP_VERSION} • {_mode_tag}")
        self.installed_ver_lbl.hide()

        self.bell_btn = QPushButton("🔔")
        self.bell_btn.setObjectName("SecondaryBtn")
        self.bell_btn.setToolTip("Notifications & App Updates")
        self.bell_btn.clicked.connect(self._on_bell_clicked)
        tb.addWidget(self.bell_btn)

        self._update_available_flag = False
        self._latest_update_msg = f"Already Updated (v{DESKTOP_VERSION})"
        QTimer.singleShot(1800, self._check_desktop_update)

        self.update_app_btn = QPushButton(f"Already Updated (v{DESKTOP_VERSION})")
        self.update_app_btn.setObjectName("SecondaryBtn")
        self.update_app_btn.clicked.connect(self._run_desktop_update)
        tb.addWidget(self.update_app_btn)

        self.role_btn = QPushButton("MH Admin ▾")
        self.role_btn.setObjectName("SecondaryBtn")
        self.role_btn.clicked.connect(self._open_login_dialog)
        tb.addWidget(self.role_btn)

        right_layout.addWidget(topbar)

        self.nav_stack = QStackedWidget()
        right_layout.addWidget(self.nav_stack, 1)
        shell.addWidget(right_area, 1)

        # Compatibility hidden containers for legacy references
        self.tabs = QTabWidget()
        self.tabs.hide()
        self.user_mode_card = QWidget()
        self.user_mode_card.hide()

        # ---------------- PAGE 0: HOME (FIGMA COMMAND CENTER) ----------------
        home_scroll = QScrollArea()
        home_scroll.setWidgetResizable(True)
        home_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        home_scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        home_page = QWidget()
        hp = QVBoxLayout(home_page)
        hp.setContentsMargins(24, 18, 24, 24)
        hp.setSpacing(16)

        welcome_row = QHBoxLayout()
        w_col = QVBoxLayout()
        w_col.setSpacing(2)
        w_kicker = QLabel("✦  PERSONAL COMMAND CENTER")
        w_kicker.setStyleSheet("color: #3B82F6; font-size: 11px; font-weight: 700; letter-spacing: 1.2px;")
        w_title = QLabel("Hello! Welcome to MH Assistant")
        w_title.setObjectName("TitleLabel")
        w_sub = QLabel("Your intelligent computer assistant is ready.")
        w_sub.setObjectName("MutedLabel")
        w_col.addWidget(w_kicker)
        w_col.addWidget(w_title)
        w_col.addWidget(w_sub)
        welcome_row.addLayout(w_col, 1)
        date_lbl = QLabel(datetime.now().strftime("🕒  %A, %d %B"))
        date_lbl.setStyleSheet("color: #94A3B8; font-size: 12px;")
        welcome_row.addWidget(date_lbl, alignment=Qt.AlignmentFlag.AlignBottom)
        hp.addLayout(welcome_row)

        # Row 1: Hero Card + Pair & Connect Card
        row1 = QHBoxLayout()
        row1.setSpacing(16)

        hero_card = QFrame()
        hero_card.setObjectName("HeroCard")
        hero_l = QHBoxLayout(hero_card)
        hero_l.setContentsMargins(26, 22, 22, 22)
        hero_l.setSpacing(16)

        hero_left = QVBoxLayout()
        hero_left.setSpacing(10)
        ai_badge = QLabel("●  AI operator online")
        ai_badge.setFixedWidth(142)
        ai_badge.setStyleSheet(
            "background: rgba(16,185,129,0.14); color: #34D399; border: 1px solid rgba(16,185,129,0.35); "
            "border-radius: 12px; padding: 4px 10px; font-size: 11px; font-weight: 700;"
        )
        hero_left.addWidget(ai_badge)
        hero_left.addStretch(1)

        self.h_t1 = QLabel("Your computer.")
        self.h_t1.setStyleSheet("font-size: 30px; font-weight: 800;")
        self.h_t2 = QLabel("Intelligently operated.")
        self.h_t2.setStyleSheet("font-size: 30px; font-weight: 800; color: #38BDF8;")
        self.h_desc = QLabel("Speak naturally and let MH Assistant handle everyday work across your PC securely.")
        self.h_desc.setObjectName("MutedLabel")
        self.h_desc.setWordWrap(True)
        hero_left.addWidget(self.h_t1)
        hero_left.addWidget(self.h_t2)
        hero_left.addWidget(self.h_desc)
        hero_left.addSpacing(8)

        hero_btns = QHBoxLayout()
        hero_btns.setSpacing(10)
        voice_cmd_btn = QPushButton("🎙  Voice command")
        voice_cmd_btn.setObjectName("PrimaryBtn")
        voice_cmd_btn.clicked.connect(self._hero_start_voice)
        install_mobile_btn = QPushButton("📱  Install Mobile App")
        install_mobile_btn.setObjectName("SecondaryBtn")
        install_mobile_btn.setToolTip("Install or download the latest MH Assistant Android APK")
        install_mobile_btn.clicked.connect(self._install_mobile_app)
        ai_manager_btn = QPushButton("🧠  AI Manager")
        ai_manager_btn.setObjectName("SecondaryBtn")
        ai_manager_btn.setToolTip("Open powerful Agentic AI Manager (All Agents Knowledge + Gemini / ChatGPT / Groq)")
        ai_manager_btn.clicked.connect(self._open_manager_cabin)
        start_chat_btn = QPushButton("💬  Start Chat")
        start_chat_btn.setObjectName("PrimaryBtn")
        start_chat_btn.setToolTip("Open AI Operator Chat")
        start_chat_btn.clicked.connect(lambda: self._switch_page(1))
        hero_btns.addWidget(voice_cmd_btn)
        hero_btns.addWidget(install_mobile_btn)
        hero_btns.addWidget(ai_manager_btn)
        hero_btns.addWidget(start_chat_btn)
        hero_btns.addStretch(1)
        hero_left.addLayout(hero_btns)
        hero_left.addStretch(1)
        hero_l.addLayout(hero_left, 3)

        self.hero_robot = Robot3DWidget(compact=False, parent=hero_card)
        self.hero_robot.double_clicked.connect(self.cycle_theme)
        hero_l.addWidget(self.hero_robot, 2)
        row1.addWidget(hero_card, 2)

        # Right: Pair & Connect Card
        pair_card = MhCard()
        pair_card.setMinimumWidth(280)
        pair_card.setMaximumWidth(350)
        pc_l = QVBoxLayout(pair_card)
        pc_l.setContentsMargins(20, 18, 20, 18)
        pc_l.setSpacing(10)

        pc_hdr = QHBoxLayout()
        pc_title_col = QVBoxLayout()
        pc_title_col.setSpacing(1)
        pc_t = QLabel("Pair & Connect")
        pc_t.setStyleSheet("font-size: 15px; font-weight: 700; color: #F8FAFC;")
        pc_s = QLabel("Secure device pairing")
        pc_s.setStyleSheet("font-size: 11px; color: #64748B;")
        pc_title_col.addWidget(pc_t)
        pc_title_col.addWidget(pc_s)
        pc_hdr.addLayout(pc_title_col, 1)
        pc_l.addLayout(pc_hdr)

        id_box = QFrame()
        id_box.setObjectName("SubTile")
        id_l = QVBoxLayout(id_box)
        id_l.setContentsMargins(14, 12, 14, 12)
        id_l.setSpacing(4)
        id_cap = QLabel("THIS DEVICE PAIR ID")
        id_cap.setObjectName("SectionHeader")
        id_l.addWidget(id_cap)
        id_row = QHBoxLayout()
        self.user_code_lbl = QLabel("—")
        self.user_code_lbl.setFont(QFont("Consolas", 24, QFont.Weight.Bold))
        self.user_code_lbl.setStyleSheet("color: #F8FAFC; letter-spacing: 3px;")
        self.user_code_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        id_row.addWidget(self.user_code_lbl, 1)
        copy_id_btn = QPushButton("Copy")
        copy_id_btn.setObjectName("SecondaryBtn")
        copy_id_btn.clicked.connect(self._copy_pair_code)
        id_row.addWidget(copy_id_btn)
        id_l.addLayout(id_row)
        pc_l.addWidget(id_box)

        self.show_pair_qr_btn = QPushButton("📱  Show QR code  ›")
        self.show_pair_qr_btn.setObjectName("SecondaryBtn")
        self.show_pair_qr_btn.clicked.connect(self._open_pair_qr_dialog)
        pc_l.addWidget(self.show_pair_qr_btn)

        div_lbl = QLabel("or connect another device")
        div_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        div_lbl.setStyleSheet("color: #64748B; font-size: 11px;")
        pc_l.addWidget(div_lbl)

        self.dash_code_input = QLineEdit()
        self.dash_code_input.setMaxLength(10)
        self.dash_code_input.setPlaceholderText("Enter 6-digit ID")
        self.dash_code_input.returnPressed.connect(lambda: self._start_remote_connect(self.dash_code_input.text()))
        pc_l.addWidget(self.dash_code_input)

        self.dash_connect_btn = QPushButton("⚡  Connect device")
        self.dash_connect_btn.setObjectName("PrimaryBtn")
        self.dash_connect_btn.clicked.connect(lambda: self._start_remote_connect(self.dash_code_input.text()))
        pc_l.addWidget(self.dash_connect_btn)

        self.dash_pair_status_lbl = QLabel("")
        self.dash_pair_status_lbl.setObjectName("MutedLabel")
        self.dash_pair_status_lbl.setWordWrap(True)
        pc_l.addWidget(self.dash_pair_status_lbl)

        self.code_lbl = QLabel("Pairing Code: —")
        self.code_lbl.hide()

        row1.addWidget(pair_card, 1)
        hp.addLayout(row1)

        # Row 2: AI Agents + Connected Devices + Quick Actions
        row2 = QHBoxLayout()
        row2.setSpacing(16)

        # Card 2A: Active AI Agents (replaces Live System Health)
        agents_card = MhCard()
        ac_l = QVBoxLayout(agents_card)
        ac_l.setContentsMargins(18, 16, 18, 16)
        ac_l.setSpacing(10)
        ac_hdr = QHBoxLayout()
        ac_t = QLabel("AI Agents")
        ac_t.setStyleSheet("font-size: 15px; font-weight: 700;")

        try:
            from .agents import AgentRegistry as _HomeAgentRegistry
            _home_agents = _HomeAgentRegistry.build_default().list_agents()
        except Exception:
            _home_agents = []

        ac_pill = QLabel(f"● {len(_home_agents)} Ready")
        ac_pill.setFixedHeight(24)
        ac_pill.setStyleSheet(
            "background: rgba(16,185,129,0.14); color: #34D399; border-radius: 10px; padding: 2px 10px; font-size: 11px; font-weight: 700;"
        )
        ac_all_btn = QPushButton("Agent Center ›")
        ac_all_btn.setStyleSheet("background:transparent; border:none; color:#3B82F6; font-weight:600; font-size:12px;")
        ac_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ac_all_btn.clicked.connect(lambda: self._switch_page(7))
        ac_hdr.addWidget(ac_t, 1)
        ac_hdr.addWidget(ac_pill)
        ac_hdr.addWidget(ac_all_btn)
        ac_l.addLayout(ac_hdr)

        agents_scroll = QScrollArea()
        agents_scroll.setWidgetResizable(True)
        agents_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        agents_scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        agents_scroll.setMinimumHeight(180)
        agents_scroll.setMaximumHeight(240)

        agents_wrap = QWidget()
        agents_wrap.setStyleSheet("background: transparent;")
        ag_grid = QGridLayout(agents_wrap)
        ag_grid.setContentsMargins(0, 0, 4, 0)
        ag_grid.setSpacing(6)
        self.home_agent_cards: dict[str, QFrame] = {}
        self._home_agent_labels: list[QLabel] = []

        for idx, ag in enumerate(_home_agents):
            aid = str(ag.get("agent_id") or "")
            aname = get_short_agent_name(aid, str(ag.get("agent_name") or aid or "Agent"))
            aicon = get_agent_icon(aid)
            adesc = str(ag.get("description") or "").strip()
            avail = str(ag.get("availability") or "ready").lower()
            is_ready = avail in {"ready", "online", "available", "active", "idle"}

            tile = QFrame()
            tile.setObjectName("SubTile")
            tile.setCursor(Qt.CursorShape.PointingHandCursor)
            tile.setToolTip(f"{aname}: {adesc}\nClick to use this agent")
            tl = QHBoxLayout(tile)
            tl.setContentsMargins(8, 6, 8, 6)
            tl.setSpacing(6)

            ico_lbl = QLabel(aicon)
            ico_lbl.setStyleSheet("font-size: 13px; background: transparent;")
            name_lbl = QLabel(aname)
            name_lbl.setStyleSheet("font-size: 11px; font-weight: 700; background: transparent;")
            dot_lbl = QLabel("●")
            dot_lbl.setStyleSheet(
                f"font-size: 9px; color: {'#34D399' if is_ready else '#FBBF24'}; background: transparent;"
            )
            tl.addWidget(ico_lbl)
            tl.addWidget(name_lbl, 1)
            tl.addWidget(dot_lbl)

            tile.mousePressEvent = (  # type: ignore[method-assign]
                lambda _ev, _aid=aid, _aname=aname, _aicon=aicon, _adesc=adesc: self._open_agent_cabin(
                    _aid, _aname, _aicon, _adesc
                )
            )

            ag_grid.addWidget(tile, idx // 3, idx % 3)
            if aid:
                self.home_agent_cards[aid] = tile
                self._home_agent_labels.append(name_lbl)

        agents_scroll.setWidget(agents_wrap)
        ac_l.addWidget(agents_scroll, 1)
        row2.addWidget(agents_card, 1)

        # Card 2B: Connected Devices
        dev_card = MhCard()
        dc_l = QVBoxLayout(dev_card)
        dc_l.setContentsMargins(18, 16, 18, 16)
        dc_l.setSpacing(10)
        dc_hdr = QHBoxLayout()
        dc_t = QLabel("Connected Devices")
        dc_t.setStyleSheet("font-size: 15px; font-weight: 700;")
        dc_mgr = QPushButton("Manage all ›")
        dc_mgr.setStyleSheet("background:transparent; border:none; color:#3B82F6; font-weight:600; font-size:12px;")
        dc_mgr.setCursor(Qt.CursorShape.PointingHandCursor)
        dc_mgr.clicked.connect(lambda: self._switch_page(2))
        dc_hdr.addWidget(dc_t, 1)
        dc_hdr.addWidget(dc_mgr)
        dc_l.addLayout(dc_hdr)

        self.home_devices_list = QListWidget()
        self.home_devices_list.setStyleSheet("background:#0B101B; border:1px solid rgba(255,255,255,0.06); border-radius:10px;")
        dc_l.addWidget(self.home_devices_list, 1)
        row2.addWidget(dev_card, 1)

        # Card 2C: How to Use & Help Chatbot (replaces Quick Actions)
        help_card = MhCard()
        qa_l = QVBoxLayout(help_card)
        qa_l.setContentsMargins(18, 16, 18, 16)
        qa_l.setSpacing(8)
        qa_t = QLabel("How to Use & Help")
        qa_t.setStyleSheet("font-size: 15px; font-weight: 700;")
        qa_s = QLabel("Quick guide & interactive AI support")
        qa_s.setObjectName("MutedLabel")
        qa_l.addWidget(qa_t)
        qa_l.addWidget(qa_s)

        guide_lbl = QLabel(
            "• Speak or type tasks in Hindi, Hinglish or English\n"
            "• Click any Agent card to open it directly in Chat\n"
            "• Hover/Click Robot to dance & wink • Double-click for Theme"
        )
        guide_lbl.setObjectName("MutedLabel")
        guide_lbl.setWordWrap(True)
        qa_l.addWidget(guide_lbl, 1)

        help_chat_btn = QPushButton("💬  Ask Help Chatbot")
        help_chat_btn.setObjectName("PrimaryBtn")
        help_chat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        help_chat_btn.clicked.connect(self._open_help_chatbot)
        qa_l.addWidget(help_chat_btn)
        row2.addWidget(help_card, 1)

        hp.addLayout(row2)

        # Row 3: Compact Recent Chats & Tasks (narrower width, auto-bullet summary)
        row3 = QHBoxLayout()
        tasks_card = MhCard()
        tasks_card.setMaximumWidth(520)
        tc_l = QVBoxLayout(tasks_card)
        tc_l.setContentsMargins(16, 12, 16, 12)
        tc_l.setSpacing(6)
        tc_hdr = QHBoxLayout()
        tc_t = QLabel("Recent Chats & Tasks")
        tc_t.setStyleSheet("font-size: 14px; font-weight: 700;")
        tc_hist = QPushButton("History ›")
        tc_hist.setStyleSheet("background:transparent; border:none; color:#3B82F6; font-weight:600; font-size:12px;")
        tc_hist.setCursor(Qt.CursorShape.PointingHandCursor)
        tc_hist.clicked.connect(lambda: self._switch_page(4))
        tc_hdr.addWidget(tc_t, 1)
        tc_hdr.addWidget(tc_hist)
        tc_l.addLayout(tc_hdr)

        self.home_tasks_list = QListWidget()
        self.home_tasks_list.setMaximumHeight(130)
        tc_l.addWidget(self.home_tasks_list)
        row3.addWidget(tasks_card, 1)
        row3.addStretch(1)
        hp.addLayout(row3)

        home_scroll.setWidget(home_page)
        self.nav_stack.addWidget(home_scroll)

        # ---------------- PAGE 1: AI OPERATOR (LEFT FLEXIBLE OPERATOR PANEL + FULL-WIDTH CHAT) ----------------
        ai_page = QWidget()
        ai_p_l = QHBoxLayout(ai_page)
        ai_p_l.setContentsMargins(14, 12, 14, 12)
        ai_p_l.setSpacing(0)

        from PySide6.QtWidgets import QSplitter

        self.ai_splitter = QSplitter(Qt.Orientation.Horizontal, ai_page)
        self.ai_splitter.setChildrenCollapsible(True)

        # Left AI Operator Panel (Hidden by Default, Resizable)
        ai_side = MhCard()
        self.ai_operator_panel = ai_side
        ai_side.setMinimumWidth(220)
        ai_side.setMaximumWidth(380)
        sr = QVBoxLayout(ai_side)
        sr.setContentsMargins(14, 14, 14, 14)
        sr.setSpacing(8)

        bot_row = QHBoxLayout()
        self.ai_robot = Robot3DWidget(compact=True, parent=ai_side)
        self.ai_robot.double_clicked.connect(self.cycle_theme)
        self.ai_robot.setFixedSize(92, 82)
        self.user_voice_orb = VoiceOrbWidget(self)
        self.user_voice_orb.setFixedSize(56, 56)
        self.user_voice_orb.clicked.connect(self._toggle_live_voice_mode)
        bot_row.addWidget(self.ai_robot)
        bot_row.addWidget(self.user_voice_orb)
        sr.addLayout(bot_row)

        self.user_voice_state_lbl = QLabel("Voice Ready • Auto Hindi/Hinglish/EN")
        self.user_voice_state_lbl.setStyleSheet("color:#F8FAFC; font-size:11px; font-weight:700;")
        self.user_voice_state_lbl.setWordWrap(True)
        sr.addWidget(self.user_voice_state_lbl)

        self.user_viewer_lbl = QLabel("Live Screen Viewer: None")
        self.user_viewer_lbl.setStyleSheet("color:#94A3B8; font-size:10px;")
        sr.addWidget(self.user_viewer_lbl)

        v_row = QHBoxLayout()
        self.user_mute_btn = QPushButton("🎙 Unmuted")
        self.user_mute_btn.setObjectName("SecondaryBtn")
        self.user_mute_btn.clicked.connect(self._toggle_user_mute)
        self.user_stop_btn = QPushButton("⏹ Stop")
        self.user_stop_btn.setObjectName("DangerBtn")
        self.user_stop_btn.clicked.connect(self._stop_all_ai_activity)
        self.user_stop_btn.hide()
        v_row.addWidget(self.user_mute_btn)
        v_row.addWidget(self.user_stop_btn)
        sr.addLayout(v_row)

        c_row = QHBoxLayout()
        u_new_chat_btn = QPushButton("+ New Chat")
        u_new_chat_btn.setObjectName("SecondaryBtn")
        u_new_chat_btn.clicked.connect(self._new_user_ai_chat)
        u_chats_btn = QPushButton("🕘 Recent Chats")
        u_chats_btn.setObjectName("SecondaryBtn")
        u_chats_btn.clicked.connect(self._open_user_chat_sessions)
        c_row.addWidget(u_new_chat_btn)
        c_row.addWidget(u_chats_btn)
        sr.addLayout(c_row)

        u_how_btn = QPushButton("❓ How to Use")
        u_how_btn.setObjectName("SecondaryBtn")
        u_how_btn.clicked.connect(self._open_how_to_use_dialog)
        sr.addWidget(u_how_btn)

        # Main Section: Clean ChatGPT-Style Full-Width Chat + Task Details Cards
        ai_card = MhCard()
        ur = QVBoxLayout(ai_card)
        ur.setContentsMargins(16, 14, 16, 14)
        ur.setSpacing(8)

        self.user_ai_chat = ChatSectionWidget(self)
        self.user_ai_input = self.user_ai_chat.input_box
        self.user_voice_btn = self.user_ai_chat.mic_btn
        self.user_ai_chat.send_requested.connect(lambda _txt: self._ask_user_ai(speak_reply=False))
        self.user_ai_chat.mic_requested.connect(self._voice_user_ai)
        self.user_ai_chat.speak_requested.connect(lambda txt: self._speak_text(txt))
        self.user_ai_chat.regenerate_requested.connect(self._regenerate_last_user_ai)
        self.user_ai_chat.cancel_requested.connect(self._cancel_active_ai_agent)
        self.user_ai_chat.pause_requested.connect(self._pause_active_ai_agent)
        self.user_ai_chat.resume_requested.connect(self._resume_active_ai_agent)
        self.user_ai_chat.view_action_requested.connect(self._handle_view_action)
        self.user_ai_chat.correction_requested.connect(self._handle_correction_dialog)
        self.user_ai_chat.memory_manage_requested.connect(self._open_memory_dialog)
        ur.addWidget(self.user_ai_chat, 1)

        self.user_ai_chat.move_controls_to_sidebar(sr)
        sr.addStretch(1)

        self.ai_splitter.addWidget(ai_side)
        self.ai_splitter.addWidget(ai_card)
        self.ai_splitter.setSizes([260, 1000])
        ai_side.show()  # Always keep AI Operator sidebar visible
        ai_p_l.addWidget(self.ai_splitter, 1)

        self._new_user_ai_chat()
        self._refresh_recent_chats_sidebar()
        self.nav_stack.addWidget(ai_page)

        # ---------------- PAGE 2: REMOTE & FILES ----------------
        remote_page = QWidget()
        rp_l = QVBoxLayout(remote_page)
        rp_l.setContentsMargins(24, 18, 24, 20)
        rp_l.setSpacing(14)

        rem_top = QHBoxLayout()
        rem_top.setSpacing(14)

        peers_card = MhCard()
        pl_l = QVBoxLayout(peers_card)
        pl_l.setContentsMargins(18, 16, 18, 16)
        pl_l.setSpacing(8)
        pl_l.addWidget(QLabel("PAIRED DEVICES & TWO-WAY FILE TRANSFER"))

        u_conn_row = QHBoxLayout()
        self.user_code_input = QLineEdit()
        self.user_code_input.setPlaceholderText("Enter Fixed Pair ID (6 digits)")
        self.user_code_input.setMaxLength(10)
        self.user_code_input.returnPressed.connect(lambda: self._start_remote_connect(self.user_code_input.text()))
        u_conn_row.addWidget(self.user_code_input, 1)
        self.user_connect_btn = QPushButton("Connect")
        self.user_connect_btn.setObjectName("PrimaryBtn")
        self.user_connect_btn.clicked.connect(lambda: self._start_remote_connect(self.user_code_input.text()))
        u_conn_row.addWidget(self.user_connect_btn)
        pl_l.addLayout(u_conn_row)

        self.user_peers_list = QListWidget()
        self.user_peers_list.itemDoubleClicked.connect(lambda _: self._reconnect_user_peer())
        pl_l.addWidget(self.user_peers_list, 1)

        u_peer_btns = QHBoxLayout()
        for b_txt, b_obj, b_cb in (
            ("Reconnect", "PrimaryBtn", self._reconnect_user_peer),
            ("Unpair", "SecondaryBtn", self._unpair_selected_user_peer),
            ("Delete", "DangerBtn", self._delete_selected_user_peer),
            ("AC / WoL ON", "SecondaryBtn", self._wake_user_peer),
        ):
            b = QPushButton(b_txt)
            b.setObjectName(b_obj)
            b.clicked.connect(b_cb)
            u_peer_btns.addWidget(b)
        pl_l.addLayout(u_peer_btns)

        u_hist_row = QHBoxLayout()
        for h_txt, h_cb in (
            ("🕘 Paired History", self._open_user_pairing_history),
            ("📤 Send File", self._user_send_file_dialog),
            ("📥 Receive / Transfers", self._user_receive_file_dialog),
        ):
            hb = QPushButton(h_txt)
            hb.setObjectName("SecondaryBtn")
            hb.clicked.connect(h_cb)
            u_hist_row.addWidget(hb)
        pl_l.addLayout(u_hist_row)
        rem_top.addWidget(peers_card, 1)

        pc_card = MhCard()
        pc_card_l = QVBoxLayout(pc_card)
        pc_card_l.setContentsMargins(14, 14, 14, 14)
        pc_card_l.addWidget(self._build_computers_tab(), 1)
        rem_top.addWidget(pc_card, 2)

        rp_l.addLayout(rem_top, 1)
        self.nav_stack.addWidget(remote_page)

        # ---------------- PAGE 3: TOOLS & AUTOMATION ----------------
        tools_page = QWidget()
        tp_l = QVBoxLayout(tools_page)
        tp_l.setContentsMargins(24, 18, 24, 20)
        tp_l.setSpacing(14)

        tools_grid_card = MhCard()
        tg_outer = QVBoxLayout(tools_grid_card)
        tg_outer.setContentsMargins(18, 16, 18, 16)
        tg_hdr = QLabel("TOOLS & AUTOMATION SUITE")
        tg_hdr.setObjectName("SectionHeader")
        tg_outer.addWidget(tg_hdr)

        tg = QGridLayout()
        tg.setSpacing(10)
        tool_cards = [
            ("🌐", "Browser & Web", "Chrome, Edge, WhatsApp Web, Gmail", lambda: BrowserControlDialog(self._get_operator_runtime()["router"], self).exec()),
            ("📁", "File Manager", "Browse, search, create & move files", lambda: FileManagerDialog(self._get_operator_runtime()["router"], self).exec()),
            ("🔌", "MCP Server", "JSON-RPC 2.0 tool host (/mcp)", lambda: MCPServerDialog(self._get_operator_runtime()["mcp"], self._get_operator_runtime()["port"], self).exec()),
            ("🤖", "AI Tools", "ChatGPT, Gemini & Claude", lambda: AIToolsDialog(self._get_operator_runtime()["ai_tools"], self).exec()),
            ("💓", "System Health", "CPU, RAM, Disk & Battery diagnostics", lambda: SystemHealthDialog(self._get_operator_runtime()["router"], self).exec()),
            ("🔐", "Credentials Vault", "Encrypted API keys & tokens", lambda: CredentialsManagerDialog(self._get_operator_runtime()["credentials"], self).exec()),
        ]
        for idx, (ico, t_title, t_sub, t_cb) in enumerate(tool_cards):
            btn = AnimatedCardButton(ico, t_title, t_sub, tools_grid_card)
            btn.clicked.connect(t_cb)
            tg.addWidget(btn, idx // 3, idx % 3)
        tg_outer.addLayout(tg)
        tp_l.addWidget(tools_grid_card)

        apps_card = MhCard()
        ac_l = QVBoxLayout(apps_card)
        ac_l.setContentsMargins(14, 14, 14, 14)
        ac_l.addWidget(self._build_apps_tab(), 1)
        tp_l.addWidget(apps_card, 1)
        self.nav_stack.addWidget(tools_page)

        # ---------------- PAGE 4: ACTIVITY & SECURITY ----------------
        sec_page = QWidget()
        sp_l = QVBoxLayout(sec_page)
        sp_l.setContentsMargins(24, 18, 24, 20)
        sp_l.setSpacing(14)

        access_card = MhCard()
        acc_l = QVBoxLayout(access_card)
        acc_l.setContentsMargins(18, 16, 18, 16)
        acc_l.setSpacing(10)
        acc_hdr = QLabel("OWNER ACCESS MODE (6 LEVELS)")
        acc_hdr.setObjectName("SectionHeader")
        acc_l.addWidget(acc_hdr)
        acc_row = QHBoxLayout()
        self.user_access_combo = QComboBox()
        for m in AccessMode:
            self.user_access_combo.addItem(ACCESS_MODE_LABELS[m], m.value)
        idx_mode = self.user_access_combo.findData(cur_mode.value)
        if idx_mode >= 0:
            self.user_access_combo.setCurrentIndex(idx_mode)
        self.user_access_combo.currentIndexChanged.connect(self._on_access_mode_changed)
        acc_row.addWidget(self.user_access_combo, 1)

        rev_btn = QPushButton("Emergency Revoke (Observer)")
        rev_btn.setObjectName("DangerBtn")
        rev_btn.clicked.connect(self._revoke_access_mode)
        acc_row.addWidget(rev_btn)

        app_btn = QPushButton("🛡️ Approval Center")
        app_btn.setObjectName("SecondaryBtn")
        app_btn.clicked.connect(lambda: ApprovalCenterDialog(self._get_operator_runtime()["approvals"], self._get_operator_runtime()["router"], self).exec())
        acc_row.addWidget(app_btn)

        task_btn = QPushButton("📋 Task History")
        task_btn.setObjectName("SecondaryBtn")
        task_btn.clicked.connect(lambda: TasksAndHistoryDialog(self._get_operator_runtime()["tasks"], title="Task History", parent=self).exec())
        acc_row.addWidget(task_btn)
        acc_l.addLayout(acc_row)
        sp_l.addWidget(access_card)

        log_card = MhCard()
        l_layout = QVBoxLayout(log_card)
        l_layout.setContentsMargins(18, 16, 18, 16)
        l_layout.setSpacing(8)
        l_hdr_row = QHBoxLayout()
        sec2 = QLabel("LIVE SESSION & AUDIT LOG")
        sec2.setObjectName("SectionHeader")
        l_hdr_row.addWidget(sec2, 1)
        exp_btn = QPushButton("📄 Export Logs")
        exp_btn.setObjectName("SecondaryBtn")
        exp_btn.clicked.connect(lambda: LogsReportDialog(self._get_operator_runtime()["audit_path"], self).exec())
        l_hdr_row.addWidget(exp_btn)
        l_layout.addLayout(l_hdr_row)

        self.status_lbl = QLabel("Bridge: Starting on port 8765...")
        self.status_lbl.setObjectName("ValueLabel")
        self.remote_lbl = QLabel("Live Screen Viewer: None")
        self.remote_lbl.setObjectName("ValueLabel")
        self.paired_lbl = QLabel("Paired Devices: None")
        self.paired_lbl.setObjectName("MutedLabel")
        self.paired_lbl.setWordWrap(True)
        l_layout.addWidget(self.status_lbl)
        l_layout.addWidget(self.remote_lbl)
        l_layout.addWidget(self.paired_lbl)

        self.log_box = QTextEdit()
        self.log_box.setObjectName("LogBox")
        self.log_box.setReadOnly(True)
        l_layout.addWidget(self.log_box, 1)
        sp_l.addWidget(log_card, 1)
        self.nav_stack.addWidget(sec_page)

        # ---------------- PAGE 5: SETTINGS & ADMIN ----------------
        set_page = QWidget()
        stp_l = QVBoxLayout(set_page)
        stp_l.setContentsMargins(24, 18, 24, 20)
        stp_l.setSpacing(14)

        upd_card = MhCard()
        uc_l = QVBoxLayout(upd_card)
        uc_l.setContentsMargins(18, 16, 18, 16)
        uc_l.setSpacing(10)
        upd_hdr = QLabel(f"SOFTWARE UPDATE & SYSTEM CONTROLS (v{DESKTOP_VERSION})")
        upd_hdr.setObjectName("SectionHeader")
        uc_l.addWidget(upd_hdr)

        upd_row = QHBoxLayout()
        self.check_update_btn = QPushButton("Check for Updates")
        self.check_update_btn.setObjectName("SecondaryBtn")
        self.check_update_btn.clicked.connect(self._check_desktop_update)
        self.update_now_btn = QPushButton("Update Now")
        self.update_now_btn.setObjectName("PrimaryBtn")
        self.update_now_btn.clicked.connect(self._install_desktop_update)
        self.autostart_btn = QPushButton("Auto-Start: ON" if is_windows_autostart_enabled() else "Auto-Start: OFF")
        self.autostart_btn.setObjectName("SecondaryBtn")
        self.autostart_btn.clicked.connect(self._toggle_autostart)
        self.web_btn = QPushButton("Open Web Console")
        self.web_btn.setObjectName("SecondaryBtn")
        self.web_btn.clicked.connect(lambda: __import__("webbrowser").open("https://relay.mediazhub.com/"))
        self.toggle_btn = QPushButton("Stop Bridge")
        self.toggle_btn.setObjectName("DangerBtn")
        self.toggle_btn.clicked.connect(self._toggle_bridge)
        for w in (self.check_update_btn, self.update_now_btn, self.autostart_btn, self.web_btn, self.toggle_btn):
            upd_row.addWidget(w)
        uc_l.addLayout(upd_row)

        self.update_progress_bar = QProgressBar()
        self.update_progress_bar.setRange(0, 100)
        self.update_progress_bar.setValue(0)
        self.update_progress_bar.hide()
        uc_l.addWidget(self.update_progress_bar)

        self.restart_update_btn = QPushButton("Restart to Update")
        self.restart_update_btn.setObjectName("PrimaryBtn")
        self.restart_update_btn.clicked.connect(self._apply_pending_update)
        self.restart_update_btn.hide()
        uc_l.addWidget(self.restart_update_btn)
        self._pending_update_cmd = ""

        self.update_status_lbl = QLabel("Update Status: Ready")
        self.update_status_lbl.setObjectName("MutedLabel")
        uc_l.addWidget(self.update_status_lbl)
        stp_l.addWidget(upd_card)

        plan_card = MhCard()
        pl_l = QVBoxLayout(plan_card)
        pl_l.setContentsMargins(16, 14, 16, 14)
        pl_l.setSpacing(10)
        pl_hdr = QLabel("ACCOUNT, PLAN & AUTONOMY SETTINGS")
        pl_hdr.setObjectName("SectionHeader")
        pl_l.addWidget(pl_hdr)
        sess = load_saved_customer_session() or {}
        self.plan_summary_lbl = QLabel(
            f"User: {sess.get('display_name', 'Guest')}  •  Plan: {str(sess.get('plan_tier', 'free_trial')).upper()}"
        )
        self.plan_summary_lbl.setObjectName("ValueLabel")
        pl_l.addWidget(self.plan_summary_lbl)
        self.autonomy_combo = QComboBox()
        self.autonomy_combo.addItems([m.value for m in AutonomyMode])
        pl_l.addWidget(self.autonomy_combo)
        upgrade_btn = QPushButton("Account / Upgrade Plan (Razorpay)")
        upgrade_btn.setObjectName("PrimaryBtn")
        upgrade_btn.clicked.connect(self._open_onboarding_wizard)
        pl_l.addWidget(upgrade_btn)
        pl_l.addStretch(1)
        stp_l.addWidget(plan_card, 1)
        self.nav_stack.addWidget(set_page)
        self.nav_stack.addWidget(self._build_knowledge_page())

        from .agent_center_ui import AgentCenterView, TaskMonitorView
        from .agents import AgentRegistry
        from .floating_mini_ui import FloatingMiniAssistant, WindowPositionManager
        from .persistence import get_operator_db

        self._ui_agent_registry = AgentRegistry.build_default()
        self.user_ai_chat.refresh_agents(self._ui_agent_registry)

        self.agent_center_view = AgentCenterView(self._ui_agent_registry, get_operator_db(), self)
        self.task_monitor_view = TaskMonitorView(
            get_operator_db(),
            on_retry_command=self._submit_external_command,
            on_cancel_task=self._cancel_task_by_id,
            parent=self,
        )
        self.nav_stack.addWidget(self.agent_center_view)
        self.nav_stack.addWidget(self.task_monitor_view)

        self._mini_pos_mgr = WindowPositionManager()
        self.mini_assistant = FloatingMiniAssistant(
            agent_registry=self._ui_agent_registry,
            pos_manager=self._mini_pos_mgr,
            parent=None,
        )
        self._sync_agent_selection(self._mini_pos_mgr.data.get("default_agent", "auto"))
        self.user_ai_chat.agent_changed.connect(self._on_main_agent_changed)
        self.mini_assistant.agent_changed.connect(self._on_mini_agent_changed)
        self.mini_assistant.command_submitted.connect(self._on_mini_command)
        self.mini_assistant.expand_main_requested.connect(self._expand_from_mini)
        self.mini_assistant.mic_requested.connect(self._voice_user_ai)
        self.mini_assistant.theme_cycle_requested.connect(self.cycle_theme)
        self._screen_observer_agent = self._ui_agent_registry.get("ScreenObserverAgent")
        self._last_observer_error_key = ""
        self.mini_assistant.observer_toggled.connect(self._on_observer_toggled)
        self.mini_assistant.visibility_changed.connect(
            lambda vis: hasattr(self, "top_mini_btn") and self.top_mini_btn.setText("✨ Mini: On" if vis else "✨ Mini: Off")
        )

        from PySide6.QtGui import QKeySequence, QShortcut

        self._mini_shortcut = QShortcut(QKeySequence(str(self._mini_pos_mgr.data.get("global_shortcut") or "Ctrl+Alt+M")), self)
        self._mini_shortcut.activated.connect(self._toggle_mini_assistant)

        self._refresh_bt_devices()
        self._apply_role_ui()
        self._new_user_ai_chat()
        self._switch_page(0)  # Open Dashboard after splash screen
        if self._mini_pos_mgr.data.get("enabled_on_startup", True):
            self.mini_assistant.show_mini()
        self.setCentralWidget(root)
        self._enable_universal_text_copy()

    def _build_knowledge_page(self) -> QWidget:
        from .knowledge_base import PersonalKnowledgeBase

        kb = PersonalKnowledgeBase()
        self._kb_engine = kb
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        hdr = QLabel("Personal Knowledge Base & Learning Center", page)
        hdr.setStyleSheet("font-size:18px; font-weight:700; color:#F8FAFC;")
        lay.addWidget(hdr)

        top_row = QHBoxLayout()
        kb_combo = QComboBox(page)
        for item in kb.list_kbs():
            kb_combo.addItem(f"{item['name']} ({item['kb_id']})", item["kb_id"])
        self.kb_combo = kb_combo
        top_row.addWidget(kb_combo, 2)

        upload_btn = QPushButton("Upload File (PDF/DOCX/XLSX/TXT/IMG/ZIP)", page)
        upload_btn.setObjectName("PrimaryBtn")
        top_row.addWidget(upload_btn)

        url_in = QLineEdit(page)
        url_in.setPlaceholderText("Paste public https:// URL to index...")
        top_row.addWidget(url_in, 2)
        url_btn = QPushButton("Index URL", page)
        top_row.addWidget(url_btn)
        lay.addLayout(top_row)

        search_row = QHBoxLayout()
        q_in = QLineEdit(page)
        q_in.setPlaceholderText("Search your knowledge base...")
        search_row.addWidget(q_in, 3)
        q_btn = QPushButton("Search Knowledge", page)
        search_row.addWidget(q_btn)
        lay.addLayout(search_row)

        kb_out = QTextEdit(page)
        kb_out.setReadOnly(True)
        self.kb_results_box = kb_out
        lay.addWidget(kb_out, 1)

        def _refresh_docs() -> None:
            cur_kb = str(kb_combo.currentData() or "")
            docs = kb.list_documents(cur_kb or None)
            lines = [f"Indexed Documents ({len(docs)}):"]
            for d in docs[:30]:
                lines.append(f"- [{d['status']}] {d['title']} ({d['source_type']}) -> {d['source_ref']}")
            kb_out.setPlainText("\n".join(lines))

        def _on_upload() -> None:
            path, _ = QFileDialog.getOpenFileName(
                page,
                "Select Knowledge File",
                "",
                "Documents (*.pdf *.docx *.xlsx *.csv *.txt *.md *.pptx *.png *.jpg *.zip);;All Files (*)",
            )
            if not path:
                return
            try:
                res = kb.ingest_file(str(kb_combo.currentData() or "kb-personal"), path)
                kb_out.setPlainText(f"Indexed: {res['title']} ({res['chunks']} chunks)")
            except Exception as exc:  # noqa: BLE001
                kb_out.setPlainText(f"Upload error: {exc}")

        def _on_url() -> None:
            u = url_in.text().strip()
            if not u:
                return
            try:
                res = kb.ingest_url(str(kb_combo.currentData() or "kb-personal"), u)
                url_in.clear()
                kb_out.setPlainText(f"Indexed URL: {res['title']} ({res['chunks']} chunks)")
            except Exception as exc:  # noqa: BLE001
                kb_out.setPlainText(f"URL error: {exc}")

        def _on_search() -> None:
            hits = kb.search(q_in.text().strip(), kb_ids=[str(kb_combo.currentData() or "kb-personal")])
            if not hits:
                kb_out.setPlainText("No matching knowledge passages found.")
                return
            kb_out.setPlainText(
                "\n\n".join(f"[{h['kb_name']} / {h['title']}] (score={h['score']})\n{h['snippet']}\nSource: {h['source_ref']}" for h in hits)
            )

        upload_btn.clicked.connect(_on_upload)
        url_btn.clicked.connect(_on_url)
        q_btn.clicked.connect(_on_search)
        kb_combo.currentIndexChanged.connect(lambda _: _refresh_docs())
        _refresh_docs()
        return page

    def _make_metric_tile(self, grid: QGridLayout, row: int, col: int, title: str) -> tuple[QLabel, QProgressBar]:
        tile = QFrame()
        tile.setObjectName("SubTile")
        tl = QVBoxLayout(tile)
        tl.setContentsMargins(10, 8, 10, 8)
        tl.setSpacing(6)
        top = QHBoxLayout()
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("color: #94A3B8; font-size: 11px; font-weight: 600;")
        lbl_v = QLabel("0%")
        lbl_v.setStyleSheet("color: #F8FAFC; font-size: 13px; font-weight: 700;")
        top.addWidget(lbl_t, 1)
        top.addWidget(lbl_v)
        tl.addLayout(top)
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(False)
        tl.addWidget(bar)
        grid.addWidget(tile, row, col)
        return lbl_v, bar

    def _enable_universal_text_copy(self) -> None:
        """Allow selecting & copying text from any informational label across all pages."""
        for lbl in self.findChildren(QLabel):
            lbl.setTextInteractionFlags(
                lbl.textInteractionFlags() | Qt.TextInteractionFlag.TextSelectableByMouse
            )

    def _toggle_left_sidebar(self) -> None:
        if hasattr(self, "left_sidebar"):
            show_now = self.left_sidebar.isHidden()
            self._sidebar_user_hidden = not show_now
            self.left_sidebar.setVisible(show_now)
            if show_now:
                self._refresh_recent_chats_sidebar()

    def _toggle_operator_panel(self) -> None:
        if hasattr(self, "ai_operator_panel"):
            self.ai_operator_panel.setVisible(self.ai_operator_panel.isHidden())

    def _refresh_recent_chats_sidebar(self) -> None:
        if not hasattr(self, "recent_chats_list"):
            return
        self.recent_chats_list.clear()
        self._sidebar_sessions = self._load_chat_sessions()
        for s in self._sidebar_sessions:
            title = str(s.get("title") or "Chat")
            self.recent_chats_list.addItem(title)

    def _on_recent_chat_clicked(self, _item: Any) -> None:
        idx = self.recent_chats_list.currentRow()
        sessions = getattr(self, "_sidebar_sessions", [])
        if 0 <= idx < len(sessions):
            self._open_chat_session(sessions[idx])
            self._switch_page(1)

    def _open_chat_session(self, sel: dict[str, Any]) -> None:
        self._current_chat_id = str(sel.get("id") or f"chat-{int(time.time())}")
        self._user_chat_history = list(sel.get("messages") or [])
        self.user_ai_chat.clear()
        for m in self._user_chat_history:
            self.user_ai_chat.add_message(m["role"], m["text"])
        try:
            from .persistence import get_operator_db

            for det in get_operator_db().list_chat_task_details(
                self._current_chat_id,
                user_id=os.environ.get("USERNAME", "default"),
            ):
                self.user_ai_chat.load_task_detail_record(det)
        except Exception:
            pass
        self._save_user_chat_history()

    def _toggle_secondary_nav(self) -> None:
        visible = any(b.isVisible() for b in getattr(self, "_secondary_nav_buttons", []))
        for b in getattr(self, "_secondary_nav_buttons", []):
            b.setVisible(not visible)
        if hasattr(self, "_more_nav_btn"):
            self._more_nav_btn.setText("☰  Hide Menus ▴" if not visible else "☰  More Menus ▾")

    def _open_onboarding_wizard(self) -> None:
        dlg = OnboardingWizardDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            sess = load_saved_customer_session() or {}
            if hasattr(self, "plan_summary_lbl"):
                self.plan_summary_lbl.setText(
                    f"User: {sess.get('display_name', 'Guest')}  •  Plan: {str(sess.get('plan_tier', 'free_trial')).upper()}"
                )

    def _switch_page(self, index: int) -> None:
        if hasattr(self, "nav_stack"):
            self.nav_stack.setCurrentIndex(index)
        if hasattr(self, "left_sidebar"):
            # Chat menu lives only beside the Chat Box, never on Dashboard
            if index == 0:
                self.left_sidebar.hide()
            elif index == 1:
                self.left_sidebar.setVisible(not getattr(self, "_sidebar_user_hidden", False))
        for i, btn in enumerate(getattr(self, "_nav_buttons", [])):
            btn.setProperty("active", i == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _copy_pair_code(self) -> None:
        txt = self.user_code_lbl.text().replace(" ", "").replace("PairID:", "").strip()
        if txt and txt != "—":
            QApplication.clipboard().setText(txt)
            self.dash_pair_status_lbl.setText(f"Pair ID {txt} copied to clipboard.")

    def _hero_start_voice(self) -> None:
        self._switch_page(1)
        if not getattr(self, "_user_live_voice", False):
            self._toggle_live_voice_mode()

    def _build_admin_panel_tab(self) -> QWidget:
        tab = QWidget()
        v = QVBoxLayout(tab)
        row = QHBoxLayout()
        row.setSpacing(16)

        # Left: Important Admin Settings & Account Passwords
        settings_card = MhCard()
        s_layout = QVBoxLayout(settings_card)
        s_layout.setContentsMargins(18, 16, 18, 16)
        s_layout.setSpacing(10)

        s_hdr = QLabel("ADMIN CONTROLS & PERMISSIONS")
        s_hdr.setObjectName("SectionHeader")
        s_layout.addWidget(s_hdr)

        self.chk_allow_input = QCheckBox("Allow Remote Touch & Mouse Control")
        self.chk_allow_input.setChecked(True)
        self.chk_allow_voice = QCheckBox("Allow Voice & Text Commands")
        self.chk_allow_voice.setChecked(True)
        self.chk_allow_apps = QCheckBox("Allow Remote App Launches")
        self.chk_allow_apps.setChecked(True)
        for chk in (self.chk_allow_input, self.chk_allow_voice, self.chk_allow_apps):
            chk.setStyleSheet("color: #E5E5EA;")
            chk.stateChanged.connect(self._sync_admin_policy)
            s_layout.addWidget(chk)

        disc_btn = QPushButton("Disconnect Active Remote User")
        disc_btn.setObjectName("SecondaryBtn")
        disc_btn.clicked.connect(self._disconnect_remote)
        s_layout.addWidget(disc_btn)

        pw_hdr = QLabel("CHANGE ACCOUNT PASSWORD")
        pw_hdr.setObjectName("SectionHeader")
        s_layout.addWidget(pw_hdr)
        self.pw_role_combo = QComboBox()
        self.pw_role_combo.addItems(["admin", "user"])
        self.pw_new_input = QLineEdit()
        self.pw_new_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw_new_input.setPlaceholderText("New password (min 4 chars)")
        self.pw_new_input.setStyleSheet(
            "background:#0E0E10; color:#FFF; border:1px solid rgba(255,255,255,0.14); border-radius:8px; padding:8px;"
        )
        pw_btn = QPushButton("Update Password")
        pw_btn.setObjectName("PrimaryBtn")
        pw_btn.clicked.connect(self._change_account_password)
        s_layout.addWidget(self.pw_role_combo)
        s_layout.addWidget(self.pw_new_input)
        s_layout.addWidget(pw_btn)
        s_layout.addStretch(1)

        # Right: Live User & Activity Tracker
        track_card = MhCard()
        t_layout = QVBoxLayout(track_card)
        t_layout.setContentsMargins(18, 16, 18, 16)
        t_layout.setSpacing(10)

        t_hdr = QLabel("LIVE USER & ACTIVITY TRACKER")
        t_hdr.setObjectName("SectionHeader")
        t_layout.addWidget(t_hdr)

        self.admin_active_lbl = QLabel("Active Controller: None")
        self.admin_active_lbl.setObjectName("ValueLabel")
        t_layout.addWidget(self.admin_active_lbl)

        self.admin_tracker_box = QTextEdit()
        self.admin_tracker_box.setObjectName("LogBox")
        self.admin_tracker_box.setReadOnly(True)
        t_layout.addWidget(self.admin_tracker_box, 1)

        row.addWidget(settings_card, 1)
        row.addWidget(track_card, 1)
        v.addLayout(row, 1)
        return tab

    def _sync_admin_policy(self) -> None:
        if self._bridge_thread and self._bridge_thread.app is not None:
            self._bridge_thread.app.state.policy = {
                "allow_remote_input": self.chk_allow_input.isChecked(),
                "allow_voice_commands": self.chk_allow_voice.isChecked(),
                "allow_app_launches": self.chk_allow_apps.isChecked(),
            }

    def _change_account_password(self) -> None:
        role = self.pw_role_combo.currentText()
        pw = self.pw_new_input.text().strip()
        if self._accounts.update_password(role, pw):
            self.pw_new_input.clear()
            QMessageBox.information(self, "MH Assistant", f"Updated {role} password.")
        else:
            QMessageBox.warning(self, "MH Assistant", "Password must be at least 4 characters.")

    def _open_login_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("MH Assistant • Account Login")
        dlg.setFixedSize(360, 230)
        dlg.setStyleSheet("background-color: #141416; color: #FFFFFF;")
        v = QVBoxLayout(dlg)
        v.setSpacing(10)
        user_inp = QLineEdit("admin" if self._role == "user" else "user")
        user_inp.setPlaceholderText("Username (admin or user)")
        pw_inp = QLineEdit()
        pw_inp.setEchoMode(QLineEdit.EchoMode.Password)
        pw_inp.setPlaceholderText("Password (default: admin123 / user123)")
        for inp in (user_inp, pw_inp):
            inp.setStyleSheet(
                "background:#0E0E10; color:#FFF; border:1px solid rgba(255,255,255,0.14); border-radius:8px; padding:8px;"
            )
            v.addWidget(inp)
        btn = QPushButton("Sign In")
        btn.setObjectName("PrimaryBtn")

        def _do_login() -> None:
            role = self._accounts.authenticate(user_inp.text(), pw_inp.text())
            if role is None:
                QMessageBox.warning(dlg, "Login Failed", "Invalid username or password.")
                return
            self._role = role
            self._apply_role_ui()
            dlg.accept()

        btn.clicked.connect(_do_login)
        v.addWidget(btn)
        dlg.exec()

    def _apply_role_ui(self) -> None:
        is_admin = self._role == "admin"
        self.role_btn.setText("MH Admin ▾" if is_admin else "Owner ▾")
        if hasattr(self, "sb_role_sub"):
            self.sb_role_sub.setText("Admin • Studio Unlocked" if is_admin else "Owner • Full access")

    def _build_computers_tab(self) -> QWidget:
        tab = QWidget()
        row = QHBoxLayout(tab)
        row.setSpacing(14)

        # Left: Paired & Saved Remote Devices (PC & Mobile) + Multi-Session Switcher
        saved_card = MhCard()
        s_layout = QVBoxLayout(saved_card)
        s_layout.setContentsMargins(18, 16, 18, 16)
        s_layout.setSpacing(10)

        s_hdr = QLabel("PAIRED & SAVED DEVICES (1-CLICK SWITCH)")
        s_hdr.setObjectName("SectionHeader")
        s_layout.addWidget(s_hdr)

        self.saved_peers_list = QListWidget()
        self.saved_peers_list.setStyleSheet(
            "background:#0E0E10; color:#FFF; border:1px solid rgba(255,255,255,0.14); border-radius:8px; padding:4px;"
        )
        self.saved_peers_list.itemDoubleClicked.connect(lambda _: self._connect_selected_peer())
        s_layout.addWidget(self.saved_peers_list, 1)

        s_btn_row = QHBoxLayout()
        switch_btn = QPushButton("Connect / Switch")
        switch_btn.setObjectName("PrimaryBtn")
        switch_btn.clicked.connect(self._connect_selected_peer)
        remove_btn = QPushButton("Remove")
        remove_btn.setObjectName("SecondaryBtn")
        remove_btn.clicked.connect(self._remove_selected_peer)
        disc_all_btn = QPushButton("Disconnect All")
        disc_all_btn.setObjectName("SecondaryBtn")
        disc_all_btn.clicked.connect(self._disconnect_all_remote_pcs)
        s_btn_row.addWidget(switch_btn)
        s_btn_row.addWidget(remove_btn)
        s_btn_row.addWidget(disc_all_btn)
        s_layout.addLayout(s_btn_row)

        # Right: Connect New Device (PC-to-PC or PC-to-Mobile)
        new_card = MhCard()
        c_layout = QVBoxLayout(new_card)
        c_layout.setContentsMargins(18, 16, 18, 16)
        c_layout.setSpacing(10)

        hdr = QLabel("CONNECT NEW DEVICE (6-DIGIT CODE)")
        hdr.setObjectName("SectionHeader")
        c_layout.addWidget(hdr)

        hint = QLabel("Enter the 6-digit Pairing Code shown on the other PC or Mobile:")
        hint.setObjectName("MutedLabel")
        hint.setWordWrap(True)
        c_layout.addWidget(hint)

        self.pc_code_input = QLineEdit()
        self.pc_code_input.setMaxLength(10)
        self.pc_code_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pc_code_input.setPlaceholderText("e.g. 482910")
        self.pc_code_input.setStyleSheet(
            "background:#0E0E10; color:#FFF; border:1px solid rgba(255,255,255,0.22); border-radius:10px; padding:14px; font-size:22px; font-weight:700; letter-spacing:4px;"
        )
        self.pc_code_input.returnPressed.connect(self._open_remote_pc)
        c_layout.addWidget(self.pc_code_input)

        self.connect_pc_btn = QPushButton("Pair & Connect")
        self.connect_pc_btn.setObjectName("PrimaryBtn")
        self.connect_pc_btn.clicked.connect(self._open_remote_pc)
        c_layout.addWidget(self.connect_pc_btn)

        self.pc_pair_status_lbl = QLabel("")
        self.pc_pair_status_lbl.setObjectName("MutedLabel")
        self.pc_pair_status_lbl.setWordWrap(True)
        c_layout.addWidget(self.pc_pair_status_lbl)
        c_layout.addStretch(1)

        row.addWidget(saved_card, 1)
        row.addWidget(new_card, 1)
        self._refresh_saved_peers_list()
        return tab

    def _load_saved_peers(self) -> list[dict[str, str]]:
        if not self._saved_peers_path.exists():
            return []
        try:
            data = json.loads(self._saved_peers_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [x for x in data if isinstance(x, dict) and x.get("host_id")]
        except Exception:
            pass
        return []

    def _save_peer_entry(
        self,
        host_id: str,
        relay_url: str,
        token: str,
        label: str = "",
        peer_type: str = "Computer (PC)",
    ) -> None:
        peers = [p for p in self._load_saved_peers() if p.get("host_id") != host_id]
        peers.insert(
            0,
            {
                "host_id": host_id,
                "label": label or host_id,
                "relay_url": relay_url,
                "token": token,
                "peer_type": peer_type,
            },
        )
        self._saved_peers_path.parent.mkdir(parents=True, exist_ok=True)
        self._saved_peers_path.write_text(json.dumps(peers, indent=2), encoding="utf-8")
        self._refresh_saved_peers_list()

    def _refresh_saved_peers_list(self) -> None:
        from PySide6.QtCore import QSize
        from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidgetItem, QPushButton, QWidget

        peers = self._load_saved_peers()
        lw_legacy = getattr(self, "saved_peers_list", None)
        if lw_legacy is not None:
            lw_legacy.clear()
            for peer in peers:
                hid = str(peer.get("host_id") or "")
                lbl = str(peer.get("label") or hid)
                ptype = str(peer.get("peer_type") or "PC")
                status = "CONNECTED" if hid in self._connected_peers else "SAVED"
                item = QListWidgetItem(f"[{status}] {lbl} ({ptype}) • {hid}")
                item.setData(Qt.ItemDataRole.UserRole, peer)
                lw_legacy.addItem(item)

        lw_user = getattr(self, "user_peers_list", None)
        if lw_user is not None:
            lw_user.clear()
            for peer in peers:
                hid = str(peer.get("host_id") or "")
                lbl = str(peer.get("label") or hid)
                ptype = str(peer.get("peer_type") or "PC")
                relay = str(peer.get("relay_url") or DEFAULT_CLOUDFLARE_RELAY).strip()
                token = str(peer.get("token") or "").strip()
                is_connected = hid in self._connected_peers

                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, peer)
                item.setSizeHint(QSize(0, 48))

                row_w = QWidget()
                row_l = QHBoxLayout(row_w)
                row_l.setContentsMargins(8, 4, 8, 4)
                row_l.setSpacing(6)

                dot = QLabel("●" if is_connected else "○")
                dot.setStyleSheet(
                    f"color: {'#34D399' if is_connected else '#71717A'}; font-size: 13px; background: transparent;"
                )
                row_l.addWidget(dot)

                title_lbl = QLabel(f"{lbl}  •  {'Connected' if is_connected else ptype}")
                title_lbl.setStyleSheet(
                    "color: #F4F4F5; font-size: 12px; font-weight: 600; background: transparent;"
                )
                row_l.addWidget(title_lbl, 1)

                if is_connected:
                    view_btn = QPushButton("View Window")
                    view_btn.setStyleSheet(
                        "QPushButton { background: #10B981; color: #052E16; border: none; border-radius: 6px; "
                        "padding: 4px 10px; font-size: 11px; font-weight: 700; }"
                        "QPushButton:hover { background: #34D399; }"
                    )
                    view_btn.clicked.connect(
                        lambda _=False, h=hid, r=relay, t=token, n=lbl: self._launch_remote_dialog(h, r, t, host_name=n)
                    )
                    row_l.addWidget(view_btn)

                    disc_btn = QPushButton("Disconnect")
                    disc_btn.setStyleSheet(
                        "QPushButton { background: rgba(239,68,68,0.16); color: #FCA5A5; "
                        "border: 1px solid rgba(239,68,68,0.45); border-radius: 6px; "
                        "padding: 4px 9px; font-size: 11px; font-weight: 600; }"
                        "QPushButton:hover { background: #DC2626; color: #FFFFFF; }"
                    )
                    disc_btn.clicked.connect(lambda _=False, h=hid: self._disconnect_peer(h))
                    row_l.addWidget(disc_btn)
                else:
                    conn_btn = QPushButton("Connect")
                    conn_btn.setStyleSheet(
                        "QPushButton { background: #2563EB; color: #FFFFFF; border: none; border-radius: 6px; "
                        "padding: 4px 12px; font-size: 11px; font-weight: 700; }"
                        "QPushButton:hover { background: #3B82F6; }"
                    )
                    conn_btn.clicked.connect(lambda _=False, p=dict(peer): self._connect_peer(p))
                    row_l.addWidget(conn_btn)

                lw_user.addItem(item)
                lw_user.setItemWidget(item, row_w)

    def _connect_peer(self, peer: dict[str, str]) -> None:
        hid = str(peer.get("host_id") or "").strip()
        lbl = str(peer.get("label") or hid).strip()
        if not hid:
            return
        self._connected_peers[hid] = peer
        self._set_remote_connect_state(
            True, f"Connected to {lbl} — click 'View Window' to open screen."
        )
        self._refresh_saved_peers_list()

    def _disconnect_peer(self, host_id: str) -> None:
        dlg = self._remote_dialogs.pop(host_id, None)
        if dlg is not None:
            dlg.close()
        self._connected_peers.pop(host_id, None)
        self._set_remote_connect_state(True, f"Disconnected from {host_id}.")
        self._refresh_saved_peers_list()

    def _disconnect_selected_user_peer(self) -> None:
        item = self.user_peers_list.currentItem()
        if item is None and self.user_peers_list.count() > 0:
            item = self.user_peers_list.item(0)
        if item is None:
            return
        peer = item.data(Qt.ItemDataRole.UserRole) or {}
        hid = str(peer.get("host_id") or "").strip()
        if hid:
            self._disconnect_peer(hid)

    def _reconnect_user_peer(self) -> None:
        item = self.user_peers_list.currentItem()
        if item is None and self.user_peers_list.count() > 0:
            item = self.user_peers_list.item(0)
        if item is None:
            return
        peer = dict(item.data(Qt.ItemDataRole.UserRole) or {})
        hid = str(peer.get("host_id") or "").strip()
        lbl = str(peer.get("label") or hid).strip()
        relay = str(peer.get("relay_url") or DEFAULT_CLOUDFLARE_RELAY).strip()
        token = str(peer.get("token") or "").strip()
        if not (hid and token):
            return
        if hid in self._connected_peers:
            self._launch_remote_dialog(hid, relay, token, host_name=lbl)
        else:
            self._connect_peer(peer)

    def _wake_user_peer(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        from .wol import send_magic_packet

        item = self.user_peers_list.currentItem()
        if item is None and self.user_peers_list.count() > 0:
            item = self.user_peers_list.item(0)
        if item is None:
            QMessageBox.information(self, "AC / WoL ON", "Select a saved PC first.")
            return
        peer = dict(item.data(Qt.ItemDataRole.UserRole) or {})
        mac = str(peer.get("mac_address") or "").strip()
        if not mac:
            entered, ok = QInputDialog.getText(
                self, "PC MAC Address", f"Enter MAC address for {peer.get('label', 'PC')} (e.g. AA:BB:CC:DD:EE:FF):"
            )
            if not ok or not entered.strip():
                return
            mac = entered.strip().upper()
            peers = self._load_saved_peers()
            for p in peers:
                if p.get("host_id") == peer.get("host_id"):
                    p["mac_address"] = mac
            self._saved_peers_path.write_text(json.dumps(peers, indent=2), encoding="utf-8")
            self._refresh_saved_peers_list()
        try:
            send_magic_packet(mac)
            QMessageBox.information(self, "AC / WoL ON", f"Wake-on-LAN Magic Packet sent to {mac}!")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "AC / WoL ON", f"Failed to send WoL: {exc}")

    def _refresh_bt_devices(self) -> None:
        from PySide6.QtCore import QSize
        from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidgetItem, QPushButton, QWidget

        lw = getattr(self, "user_bt_list", None)
        if lw is None:
            return
        lw.clear()
        devices = list_windows_bluetooth_devices()
        if not devices:
            lw.addItem("No paired Bluetooth earbuds/watch found. Click 'BT Settings' to pair.")
            return
        for dev in devices:
            name = str(dev.get("name") or "")
            cat = str(dev.get("category") or "Bluetooth")
            conn = bool(dev.get("connected"))
            inst_id = str(dev.get("instance_id") or "")
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, 38))
            rw = QWidget()
            rl = QHBoxLayout(rw)
            rl.setContentsMargins(6, 2, 6, 2)
            rl.setSpacing(6)
            dot = QLabel("●" if conn else "○")
            dot.setStyleSheet(f"color: {'#34D399' if conn else '#71717A'}; font-size: 12px; background: transparent;")
            rl.addWidget(dot)
            lbl = QLabel(f"{name} ({cat})")
            lbl.setStyleSheet("color: #E4E4E7; font-size: 11px; background: transparent;")
            rl.addWidget(lbl, 1)
            btn = QPushButton("Disconnect" if conn else "Connect")
            btn.setStyleSheet(
                "QPushButton { background: "
                + ("rgba(239,68,68,0.18)" if conn else "#2563EB")
                + "; color: #FFFFFF; border: none; border-radius: 5px; padding: 3px 8px; font-size: 10px; font-weight: 600; }"
            )
            btn.clicked.connect(
                lambda _=False, iid=inst_id, en=(not conn): (
                    toggle_windows_bluetooth_device(iid, enable=en),
                    self._refresh_bt_devices(),
                )
            )
            rl.addWidget(btn)
            lw.addItem(item)
            lw.setItemWidget(item, rw)

    def _render_user_chat_bubble(self, role: str, text: str) -> str:
        import html as _html
        import socket as _sock
        from datetime import datetime as _dt

        safe = _html.escape(text).replace("\n", "<br>")
        ts = _dt.now().strftime("%H:%M")
        pc_name = _sock.gethostname()
        if role == "user":
            return (
                "<table width='100%' cellspacing='0' cellpadding='2'><tr>"
                "<td width='20%'></td>"
                "<td align='right'>"
                "<div style='background:#005C4B; color:#FFFFFF; padding:8px 12px; "
                "border-radius:10px; display:inline-block; text-align:left;'>"
                f"<div style='font-size:10px; color:#A7F3D0; font-weight:700;'>You • {ts}</div>"
                f"<div style='font-size:12px; margin-top:2px;'>{safe}</div>"
                "</div></td></tr></table>"
            )
        return (
            "<table width='100%' cellspacing='0' cellpadding='2'><tr>"
            "<td align='left'>"
            "<div style='background:#1F2C34; color:#F4F4F5; padding:8px 12px; "
            "border-radius:10px; display:inline-block; text-align:left;'>"
            f"<div style='font-size:10px; color:#60A5FA; font-weight:700;'>{pc_name} (MH AI) • {ts}</div>"
            f"<div style='font-size:12px; margin-top:2px;'>{safe}</div>"
            "</div></td>"
            "<td width='20%'></td></tr></table>"
        )

    def _load_user_chat_history(self) -> None:
        self._user_chat_history = []
        if self._user_chat_history_path.exists():
            try:
                raw = json.loads(self._user_chat_history_path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    self._user_chat_history = [
                        {"role": str(x.get("role") or "user"), "text": str(x.get("text") or "")}
                        for x in raw
                        if isinstance(x, dict) and x.get("text")
                    ]
            except Exception:
                self._user_chat_history = []
        self.user_ai_chat.clear()
        for entry in self._user_chat_history:
            self.user_ai_chat.add_message(entry["role"], entry["text"])

    def _load_chat_sessions(self) -> list[dict[str, Any]]:
        if self._chat_sessions_path.exists():
            try:
                raw = json.loads(self._chat_sessions_path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    return [x for x in raw if isinstance(x, dict) and x.get("messages")]
            except Exception:
                pass
        return []

    def _save_current_to_sessions(self) -> None:
        if not self._user_chat_history:
            return
        try:
            sessions = self._load_chat_sessions()
            first_user = next(
                (m["text"] for m in self._user_chat_history if m.get("role") == "user" and m.get("text")),
                self._user_chat_history[0].get("text", "Chat"),
            )
            title = (first_user[:42] + "…") if len(first_user) > 42 else first_user
            entry = {
                "id": self._current_chat_id,
                "title": title,
                "updated_at": time.strftime("%Y-%m-%d %H:%M"),
                "messages": self._user_chat_history[-100:],
            }
            sessions = [s for s in sessions if s.get("id") != self._current_chat_id]
            sessions.insert(0, entry)
            self._chat_sessions_path.parent.mkdir(parents=True, exist_ok=True)
            self._chat_sessions_path.write_text(
                json.dumps(sessions[:50], indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _save_user_chat_history(self) -> None:
        try:
            self._user_chat_history_path.parent.mkdir(parents=True, exist_ok=True)
            self._user_chat_history_path.write_text(
                json.dumps(self._user_chat_history[-100:], indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass
        self._save_current_to_sessions()

    def _new_user_ai_chat(self) -> None:
        self._save_current_to_sessions()
        self._current_chat_id = f"chat-{int(time.time() * 1000)}"
        self._user_chat_history.clear()
        self._save_user_chat_history()
        self.user_ai_chat.clear()
        self._refresh_recent_chats_sidebar()

    def _append_user_chat_msg(self, role: str, text: str) -> None:
        self.user_ai_chat.add_message(role, text)
        self._user_chat_history.append({"role": role, "text": text})
        self._save_user_chat_history()

    def _regenerate_last_user_ai(self) -> None:
        last_q = next(
            (m["text"] for m in reversed(self._user_chat_history) if m.get("role") == "user" and m.get("text")),
            "",
        )
        if last_q:
            clean_q = last_q.removeprefix("[Mobile]").strip()
            self.user_ai_input.setText(clean_q)
            self._ask_user_ai(speak_reply=False)

    def _open_user_chat_sessions(self) -> None:
        sessions = self._load_chat_sessions()
        dlg = QDialog(self)
        dlg.setWindowTitle("Previous Chats — MH Assistant")
        dlg.resize(520, 400)
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel("Select a previous conversation to resume (persists across updates):"))
        lst = QListWidget(dlg)
        for s in sessions:
            lst.addItem(f"{s.get('title', 'Chat')}  •  {s.get('updated_at', '')}")
        if not sessions:
            lst.addItem("No previous chats saved yet.")
        v.addWidget(lst, 1)
        row = QHBoxLayout()
        open_btn = QPushButton("Open Chat")
        open_btn.setObjectName("PrimaryBtn")
        del_btn = QPushButton("Delete")
        del_btn.setObjectName("SecondaryBtn")
        row.addWidget(open_btn)
        row.addWidget(del_btn)
        v.addLayout(row)

        def _open_sel() -> None:
            r = lst.currentRow()
            if 0 <= r < len(sessions):
                self._open_chat_session(sessions[r])
                dlg.accept()

        def _del_sel() -> None:
            r = lst.currentRow()
            if 0 <= r < len(sessions):
                sessions.pop(r)
                self._chat_sessions_path.write_text(
                    json.dumps(sessions, indent=2, ensure_ascii=False), encoding="utf-8"
                )
                lst.takeItem(r)

        open_btn.clicked.connect(_open_sel)
        lst.itemDoubleClicked.connect(lambda _: _open_sel())
        del_btn.clicked.connect(_del_sel)
        dlg.exec()

    def _open_how_to_use_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("How to Use MH Assistant (English & Hindi)")
        dlg.resize(560, 440)
        v = QVBoxLayout(dlg)
        box = QTextEdit(dlg)
        box.setReadOnly(True)
        box.setStyleSheet("background:#141418; color:#F8FAFC; border:1px solid rgba(255,255,255,0.14); border-radius:10px; padding:10px; font-size:13px;")
        box.setPlainText(
            "=== ENGLISH ===\n"
            "1. Pair Device: Share your 6-digit Pairing Code or scan QR from Mobile.\n"
            "2. Remote Control: Enter another PC's code and click Reconnect to view & control screen.\n"
            "3. Voice / Siya Assistant: Tap the 3D Voice Orb or say 'Hello Siya' on Mobile — speak in Hindi, Hinglish, or English to operate your PC.\n"
            "4. File Transfer: Use Send File / Receive File (or drag & drop onto Remote PC screen) — received files save to Downloads\\MH-Transfers and auto-copy to clipboard (Ctrl+V).\n\n"
            "=== हिंदी / HINGLISH ===\n"
            "1. Device Pair Karein: Apna 6-digit code share karein ya Mobile se QR scan karein.\n"
            "2. Remote Control: Dusre PC ka code daalkar Reconnect dabayein aur screen control karein.\n"
            "3. Voice / Siya Assistant: 3D Voice Orb dabakar ya Mobile par 'Hello Siya' bolkar command dein — PC par kaam turant execute hoga.\n"
            "4. File Transfer: Send File / Receive File (ya Remote screen par Drag & Drop) use karein — files Downloads\\MH-Transfers mein save aur Ctrl+V ke liye ready hongi."
        )
        v.addWidget(box, 1)
        ok_btn = QPushButton("Got it")
        ok_btn.setObjectName("PrimaryBtn")
        ok_btn.clicked.connect(dlg.accept)
        v.addWidget(ok_btn)
        dlg.exec()

    def _open_user_pairing_history(self) -> None:
        pairing = self._bridge_thread.pairing if self._bridge_thread else None
        dlg = PairingHistoryDialog(
            pairing,
            self,
            on_reconnect=lambda did: self.dash_pair_status_lbl.setText(f"Re-enabled {did} — ready to connect!"),
        )
        dlg.exec()

    def _unpair_selected_user_peer(self) -> None:
        item = self.user_peers_list.currentItem()
        if item is None:
            return
        code = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if code in self._connected_peers:
            self._connected_peers[code]["status"] = "unpaired"
        self._save_saved_peers()
        self._refresh_user_peers_list()

    def _delete_selected_user_peer(self) -> None:
        item = self.user_peers_list.currentItem()
        if item is None:
            return
        code = str(item.data(Qt.ItemDataRole.UserRole) or "")
        self._connected_peers.pop(code, None)
        if code in self._remote_dialogs:
            self._remote_dialogs[code].close()
        self._save_saved_peers()
        self._refresh_user_peers_list()

    def _user_send_file_dialog(self) -> None:
        if self._remote_dialogs:
            first_dlg = next(iter(self._remote_dialogs.values()))
            first_dlg._send_file_to_remote()
            return
        QMessageBox.information(
            self,
            "Send File",
            "Connect to a remote PC first (via Reconnect), or drag & drop files directly onto the Remote PC window!",
        )

    def _user_receive_file_dialog(self) -> None:
        if self._remote_dialogs:
            first_dlg = next(iter(self._remote_dialogs.values()))
            first_dlg._open_receive_file_dialog()
            return
        dest = Path.home() / "Downloads" / "MH-Transfers"
        dest.mkdir(parents=True, exist_ok=True)
        os.startfile(str(dest))  # noqa: S606

    def _toggle_user_mute(self) -> None:
        self._user_mic_muted = not self._user_mic_muted
        self.user_mute_btn.setText("🔇 Muted" if self._user_mic_muted else "🎙 Unmuted")
        if self._user_mic_muted:
            self._user_live_voice = False
            self.user_voice_orb.set_state("idle")
            self.user_voice_state_lbl.setText("Mic Muted • Unmute to use Voice")

    def _stop_speaking(self) -> None:
        self._user_live_voice = False
        if self._tts_proc is not None and self._tts_proc.poll() is None:
            try:
                self._tts_proc.terminate()
            except Exception:
                pass
        self._tts_proc = None
        if hasattr(self, "user_voice_orb"):
            self.user_voice_orb.set_state("idle")
            self.user_voice_state_lbl.setText("Stopped • Tap Voice Orb to talk again")
        self._set_stop_button_visible(False)

    def _toggle_live_voice_mode(self) -> None:
        if self._user_mic_muted:
            self._toggle_user_mute()
        if self._tts_proc is not None and self._tts_proc.poll() is None:
            # Full-duplex barge-in: interrupt AI speech and immediately listen
            try:
                self._tts_proc.terminate()
            except Exception:
                pass
            self._tts_proc = None
            self._user_live_voice = True
            self._voice_user_ai()
            return
        if self._user_live_voice:
            self._stop_speaking()
            return
        self._user_live_voice = True
        self._voice_user_ai()

    def _speak_text(self, text: str, on_done=None) -> None:
        if self._tts_proc is not None and self._tts_proc.poll() is None:
            try:
                self._tts_proc.terminate()
            except Exception:
                pass
        cleaned = text.replace('"', "'").replace("\n", " ")[:400]
        if not cleaned.strip():
            if on_done:
                on_done()
            return
        if hasattr(self, "user_voice_orb"):
            self.user_voice_orb.set_state("speaking")
            self.user_voice_state_lbl.setText("Speaking... (Tap Orb or Stop to interrupt)")
        self._set_stop_button_visible(True)
        gender = self.user_ai_chat.selected_voice_gender() if hasattr(self, "user_ai_chat") else "female"
        from .neural_tts import spawn_neural_playback

        self._tts_proc = spawn_neural_playback(cleaned, gender=gender)
        if self._tts_proc is None:
            ps = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "$inVoice = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -match 'en-IN|hi-IN' -or $_.VoiceInfo.Name -match 'Heera|Ravi|Neerja|Prabhat|India' } | Select-Object -First 1; "
                "if ($inVoice) { $s.SelectVoice($inVoice.VoiceInfo.Name) }; "
                f"$s.Rate = {self._user_tts_rate}; "
                "$s.SetOutputToDefaultAudioDevice(); "
                f'$s.Speak("{cleaned}")'
            )
            self._tts_proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                close_fds=True,
            )
        poll_timer = QTimer(self)

        def _check_tts() -> None:
            if self._tts_proc is None or self._tts_proc.poll() is not None:
                poll_timer.stop()
                self._tts_proc = None
                if hasattr(self, "user_voice_orb"):
                    self.user_voice_orb.set_state("idle")
                    self.user_voice_state_lbl.setText(
                        "Live Chat Active • Listening..." if self._user_live_voice else "Tap Voice Orb for Live Chat"
                    )
                if on_done:
                    on_done()

        poll_timer.timeout.connect(_check_tts)
        poll_timer.start(200)

    def _voice_user_ai(self) -> None:
        if self._user_mic_muted:
            return
        if self._tts_proc is not None and self._tts_proc.poll() is None:
            try:
                self._tts_proc.terminate()
            except Exception:
                pass
            self._tts_proc = None
        self.user_voice_btn.setEnabled(False)
        self.user_voice_btn.setText("Listening...")
        if hasattr(self, "user_voice_orb"):
            self.user_voice_orb.set_state("listening")
            self.user_voice_state_lbl.setText("Listening... Speak naturally")
        self._set_stop_button_visible(True)

        class _ListenWorker(QThread):
            heard = Signal(str)

            def run(self) -> None:
                from .voice_stt import listen_and_transcribe

                try:
                    out = listen_and_transcribe(duration_sec=5.0)
                except Exception:
                    out = ""
                self.heard.emit(out)

        self._listen_worker = _ListenWorker(self)

        def _on_heard(txt: str) -> None:
            self.user_voice_btn.setEnabled(True)
            self.user_voice_btn.setText("🎙 Mic")
            if not txt:
                if self._user_live_voice and not self._user_mic_muted:
                    # Natural pause: stay in continuous live mode without terminating!
                    QTimer.singleShot(250, self._voice_user_ai)
                    return
                if hasattr(self, "user_voice_orb"):
                    self.user_voice_orb.set_state("idle")
                    self.user_voice_state_lbl.setText("Tap Voice Orb for Live Chat")
                self.user_ai_chat.add_message("ai", "Didn't catch that — please try again or type below.")
                return
            self.user_ai_input.setText(txt)
            self._ask_user_ai(speak_reply=True)

        self._listen_worker.heard.connect(_on_heard)
        self._listen_worker.start()

    def _set_stop_button_visible(self, active: bool) -> None:
        """Show the Stop button only while a task or voice process is actively running."""
        if hasattr(self, "user_stop_btn"):
            self.user_stop_btn.setVisible(bool(active))

    def _stop_all_ai_activity(self) -> None:
        """Stop voice/TTS, listening, and cancel any running AI task or coordinator."""
        self._stop_speaking()
        wt = getattr(self, "_ai_wait_timer", None)
        if wt is not None and wt.isActive():
            wt.stop()
        lw = getattr(self, "_listen_worker", None)
        if lw is not None and lw.isRunning():
            try:
                lw.requestInterruption()
                lw.quit()
            except Exception:
                pass
        if hasattr(self, "user_voice_btn"):
            self.user_voice_btn.setEnabled(True)
            self.user_voice_btn.setText("🎙 Mic")
        self._cancel_active_ai_agent()
        if hasattr(self, "user_ai_chat"):
            self.user_ai_chat._clear_processing()
        self._set_stop_button_visible(False)

    def _cancel_active_ai_agent(self) -> None:
        ag = getattr(self, "_active_desktop_agent", None)
        if ag is not None:
            ag.cancel()
        coord = getattr(self, "_main_coordinator", None)
        coord_tid = getattr(self, "_active_coord_task_id", "")
        if coord is not None and coord_tid:
            coord.cancel(coord_tid)
        self.user_ai_chat.update_agent_activity("cancelled", "Task cancelled by user")

    def _pause_active_ai_agent(self) -> None:
        ag = getattr(self, "_active_desktop_agent", None)
        if ag is not None:
            ag.pause("Paused by user")
        self.user_ai_chat.update_agent_activity("paused", "Task paused — click Resume to continue")

    def _resume_active_ai_agent(self) -> None:
        ag = getattr(self, "_active_desktop_agent", None)
        if ag is not None:
            ag.resume()
        self.user_ai_chat.update_agent_activity("executing", "Resuming task from checkpoint...")

    def _local_auth_headers(self) -> dict[str, str]:
        pairing = getattr(self._bridge_thread, "pairing", None) if self._bridge_thread else None
        code = pairing._active_code.pairing_code if (pairing and getattr(pairing, "_active_code", None)) else ""
        return {
            "x-device-id": "desktop-local",
            "x-device-token": f"paired-{code}" if code else "",
        }

    def _open_memory_dialog(self) -> None:
        import json as _json
        from datetime import datetime
        from PySide6.QtWidgets import QCheckBox, QDialog, QFileDialog, QHBoxLayout, QInputDialog, QListWidget, QMessageBox, QPushButton, QVBoxLayout
        from .memory_engine import get_memory_engine

        mem = get_memory_engine()
        dlg = QDialog(self)
        dlg.setWindowTitle("Memory & Learning Manager")
        dlg.resize(620, 440)
        lay = QVBoxLayout(dlg)

        learn_chk = QCheckBox("Enable background learning & personalization")
        learn_chk.setChecked(mem.enabled)
        learn_chk.toggled.connect(mem.set_enabled)
        lay.addWidget(learn_chk)

        lst = QListWidget()
        lay.addWidget(lst, 1)

        row_map: list[tuple[str, str, Any]] = []

        def _reload() -> None:
            lst.clear()
            row_map.clear()
            snap = mem.inspect_memory()
            for cat, items in snap.get("entries", {}).items():
                for k, meta in items.items():
                    ts = datetime.fromtimestamp(float(meta.get("updated_at") or 0)).strftime("%Y-%m-%d %H:%M")
                    src = meta.get("source", "user")
                    lst.addItem(f"[{cat}] {k} = {meta.get('value')}  (source: {src}, updated: {ts})")
                    row_map.append((cat, k, meta.get("value")))
            for wf in snap.get("workflows", []):
                lst.addItem(f"[workflow] {wf['goal_pattern']} (success: {wf['success_count']}x)")
                row_map.append(("__workflow__", wf["workflow_id"], wf))

        _reload()

        btns = QHBoxLayout()
        edit_btn = QPushButton("Edit Selected")
        del_btn = QPushButton("Delete Selected")
        clear_btn = QPushButton("Clear All")
        exp_btn = QPushButton("Export JSON")
        imp_btn = QPushButton("Import JSON")
        for b in (edit_btn, del_btn, clear_btn, exp_btn, imp_btn):
            btns.addWidget(b)
        lay.addLayout(btns)

        def _edit() -> None:
            idx = lst.currentRow()
            if idx < 0 or idx >= len(row_map):
                return
            cat, k, old_val = row_map[idx]
            if cat == "__workflow__":
                return
            txt, ok = QInputDialog.getText(dlg, "Edit Memory", f"New value for {cat}.{k}:", text=str(old_val))
            if ok:
                try:
                    mem.edit_entry(cat, k, txt)
                    _reload()
                except ValueError as exc:
                    QMessageBox.warning(dlg, "Blocked", str(exc))

        def _delete() -> None:
            idx = lst.currentRow()
            if idx < 0 or idx >= len(row_map):
                return
            cat, k, _ = row_map[idx]
            if cat != "__workflow__":
                mem.delete_entry(cat, k)
                _reload()

        def _clear() -> None:
            if QMessageBox.question(dlg, "Clear Memory", "Delete all local learned memories and workflows?") == QMessageBox.StandardButton.Yes:
                mem.clear_all()
                _reload()

        def _export() -> None:
            out_path, _ = QFileDialog.getSaveFileName(dlg, "Export Memory", "mh_memory_export.json", "JSON (*.json)")
            if out_path:
                Path(out_path).write_text(mem.export_memory(), encoding="utf-8")

        def _import() -> None:
            in_path, _ = QFileDialog.getOpenFileName(dlg, "Import Memory", "", "JSON (*.json)")
            if in_path:
                res = mem.import_memory(Path(in_path).read_text(encoding="utf-8"))
                QMessageBox.information(dlg, "Imported", _json.dumps(res))
                _reload()

        edit_btn.clicked.connect(_edit)
        del_btn.clicked.connect(_delete)
        clear_btn.clicked.connect(_clear)
        exp_btn.clicked.connect(_export)
        imp_btn.clicked.connect(_import)
        dlg.exec()

    def _register_task_artifact(self, art: Any) -> None:
        if not hasattr(self, "_correction_engine") or self._correction_engine is None:
            svc = self._bridge_thread.service if self._bridge_thread else getattr(self, "_fallback_agent_service", None)
            if svc is not None:
                from .memory_engine import get_memory_engine
                from .task_lifecycle import CorrectionEngine

                self._correction_engine = CorrectionEngine(svc.router, memory_engine=get_memory_engine())
        if getattr(self, "_correction_engine", None) is not None:
            self._correction_engine.register_task(art)
        bridge_app = getattr(self._bridge_thread, "app", None) if self._bridge_thread else None
        if bridge_app is not None and hasattr(bridge_app.state, "correction_engine"):
            bridge_app.state.correction_engine.register_task(art)

    def _handle_view_action(self, action_type: str, target: str) -> None:
        from .task_lifecycle import ViewActionHandler

        bridge_app = getattr(self._bridge_thread, "app", None) if self._bridge_thread else None
        if self._bridge_thread is not None and self._bridge_thread.isRunning() and bridge_app is not None:
            port = getattr(self._bridge_thread, "port", 8765)
            headers = self._local_auth_headers()
            if headers.get("x-device-token"):
                try:
                    import httpx

                    resp = httpx.post(
                        f"http://127.0.0.1:{port}/api/task/view",
                        json={"action_type": action_type, "target": target, "dry_run": False},
                        headers=headers,
                        timeout=8.0,
                    )
                    if resp.status_code >= 400:
                        detail = resp.json().get("detail", resp.text) if resp.headers.get("content-type", "").startswith("application/json") else resp.text
                        raise RuntimeError(detail)
                    return
                except Exception as exc:  # noqa: BLE001
                    self._append_user_chat_msg("ai", f"Could not open output: {exc}")
                    return

        svc = self._bridge_thread.service if self._bridge_thread else getattr(self, "_fallback_agent_service", None)
        if svc is None:
            return
        try:
            ViewActionHandler.execute_view(action_type, target, svc.router, dry_run=False)
        except Exception as exc:  # noqa: BLE001
            self._append_user_chat_msg("ai", f"Could not open output: {exc}")

    def _handle_correction_dialog(self, task_id: str) -> None:
        from PySide6.QtWidgets import QInputDialog

        eng = getattr(self, "_correction_engine", None)
        bridge_app = getattr(self._bridge_thread, "app", None) if self._bridge_thread else None
        bridge_eng = getattr(bridge_app.state, "correction_engine", None) if bridge_app is not None else None
        has_record = (eng is not None and task_id in eng.records) or (bridge_eng is not None and task_id in bridge_eng.records)
        if not has_record:
            self._append_user_chat_msg("ai", "Original task context not found for correction.")
            return
        text, ok = QInputDialog.getText(
            self,
            "Correct / Modify Result",
            "Enter new file name or correction instruction:",
        )
        if not ok or not text.strip():
            return
        req = text.strip()
        new_name = req if "." in req and " " not in req else ""
        new_content = "" if new_name else req

        if self._bridge_thread is not None and self._bridge_thread.isRunning() and bridge_app is not None:
            port = getattr(self._bridge_thread, "port", 8765)
            headers = self._local_auth_headers()
            if headers.get("x-device-token"):
                try:
                    import httpx

                    resp = httpx.post(
                        f"http://127.0.0.1:{port}/api/task/correct",
                        json={
                            "task_id": task_id,
                            "correction_request": req,
                            "new_name": new_name,
                            "new_content": new_content,
                        },
                        headers=headers,
                        timeout=12.0,
                    )
                    if resp.status_code >= 400:
                        detail = resp.json().get("detail", resp.text) if resp.headers.get("content-type", "").startswith("application/json") else resp.text
                        raise RuntimeError(detail)
                    art = resp.json().get("result_artifact") or {}
                    self.user_ai_chat.attach_task_result(task_id, art)
                    self._append_user_chat_msg("ai", str(art.get("summary") or "Updated."))
                    return
                except Exception as exc:  # noqa: BLE001
                    self._append_user_chat_msg("ai", f"Correction failed: {exc}")
                    return

        if eng is None or task_id not in eng.records:
            self._append_user_chat_msg("ai", "Original task context not found for correction.")
            return
        try:
            updated = eng.apply_correction(
                task_id,
                correction_request=req,
                new_name=new_name,
                new_content=new_content,
            )
            art = updated.to_dict()
            self.user_ai_chat.attach_task_result(task_id, art)
            self._append_user_chat_msg("ai", updated.summary)
        except Exception as exc:  # noqa: BLE001
            self._append_user_chat_msg("ai", f"Correction failed: {exc}")

    def _ask_user_ai(self, speak_reply: bool = False) -> None:
        q = self.user_ai_input.text().strip()
        if not q:
            return
        self.user_ai_input.clear()
        self._append_user_chat_msg("user", q)
        if hasattr(self, "user_voice_orb"):
            self.user_voice_orb.set_state("thinking")
            self.user_voice_state_lbl.setText("Thinking...")
        self._set_stop_button_visible(True)

        selected_provider = self.user_ai_chat.selected_provider() if hasattr(self, "user_ai_chat") else "auto"
        selected_model = self.user_ai_chat.selected_model() if hasattr(self, "user_ai_chat") else "openai/gpt-oss-120b"
        selected_agent = self.user_ai_chat.selected_agent() if hasattr(self, "user_ai_chat") else "auto"
        if hasattr(self, "mini_assistant") and not getattr(self, "_from_mini_submit", False):
            self.mini_assistant.add_message("user", q)
            self.mini_assistant.update_live_status("understanding", f"{selected_agent}: {q[:45]}")
        from .language_translator import format_human_reply, translate_and_normalize

        tr_in = translate_and_normalize(q)
        q_exec = tr_in.normalized_english or q
        selected_lang = tr_in.style.title()
        service = self._bridge_thread.service if self._bridge_thread else None
        connected_names = ", ".join(str(p.get("label") or k) for k, p in self._connected_peers.items()) or "None"
        pc_ctx = f"Host PC: {socket.gethostname()}, Connected Paired Devices: {connected_names}"

        wait_timer = QTimer(self)
        wait_timer.setSingleShot(True)
        self._ai_wait_timer = wait_timer

        def _on_slow() -> None:
            self.user_ai_chat.show_processing("Working on your PC, please wait...")
            if speak_reply:
                self._speak_text("Thoda time lag raha hai, please wait.")

        wait_timer.timeout.connect(_on_slow)
        wait_timer.start(2500)

        class _AiWorker(QThread):
            done = Signal(str, dict)
            progress_ev = Signal(dict)

            def run(self_w) -> None:
                import asyncio as _aio
                from mh_protocol import ActionRequest, VoiceCommandRequest
                from .ai_agent import AutonomousAIAgent
                from .ai_planner import CloudLLMPlannerProvider
                from .voice_router import IntentRouteType, VoiceIntentRouter

                seen_evt_ids: set[str] = set()
                last_artifact: dict[str, Any] = {}

                async def _exec() -> str:
                    nonlocal last_artifact
                    low = q.lower()
                    if "bluetooth" in low and any(k in low for k in ("list", "show", "check", "connect", "device")):
                        devs = list_windows_bluetooth_devices()
                        if "open" in low or "pair" in low or "setting" in low:
                            open_windows_bluetooth_settings()
                        if devs:
                            names = ", ".join(f"{d['name']} ({d['status']})" for d in devs[:6])
                            return f"Bluetooth devices: {names}."
                        open_windows_bluetooth_settings()
                        return "Opened Windows Bluetooth Settings so you can pair your earbuds or smartwatch."

                    active_svc = service
                    if active_svc is None:
                        from .config import AgentConfig
                        from .service import AgentService

                        if not hasattr(self, "_fallback_agent_service") or self._fallback_agent_service is None:
                            self._fallback_agent_service = AgentService(AgentConfig())
                        active_svc = self._fallback_agent_service

                    from .hybrid_engine import (
                        HybridTaskState,
                        MHAPIProvider,
                        RouteKind,
                        build_default_hybrid_engine,
                    )
                    from .memory_engine import get_memory_engine
                    from .multi_agent import MainAgentCoordinator
                    from .persistence import get_operator_db
                    from .task_lifecycle import CorrectionEngine, StructuredTaskResult
                    from .task_manager import TaskManager

                    mem_eng = get_memory_engine()
                    if not hasattr(self, "_desktop_task_manager") or self._desktop_task_manager is None:
                        self._desktop_task_manager = TaskManager(db=get_operator_db())
                    task_mgr = self._desktop_task_manager
                    if not hasattr(self, "_correction_engine") or self._correction_engine is None:
                        self._correction_engine = CorrectionEngine(active_svc.router, memory_engine=mem_eng)

                    chat_id_snap = str(getattr(self, "_current_chat_id", "default") or "default")
                    op_db = get_operator_db()
                    task_started_at = time.time()

                    def _on_live_event(ev: dict[str, Any]) -> None:
                        eid = str(ev.get("event_id") or "")
                        if eid and eid in seen_evt_ids:
                            return
                        if eid:
                            seen_evt_ids.add(eid)
                        self_w.progress_ev.emit(ev)
                        try:
                            tid_ev = str(ev.get("task_id") or "")
                            if tid_ev:
                                st_ev = str(ev.get("status") or ev.get("stage") or "running").lower()
                                op_db.upsert_chat_task_detail({
                                    "task_id": tid_ev,
                                    "chat_id": chat_id_snap,
                                    "user_id": os.environ.get("USERNAME", "default"),
                                    "command": q,
                                    "status": st_ev,
                                    "subtasks": list(ev.get("plan_steps") or []),
                                    "errors": [str(ev.get("error"))] if ev.get("error") else [],
                                    "summary": str(ev.get("message") or ""),
                                    "started_at": task_started_at,
                                    "ended_at": time.time() if st_ev in {"verified", "completed", "complete", "failed", "partial", "cancelled"} else 0.0,
                                })
                        except Exception:
                            pass

                    task_mgr.subscribe(_on_live_event)
                    try:
                        if not hasattr(self, "_hybrid_engine") or self._hybrid_engine is None:
                            self._hybrid_engine = build_default_hybrid_engine(
                                active_svc.router,
                                active_svc.audit,
                                model=selected_model,
                                provider_pref=selected_provider,
                                task_manager=task_mgr,
                                memory_engine=mem_eng,
                            )
                        hybrid = self._hybrid_engine
                        if not hasattr(self, "_main_coordinator") or self._main_coordinator is None:
                            self._main_coordinator = MainAgentCoordinator(
                                hybrid.local_engine,
                                task_manager=task_mgr,
                                memory_engine=mem_eng,
                            )
                        from .agentic_controller import CentralAgenticController
                        if not hasattr(self, "_agentic_controller") or self._agentic_controller is None:
                            self._agentic_controller = CentralAgenticController(
                                coordinator=self._main_coordinator,
                                hybrid_engine=hybrid,
                                db=op_db,
                            )

                        ctrl_tid = f"ag-{int(time.time() * 1000)}"
                        self._active_coord_task_id = ctrl_tid
                        try:
                            ag_res = await self._agentic_controller.handle_objective(
                                q,
                                task_id=ctrl_tid,
                                source="desktop_ui",
                                allow_web_research=True,
                                preferred_provider=selected_provider,
                                preferred_agent=selected_agent,
                                language_mode=selected_lang,
                                context={"pc_context": pc_ctx, "user_original_text": q},
                            )
                        finally:
                            self._active_coord_task_id = ""

                        if not (ag_res.intent_type == "hybrid_ai_fallback" and not ag_res.verified and MHAPIProvider().is_configured()):
                            created = list(dict.fromkeys(str(p) for p in (ag_res.files_created or []) if p))
                            art = StructuredTaskResult(
                                task_id=ag_res.task_id,
                                command=q,
                                status="verified" if ag_res.verified else ag_res.status,
                                summary=ag_res.summary or ag_res.human_reply,
                                completed_steps=list(ag_res.completed_steps or []),
                                files_created=created,
                                verification_results={
                                    "verified": ag_res.verified,
                                    "specialists_used": ag_res.specialists_used,
                                    "intent_type": ag_res.intent_type,
                                },
                            )
                            self._register_task_artifact(art)
                            try:
                                op_db.upsert_chat_task_detail({
                                    "task_id": ag_res.task_id,
                                    "chat_id": chat_id_snap,
                                    "user_id": os.environ.get("USERNAME", "default"),
                                    "command": q,
                                    "status": art.status,
                                    "files_affected": created,
                                    "verification": art.verification_results,
                                    "summary": art.summary,
                                    "started_at": task_started_at,
                                    "ended_at": time.time(),
                                })
                            except Exception:
                                pass
                            last_artifact = art.to_dict()
                            self._last_task_artifact = art
                            return ag_res.human_reply

                        provider = CloudLLMPlannerProvider(model=selected_model, provider_pref=selected_provider)
                        agent = AutonomousAIAgent(
                            active_svc.router,
                            active_svc.audit,
                            provider=provider,
                            task_manager=task_mgr,
                            memory_engine=mem_eng,
                        )
                        self._active_desktop_agent = agent

                        async def _approve_if_safe(step) -> bool:
                            if step.action == "file_delete":
                                return False
                            if step.action == "run_terminal":
                                cmd_low = str(step.params.get("command") or "").lower()
                                if any(bad in cmd_low for bad in ("remove-item", "del ", "rmdir", "format", "shutdown", "restart-computer")):
                                    return False
                            from mh_protocol import AccessMode

                            return active_svc.router.access_mode in {
                                AccessMode.STANDARD,
                                AccessMode.ADVANCED,
                                AccessMode.FULL_OWNER,
                            }

                        async def _on_ev(ev: dict[str, Any]) -> None:
                            self_w.progress_ev.emit(ev)

                        res = await agent.run(
                            q_exec,
                            pc_context=pc_ctx,
                            language_mode=selected_lang,
                            conversation_id="desktop-user",
                            approval_callback=_approve_if_safe,
                            on_event=_on_ev,
                        )
                        siya_tid = next(
                            (e.get("task_id") for e in task_mgr.list_events(limit=5) if str(e.get("task_id") or "").startswith("siya-")),
                            f"siya-{abs(hash(q)) % 100000}",
                        )
                        created_files = [
                            str(r.data["path"])
                            for r in res.results
                            if r.action in {"file_write", "create_file", "run_skill"}
                            and isinstance(r.data, dict)
                            and r.data.get("path")
                        ]
                        from .task_lifecycle import verify_task_completion

                        exp_folders: list[str] = []
                        exp_files: list[str] = []
                        exp_contents: dict[str, str] = {}
                        if getattr(res, "plan", None) is not None:
                            for st in res.plan.steps:
                                p_val = str((st.params or {}).get("path") or "").strip()
                                if not p_val:
                                    continue
                                resolved_p = str(active_svc.router._resolve_user_path(p_val))
                                if st.action in {"create_folder", "mkdir"}:
                                    exp_folders.append(resolved_p)
                                elif st.action in {"file_write", "create_file"}:
                                    exp_files.append(resolved_p)
                                    c_val = str((st.params or {}).get("content") or "")
                                    if c_val:
                                        exp_contents[resolved_p] = c_val
                                elif st.action == "run_skill" and str((st.params or {}).get("skill_name") or "") in {"create_docx", "create_xlsx", "create_pptx", "create_pdf"}:
                                    exp_files.append(resolved_p)
                        ver = verify_task_completion(
                            expected_folders=exp_folders,
                            expected_files=exp_files or created_files,
                            expected_contents=exp_contents,
                            original_goal=q,
                            path_resolver=active_svc.router._resolve_user_path,
                        )
                        verified_files = [f for f in (ver.get("verified_files") or created_files) if Path(f).exists()]
                        final_status = "verified" if (res.status == "complete" and ver["verified"]) else (ver["status"] if not ver["verified"] else res.status)
                        warnings_list: list[str] = []
                        if not ver["verified"]:
                            if ver["missing_folders"]:
                                warnings_list.append(f"Missing folders: {', '.join(ver['missing_folders'])}")
                            if ver["missing_files"]:
                                warnings_list.append(f"Missing files: {', '.join(ver['missing_files'])}")
                            if ver["content_mismatches"]:
                                warnings_list.append(f"Content mismatch: {', '.join(ver['content_mismatches'])}")
                            if ver.get("unexpected_items"):
                                warnings_list.append(f"Unexpected items: {', '.join(ver['unexpected_items'])}")
                            done_cnt = sum(1 for s in (res.plan_steps or []) if str(s.get("status") or "").lower() in {"completed", "verified"})
                            task_mgr.emit_event(
                                task_id=str(siya_tid),
                                status=final_status,
                                current_action="verify",
                                progress=100,
                                message="; ".join(warnings_list),
                                error="; ".join(warnings_list),
                                subagents=res.subagents_used,
                                plan_steps=list(res.plan_steps or []),
                                completed_count=done_cnt,
                                total_count=len(res.plan_steps or []),
                            )
                        art = StructuredTaskResult(
                            task_id=str(siya_tid),
                            command=q,
                            status=final_status,
                            summary=res.spoken_reply or "Done.",
                            files_created=verified_files,
                            warnings=warnings_list,
                            verification_results={"verified": res.quality_verified and ver["verified"], "specialists_used": res.subagents_used, **ver},
                        )
                        self._register_task_artifact(art)
                        last_artifact = art.to_dict()
                        self._last_task_artifact = art
                        if warnings_list:
                            return f"{res.spoken_reply or 'Partial completion.'}\nVerification warnings: {'; '.join(warnings_list)}"
                        return res.spoken_reply or "Done."
                    finally:
                        task_mgr.unsubscribe(_on_live_event)

                try:
                    reply = _aio.run(_exec())
                except Exception as exc:  # noqa: BLE001
                    reply = f"Error: {exc}"
                self_w.done.emit(reply, last_artifact)

        self._user_ai_worker = _AiWorker(self)

        def _handle_progress_ev(ev: dict[str, Any]) -> None:
            stage = str(ev.get("stage") or ev.get("status") or "executing")
            detail = str(ev.get("detail") or ev.get("message") or "")
            self.user_ai_chat.update_agent_activity(
                stage,
                detail,
                plan_steps=ev.get("plan_steps"),
                subagents=ev.get("subagents"),
                logs=ev.get("logs"),
            )
            self.user_ai_chat.upsert_task_tracker(ev, task_name=q)
            if hasattr(self, "mini_assistant"):
                self.mini_assistant.update_live_status(stage, detail or stage)

        self._user_ai_worker.progress_ev.connect(_handle_progress_ev)

        def _on_reply(reply: str, artifact: dict[str, Any]) -> None:
            wait_timer.stop()
            if artifact and artifact.get("task_id"):
                self.user_ai_chat.attach_task_result(str(artifact["task_id"]), artifact)
            if "Error:" in reply or "Could not complete" in reply:
                self.user_ai_chat.update_agent_activity("failed", reply[:70])
            else:
                self.user_ai_chat.update_agent_activity(
                    "completed",
                    "Ready",
                    subagents=(artifact.get("verification_results", {}).get("specialists_used") if artifact else None),
                )
            self._append_user_chat_msg("ai", reply)
            if hasattr(self, "mini_assistant"):
                self.mini_assistant.add_message("ai", reply)
                self.mini_assistant.update_live_status("completed" if "Error:" not in reply else "failed", "Ready")
            if hasattr(self, "task_monitor_view"):
                self.task_monitor_view.refresh()
            if hasattr(self, "agent_center_view"):
                self.agent_center_view.refresh()
            if speak_reply:
                self._speak_text(
                    reply,
                    on_done=(
                        (lambda: QTimer.singleShot(250, self._voice_user_ai))
                        if self._user_live_voice and not self._user_mic_muted
                        else None
                    ),
                )
            elif hasattr(self, "user_voice_orb"):
                self.user_voice_orb.set_state("idle")
                self.user_voice_state_lbl.setText("Tap Voice Orb for Live Chat")
                self._set_stop_button_visible(False)
            else:
                self._set_stop_button_visible(False)

        self._user_ai_worker.done.connect(_on_reply)
        self._user_ai_worker.start()

    def _launch_remote_dialog(
        self, host_id: str, relay: str, token: str, host_name: str = ""
    ) -> None:
        existing = self._remote_dialogs.get(host_id)
        if existing is not None and existing.isVisible():
            existing.showFullScreen()
            existing.raise_()
            existing.activateWindow()
            return
        resolved_name = host_name.strip() or str(
            (self._connected_peers.get(host_id) or {}).get("label") or host_id
        )
        dlg = RemotePcControlDialog(
            relay_url=relay,
            target_host_id=host_id,
            controller_device_id=f"pc-{get_lan_ip().replace('.', '-')}",
            token=token,
            target_host_name=resolved_name,
            parent=self,
        )
        dlg.finished.connect(lambda _res, h=host_id: self._on_remote_dialog_closed(h))
        self._remote_dialogs[host_id] = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        self._refresh_saved_peers_list()

    def _on_remote_dialog_closed(self, host_id: str) -> None:
        self._remote_dialogs.pop(host_id, None)
        self._refresh_saved_peers_list()

    def _connect_selected_peer(self) -> None:
        item = self.saved_peers_list.currentItem()
        if item is None:
            return
        peer = item.data(Qt.ItemDataRole.UserRole) or {}
        hid = str(peer.get("host_id") or "").strip()
        relay = str(peer.get("relay_url") or DEFAULT_CLOUDFLARE_RELAY).strip()
        token = str(peer.get("token") or "").strip()
        if hid and token:
            self._launch_remote_dialog(hid, relay, token)

    def _remove_selected_peer(self) -> None:
        item = self.saved_peers_list.currentItem()
        if item is None:
            return
        peer = item.data(Qt.ItemDataRole.UserRole) or {}
        hid = str(peer.get("host_id") or "").strip()
        if not hid:
            return
        dlg = self._remote_dialogs.pop(hid, None)
        if dlg is not None:
            dlg.close()
        peers = [p for p in self._load_saved_peers() if p.get("host_id") != hid]
        self._saved_peers_path.parent.mkdir(parents=True, exist_ok=True)
        self._saved_peers_path.write_text(json.dumps(peers, indent=2), encoding="utf-8")
        self._refresh_saved_peers_list()

    def _disconnect_all_remote_pcs(self) -> None:
        for dlg in list(self._remote_dialogs.values()):
            dlg.close()
        self._remote_dialogs.clear()
        self._refresh_saved_peers_list()

    def _set_remote_connect_state(self, enabled: bool, status_text: str, clear_inputs: bool = False) -> None:
        for btn_name in ("connect_pc_btn", "dash_connect_btn"):
            btn = getattr(self, btn_name, None)
            if btn is not None:
                btn.setEnabled(enabled)
        for lbl_name in ("pc_pair_status_lbl", "dash_pair_status_lbl"):
            lbl = getattr(self, lbl_name, None)
            if lbl is not None:
                lbl.setText(status_text)
        if clear_inputs:
            for inp_name in ("pc_code_input", "dash_code_input"):
                inp = getattr(self, inp_name, None)
                if inp is not None:
                    inp.clear()

    def _open_remote_pc(self) -> None:
        self._start_remote_connect(self.pc_code_input.text())

    def _start_remote_connect(self, raw_code: str) -> None:
        code = raw_code.strip().upper()
        if not code:
            self._set_remote_connect_state(True, "Enter the 6-digit Pairing Code.")
            return
        self._set_remote_connect_state(False, f"Connecting with code {code}...")
        relay = DEFAULT_CLOUDFLARE_RELAY
        if self._bridge_thread and self._bridge_thread.pairing:
            relay = self._bridge_thread.pairing.relay_url or DEFAULT_CLOUDFLARE_RELAY
        self._lookup_worker = _CodeLookupWorker(code, relay)
        self._lookup_worker.resolved.connect(self._on_code_resolved)
        self._lookup_worker.failed.connect(self._on_code_failed)
        self._lookup_worker.start()

    def _on_code_resolved(self, host_id: str, host_name: str, relay: str, token: str) -> None:
        self._set_remote_connect_state(
            True, f"Connected to {host_name} ({host_id}) — click 'View Window' to open screen.", clear_inputs=True
        )
        ptype = "Mobile" if host_id.startswith("mobile-") else "Computer (PC)"
        self._save_peer_entry(host_id, relay, token, label=host_name, peer_type=ptype)
        self._connected_peers[host_id] = {
            "host_id": host_id,
            "label": host_name,
            "peer_type": ptype,
            "relay_url": relay,
            "token": token,
        }
        self._refresh_saved_peers_list()

    def _on_code_failed(self, err: str) -> None:
        self._set_remote_connect_state(
            True, f"Could not connect: {err}. Ensure target PC/Mobile is online."
        )

    def _get_operator_runtime(self) -> dict[str, Any]:
        """Return live host app state objects or safe standalone fallbacks."""
        app = getattr(self._bridge_thread, "app", None)
        state = getattr(app, "state", None) if app is not None else None
        if state is not None and hasattr(state, "service"):
            return {
                "router": state.service.router,
                "audit_path": Path(state.service.audit.log_path),
                "credentials": state.credentials,
                "ai_tools": state.ai_tools,
                "approvals": state.approvals,
                "tasks": state.tasks,
                "mcp": state.mcp,
                "port": getattr(state, "port", 8765),
            }
        from .ai_tools import AIToolsManager
        from .approval_manager import ApprovalManager
        from .audit_log import AuditLogger
        from .command_router import CommandRouter
        from .config import AgentConfig
        from .credentials_manager import CredentialsManager
        from .mcp_server import MCPServer
        from .task_manager import TaskManager

        if not hasattr(self, "_fallback_runtime"):
            cfg = AgentConfig()
            audit = AuditLogger(Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant" / "audit.log")
            router = CommandRouter(cfg, audit)
            creds = CredentialsManager()
            tasks = TaskManager()
            self._fallback_runtime = {
                "router": router,
                "audit_path": Path(audit.log_path),
                "credentials": creds,
                "ai_tools": AIToolsManager(creds),
                "approvals": ApprovalManager(),
                "tasks": tasks,
                "mcp": MCPServer(router, tasks),
                "port": getattr(self._bridge_thread, "port", 8765),
            }
        return self._fallback_runtime

    def _build_universal_3d_hub_panel(self) -> QWidget:
        """Build the 18-card Animated 3D Universal AI Computer Operator Hub."""
        card = MhCard()
        outer = QVBoxLayout(card)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(8)

        hdr = QLabel("MEDIAZZ HUB — UNIVERSAL AI COMPUTER OPERATOR (3D WORKSPACE)")
        hdr.setObjectName("SectionHeader")
        outer.addWidget(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        inner = QWidget()
        grid = QGridLayout(inner)
        grid.setContentsMargins(2, 2, 2, 2)
        grid.setSpacing(10)

        def _focus_voice() -> None:
            btn = getattr(self, "desktop_voice_btn", None)
            if btn is not None:
                btn.click()
            else:
                self._open_web_console()

        def _focus_text_cmd() -> None:
            inp = getattr(self, "desktop_cmd_input", None)
            if inp is not None:
                inp.setFocus()
            else:
                self._open_web_console()

        def _open_computer_control() -> None:
            combo = getattr(self, "access_mode_combo", None)
            if combo is not None:
                combo.setFocus()
                combo.showPopup()
            else:
                self.tabs.setCurrentIndex(1)

        def _open_live_screen() -> None:
            if hasattr(self, "pc_code_input") and self.pc_code_input.text().strip():
                self._open_remote_pc()
            else:
                self.tabs.setCurrentIndex(2)

        def _open_apps() -> None:
            self.tabs.setCurrentIndex(3)

        def _open_browser() -> None:
            rt = self._get_operator_runtime()
            BrowserControlDialog(rt["router"], self).exec()

        def _open_files() -> None:
            rt = self._get_operator_runtime()
            FileManagerDialog(rt["router"], self).exec()

        def _open_ai_tools() -> None:
            rt = self._get_operator_runtime()
            AIToolsDialog(rt["ai_tools"], self).exec()

        def _open_mcp() -> None:
            rt = self._get_operator_runtime()
            MCPServerDialog(rt["mcp"], rt["port"], self).exec()

        def _open_tasks(title: str) -> None:
            rt = self._get_operator_runtime()
            TasksAndHistoryDialog(rt["tasks"], title=title, parent=self).exec()

        def _open_approvals() -> None:
            rt = self._get_operator_runtime()
            ApprovalCenterDialog(rt["approvals"], rt["router"], self).exec()

        def _open_credentials() -> None:
            rt = self._get_operator_runtime()
            CredentialsManagerDialog(rt["credentials"], self).exec()

        def _open_devices() -> None:
            pairing = getattr(self._bridge_thread, "pairing", None)
            if pairing is not None:
                PairingHistoryDialog(pairing, self).exec()
            else:
                self._open_pair_qr_dialog()

        def _open_settings() -> None:
            self.tabs.setCurrentIndex(1)

        def _open_health() -> None:
            rt = self._get_operator_runtime()
            SystemHealthDialog(rt["router"], self).exec()

        def _open_logs() -> None:
            rt = self._get_operator_runtime()
            LogsReportDialog(rt["audit_path"], self).exec()

        cards = [
            ("🎙️", "Voice Assistant", "Live Hinglish/English voice", _focus_voice),
            ("⌨️", "Text Commands", "Run AI & PC instructions", _focus_text_cmd),
            ("🖥️", "Computer Control", "6 Owner Access Modes", _open_computer_control),
            ("📺", "Live Screen", "Remote PC screen & control", _open_live_screen),
            ("🧩", "Application Control", "Launch & manage apps", _open_apps),
            ("🌐", "Browser Control", "Chrome, Edge, tabs & URLs", _open_browser),
            ("⚡", "Website Automation", "WhatsApp Web, Gmail, web", _open_browser),
            ("📁", "File Manager", "Browse, search & create", _open_files),
            ("🤖", "AI Tools", "ChatGPT, Gemini, Claude", _open_ai_tools),
            ("🔌", "MCP Server", "JSON-RPC 2.0 tool host", _open_mcp),
            ("📋", "Task Manager", "Active tasks & progress", lambda: _open_tasks("Task Manager")),
            ("🕒", "Automation History", "Completed & failed logs", lambda: _open_tasks("Automation History")),
            ("🛡️", "Approval Center", "Voice-confirmed risky ops", _open_approvals),
            ("🔐", "Credentials Manager", "Encrypted credentials/ vault", _open_credentials),
            ("📱", "Device Connections", "Mobile & PC QR Pairing", _open_devices),
            ("⚙️", "Settings", "Service, Relay & Updates", _open_settings),
            ("💓", "System Health", "CPU, RAM, Disk & Battery", _open_health),
            ("📄", "Logs and Reports", "Audit trail & export", _open_logs),
        ]
        for idx, (ico, title, sub, cb) in enumerate(cards):
            btn = AnimatedCardButton(ico, title, sub, inner)
            btn.clicked.connect(cb)
            grid.addWidget(btn, idx // 6, idx % 6)

        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        return card

    def _build_apps_tab(self) -> QWidget:
        tab = QWidget()
        v = QVBoxLayout(tab)
        card = MhCard()
        a_layout = QVBoxLayout(card)
        a_layout.setContentsMargins(18, 16, 18, 16)
        a_layout.setSpacing(10)

        top = QHBoxLayout()
        self.apps_search = QLineEdit()
        self.apps_search.setPlaceholderText("Search installed applications on this PC...")
        self.apps_search.setStyleSheet(
            "background:#0E0E10; color:#FFF; border:1px solid rgba(255,255,255,0.14); border-radius:8px; padding:8px;"
        )
        self.apps_search.textChanged.connect(self._filter_apps_list)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("SecondaryBtn")
        refresh_btn.clicked.connect(self._reload_apps_list)
        top.addWidget(self.apps_search, 1)
        top.addWidget(refresh_btn)
        a_layout.addLayout(top)

        self.apps_list_widget = QListWidget()
        self.apps_list_widget.setStyleSheet(
            "background:#0E0E10; color:#E5E5EA; border:1px solid rgba(255,255,255,0.08); border-radius:10px; padding:6px;"
        )
        a_layout.addWidget(self.apps_list_widget, 1)
        v.addWidget(card)
        self._all_apps = discover_installed_apps()
        self._filter_apps_list("")
        return tab

    def _reload_apps_list(self) -> None:
        self._all_apps = discover_installed_apps()
        self._filter_apps_list(self.apps_search.text())

    def _filter_apps_list(self, text: str) -> None:
        q = text.strip().lower()
        self.apps_list_widget.clear()
        for app in self._all_apps:
            if not q or q in app.name.lower() or q in app.publisher.lower():
                label = f"{app.name}" + (f"  ({app.version})" if app.version else "")
                self.apps_list_widget.addItem(label)

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(_create_tray_icon(), self)
        menu = QMenu()
        open_act = QAction("Open Dashboard", menu)
        open_act.triggered.connect(self.showNormal)
        quit_act = QAction("Quit", menu)
        quit_act.triggered.connect(self._quit_app)
        menu.addAction(open_act)
        menu.addSeparator()
        menu.addAction(quit_act)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self.showNormal()
            if reason == QSystemTrayIcon.ActivationReason.DoubleClick
            else None
        )
        self.tray.show()

    def _setup_activation_server(self) -> None:
        QLocalServer.removeServer(_ACTIVATE_SERVER_NAME)
        self._activation_server = QLocalServer(self)
        self._activation_server.newConnection.connect(self._on_activation_request)
        self._activation_server.listen(_ACTIVATE_SERVER_NAME)

    def _on_activation_request(self) -> None:
        while self._activation_server.hasPendingConnections():
            conn = self._activation_server.nextPendingConnection()
            if conn is not None:
                conn.close()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def start_bridge(self) -> None:
        if self._bridge_thread is not None and self._bridge_thread.isRunning():
            return
        self._bridge_thread = LiveBridgeThread(port=8765)
        self._bridge_thread.bridge_ready.connect(self._on_bridge_ready)
        self._bridge_thread.bridge_stopped.connect(self._on_bridge_stopped)
        self._bridge_thread.bridge_error.connect(
            lambda err: self.status_lbl.setText(f"Bridge Error: {err}")
        )
        self._bridge_thread.start()
        self.toggle_btn.setText("Stop Bridge")

    def stop_bridge(self) -> None:
        if self._bridge_thread is not None and self._bridge_thread.isRunning():
            self._bridge_thread.stop_bridge()
            self._bridge_thread.wait(3000)
        self.toggle_btn.setText("Start Bridge")

    def _toggle_autostart(self) -> None:
        new_state = not is_windows_autostart_enabled()
        actual = set_windows_autostart(new_state)
        self.autostart_btn.setText("Auto-Start: ON" if actual else "Auto-Start: OFF")

    def _on_logo_clicked(self, event) -> None:
        import time as _t

        now = _t.monotonic()
        if now - self._logo_last_click <= 2.0:
            self._logo_clicks += 1
        else:
            self._logo_clicks = 1
        self._logo_last_click = now
        if self._logo_clicks >= 3:
            self._logo_clicks = 0
            self._open_admin_panel_login()

    def _open_admin_panel_login(self) -> None:
        # Admin panel removed per Phase 09 redesign; open customer onboarding/account instead.
        self._open_onboarding_wizard()

    def _apply_cms_config(self, cfg: dict) -> None:
        self.title_lbl.setText(str(cfg.get("app_title") or "MH Assistant"))
        sub_text = str(cfg.get("announcement") or "").strip() or str(
            cfg.get("app_subtitle") or "Intelligent Remote Control • Secure Desktop & Voice Host"
        )
        self.sub_lbl.setText(sub_text)
        if self._bridge_thread and self._bridge_thread.app:
            self._bridge_thread.app.state.policy = {
                "allow_remote_input": bool(cfg.get("allow_remote_input", True)),
                "allow_voice_commands": bool(cfg.get("allow_voice_commands", True)),
                "allow_app_launch": bool(cfg.get("allow_app_launch", True)),
                "allow_file_access": bool(cfg.get("allow_file_access", True)),
            }

    def _run_desktop_update(self) -> None:
        self._install_desktop_update()

    def _toggle_bridge(self) -> None:
        if self._bridge_thread is not None and self._bridge_thread.isRunning():
            self.stop_bridge()
        else:
            self.start_bridge()

    def _on_bridge_ready(
        self, host_id: str, relay_url: str, code: str, qr_json: str, qr_png: bytes
    ) -> None:
        self._qr_json = qr_json
        self._pair_qr_png = qr_png
        host_name = self._bridge_thread.service.config.host_name if self._bridge_thread and self._bridge_thread.service else "Windows PC"
        query = urlencode(
            {
                "host_id": host_id,
                "host_name": host_name,
                "relay_url": relay_url,
                "code": code,
            }
        )
        self._pair_link = f"mhpair://pair?{query}"
        self.code_lbl.setText(f"Pairing Code: {code}")
        formatted_code = f"{code[:3]} {code[3:]}" if len(code) == 6 else code
        if hasattr(self, "user_code_lbl"):
            self.user_code_lbl.setText(formatted_code)
        self.status_lbl.setText("Bridge: Connected to Cloudflare Relay (wss://)")
        if hasattr(self, "top_relay_pill"):
            self.top_relay_pill.setText("● Relay connected")
        if hasattr(self, "sb_relay_title"):
            self.sb_relay_title.setText("● Relay connected")

    def _open_pair_qr_dialog(self) -> None:
        if not self._pair_qr_png:
            return
        dlg = MhQrDialog(
            title="Pair Android Phone",
            subtitle="Open MH Assistant on your phone -> Pair PC -> Scan QR from Laptop.",
            qr_png=self._pair_qr_png,
            copy_text=self._pair_link or self._qr_json,
            copy_label="Copy Pair Link",
            parent=self,
        )
        dlg.exec()

    def _open_apk_qr_dialog(self) -> None:
        qr_bytes = _render_qr_bytes(self._download_url)
        dlg = MhQrDialog(
            title="Download Android App (APK)",
            subtitle=f"Scan with your phone camera on the same Wi-Fi to download & install:\n{self._download_url}",
            qr_png=qr_bytes,
            copy_text=self._download_url,
            copy_label="Copy APK Download Link",
            parent=self,
        )
        dlg.exec()

    def _on_bridge_stopped(self) -> None:
        self.status_lbl.setText("Bridge: Stopped")
        self.toggle_btn.setText("Start Bridge")

    def _copy_pair_link(self) -> None:
        link = getattr(self, "_pair_link", "")
        if link:
            QApplication.clipboard().setText(link)
            self.copy_link_btn.setText("Link Copied!")
            QTimer.singleShot(1500, lambda: self.copy_link_btn.setText("Copy Pair Link"))

    def _copy_qr(self) -> None:
        if self._qr_json:
            QApplication.clipboard().setText(self._qr_json)
            self.copy_qr_btn.setText("Copied!")
            QTimer.singleShot(1500, lambda: self.copy_qr_btn.setText("Copy QR JSON"))

    def _disconnect_remote(self) -> None:
        if self._bridge_thread and self._bridge_thread.service:
            self._bridge_thread.service.set_remote_session(None)

    def _save_update_url(self) -> str:
        cfg = Path(os.environ.get("LOCALAPPDATA", ".")) / "MH-Assistant" / "update_url.txt"
        if cfg.exists():
            saved = cfg.read_text(encoding="utf-8").strip().rstrip("/")
            if saved:
                return saved
        return f"http://{get_lan_ip()}:8765"

    def _check_desktop_update(self) -> None:
        url = self._save_update_url()
        if not url:
            self.update_status_lbl.setText("Enter an Update Server URL first.")
            return
        self.update_status_lbl.setText("Checking for updates...")
        self.check_update_btn.setEnabled(False)
        self._upd_worker = _DesktopUpdateWorker("check", url)
        self._upd_worker.status_ready.connect(self._on_update_checked)
        self._upd_worker.error_occurred.connect(self._on_update_error)
        self._upd_worker.start()

    def _on_bell_clicked(self) -> None:
        if getattr(self, "_update_available_flag", False):
            reply = QMessageBox.question(
                self,
                "New Update Available",
                f"{self._latest_update_msg}\n\nKya aap abhi update install karna chahte hain?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._install_desktop_update()
        else:
            self._check_desktop_update()
            QMessageBox.information(self, "App Update", self._latest_update_msg)

    def _on_update_checked(self, msg: str, avail: bool) -> None:
        self.check_update_btn.setEnabled(True)
        self.update_now_btn.setEnabled(True)
        self.update_progress_bar.hide()
        self._update_available_flag = avail
        self._latest_update_msg = msg
        self.update_status_lbl.setText(msg)
        if avail:
            self.bell_btn.setText("🔔 Update")
            self.bell_btn.setStyleSheet(
                "QPushButton { background: #dc2626; color: #ffffff; border: 1px solid #f87171; "
                "border-radius: 8px; padding: 5px 10px; font-weight: 700; }"
            )
            self.update_app_btn.setText("Update Available!")
            self.update_now_btn.setText("Update Now")
        else:
            self.bell_btn.setText("🔔")
            self.bell_btn.setStyleSheet("")
            self.update_app_btn.setText(f"Already Updated (v{DESKTOP_VERSION})")
            self.update_now_btn.setText("Already Updated")

    def _install_desktop_update(self) -> None:
        url = self._save_update_url()
        if not url:
            self.update_status_lbl.setText("Update URL unavailable.")
            return
        self._pending_update_cmd = ""
        self.restart_update_btn.hide()
        self.update_progress_bar.setValue(0)
        self.update_progress_bar.show()
        self.update_status_lbl.setText("Checking & downloading update... 0%")
        self.update_now_btn.setEnabled(False)
        self._upd_worker = _DesktopUpdateWorker("install", url)
        self._upd_worker.status_ready.connect(self._on_update_checked)
        self._upd_worker.progress_changed.connect(self._on_update_progress)
        self._upd_worker.install_ready.connect(self._on_update_ready)
        self._upd_worker.error_occurred.connect(self._on_update_error)
        self._upd_worker.start()

    def _on_update_progress(self, pct: int) -> None:
        self.update_progress_bar.setValue(pct)
        self.update_status_lbl.setText(f"Downloading update... {pct}%")

    def _on_update_ready(self, cmd_path: str) -> None:
        self._pending_update_cmd = cmd_path
        self.update_progress_bar.setValue(100)
        self.update_now_btn.setEnabled(True)
        self.update_status_lbl.setText("Installing update in-app (no close/restart)...")
        self.restart_update_btn.hide()
        self._apply_pending_update()

    def _apply_pending_update(self) -> None:
        if not self._pending_update_cmd:
            return
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        clean_env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_")}
        try:
            subprocess.Popen(
                ["cmd.exe", "/c", self._pending_update_cmd],
                env=clean_env,
                creationflags=creationflags,
            )
        except Exception:
            pass
        self.update_status_lbl.setText("Latest update installed seamlessly! App close/restart karne ki zaroorat nahi hai.")
        self.bell_btn.setText("🔔")
        self.bell_btn.setStyleSheet("")

    def _on_update_error(self, err: str) -> None:
        self.check_update_btn.setEnabled(True)
        self.update_now_btn.setEnabled(True)
        self.update_progress_bar.hide()
        self.update_status_lbl.setText(f"Update failed: {err}")

    def _on_access_mode_changed(self) -> None:
        from mh_protocol import AccessMode
        from .command_router import save_access_mode

        val = str(self.user_access_combo.currentData() or "full_owner")
        mode = AccessMode(val)
        save_access_mode(mode)
        if self._bridge_thread and self._bridge_thread.service:
            self._bridge_thread.service.router.set_access_mode(mode)
        if hasattr(self, "user_voice_sub_lbl"):
            self.user_voice_sub_lbl.setText(f"Access Mode: {self.user_access_combo.currentText()}")

    def _revoke_access_mode(self) -> None:
        from mh_protocol import AccessMode

        idx = self.user_access_combo.findData(AccessMode.OBSERVER.value)
        if idx >= 0:
            self.user_access_combo.setCurrentIndex(idx)

    def _sync_operator_feed(self) -> None:
        from .live_host import _operator_feed_paths

        for p in _operator_feed_paths():
            if not p.exists():
                continue
            try:
                items = json.loads(p.read_text(encoding="utf-8"))
                if not isinstance(items, list):
                    continue
                for ev in items[-25:]:
                    eid = str(ev.get("id") or "")
                    if not eid or eid in self._seen_operator_ids:
                        continue
                    self._seen_operator_ids.add(eid)
                    kind = str(ev.get("kind") or "")
                    text = str(ev.get("text") or "")
                    stage = str(ev.get("stage") or "")
                    if kind == "user_msg" and text:
                        self._append_user_chat_msg("user", f"[Mobile] {text}")
                        if hasattr(self, "user_voice_orb"):
                            self.user_voice_orb.set_state("thinking")
                        self._set_stop_button_visible(True)
                    elif kind == "progress" and hasattr(self, "user_voice_state_lbl"):
                        self.user_voice_state_lbl.setText(stage or text)
                        self._set_stop_button_visible(True)
                    elif kind == "ai_reply" and text:
                        self._append_user_chat_msg("ai", text)
                        if hasattr(self, "user_voice_orb"):
                            self.user_voice_orb.set_state("idle")
                        if hasattr(self, "user_voice_state_lbl"):
                            self.user_voice_state_lbl.setText(stage or "Completed")
                        self._set_stop_button_visible(False)
                break
            except Exception:
                continue

    def _on_observer_toggled(self, enabled: bool) -> None:
        ag = getattr(self, "_screen_observer_agent", None)
        if ag is not None and hasattr(ag, "set_permission"):
            ag.set_permission(bool(enabled), reason="mini_assistant_toggle")
        if hasattr(self, "mini_assistant"):
            if enabled:
                snap = ag.observer_engine.observe(force=True, run_ocr=False) if ag is not None else None
                self.mini_assistant.update_observer_status(
                    enabled=True,
                    active_app=snap.active_window.app_name if snap else "",
                    state=snap.screen_state if snap else "idle",
                )
                self.mini_assistant.add_message("ai", "👁 Screen Observer ON — active window & errors monitoring (in-memory only, no disk screenshots).")
            else:
                self._last_observer_error_key = ""
                self.mini_assistant.update_observer_status(enabled=False)
                self.mini_assistant.add_message("ai", "👁 Screen Observer OFF — observation stopped.")

    def _refresh_status(self) -> None:
        self._sync_operator_feed()
        # Throttled ScreenObserverAgent status sync for Mini Assistant (only when permission ON)
        ag = getattr(self, "_screen_observer_agent", None)
        if ag is not None and ag.is_permitted() and hasattr(self, "mini_assistant"):
            try:
                snap = ag.observer_engine.observe(force=False, run_ocr=False)
                err_txt = ""
                if snap.detected_errors:
                    err_txt = str(snap.detected_errors[0].get("title") or "Dialog detected")
                    ekey = f"{snap.active_window.hwnd}:{err_txt}"
                    if ekey != getattr(self, "_last_observer_error_key", ""):
                        self._last_observer_error_key = ekey
                        self.mini_assistant.add_message("ai", f"👁 Observer detected {snap.screen_state}: {err_txt}")
                self.mini_assistant.update_observer_status(
                    enabled=True,
                    active_app=snap.active_window.app_name,
                    state=snap.screen_state,
                    error_text=err_txt,
                )
            except Exception:
                pass
        if not self._bridge_thread or not self._bridge_thread.service:
            return
        st = self._bridge_thread.service.status()
        remote = st.get("active_remote_device")
        if remote:
            self.remote_lbl.setText(f"Live Screen Viewer: {remote} (Streaming)")
            if hasattr(self, "user_viewer_lbl"):
                self.user_viewer_lbl.setText(f"Who's Viewing Your Screen: {remote} (LIVE)")
        else:
            self.remote_lbl.setText("Live Screen Viewer: None")
            if hasattr(self, "user_viewer_lbl"):
                self.user_viewer_lbl.setText("Who's Viewing Your Screen: None")

        if self._bridge_thread.pairing:
            devs = self._bridge_thread.pairing.list_devices()
            active_devs = [f"{d.device_name} ({d.device_id})" for d in devs if not d.revoked]
            self.paired_lbl.setText(
                "Paired Devices: " + (", ".join(active_devs) if active_devs else "None")
            )
            if hasattr(self, "home_devices_list"):
                self.home_devices_list.clear()
                host_name = self._bridge_thread.service.config.host_name
                self.home_devices_list.addItem(f"🖥️  {host_name} (This PC)  •  ● Online")
                for d in devs:
                    if not d.revoked:
                        self.home_devices_list.addItem(f"📱  {d.device_name} ({d.device_id})  •  ● Online")

        # Update Figma Home System Health gauges & Recent Tasks
        try:
            if hasattr(self, "home_cpu_lbl"):
                cpu_v = int(psutil.cpu_percent(interval=None))
                ram_v = int(psutil.virtual_memory().percent)
                disk_v = int(psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\").percent)
                batt = psutil.sensors_battery()
                batt_v = int(batt.percent) if batt else 100
                self.home_cpu_lbl.setText(f"{cpu_v}%")
                self.home_cpu_bar.setValue(cpu_v)
                self.home_ram_lbl.setText(f"{ram_v}%")
                self.home_ram_bar.setValue(ram_v)
                self.home_disk_lbl.setText(f"{disk_v}%")
                self.home_disk_bar.setValue(disk_v)
                self.home_batt_lbl.setText(f"{batt_v}%" if batt else "AC")
                self.home_batt_bar.setValue(batt_v)
            if hasattr(self, "top_mode_pill"):
                self.top_mode_pill.setText(
                    f"🛡 Owner Access Mode: {self._bridge_thread.service.router.access_mode.value.upper()}"
                )
            if hasattr(self, "home_tasks_list"):
                rt = self._get_operator_runtime()
                self.home_tasks_list.clear()
                sessions = []
                try:
                    sessions = rt["db"].list_chat_sessions(limit=5)
                except Exception:
                    sessions = []
                if sessions:
                    for s in sessions:
                        title = " ".join(str(s.get("title") or s.get("last_message") or "Chat").split())
                        if len(title) > 52:
                            title = title[:49] + "..."
                        self.home_tasks_list.addItem(f"• {title}")
                else:
                    tasks = rt["tasks"].list_tasks(limit=5)
                    for t in tasks:
                        goal = " ".join(str(t.get("goal") or t.get("title") or t.get("action") or "Task").split())
                        if len(goal) > 52:
                            goal = goal[:49] + "..."
                        self.home_tasks_list.addItem(f"• {goal}")
                    if not tasks:
                        self.home_tasks_list.addItem("• Ready — Start a chat to see recent summaries")
        except Exception:
            pass

        entries = self._bridge_thread.service.audit.tail(12)
        self.log_box.setPlainText(
            "\n".join(f"{e['ts']} | {e['event']}" for e in entries)
        )
        if hasattr(self, "admin_active_lbl"):
            self.admin_active_lbl.setText(
                f"Active Controller: {remote or 'None'}"
            )
        if hasattr(self, "admin_tracker_box"):
            admin_entries = self._bridge_thread.service.audit.tail(40)
            self.admin_tracker_box.setPlainText(
                "\n".join(f"{e['ts']} | {e['event']} | {e.get('details', '')}" for e in admin_entries)
            )

    def shutdown(self) -> None:
        """Cleanly stop background timers, bridge thread, tray icon, and local IPC server."""
        try:
            from .memory_engine import get_memory_engine

            get_memory_engine(start_background_worker=False).stop_background()
        except Exception:
            pass
        if hasattr(self, "user_ai_chat") and hasattr(self.user_ai_chat, "_trackers"):
            for card in list(self.user_ai_chat._trackers.values()):
                if hasattr(card, "stop_animation"):
                    card.stop_animation()
        for timer in self.findChildren(QTimer):
            try:
                timer.stop()
            except RuntimeError:
                pass
        if getattr(self, "mini_assistant", None) is not None:
            for timer in self.mini_assistant.findChildren(QTimer):
                try:
                    timer.stop()
                except RuntimeError:
                    pass
            try:
                self.mini_assistant.hide()
                self.mini_assistant.close()
            except RuntimeError:
                pass
        if hasattr(self, "_activation_server"):
            self._activation_server.close()
        self.stop_bridge()
        if getattr(self, "_bridge_thread", None) is not None and self._bridge_thread.isRunning():
            self._bridge_thread.wait(3000)
        if hasattr(self, "tray"):
            self.tray.hide()

    def _sync_agent_selection(self, agent_id: str) -> None:
        aid = agent_id or "auto"
        if hasattr(self, "user_ai_chat"):
            self.user_ai_chat.set_selected_agent(aid)
        if hasattr(self, "mini_assistant"):
            self.mini_assistant.agent_selector.set_selected_agent_id(aid)

    def apply_theme(self, theme_id: str) -> str:
        tid = str(theme_id or "dark").strip().lower()
        if tid not in THEME_ORDER:
            tid = "dark"
        self._current_theme = tid
        self.setStyleSheet(get_theme_qss(tid))
        light = is_light_theme(tid)
        fg_primary = "#0F172A" if light else "#F8FAFC"
        fg_accent = "#2563EB" if light else "#38BDF8"
        list_bg = "#FFFFFF" if light else "#0B101B"
        list_border = "rgba(15,23,42,0.14)" if light else "rgba(255,255,255,0.08)"

        if hasattr(self, "title_lbl"):
            self.title_lbl.setStyleSheet(f"font-size: 13px; font-weight: 800; color: {fg_primary}; letter-spacing: 0.6px;")
        if hasattr(self, "h_t1"):
            self.h_t1.setStyleSheet(f"font-size: 30px; font-weight: 800; color: {fg_primary};")
        if hasattr(self, "h_t2"):
            self.h_t2.setStyleSheet(f"font-size: 30px; font-weight: 800; color: {fg_accent};")
        for lbl in getattr(self, "_home_agent_labels", []):
            lbl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {fg_primary}; background: transparent;")
        for lw_name in ("recent_chats_list", "home_tasks_list", "home_devices_list"):
            lw = getattr(self, lw_name, None)
            if lw is not None:
                lw.setStyleSheet(
                    f"QListWidget {{ background: {list_bg}; border: 1px solid {list_border}; "
                    f"border-radius: 10px; color: {fg_primary}; font-size: 12px; padding: 4px; }}"
                )
        if hasattr(self, "user_ai_chat") and hasattr(self.user_ai_chat, "apply_theme"):
            self.user_ai_chat.apply_theme(tid)
        if hasattr(self, "mini_assistant") and hasattr(self.mini_assistant, "apply_theme"):
            self.mini_assistant.apply_theme(tid)
        label = THEME_LABELS.get(tid, tid.title())
        for rname in ("hero_robot", "ai_robot", "sidebar_robot"):
            r = getattr(self, rname, None)
            if r is not None:
                r.setToolTip(f"Theme: {label}  •  Hover/Click: Dance & Wink  •  Double-click: Switch Theme")
        return tid

    def _open_help_chatbot(self) -> None:
        """Open interactive Help Chatbot with complete MH Assistant knowledge."""
        dlg = HelpChatbotDialog(self)
        dlg.exec()

    def _install_mobile_app(self) -> None:
        """Open QR & Link dialog to scan/download/install the latest Android APK."""
        MobileInstallDialog(self).exec()

    def _delegate_cabin_task(self, agent_id: str, prompt: str) -> None:
        self._sync_agent_selection(agent_id)
        self._switch_page(1)
        if hasattr(self, "chat_input"):
            self.chat_input.setText(prompt)
            if hasattr(self, "_send_chat"):
                self._send_chat()

    def _open_agent_cabin(self, agent_id: str, agent_name: str, agent_icon: str = "🤖", agent_desc: str = "") -> None:
        from .agent_cabin import AgentCabinDialog, AgentCabinStore

        if not hasattr(self, "_cabin_store"):
            self._cabin_store = AgentCabinStore()
        dlg = AgentCabinDialog(
            agent_id=agent_id,
            agent_name=agent_name,
            agent_icon=agent_icon,
            agent_desc=agent_desc,
            store=self._cabin_store,
            on_delegate_to_main_chat=self._delegate_cabin_task,
            parent=self,
        )
        dlg.exec()

    def _open_manager_cabin(self) -> None:
        from .agent_cabin import MANAGER_AGENT_ID

        self._open_agent_cabin(
            MANAGER_AGENT_ID,
            "Agentic AI Manager",
            "🧠",
            "Master AI Orchestrator with full knowledge from all agents + direct Gemini / OpenAI ChatGPT / Groq connection.",
        )

    def cycle_theme(self) -> str:
        try:
            idx = THEME_ORDER.index(getattr(self, "_current_theme", "dark"))
        except ValueError:
            idx = 0
        nxt = THEME_ORDER[(idx + 1) % len(THEME_ORDER)]
        return self.apply_theme(nxt)
        if hasattr(self, "top_agent_pill"):
            lbl = "Agentic AI Manager" if aid == "auto" else aid
            self.top_agent_pill.setText(f"Agent: {lbl}")

    def _on_main_agent_changed(self, agent_id: str) -> None:
        self._sync_agent_selection(agent_id)

    def _on_mini_agent_changed(self, agent_id: str) -> None:
        self._sync_agent_selection(agent_id)

    def _toggle_mini_assistant(self) -> None:
        if hasattr(self, "mini_assistant"):
            self.mini_assistant.toggle_visible()

    def _expand_from_mini(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self._switch_page(1)

    def _submit_external_command(self, text: str) -> None:
        self._switch_page(1)
        self.user_ai_input.setText(text)
        self._ask_user_ai(speak_reply=False)

    def _cancel_task_by_id(self, task_id: str) -> None:
        if getattr(self, "_main_coordinator", None) is not None:
            self._main_coordinator.cancel(task_id)

    def _on_mini_command(self, text: str, agent_id: str, attachment_path: str, use_screen: bool) -> None:
        self._sync_agent_selection(agent_id)
        full_cmd = text.strip()
        if attachment_path:
            full_cmd = f"{full_cmd}\n[Attached file: {attachment_path}]".strip()
        if use_screen:
            full_cmd = f"{full_cmd}\n[Screen context enabled by user]".strip()
        if not full_cmd:
            return
        self._from_mini_submit = True
        try:
            self.mini_assistant.add_message("user", full_cmd)
            self.user_ai_input.setText(full_cmd)
            self._ask_user_ai(speak_reply=False)
        finally:
            self._from_mini_submit = False

    def _quit_app(self) -> None:
        if hasattr(self, "mini_assistant") and self.mini_assistant is not None:
            try:
                self.mini_assistant.close()
            except Exception:
                pass
        self.shutdown()
        QApplication.quit()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        event.ignore()
        self.hide()
        if hasattr(self, "tray") and self.tray is not None:
            self.tray.showMessage(
                "MH Assistant",
                "Running in background tray. Double-click tray icon to reopen.",
            )


class MobileInstallDialog(QDialog):
    """QR Code + Copyable/Clickable Link dialog to install latest Mobile APK on phone or laptop."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Install MH Assistant Mobile App (v{APP_VERSION})")
        self.resize(440, 500)
        self._apk_url = f"http://{get_lan_ip()}:8765/api/app-update.apk?v={APP_VERSION}"

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        hdr = QLabel(f"📱 Install Latest Mobile App (v{APP_VERSION})")
        hdr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hdr.setStyleSheet("font-size: 16px; font-weight: 800;")
        lay.addWidget(hdr)

        sub = QLabel("Scan the QR code with your phone camera to download and install the latest app:")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setWordWrap(True)
        sub.setObjectName("MutedLabel")
        lay.addWidget(sub)

        # QR Code preview
        qr_wrap = QFrame()
        qr_wrap.setStyleSheet("background: #FFFFFF; border-radius: 14px; padding: 10px;")
        qrl = QVBoxLayout(qr_wrap)
        qrl.setContentsMargins(10, 10, 10, 10)
        self.qr_lbl = QLabel()
        self.qr_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_lbl.setFixedSize(210, 210)
        try:
            import io
            import qrcode

            img = qrcode.make(self._apk_url)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            pix = QPixmap()
            pix.loadFromData(buf.getvalue())
            self.qr_lbl.setPixmap(
                pix.scaled(210, 210, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
        except Exception as exc:
            self.qr_lbl.setText(f"QR unavailable:\n{exc}")
            self.qr_lbl.setStyleSheet("color: #0F172A; font-size: 11px;")
        qrl.addWidget(self.qr_lbl, 0, Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(qr_wrap, 0, Qt.AlignmentFlag.AlignCenter)

        # Clickable link below QR (downloads APK to laptop) + Copy Link button
        link_row = QHBoxLayout()
        link_row.setSpacing(8)
        self.link_btn = QPushButton(self._apk_url)
        self.link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.link_btn.setToolTip("Click to download latest APK on this laptop")
        self.link_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #38BDF8; "
            "text-decoration: underline; font-size: 12px; font-weight: 600; text-align: left; }"
            "QPushButton:hover { color: #60A5FA; }"
        )
        self.link_btn.clicked.connect(self._download_on_laptop)

        self.copy_btn = QPushButton("📋 Copy")
        self.copy_btn.setObjectName("SecondaryBtn")
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy_link)

        link_row.addWidget(self.link_btn, 1)
        link_row.addWidget(self.copy_btn)
        lay.addLayout(link_row)

        self._status_lbl = QLabel("Scan the QR with your phone camera, or click the link to download on this laptop.")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setObjectName("MutedLabel")
        self._status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._status_lbl)

        btn_row = QHBoxLayout()
        adb_btn = QPushButton("📲 Install via USB (ADB)")
        adb_btn.setObjectName("SecondaryBtn")
        adb_btn.clicked.connect(self._install_via_adb)
        close_btn = QPushButton("Close")
        close_btn.setObjectName("PrimaryBtn")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(adb_btn)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

    @staticmethod
    def _find_local_apk() -> Path | None:
        candidates = [
            Path(r"C:\Antigravity projects\mh-computer-assistant\apps\android\build\app\outputs\flutter-apk\app-release.apk"),
            Path(r"C:\Antigravity projects\mh-computer-assistant\dist\MH-Computer-Assistant-Android.apk"),
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "MH-Assistant" / "MH-Computer-Assistant-Android.apk",
            Path(r"C:\Antigravity projects\mh-computer-assistant\release\MH-Computer-Assistant-v1.0.0\Android\MH-Computer-Assistant-Android.apk"),
        ]
        if getattr(sys, "frozen", False):
            candidates.insert(0, Path(sys.executable).parent / "MH-Computer-Assistant-Android.apk")
        existing = [p for p in candidates if p.exists() and p.is_file()]
        if not existing:
            return None
        return max(existing, key=lambda p: p.stat().st_mtime)

    def _copy_link(self) -> None:
        QApplication.clipboard().setText(self._apk_url)
        self.copy_btn.setText("✓ Copied")
        self._status_lbl.setText("APK link copied to clipboard!")

    def _download_on_laptop(self) -> None:
        import shutil
        import urllib.request

        downloads_dir = Path.home() / "Downloads"
        downloads_dir.mkdir(parents=True, exist_ok=True)
        dest = downloads_dir / "MH-Computer-Assistant-Android.apk"
        local_apk = self._find_local_apk()
        try:
            if local_apk is not None:
                shutil.copy2(local_apk, dest)
            else:
                urllib.request.urlretrieve(self._apk_url, str(dest))
            self._status_lbl.setText(f"✓ Downloaded to: {dest}")
            QMessageBox.information(self, "APK Downloaded", f"Latest APK (v{APP_VERSION}) downloaded to:\n{dest}")
        except Exception as exc:
            self._status_lbl.setText(f"Download failed: {exc}")

    def _install_via_adb(self) -> None:
        apk_path = self._find_local_apk()
        if apk_path is None:
            self._status_lbl.setText("Local APK file not found for ADB install.")
            return
        try:
            proc = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=4)
            lines = [ln.strip() for ln in proc.stdout.splitlines()[1:] if ln.strip() and "\tdevice" in ln]
            if not lines:
                self._status_lbl.setText("No USB-connected Android device detected. Scan QR or use link instead.")
                return
            inst = subprocess.run(["adb", "install", "-r", str(apk_path)], capture_output=True, text=True, timeout=45)
            if inst.returncode == 0:
                self._status_lbl.setText(f"✓ Installed {apk_path.name} via USB ADB!")
            else:
                self._status_lbl.setText(inst.stderr.strip() or inst.stdout.strip() or "ADB install failed.")
        except Exception as exc:
            self._status_lbl.setText(f"ADB unavailable: {exc}")


class HelpChatbotDialog(QDialog):
    """Interactive Help Chatbot with complete built-in MH Assistant knowledge."""

    _KB: list[tuple[tuple[str, ...], str]] = [
        (
            ("theme", "dark", "light", "black", "color", "colour"),
            "Theme change karne ke liye kisi bhi **3D Robot** (Dashboard, Sidebar, AI Chat, ya Floating Mini Assistant) par **Double-Click** karein!\n"
            "Themes cycle hoti hain: Dark Obsidian → AMOLED Black → Light Studio → Midnight Blue → Emerald Dark.\n"
            "Light theme me text automatically dark ho jata hai aur dark themes me light.",
        ),
        (
            ("agent", "specialist", "browser", "excel", "files", "coding", "media", "qa"),
            "MH Assistant me **11 Specialist Agents** hain:\n"
            "• 🌐 Browser — Web research & websites\n"
            "• 🖥️ Operator — Windows apps, keyboard/mouse\n"
            "• 📄 Files & Docs — Folders, TXT, DOCX, PDF\n"
            "• 📊 Data & Excel — XLSX sheets & formulas\n"
            "• 🎬 Media — Audio/Video/Image tasks\n"
            "• 💻 Coding — Code, scripts & git\n"
            "• ⚙️ System — PC health, processes, apps\n"
            "• 🧠 Knowledge — Local memory & docs\n"
            "• ✅ QA Check — Independent verification\n"
            "• 🔧 Recovery — Auto error retry\n"
            "• 🔌 API Tools — External integrations",
        ),
        (
            ("mobile", "apk", "android", "phone", "install", "pair", "qr"),
            "Mobile App install karne ke liye Dashboard par **📱 Install Mobile App** button dabayein:\n"
            "• USB cable (ADB) connected hai toh latest APK seedha phone par install ho jayega.\n"
            "• Wi-Fi par phone ke browser me QR/LAN link (`http://<PC-IP>:8765/api/app-update.apk`) se download & install kar sakte hain.\n"
            "• Pair karne ke liye Dashboard ke **Pair & Connect** card ka 6-digit code mobile app me daalein.",
        ),
        (
            ("mini", "floating", "shortcut", "robot"),
            "Floating **Mini Assistant** har Windows app ke upar rehta hai (`Ctrl+Alt+M` se toggle hota hai).\n"
            "• Robot par **Hover / Single-Click** karne par wo dance aur wink (aankh maarta) karta hai.\n"
            "• **Double-Click** karne par theme change hoti hai.\n"
            "• **▲** dabakar aap kahin se bhi voice ya text command de sakte hain.",
        ),
        (
            ("copy", "reply", "edit", "chat", "voice", "mic"),
            "AI Chat me:\n"
            "• Hindi, Hinglish ya English me command likhein ya **🎙 Mic** se bolein.\n"
            "• Har message ke neeche **📋 Copy**, **↩ Reply**, aur **✏ Edit** buttons hain.\n"
            "• **Task Details** dropdown par click karke har step ka live status aur verification dekh sakte hain.",
        ),
    ]

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("MH Assistant — Help Chatbot")
        self.resize(520, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        hdr = QLabel("💬 MH Assistant Help & Guide")
        hdr.setStyleSheet("font-size: 16px; font-weight: 800;")
        lay.addWidget(hdr)

        self._feed = QTextEdit()
        self._feed.setReadOnly(True)
        self._feed.setStyleSheet("border-radius: 10px; padding: 8px; font-size: 13px;")
        lay.addWidget(self._feed, 1)

        chips = QHBoxLayout()
        for q_txt in ("Agents kaise use karein?", "Theme kaise change karein?", "Mobile App install", "Mini Assistant"):
            b = QPushButton(q_txt)
            b.setObjectName("SecondaryBtn")
            b.clicked.connect(lambda _c=False, _q=q_txt: self._ask(_q))
            chips.addWidget(b)
        lay.addLayout(chips)

        row = QHBoxLayout()
        self._inp = QLineEdit()
        self._inp.setPlaceholderText("MH Assistant ke baare me kuch bhi poochein...")
        self._inp.returnPressed.connect(lambda: self._ask(self._inp.text()))
        send = QPushButton("Ask")
        send.setObjectName("PrimaryBtn")
        send.clicked.connect(lambda: self._ask(self._inp.text()))
        row.addWidget(self._inp, 1)
        row.addWidget(send)
        lay.addLayout(row)

        self._append("MH Help", "Namaste! Main MH Assistant Help Chatbot hoon. Aap mujhse AI Agents, Mobile App install, Themes, Mini Assistant, Voice AI ya kisi bhi feature ke baare me pooch sakte hain.")

    def _append(self, sender: str, msg: str) -> None:
        self._feed.append(f"<b>{sender}:</b><br>{msg.replace(chr(10), '<br>')}<br>")

    def _answer_for(self, query: str) -> str:
        low = (query or "").strip().lower()
        for keys, ans in self._KB:
            if any(k in low for k in keys):
                return ans
        return (
            "MH Assistant ek **Autonomous Windows AI Computer Operator** hai:\n"
            "• **AI Chat**: Hindi/Hinglish/English me task dein (folders, files, Excel/Word/PDF, browser, apps).\n"
            "• **Dashboard**: Agent cards, Pair & Connect, Mobile App Install, aur Recent Chats.\n"
            "• **Robot**: Hover/Click par dance & wink, Double-Click par Theme change.\n"
            "• **Menu (☰)**: Settings, Remote Screen, Agent Center, Task Activity, aur Mini Assistant."
        )

    def _ask(self, text: str) -> None:
        q = (text or "").strip()
        if not q:
            return
        self._inp.clear()
        self._append("You", q)
        self._append("MH Help", self._answer_for(q))


def _show_desktop_splash(win: MHDesktopWindow) -> None:
    splash = FullScreen3DRobotSplash(duration_ms=2200, parent=None)
    win._splash = splash

    def _finish() -> None:
        win._splash = None
        if load_saved_customer_session() is None:
            wiz = OnboardingWizardDialog(win)
            wiz.setWindowState(Qt.WindowState.WindowMaximized)
            wiz.showMaximized()
            wiz.exec()
            sess = load_saved_customer_session() or {}
            if hasattr(win, "plan_summary_lbl"):
                win.plan_summary_lbl.setText(
                    f"User: {sess.get('display_name', 'Guest')}  •  Plan: {str(sess.get('plan_tier', 'free_trial')).upper()}"
                )
        win.showMaximized()
        win.raise_()
        win.activateWindow()

    splash.finished_splash.connect(_finish)
    splash.showFullScreen()


_ACTIVATE_SERVER_NAME = "MHAssistantActivate"


def _signal_existing_instance() -> None:
    """Ask the already-running MH-Assistant instance to show and focus its window."""
    app = QApplication.instance() or QApplication(sys.argv)
    sock = QLocalSocket()
    sock.connectToServer(_ACTIVATE_SERVER_NAME)
    if sock.waitForConnected(500):
        sock.write(b"SHOW\n")
        sock.flush()
        sock.waitForBytesWritten(500)
        sock.disconnectFromServer()
    del app


def _acquire_single_instance_mutex() -> object | None:
    if os.name != "nt":
        return True
    try:
        import ctypes

        handle = ctypes.windll.kernel32.CreateMutexW(
            None, False, "Local\\MHComputerAssistantSingleInstance"
        )
        if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return handle
    except Exception:
        return True


def main() -> int:
    print("[boot] main start", flush=True)
    mutex = _acquire_single_instance_mutex()
    if mutex is None:
        print("[boot] mutex exists, signaling", flush=True)
        _signal_existing_instance()
        return 0
    print("[boot] creating QApplication", flush=True)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    print("[boot] creating MHDesktopWindow", flush=True)
    win = MHDesktopWindow()
    print("[boot] window created", flush=True)
    if "--minimized" not in sys.argv:
        _show_desktop_splash(win)
        print("[boot] full-screen 3D splash shown", flush=True)
    print("[boot] entering app.exec()", flush=True)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
