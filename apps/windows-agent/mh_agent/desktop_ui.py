"""Mediazz Hub monochrome 3D-style Desktop UI + Live Host Bridge (PySide6)."""

import asyncio
import contextlib
import io
import json
import os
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
    QSystemTrayIcon,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .admin_panel import AdminPanelWindow, load_cms_config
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
from .pc_remote_dialog import RemotePcControlDialog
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
                tok = str(p.get("token") or f"paired-{self.code}")
                if hid:
                    self.resolved.emit(hid, hname, rurl, tok)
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
        _apply_3d_card_shadow(self)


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

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MH Assistant — Intelligent Remote Control")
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
        self._admin_panel: AdminPanelWindow | None = None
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
        if not is_windows_autostart_enabled():
            set_windows_autostart(True)
        try:
            import ctypes as _ct

            if _ct.windll.shell32.IsUserAnAdmin():
                if not is_prelogin_service_running():
                    install_prelogin_service(start_now=True)
            elif not is_prelogin_service_installed():
                flag_file = Path(os.environ.get("LOCALAPPDATA", ".")) / "MH-Assistant" / "prelogin_uac_prompted.flag"
                if not flag_file.exists():
                    flag_file.parent.mkdir(parents=True, exist_ok=True)
                    flag_file.write_text("1", encoding="utf-8")
                    if getattr(sys, "frozen", False):
                        _ct.windll.shell32.ShellExecuteW(None, "runas", sys.executable, "--install-service", None, 0)
                    else:
                        _launcher = str(Path(__file__).resolve().parents[1] / "launch_desktop.py")
                        _ct.windll.shell32.ShellExecuteW(
                            None, "runas", sys.executable, f'"{_launcher}" --install-service', None, 0
                        )
        except Exception:
            pass

        self._setup_styles()
        self._build_ui()
        self._setup_tray()
        self._setup_activation_server()

        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self._refresh_status)
        self._status_timer.start(1500)

        self.start_bridge()

    def _setup_styles(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget#RootCanvas, QDialog, QMessageBox {
                background-color: #0A0A0B;
                color: #F8FAFC;
                font-family: "Segoe UI", Arial, sans-serif;
            }
            QLabel {
                color: #F8FAFC;
                background: transparent;
            }
            QComboBox, QLineEdit {
                background-color: #141418;
                color: #F8FAFC;
                border: 1px solid rgba(255, 255, 255, 0.18);
                border-radius: 8px;
                padding: 6px 10px;
            }
            QComboBox QAbstractItemView, QListWidget {
                background-color: #141418;
                color: #F8FAFC;
                selection-background-color: #2563EB;
                selection-color: #FFFFFF;
                border: 1px solid rgba(255, 255, 255, 0.16);
            }
            QFrame#MhCard {
                background-color: qlineargradient(
                    x1:0, y1:0, x2:0, y2:1,
                    stop:0 #202026, stop:1 #111115
                );
                border: 1px solid rgba(255, 255, 255, 0.14);
                border-top: 1px solid rgba(255, 255, 255, 0.26);
                border-bottom: 2px solid rgba(0, 0, 0, 0.7);
                border-radius: 16px;
            }
            QLabel#TitleLabel {
                font-size: 20px;
                font-weight: 700;
                color: #FFFFFF;
            }
            QLabel#MutedLabel {
                font-size: 12px;
                color: #A1A1AA;
            }
            QLabel#SectionHeader {
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 1.5px;
                color: #94A3B8;
            }
            QLabel#ValueLabel {
                font-size: 14px;
                font-weight: 600;
                color: #FFFFFF;
            }
            QPushButton#PrimaryBtn {
                background-color: qlineargradient(
                    x1:0, y1:0, x2:0, y2:1,
                    stop:0 #3B82F6, stop:1 #1D4ED8
                );
                color: #FFFFFF;
                border: 1px solid rgba(255, 255, 255, 0.28);
                border-bottom: 2px solid #1E3A8A;
                border-radius: 10px;
                padding: 10px 18px;
                font-weight: 700;
                font-size: 13px;
            }
            QPushButton#PrimaryBtn:hover {
                background-color: qlineargradient(
                    x1:0, y1:0, x2:0, y2:1,
                    stop:0 #60A5FA, stop:1 #2563EB
                );
            }
            QPushButton#SecondaryBtn {
                background-color: qlineargradient(
                    x1:0, y1:0, x2:0, y2:1,
                    stop:0 #2A2A32, stop:1 #1B1B20
                );
                color: #F8FAFC;
                border: 1px solid rgba(255, 255, 255, 0.16);
                border-top: 1px solid rgba(255, 255, 255, 0.24);
                border-bottom: 2px solid rgba(0, 0, 0, 0.6);
                border-radius: 10px;
                padding: 10px 16px;
                font-weight: 600;
                font-size: 13px;
            }
            QPushButton#SecondaryBtn:hover {
                background-color: #34343E;
            }
            QTextEdit#LogBox {
                background-color: #0E0E10;
                color: #E2E8F0;
                border: 1px solid rgba(255, 255, 255, 0.12);
                border-radius: 10px;
                font-family: Consolas, monospace;
                font-size: 12px;
                padding: 8px;
            }
            """
        )

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("RootCanvas")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        # Header Card
        header = MhCard()
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(18, 14, 18, 14)
        h_layout.setSpacing(14)

        logo_path = _resolve_logo_path()
        if logo_path is not None and logo_path.suffix.lower() == ".png":
            lbl_logo = QLabel()
            lbl_logo.setFixedSize(52, 52)
            lbl_logo.setPixmap(
                QPixmap(str(logo_path)).scaled(
                    52, 52, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                )
            )
            logo_widget: QWidget = lbl_logo
        elif logo_path is not None:
            logo_widget = QSvgWidget(str(logo_path))
            logo_widget.setFixedSize(52, 52)
        else:
            badge = QLabel("MH")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedSize(52, 52)
            badge.setStyleSheet(
                "background:#111; border:2px solid #fff; border-radius:26px; font-weight:700; font-size:18px;"
            )
            logo_widget = badge
        logo_widget.setCursor(Qt.CursorShape.PointingHandCursor)
        logo_widget.mousePressEvent = self._on_logo_clicked  # type: ignore[method-assign]
        self._logo_pulse_timer = attach_logo_pulse(logo_widget)
        h_layout.addWidget(logo_widget)

        cms_cfg = load_cms_config()
        title_col = QVBoxLayout()
        self.title_lbl = QLabel(str(cms_cfg.get("app_title") or "MH Assistant"))
        self.title_lbl.setObjectName("TitleLabel")
        sub_text = str(cms_cfg.get("announcement") or "").strip() or str(
            cms_cfg.get("app_subtitle") or "Intelligent Remote Control • Secure Desktop & Voice Host"
        )
        self.sub_lbl = QLabel(sub_text)
        self.sub_lbl.setObjectName("MutedLabel")
        title_col.addWidget(self.title_lbl)
        title_col.addWidget(self.sub_lbl)
        h_layout.addLayout(title_col, 1)

        self.role_btn = QPushButton("Account: User")
        self.role_btn.setObjectName("SecondaryBtn")
        self.role_btn.clicked.connect(self._open_login_dialog)
        self.role_btn.setVisible(False)
        h_layout.addWidget(self.role_btn)

        self.web_btn = QPushButton("Open in Browser")
        self.web_btn.setObjectName("SecondaryBtn")
        self.web_btn.clicked.connect(lambda: __import__("webbrowser").open("https://relay.mediazhub.com/"))
        self.web_btn.setVisible(False)
        h_layout.addWidget(self.web_btn)

        self.autostart_btn = QPushButton(
            "Auto-Start: ON" if is_windows_autostart_enabled() else "Auto-Start: OFF"
        )
        self.autostart_btn.setObjectName("SecondaryBtn")
        self.autostart_btn.clicked.connect(self._toggle_autostart)
        self.autostart_btn.setVisible(False)
        h_layout.addWidget(self.autostart_btn)

        self.installed_ver_lbl = QLabel(f"v{DESKTOP_VERSION}")
        self.installed_ver_lbl.setStyleSheet(
            "background: rgba(59,130,246,0.16); color: #93C5FD; border: 1px solid rgba(59,130,246,0.35); "
            "border-radius: 8px; padding: 4px 10px; font-size: 11px; font-weight: 700;"
        )
        self.installed_ver_lbl.setToolTip("Currently Installed Version")
        h_layout.addWidget(self.installed_ver_lbl)

        self.bell_btn = QPushButton("🔔")
        self.bell_btn.setObjectName("SecondaryBtn")
        self.bell_btn.setToolTip("Check for App Updates")
        self.bell_btn.clicked.connect(self._on_bell_clicked)
        h_layout.addWidget(self.bell_btn)
        self._update_available_flag = False
        self._latest_update_msg = f"Already Updated (v{DESKTOP_VERSION})"
        QTimer.singleShot(1800, self._check_desktop_update)

        self.update_app_btn = QPushButton(f"Already Updated (v{DESKTOP_VERSION})")
        self.update_app_btn.setObjectName("SecondaryBtn")
        self.update_app_btn.setToolTip("Download and install latest MH-Assistant via Cloudflare Relay")
        self.update_app_btn.clicked.connect(self._run_desktop_update)
        h_layout.addWidget(self.update_app_btn)

        self.toggle_btn = QPushButton("Stop Bridge")
        self.toggle_btn.setObjectName("PrimaryBtn")
        self.toggle_btn.clicked.connect(self._toggle_bridge)
        self.toggle_btn.setVisible(False)
        h_layout.addWidget(self.toggle_btn)

        layout.addWidget(header)

        # Middle Two-Column Row
        mid_row = QHBoxLayout()
        mid_row.setSpacing(16)

        # Left: Connection & Pairing Card (Two-Way: Share Your Code OR Enter Remote Code)
        pair_card = MhCard()
        p_layout = QVBoxLayout(pair_card)
        p_layout.setContentsMargins(18, 16, 18, 16)
        p_layout.setSpacing(8)

        sec1 = QLabel("1. YOUR PAIRING CODE (SHARE THIS SCREEN)")
        sec1.setObjectName("SectionHeader")
        p_layout.addWidget(sec1)

        self.code_lbl = QLabel("Pairing Code: —")
        self.code_lbl.setObjectName("ValueLabel")
        self.code_lbl.setFont(QFont("Consolas", 22, QFont.Weight.Bold))
        self.code_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        p_layout.addWidget(self.code_lbl)

        self.show_pair_qr_btn = QPushButton("Show Pair QR")
        self.show_pair_qr_btn.setObjectName("SecondaryBtn")
        self.show_pair_qr_btn.clicked.connect(self._open_pair_qr_dialog)
        p_layout.addWidget(self.show_pair_qr_btn)

        sec_remote = QLabel("2. REMOTE ANOTHER PC OR MOBILE")
        sec_remote.setObjectName("SectionHeader")
        p_layout.addWidget(sec_remote)

        dash_connect_row = QHBoxLayout()
        dash_connect_row.setSpacing(8)
        self.dash_code_input = QLineEdit()
        self.dash_code_input.setMaxLength(10)
        self.dash_code_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dash_code_input.setPlaceholderText("e.g. 482910")
        self.dash_code_input.setStyleSheet(
            "background:#0E0E10; color:#FFF; border:1px solid rgba(255,255,255,0.22); border-radius:8px; padding:8px; font-size:16px; font-weight:700; letter-spacing:3px;"
        )
        self.dash_code_input.returnPressed.connect(
            lambda: self._start_remote_connect(self.dash_code_input.text())
        )
        self.dash_connect_btn = QPushButton("Connect & Remote")
        self.dash_connect_btn.setObjectName("PrimaryBtn")
        self.dash_connect_btn.clicked.connect(
            lambda: self._start_remote_connect(self.dash_code_input.text())
        )
        dash_connect_row.addWidget(self.dash_code_input, 1)
        dash_connect_row.addWidget(self.dash_connect_btn)
        p_layout.addLayout(dash_connect_row)

        self.dash_pair_status_lbl = QLabel("")
        self.dash_pair_status_lbl.setObjectName("MutedLabel")
        self.dash_pair_status_lbl.setWordWrap(True)
        p_layout.addWidget(self.dash_pair_status_lbl)

        upd_hdr = QLabel(f"SOFTWARE UPDATE (CURRENT: v{DESKTOP_VERSION})")
        upd_hdr.setObjectName("SectionHeader")
        p_layout.addWidget(upd_hdr)

        upd_row = QHBoxLayout()
        self.check_update_btn = QPushButton("Check for Updates")
        self.check_update_btn.setObjectName("SecondaryBtn")
        self.check_update_btn.clicked.connect(self._check_desktop_update)
        self.update_now_btn = QPushButton("Update Now")
        self.update_now_btn.setObjectName("PrimaryBtn")
        self.update_now_btn.clicked.connect(self._install_desktop_update)
        upd_row.addWidget(self.check_update_btn)
        upd_row.addWidget(self.update_now_btn)
        p_layout.addLayout(upd_row)

        self.update_progress_bar = QProgressBar()
        self.update_progress_bar.setRange(0, 100)
        self.update_progress_bar.setValue(0)
        self.update_progress_bar.setFormat("%p%")
        self.update_progress_bar.setStyleSheet(
            "QProgressBar { background:#0E0E10; border:1px solid rgba(255,255,255,0.12); border-radius:6px; height:16px; text-align:center; color:#FFF; font-size:11px; }"
            "QProgressBar::chunk { background:#3B82F6; border-radius:5px; }"
        )
        self.update_progress_bar.hide()
        p_layout.addWidget(self.update_progress_bar)

        self.restart_update_btn = QPushButton("Restart to Update")
        self.restart_update_btn.setObjectName("PrimaryBtn")
        self.restart_update_btn.clicked.connect(self._apply_pending_update)
        self.restart_update_btn.hide()
        p_layout.addWidget(self.restart_update_btn)
        self._pending_update_cmd = ""

        self.update_status_lbl = QLabel("Update Status: Ready")
        self.update_status_lbl.setObjectName("MutedLabel")
        p_layout.addWidget(self.update_status_lbl)

        p_layout.addStretch(1)

        mid_row.addWidget(pair_card, 1)

        # Right: Session Status & Audit Logs Card
        log_card = MhCard()
        l_layout = QVBoxLayout(log_card)
        l_layout.setContentsMargins(18, 16, 18, 16)
        l_layout.setSpacing(10)

        sec2 = QLabel("LIVE SESSION & AUDIT LOG")
        sec2.setObjectName("SectionHeader")
        l_layout.addWidget(sec2)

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

        mid_row.addWidget(log_card, 1)

        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(
            "QTabWidget::pane { border: none; } QTabBar::tab { background: #16161A; color: #A1A1AA; padding: 8px 18px; border-radius: 8px; margin-right: 6px; } QTabBar::tab:selected { background: #FFFFFF; color: #000000; font-weight: 700; }"
        )
        dash_outer = QVBoxLayout()
        dash_outer.setContentsMargins(0, 0, 0, 0)
        dash_outer.setSpacing(12)
        dash_outer.addLayout(mid_row, 1)
        dash_outer.addWidget(self._build_universal_3d_hub_panel(), 1)

        dash_tab = QWidget()
        dash_tab.setLayout(dash_outer)
        self.tabs.addTab(dash_tab, "Dashboard")
        self.tabs.addTab(self._build_admin_panel_tab(), "Admin Panel")
        self.tabs.addTab(self._build_computers_tab(), "Computers (PC-to-PC)")
        self.tabs.addTab(self._build_apps_tab(), "Installed Apps")

        self.user_mode_card = QWidget()
        u_row = QHBoxLayout(self.user_mode_card)
        u_row.setContentsMargins(0, 0, 0, 0)
        u_row.setSpacing(16)

        u_left = MhCard()
        ul = QVBoxLayout(u_left)
        ul.setContentsMargins(18, 16, 18, 16)
        ul.setSpacing(10)

        u_sec1 = QLabel("YOUR FIXED PAIR ID & QR")
        u_sec1.setObjectName("SectionHeader")
        ul.addWidget(u_sec1)

        pair_top = QHBoxLayout()
        self.user_code_lbl = QLabel("Pair ID: —")
        self.user_code_lbl.setFont(QFont("Consolas", 20, QFont.Weight.Bold))
        self.user_code_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        pair_top.addWidget(self.user_code_lbl, 1)

        u_qr_btn = QPushButton("Show QR")
        u_qr_btn.setObjectName("SecondaryBtn")
        u_qr_btn.clicked.connect(self._open_pair_qr_dialog)
        pair_top.addWidget(u_qr_btn)
        ul.addLayout(pair_top)

        u_sec2 = QLabel("CONNECT TO ANOTHER PC / MOBILE")
        u_sec2.setObjectName("SectionHeader")
        ul.addWidget(u_sec2)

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
        ul.addLayout(u_conn_row)

        u_sec3 = QLabel("PAIRED DEVICES (CONNECT / VIEW WINDOW / DISCONNECT)")
        u_sec3.setObjectName("SectionHeader")
        ul.addWidget(u_sec3)

        self.user_peers_list = QListWidget()
        self.user_peers_list.setStyleSheet(
            "background:#0E0E10; border:1px solid rgba(255,255,255,0.1); border-radius:10px; padding:4px;"
        )
        self.user_peers_list.itemDoubleClicked.connect(lambda _: self._reconnect_user_peer())
        ul.addWidget(self.user_peers_list, 1)

        u_peer_btns = QHBoxLayout()
        u_reconn_btn = QPushButton("Reconnect")
        u_reconn_btn.setObjectName("PrimaryBtn")
        u_reconn_btn.clicked.connect(self._reconnect_user_peer)
        u_peer_btns.addWidget(u_reconn_btn)

        u_disc_btn = QPushButton("Unpair")
        u_disc_btn.setObjectName("SecondaryBtn")
        u_disc_btn.clicked.connect(self._unpair_selected_user_peer)
        u_peer_btns.addWidget(u_disc_btn)

        u_del_btn = QPushButton("Delete")
        u_del_btn.setObjectName("SecondaryBtn")
        u_del_btn.clicked.connect(self._delete_selected_user_peer)
        u_peer_btns.addWidget(u_del_btn)

        u_wol_btn = QPushButton("AC / WoL ON")
        u_wol_btn.setObjectName("SecondaryBtn")
        u_wol_btn.clicked.connect(self._wake_user_peer)
        u_peer_btns.addWidget(u_wol_btn)
        ul.addLayout(u_peer_btns)

        u_hist_row = QHBoxLayout()
        u_pair_hist_btn = QPushButton("🕘 Paired History")
        u_pair_hist_btn.setObjectName("SecondaryBtn")
        u_pair_hist_btn.setToolTip("View all paired devices history (persists across updates)")
        u_pair_hist_btn.clicked.connect(self._open_user_pairing_history)
        u_hist_row.addWidget(u_pair_hist_btn)

        u_send_file_btn = QPushButton("📤 Send File")
        u_send_file_btn.setObjectName("SecondaryBtn")
        u_send_file_btn.setToolTip("Send any file to connected remote PC")
        u_send_file_btn.clicked.connect(self._user_send_file_dialog)
        u_hist_row.addWidget(u_send_file_btn)

        u_recv_file_btn = QPushButton("📥 Receive / Transfers")
        u_recv_file_btn.setObjectName("SecondaryBtn")
        u_recv_file_btn.setToolTip("Receive file from remote PC or open Downloads/MH-Transfers")
        u_recv_file_btn.clicked.connect(self._user_receive_file_dialog)
        u_hist_row.addWidget(u_recv_file_btn)
        ul.addLayout(u_hist_row)

        from mh_protocol import ACCESS_MODE_LABELS, AccessMode
        from .command_router import load_access_mode

        acc_hdr = QLabel("OWNER ACCESS MODE (6 LEVELS)")
        acc_hdr.setObjectName("SectionHeader")
        ul.addWidget(acc_hdr)
        acc_row = QHBoxLayout()
        self.user_access_combo = QComboBox()
        for m in AccessMode:
            self.user_access_combo.addItem(ACCESS_MODE_LABELS[m], m.value)
        cur_mode = load_access_mode()
        idx_mode = self.user_access_combo.findData(cur_mode.value)
        if idx_mode >= 0:
            self.user_access_combo.setCurrentIndex(idx_mode)
        self.user_access_combo.currentIndexChanged.connect(self._on_access_mode_changed)
        acc_row.addWidget(self.user_access_combo, 1)
        rev_btn = QPushButton("Revoke")
        rev_btn.setObjectName("SecondaryBtn")
        rev_btn.setToolTip("Restrict immediately to Observer (Read-Only)")
        rev_btn.clicked.connect(self._revoke_access_mode)
        acc_row.addWidget(rev_btn)
        ul.addLayout(acc_row)

        u_right = MhCard()
        ur = QVBoxLayout(u_right)
        ur.setContentsMargins(18, 16, 18, 16)
        ur.setSpacing(10)

        viewer_hdr = QHBoxLayout()
        self.user_pulse_dot = QLabel("●")
        self.user_pulse_dot.setStyleSheet("color: #34D399; font-size: 16px;")
        from PySide6.QtCore import QPropertyAnimation
        from PySide6.QtWidgets import QGraphicsOpacityEffect

        self._pulse_fx = QGraphicsOpacityEffect(self.user_pulse_dot)
        self.user_pulse_dot.setGraphicsEffect(self._pulse_fx)
        self._pulse_anim = QPropertyAnimation(self._pulse_fx, b"opacity", self)
        self._pulse_anim.setDuration(1400)
        self._pulse_anim.setStartValue(0.35)
        self._pulse_anim.setEndValue(1.0)
        self._pulse_anim.setLoopCount(-1)
        self._pulse_anim.start()
        viewer_hdr.addWidget(self.user_pulse_dot)

        self.user_viewer_lbl = QLabel("Who's Viewing Your Screen: None")
        self.user_viewer_lbl.setStyleSheet("font-size: 14px; font-weight: 600;")
        viewer_hdr.addWidget(self.user_viewer_lbl, 1)
        ur.addLayout(viewer_hdr)

        u_ai_hdr = QHBoxLayout()
        u_ai_sec = QLabel("AI ASSISTANT (REAL-TIME VOICE & TEXT)")
        u_ai_sec.setObjectName("SectionHeader")
        u_ai_hdr.addWidget(u_ai_sec, 1)
        self.user_mute_btn = QPushButton("🎙 Unmuted")
        self.user_mute_btn.setObjectName("SecondaryBtn")
        self.user_mute_btn.clicked.connect(self._toggle_user_mute)
        u_ai_hdr.addWidget(self.user_mute_btn)

        self.user_stop_btn = QPushButton("⏹ Stop")
        self.user_stop_btn.setObjectName("SecondaryBtn")
        self.user_stop_btn.setToolTip("Interrupt AI speech & cancel active voice turn")
        self.user_stop_btn.clicked.connect(self._stop_speaking)
        u_ai_hdr.addWidget(self.user_stop_btn)

        u_chats_btn = QPushButton("🕘 Chats")
        u_chats_btn.setObjectName("SecondaryBtn")
        u_chats_btn.setToolTip("View & resume previous chat conversations")
        u_chats_btn.clicked.connect(self._open_user_chat_sessions)
        u_ai_hdr.addWidget(u_chats_btn)

        u_how_btn = QPushButton("❓ How to Use")
        u_how_btn.setObjectName("SecondaryBtn")
        u_how_btn.setToolTip("How to use MH Assistant (English & Hindi)")
        u_how_btn.clicked.connect(self._open_how_to_use_dialog)
        u_ai_hdr.addWidget(u_how_btn)

        u_new_chat_btn = QPushButton("+ New Chat")
        u_new_chat_btn.setObjectName("SecondaryBtn")
        u_new_chat_btn.clicked.connect(self._new_user_ai_chat)
        u_ai_hdr.addWidget(u_new_chat_btn)
        ur.addLayout(u_ai_hdr)

        orb_bar = QHBoxLayout()
        self.user_voice_orb = VoiceOrbWidget(self)
        self.user_voice_orb.setToolTip("Tap Orb for ChatGPT-style Continuous Live Voice (tap again to interrupt/stop)")
        self.user_voice_orb.clicked.connect(self._toggle_live_voice_mode)
        orb_bar.addWidget(self.user_voice_orb)
        orb_meta = QVBoxLayout()
        self.user_voice_state_lbl = QLabel("Tap Voice Orb for Live Chat • Full-Duplex Ready")
        self.user_voice_state_lbl.setStyleSheet("color:#F8FAFC; font-size:12px; font-weight:600;")
        orb_meta.addWidget(self.user_voice_state_lbl)
        self.user_voice_sub_lbl = QLabel("Supports Hindi, Hinglish & English • Interrupt anytime")
        self.user_voice_sub_lbl.setStyleSheet("color:#94A3B8; font-size:11px;")
        orb_meta.addWidget(self.user_voice_sub_lbl)
        orb_bar.addLayout(orb_meta, 1)
        ur.addLayout(orb_bar)

        self.user_ai_chat = QTextEdit()
        self.user_ai_chat.setReadOnly(True)
        self.user_ai_chat.setObjectName("LogBox")
        self.user_ai_chat.setPlaceholderText("Your saved voice & text chat history appears here...")
        ur.addWidget(self.user_ai_chat, 1)

        ai_row = QHBoxLayout()
        self.user_ai_input = QLineEdit()
        self.user_ai_input.setPlaceholderText("Ask AI or tap Mic (e.g. Open Chrome, check status)...")
        self.user_ai_input.returnPressed.connect(lambda: self._ask_user_ai(speak_reply=False))
        ai_row.addWidget(self.user_ai_input, 1)

        ai_btn = QPushButton("Ask AI")
        ai_btn.setObjectName("PrimaryBtn")
        ai_btn.clicked.connect(lambda: self._ask_user_ai(speak_reply=False))
        ai_row.addWidget(ai_btn)

        self.user_voice_btn = QPushButton("🎙 Mic")
        self.user_voice_btn.setObjectName("SecondaryBtn")
        self.user_voice_btn.setToolTip("Speak command — AI runs tools and speaks the answer back")
        self.user_voice_btn.clicked.connect(self._voice_user_ai)
        ai_row.addWidget(self.user_voice_btn)
        ur.addLayout(ai_row)

        self._load_user_chat_history()
        self._refresh_bt_devices()

        u_row.addWidget(u_left, 1)
        u_row.addWidget(u_right, 1)
        self.user_mode_card.hide()

        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.user_mode_card, 1)
        self._apply_role_ui()

        self.setCentralWidget(root)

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
        self.role_btn.setVisible(False)
        self.autostart_btn.setVisible(False)
        self.web_btn.setVisible(False)
        self.toggle_btn.setVisible(False)
        self.tabs.setVisible(is_admin)
        self.user_mode_card.setVisible(not is_admin)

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
            self.user_ai_chat.append(self._render_user_chat_bubble(entry["role"], entry["text"]))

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
        self._current_chat_id = f"chat-{int(time.time())}"
        self._user_chat_history.clear()
        self._save_user_chat_history()
        self.user_ai_chat.clear()

    def _append_user_chat_msg(self, role: str, text: str) -> None:
        self.user_ai_chat.append(self._render_user_chat_bubble(role, text))
        sb = self.user_ai_chat.verticalScrollBar()
        sb.setValue(sb.maximum())
        self._user_chat_history.append({"role": role, "text": text})
        self._save_user_chat_history()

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
                sel = sessions[r]
                self._current_chat_id = str(sel.get("id") or f"chat-{int(time.time())}")
                self._user_chat_history = list(sel.get("messages") or [])
                self.user_ai_chat.clear()
                for m in self._user_chat_history:
                    self.user_ai_chat.append(self._render_user_chat_bubble(m["role"], m["text"]))
                self._save_user_chat_history()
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

        class _ListenWorker(QThread):
            heard = Signal(str)

            def run(self) -> None:
                ps = (
                    "Add-Type -AssemblyName System.Speech; "
                    "$r = New-Object System.Speech.Recognition.SpeechRecognitionEngine; "
                    "$r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); "
                    "$r.SetInputToDefaultAudioDevice(); "
                    "$res = $r.Recognize([TimeSpan]::FromSeconds(8)); "
                    "if ($res) { Write-Output $res.Text }"
                )
                try:
                    out = subprocess.check_output(
                        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                        text=True,
                        timeout=14,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    ).strip()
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
                self.user_ai_chat.append("<i>Didn't catch that — please try again or type below.</i><br>")
                return
            self.user_ai_input.setText(txt)
            self._ask_user_ai(speak_reply=True)

        self._listen_worker.heard.connect(_on_heard)
        self._listen_worker.start()

    def _ask_user_ai(self, speak_reply: bool = False) -> None:
        q = self.user_ai_input.text().strip()
        if not q:
            return
        self.user_ai_input.clear()
        self._append_user_chat_msg("user", q)
        if hasattr(self, "user_voice_orb"):
            self.user_voice_orb.set_state("thinking")
            self.user_voice_state_lbl.setText("Thinking...")

        selected_model = "gemini-3.5-flash-lite"
        selected_lang = "Auto"
        service = self._bridge_thread.service if self._bridge_thread else None
        connected_names = ", ".join(str(p.get("label") or k) for k, p in self._connected_peers.items()) or "None"
        pc_ctx = f"Host PC: {socket.gethostname()}, Connected Paired Devices: {connected_names}"

        wait_timer = QTimer(self)
        wait_timer.setSingleShot(True)

        def _on_slow() -> None:
            self.user_ai_chat.append("<i>⏳ Thoda time lag raha hai, please wait...</i><br>")
            if speak_reply:
                self._speak_text("Thoda time lag raha hai, please wait.")

        wait_timer.timeout.connect(_on_slow)
        wait_timer.start(2500)

        class _AiWorker(QThread):
            done = Signal(str)

            def run(self) -> None:
                import asyncio as _aio
                from mh_protocol import ActionRequest, VoiceCommandRequest
                from .ai_planner import CloudLLMPlannerProvider, SafePlanExecutor
                from .voice_router import IntentRouteType, VoiceIntentRouter

                async def _exec() -> str:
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

                    router = VoiceIntentRouter()
                    vreq = VoiceCommandRequest(
                        request_id=f"ui-{int(__import__('time').time() * 1000)}",
                        transcript=q,
                        preferred_language=selected_lang,
                        preferred_model=selected_model,
                        push_to_talk_confirmed=True,
                    )
                    vintent = router.parse(vreq)
                    if vintent.route == IntentRouteType.LOCAL_ACTION and vintent.action and service:
                        res = await service.execute_action(
                            ActionRequest(
                                request_id=vreq.request_id,
                                action=vintent.action,
                                params=vintent.params,
                                approved=True,
                            )
                        )
                        return res.error or vintent.spoken_response

                    provider = CloudLLMPlannerProvider(model=selected_model)
                    plan = await provider.generate_plan(
                        q, pc_ctx, language_mode=selected_lang, conversation_id="desktop-user"
                    )
                    if plan.steps and service:
                        executor = SafePlanExecutor(service.router, service.audit)
                        results = await executor.execute_plan(plan)
                        fallback = plan.spoken_reply or f"Done, completed {len(results)} step(s)."
                        return await provider.summarize_tool_results(
                            q,
                            results,
                            fallback,
                            language_mode=selected_lang,
                            conversation_id="desktop-user",
                        )
                    return plan.spoken_reply or vintent.spoken_response

                try:
                    reply = _aio.run(_exec())
                except Exception as exc:  # noqa: BLE001
                    reply = f"Error: {exc}"
                self.done.emit(reply)

        self._user_ai_worker = _AiWorker(self)

        def _on_reply(reply: str) -> None:
            wait_timer.stop()
            self._append_user_chat_msg("ai", reply)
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
        dlg = QDialog(self)
        dlg.setWindowTitle("Admin Panel Login")
        dlg.setFixedWidth(360)
        dlg.setStyleSheet("background-color: #141418; color: #FFFFFF;")
        v = QVBoxLayout(dlg)
        v.setSpacing(10)
        v.addWidget(QLabel("Enter Admin ID & Password to open Admin Studio:"))

        id_inp = QLineEdit()
        id_inp.setPlaceholderText("Admin ID")
        pw_inp = QLineEdit()
        pw_inp.setEchoMode(QLineEdit.EchoMode.Password)
        pw_inp.setPlaceholderText("Admin Password")
        v.addWidget(id_inp)
        v.addWidget(pw_inp)

        btn = QPushButton("Open Admin Panel")
        btn.setStyleSheet("background:#fff; color:#000; padding:8px; border-radius:8px; font-weight:700;")

        def _auth() -> None:
            role = self._accounts.authenticate(id_inp.text(), pw_inp.text())
            if role != "admin":
                QMessageBox.warning(dlg, "Access Denied", "Invalid Admin ID or Password.")
                return
            dlg.accept()
            if self._admin_panel is None:
                self._admin_panel = AdminPanelWindow(self)
                self._admin_panel.cms_applied.connect(self._apply_cms_config)
                self._admin_panel.peers_changed.connect(self._refresh_saved_peers_list)
            self._admin_panel.show()
            self._admin_panel.raise_()
            self._admin_panel.activateWindow()

        pw_inp.returnPressed.connect(_auth)
        btn.clicked.connect(_auth)
        v.addWidget(btn)
        dlg.exec()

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
        if hasattr(self, "user_code_lbl"):
            self.user_code_lbl.setText(f"Pair ID: {code}")
        self.status_lbl.setText("Bridge: Connected to Cloudflare Relay (wss://)")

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
                    elif kind == "progress" and hasattr(self, "user_voice_state_lbl"):
                        self.user_voice_state_lbl.setText(stage or text)
                    elif kind == "ai_reply" and text:
                        self._append_user_chat_msg("ai", text)
                        if hasattr(self, "user_voice_orb"):
                            self.user_voice_orb.set_state("idle")
                        if hasattr(self, "user_voice_state_lbl"):
                            self.user_voice_state_lbl.setText(stage or "Completed")
                break
            except Exception:
                continue

    def _refresh_status(self) -> None:
        self._sync_operator_feed()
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

    def _quit_app(self) -> None:
        self.stop_bridge()
        self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        event.ignore()
        self.hide()
        self.tray.showMessage(
            "MH Assistant",
            "Running in background tray. Double-click tray icon to reopen.",
        )


def _show_desktop_splash(win: MHDesktopWindow) -> None:
    splash = QDialog(win)
    win._splash = splash
    splash.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.SplashScreen)
    splash.setFixedSize(420, 260)
    splash.setStyleSheet(
        "QDialog { background-color: #0E0E10; border: 1px solid rgba(255,255,255,0.16); border-radius: 18px; }"
    )
    v = QVBoxLayout(splash)
    v.setAlignment(Qt.AlignmentFlag.AlignCenter)
    v.setSpacing(12)
    logo_path = _resolve_logo_path()
    if logo_path is not None:
        svg = QSvgWidget(str(logo_path))
        svg.setFixedSize(72, 72)
        v.addWidget(svg, alignment=Qt.AlignmentFlag.AlignCenter)
    t = QLabel("MH Assistant")
    t.setStyleSheet("font-size: 24px; font-weight: 800; color: #FFFFFF;")
    t.setAlignment(Qt.AlignmentFlag.AlignCenter)
    sub = QLabel("Intelligent Remote Control")
    sub.setStyleSheet("font-size: 12px; color: #8E8E93;")
    sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
    bar = QProgressBar()
    bar.setRange(0, 0)
    bar.setFixedWidth(220)
    bar.setStyleSheet("QProgressBar { background:#1C1C20; border-radius:4px; height:6px; } QProgressBar::chunk { background:#3B82F6; border-radius:4px; }")
    v.addWidget(t)
    v.addWidget(sub)
    v.addWidget(bar, alignment=Qt.AlignmentFlag.AlignCenter)
    splash.show()

    def _finish() -> None:
        splash.close()
        win._splash = None
        win.showNormal()
        win.raise_()
        win.activateWindow()

    QTimer.singleShot(900, _finish)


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
        win.showNormal()
        win.raise_()
        win.activateWindow()
        print("[boot] window shown", flush=True)
    print("[boot] entering app.exec()", flush=True)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
