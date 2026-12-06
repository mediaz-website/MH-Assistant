"""Mediazz Hub monochrome 3D-style Desktop UI + Live Host Bridge (PySide6)."""

import asyncio
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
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
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSystemTrayIcon,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .apps_discovery import discover_installed_apps
from .auth_roles import DesktopAccountStore
from .live_host import (
    DEFAULT_CLOUDFLARE_RELAY,
    build_live_host_app,
    cloudflare_outbound_loop,
    get_lan_ip,
    stream_loop,
)
from .pc_remote_dialog import RemotePcControlDialog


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
    """Locate mh_logo.svg both in source tree and PyInstaller bundle."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "assets" / "brand" / "mh_logo.svg")
    here = Path(__file__).resolve()
    candidates.append(here.parents[3] / "assets" / "brand" / "mh_logo.svg")
    for p in candidates:
        if p.exists():
            return p
    return None


def _create_tray_icon() -> QIcon:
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


DESKTOP_VERSION = "2.0.1"


class _DesktopUpdateWorker(QThread):
    status_ready = Signal(str, bool)  # message, update_available
    progress_changed = Signal(int)  # 0..100
    install_ready = Signal(str)  # cmd_script_path
    error_occurred = Signal(str)

    def __init__(self, mode: str, base_url: str) -> None:
        super().__init__()
        self.mode = mode
        self.base_url = base_url.strip().rstrip("/")

    def run(self) -> None:
        try:
            if self.mode == "check":
                req = urllib.request.Request(f"{self.base_url}/api/desktop-version")
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                remote_ver = str(data.get("version") or "")
                avail = bool(data.get("available"))
                size_mb = float(data.get("size_bytes") or 0) / (1024 * 1024)
                if not avail:
                    self.status_ready.emit("No desktop package hosted on server.", False)
                    return
                if remote_ver and remote_ver != DESKTOP_VERSION:
                    self.status_ready.emit(
                        f"Update available: v{remote_ver} ({size_mb:.1f} MB)", True
                    )
                else:
                    self.status_ready.emit(
                        f"Up to date (v{DESKTOP_VERSION}, {size_mb:.1f} MB)", False
                    )
            elif self.mode == "install":
                tmp_dir = Path(tempfile.gettempdir())
                tmp_exe = tmp_dir / "MH-Assistant-update.exe"
                req = urllib.request.Request(f"{self.base_url}/api/desktop-update.exe")
                with urllib.request.urlopen(req, timeout=120) as resp, open(tmp_exe, "wb") as out:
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
                target_exe = (
                    Path(sys.executable)
                    if getattr(sys, "frozen", False)
                    else Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "MH-Assistant" / "MH-Assistant.exe"
                )
                target_exe.parent.mkdir(parents=True, exist_ok=True)
                cmd_path = tmp_dir / "mh_desktop_self_update.cmd"
                cmd_path.write_text(
                    "@echo off\r\n"
                    "set _PYI_PARENT_PROCESS_LEVEL=\r\n"
                    "set _PYI_ARCHIVE_FILE=\r\n"
                    "set _PYI_APPLICATION_HOME_DIR=\r\n"
                    "timeout /t 2 /nobreak >nul\r\n"
                    f'copy /y "{tmp_exe}" "{target_exe}" >nul\r\n'
                    f'start "" "{target_exe}"\r\n'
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
        app, pairing, service, qr_json = build_live_host_app(port=self.port)
        self.app = app
        self.service = service
        self.pairing = pairing
        relay_url = pairing.relay_url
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
        self._role = "admin"
        self._remote_dialogs: dict[str, RemotePcControlDialog] = {}
        self._saved_peers_path = (
            Path(os.environ.get("LOCALAPPDATA", ".")) / "MH-Assistant" / "saved_peers.json"
        )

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
            QMainWindow, QWidget#RootCanvas {
                background-color: #0A0A0B;
                color: #FFFFFF;
                font-family: "Segoe UI", Arial, sans-serif;
            }
            QFrame#MhCard {
                background-color: qlineargradient(
                    x1:0, y1:0, x2:0, y2:1,
                    stop:0 #1D1D21, stop:1 #131316
                );
                border: 1px solid rgba(255, 255, 255, 0.11);
                border-top: 1px solid rgba(255, 255, 255, 0.20);
                border-radius: 16px;
            }
            QLabel#TitleLabel {
                font-size: 20px;
                font-weight: 700;
                color: #FFFFFF;
            }
            QLabel#MutedLabel {
                font-size: 12px;
                color: #8E8E93;
            }
            QLabel#SectionHeader {
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 1.5px;
                color: #8E8E93;
            }
            QLabel#ValueLabel {
                font-size: 14px;
                font-weight: 600;
                color: #FFFFFF;
            }
            QPushButton#PrimaryBtn {
                background-color: #FFFFFF;
                color: #0A0A0B;
                border: none;
                border-radius: 10px;
                padding: 10px 18px;
                font-weight: 700;
                font-size: 13px;
            }
            QPushButton#PrimaryBtn:hover {
                background-color: #E5E5EA;
            }
            QPushButton#SecondaryBtn {
                background-color: #242429;
                color: #FFFFFF;
                border: 1px solid rgba(255, 255, 255, 0.14);
                border-radius: 10px;
                padding: 10px 16px;
                font-weight: 600;
                font-size: 13px;
            }
            QPushButton#SecondaryBtn:hover {
                background-color: #2E2E34;
            }
            QTextEdit#LogBox {
                background-color: #0E0E10;
                color: #D1D1D6;
                border: 1px solid rgba(255, 255, 255, 0.08);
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
        if logo_path is not None:
            svg = QSvgWidget(str(logo_path))
            svg.setFixedSize(52, 52)
            h_layout.addWidget(svg)
        else:
            badge = QLabel("MH")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedSize(52, 52)
            badge.setStyleSheet(
                "background:#111; border:2px solid #fff; border-radius:26px; font-weight:700; font-size:18px;"
            )
            h_layout.addWidget(badge)

        title_col = QVBoxLayout()
        title_lbl = QLabel("MH Assistant")
        title_lbl.setObjectName("TitleLabel")
        sub_lbl = QLabel("Intelligent Remote Control • Secure Desktop & Voice Host")
        sub_lbl.setObjectName("MutedLabel")
        title_col.addWidget(title_lbl)
        title_col.addWidget(sub_lbl)
        h_layout.addLayout(title_col, 1)

        self.role_btn = QPushButton("Account: Admin")
        self.role_btn.setObjectName("SecondaryBtn")
        self.role_btn.clicked.connect(self._open_login_dialog)
        h_layout.addWidget(self.role_btn)

        web_btn = QPushButton("Open in Browser")
        web_btn.setObjectName("SecondaryBtn")
        web_btn.clicked.connect(lambda: __import__("webbrowser").open("https://relay.mediazhub.com/"))
        h_layout.addWidget(web_btn)

        self.autostart_btn = QPushButton(
            "Auto-Start: ON" if is_windows_autostart_enabled() else "Auto-Start: OFF"
        )
        self.autostart_btn.setObjectName("SecondaryBtn")
        self.autostart_btn.clicked.connect(self._toggle_autostart)
        h_layout.addWidget(self.autostart_btn)

        self.toggle_btn = QPushButton("Stop Bridge")
        self.toggle_btn.setObjectName("PrimaryBtn")
        self.toggle_btn.clicked.connect(self._toggle_bridge)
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

        share_hint = QLabel(
            "Share this code with another PC or Mobile so they can view & remote-control your screen and send commands."
        )
        share_hint.setObjectName("MutedLabel")
        share_hint.setWordWrap(True)
        p_layout.addWidget(share_hint)

        self.show_pair_qr_btn = QPushButton("Show Pair QR")
        self.show_pair_qr_btn.setObjectName("SecondaryBtn")
        self.show_pair_qr_btn.clicked.connect(self._open_pair_qr_dialog)
        p_layout.addWidget(self.show_pair_qr_btn)

        sec_remote = QLabel("2. REMOTE ANOTHER PC OR MOBILE (ENTER CODE)")
        sec_remote.setObjectName("SectionHeader")
        p_layout.addWidget(sec_remote)

        remote_hint = QLabel(
            "Enter another PC or Mobile's 6-digit code to view & remote-control their screen:"
        )
        remote_hint.setObjectName("MutedLabel")
        remote_hint.setWordWrap(True)
        p_layout.addWidget(remote_hint)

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
        dash_tab = QWidget()
        dash_tab.setLayout(mid_row)
        self.tabs.addTab(dash_tab, "Dashboard")
        self.tabs.addTab(self._build_admin_panel_tab(), "Admin Panel")
        self.tabs.addTab(self._build_computers_tab(), "Computers (PC-to-PC)")
        self.tabs.addTab(self._build_apps_tab(), "Installed Apps")

        self.user_mode_card = MhCard()
        u_layout = QVBoxLayout(self.user_mode_card)
        u_layout.setContentsMargins(24, 24, 24, 24)
        u_layout.setSpacing(12)
        u_title = QLabel("User Mode Active")
        u_title.setObjectName("TitleLabel")
        self.user_status_lbl = QLabel(
            "Your paired MH Assistant Mobile App can operate this PC via Touch, Voice, and Text.\n"
            "Dashboard, Pairing QR, and Admin Settings are hidden in User Mode."
        )
        self.user_status_lbl.setObjectName("MutedLabel")
        self.user_status_lbl.setWordWrap(True)
        switch_admin_btn = QPushButton("Switch to Admin Account")
        switch_admin_btn.setObjectName("PrimaryBtn")
        switch_admin_btn.clicked.connect(self._open_login_dialog)
        u_layout.addWidget(u_title)
        u_layout.addWidget(self.user_status_lbl)
        u_layout.addWidget(switch_admin_btn)
        u_layout.addStretch(1)
        self.user_mode_card.hide()

        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.user_mode_card, 1)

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
        self.role_btn.setText(f"Account: {'Admin' if is_admin else 'User'}")
        self.autostart_btn.setVisible(is_admin)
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
        if not hasattr(self, "saved_peers_list"):
            return
        self.saved_peers_list.clear()
        for peer in self._load_saved_peers():
            hid = str(peer.get("host_id") or "")
            lbl = str(peer.get("label") or hid)
            ptype = str(peer.get("peer_type") or "PC")
            is_open = hid in self._remote_dialogs and self._remote_dialogs[hid].isVisible()
            status = "OPEN" if is_open else "SAVED"
            from PySide6.QtWidgets import QListWidgetItem

            item = QListWidgetItem(f"[{status}] {lbl} ({ptype}) • {hid}")
            item.setData(Qt.ItemDataRole.UserRole, peer)
            self.saved_peers_list.addItem(item)

    def _launch_remote_dialog(self, host_id: str, relay: str, token: str) -> None:
        existing = self._remote_dialogs.get(host_id)
        if existing is not None and existing.isVisible():
            existing.showNormal()
            existing.raise_()
            existing.activateWindow()
            return
        dlg = RemotePcControlDialog(
            relay_url=relay,
            target_host_id=host_id,
            controller_device_id=f"pc-{get_lan_ip().replace('.', '-')}",
            token=token,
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
            True, f"Connected to {host_name} ({host_id})", clear_inputs=True
        )
        ptype = "Mobile" if host_id.startswith("mobile-") else "Computer (PC)"
        self._save_peer_entry(host_id, relay, token, label=host_name, peer_type=ptype)
        self._launch_remote_dialog(host_id, relay, token)

    def _on_code_failed(self, err: str) -> None:
        self._set_remote_connect_state(
            True, f"Could not connect: {err}. Ensure target PC/Mobile is online."
        )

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

    def _on_update_checked(self, msg: str, _avail: bool) -> None:
        self.check_update_btn.setEnabled(True)
        self.update_status_lbl.setText(msg)

    def _install_desktop_update(self) -> None:
        url = self._save_update_url()
        if not url:
            self.update_status_lbl.setText("Update URL unavailable.")
            return
        self._pending_update_cmd = ""
        self.restart_update_btn.hide()
        self.update_progress_bar.setValue(0)
        self.update_progress_bar.show()
        self.update_status_lbl.setText("Downloading update... 0%")
        self.update_now_btn.setEnabled(False)
        self._upd_worker = _DesktopUpdateWorker("install", url)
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
        self.update_status_lbl.setText("Update ready (100%). Click Restart to Update.")
        self.restart_update_btn.show()

    def _apply_pending_update(self) -> None:
        if not self._pending_update_cmd:
            return
        self.update_status_lbl.setText("Restarting to apply update...")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        clean_env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_")}
        subprocess.Popen(
            ["cmd.exe", "/c", self._pending_update_cmd],
            env=clean_env,
            creationflags=creationflags,
        )
        self._quit_app()

    def _on_update_error(self, err: str) -> None:
        self.check_update_btn.setEnabled(True)
        self.update_now_btn.setEnabled(True)
        self.update_progress_bar.hide()
        self.update_status_lbl.setText(f"Update failed: {err}")

    def _refresh_status(self) -> None:
        if not self._bridge_thread or not self._bridge_thread.service:
            return
        st = self._bridge_thread.service.status()
        remote = st.get("active_remote_device")
        if remote:
            self.remote_lbl.setText(f"Live Screen Viewer: {remote} (Streaming)")
        else:
            self.remote_lbl.setText("Live Screen Viewer: None")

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
