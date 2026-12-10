"""PC-to-PC AnyDesk-style Remote Control viewer, input forwarder & command runner for MH Assistant Desktop."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

import websockets
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


_QT_KEY_MAP: dict[int, str] = {
    Qt.Key.Key_Return: "enter",
    Qt.Key.Key_Enter: "enter",
    Qt.Key.Key_Backspace: "backspace",
    Qt.Key.Key_Tab: "tab",
    Qt.Key.Key_Escape: "esc",
    Qt.Key.Key_Space: "space",
    Qt.Key.Key_Delete: "delete",
    Qt.Key.Key_Insert: "insert",
    Qt.Key.Key_Home: "home",
    Qt.Key.Key_End: "end",
    Qt.Key.Key_PageUp: "page_up",
    Qt.Key.Key_PageDown: "page_down",
    Qt.Key.Key_Left: "left",
    Qt.Key.Key_Up: "up",
    Qt.Key.Key_Right: "right",
    Qt.Key.Key_Down: "down",
    Qt.Key.Key_CapsLock: "capslock",
    Qt.Key.Key_Meta: "win",
    **{getattr(Qt.Key, f"Key_F{i}"): f"f{i}" for i in range(1, 13)},
}


class _PcRelayWorker(QThread):
    frame_received = Signal(bytes)
    apps_received = Signal(list)
    status_changed = Signal(str)
    task_update_received = Signal(str)
    pc_files_received = Signal(dict)
    file_received = Signal(str, str)

    def __init__(
        self,
        relay_url: str,
        target_host_id: str,
        controller_device_id: str,
        token: str,
    ) -> None:
        super().__init__()
        self.relay_url = relay_url.rstrip("/")
        self.target_host_id = target_host_id
        self.controller_device_id = controller_device_id
        self.token = token
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ws: Any = None
        self._stop = False
        self._dl_buffers: dict[str, dict[int, bytes]] = {}

    def run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._session())
        finally:
            self._loop.close()

    async def _session(self) -> None:
        ws_uri = f"{self.relay_url}/ws/{self.controller_device_id}"
        self.status_changed.emit(f"Connecting to {self.target_host_id}...")
        try:
            async with websockets.connect(ws_uri, ping_interval=20, ping_timeout=20) as ws:
                self._ws = ws
                await ws.send(
                    json.dumps(
                        {
                            "msg_type": "auth",
                            "sender_id": self.controller_device_id,
                            "target_id": self.target_host_id,
                            "payload": {"token": self.token},
                        }
                    )
                )
                ack = json.loads(await ws.recv())
                if ack.get("msg_type") != "auth_ok":
                    self.status_changed.emit(f"Auth rejected: {ack}")
                    return
                self.status_changed.emit(f"Connected to {self.target_host_id} (Full Control)")
                await self._send_envelope("stream_control", {"paused": False})
                await self._send_envelope("list_apps", {"refresh": False})
                async for raw in ws:
                    if self._stop:
                        break
                    msg = json.loads(raw)
                    mtype = msg.get("msg_type")
                    payload = msg.get("payload") or {}
                    if mtype == "frame":
                        b64 = payload.get("data_b64")
                        if b64:
                            self.frame_received.emit(base64.b64decode(b64))
                    elif mtype == "apps_list":
                        self.apps_received.emit(payload.get("apps") or [])
                    elif mtype == "task_update":
                        summary = payload.get("message") or payload.get("status")
                        if summary:
                            self.task_update_received.emit(str(summary))
                    elif mtype == "pc_files_list":
                        self.pc_files_received.emit(payload)
                    elif mtype == "file_transfer_download":
                        tid = str(payload.get("transfer_id") or "dl")
                        raw_name = str(payload.get("filename") or "received_file.bin")
                        safe_name = Path(raw_name).name or "received_file.bin"
                        c_idx = int(payload.get("chunk_index") or 0)
                        total_c = max(1, int(payload.get("total_chunks") or 1))
                        b64 = str(payload.get("data_b64") or "")
                        try:
                            c_bytes = base64.b64decode(b64)
                        except Exception:
                            c_bytes = b""
                        buf = self._dl_buffers.setdefault(tid, {})
                        buf[c_idx] = c_bytes
                        if len(buf) >= total_c:
                            ordered = b"".join(buf[i] for i in sorted(buf.keys()))
                            self._dl_buffers.pop(tid, None)
                            dest_dir = Path.home() / "Downloads" / "MH-Transfers"
                            dest_dir.mkdir(parents=True, exist_ok=True)
                            dest_path = dest_dir / safe_name
                            if dest_path.exists():
                                stem, suf = dest_path.stem, dest_path.suffix
                                idx = 1
                                while (dest_dir / f"{stem}_{idx}{suf}").exists():
                                    idx += 1
                                dest_path = dest_dir / f"{stem}_{idx}{suf}"
                            dest_path.write_bytes(ordered)
                            if os.name == "nt":
                                try:
                                    escaped = str(dest_path).replace("'", "''")
                                    subprocess.run(
                                        [
                                            "powershell",
                                            "-NoProfile",
                                            "-WindowStyle",
                                            "Hidden",
                                            "-Command",
                                            f"Set-Clipboard -Path '{escaped}'",
                                        ],
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                        timeout=6,
                                        check=False,
                                    )
                                except Exception:
                                    pass
                            self.file_received.emit(dest_path.name, str(dest_path))
        except Exception as exc:  # noqa: BLE001
            self.status_changed.emit(f"Disconnected: {exc}")

    async def _send_envelope(self, msg_type: str, payload: dict[str, Any]) -> None:
        if self._ws is None:
            return
        await self._ws.send(
            json.dumps(
                {
                    "msg_type": msg_type,
                    "sender_id": self.controller_device_id,
                    "target_id": self.target_host_id,
                    "payload": payload,
                }
            )
        )

    def send_command(self, msg_type: str, payload: dict[str, Any]) -> None:
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self._send_envelope(msg_type, payload), self._loop)

    def stop(self) -> None:
        self._stop = True
        if self._loop and self._loop.is_running() and self._ws is not None:
            try:
                asyncio.run_coroutine_threadsafe(self._ws.close(), self._loop)
            except Exception:
                pass


class _RemoteScreenCanvas(QLabel):
    """Interactive AnyDesk-style canvas capturing mouse move/drag/click/wheel and keyboard."""

    def __init__(self, dialog: RemotePcControlDialog) -> None:
        super().__init__("Waiting for remote desktop frames...")
        self._dialog = dialog
        self._frame_size: tuple[int, int] = (1280, 720)
        self._last_move_ts = 0.0
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(720, 480)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAcceptDrops(True)
        self.setStyleSheet("background: #000000; border: 1px solid #2C2C32;")

    def dragEnterEvent(self, event) -> None:  # type: ignore[override]
        if event.mimeData().hasUrls() and any(
            u.isLocalFile() and Path(u.toLocalFile()).is_file()
            for u in event.mimeData().urls()
        ):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event) -> None:  # type: ignore[override]
        paths = [
            Path(u.toLocalFile())
            for u in event.mimeData().urls()
            if u.isLocalFile() and Path(u.toLocalFile()).is_file()
        ]
        if paths:
            self._dialog._send_file_paths_to_remote(paths)
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def update_frame_pixmap(self, pix: QPixmap) -> None:
        self._frame_size = (max(1, pix.width()), max(1, pix.height()))
        scaled = pix.scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.setPixmap(scaled)

    def _map_pos(self, pos) -> tuple[float, float]:
        cw = max(1.0, float(self.width()))
        ch = max(1.0, float(self.height()))
        fw, fh = self._frame_size
        c_ratio = cw / ch
        f_ratio = fw / fh
        if c_ratio > f_ratio:
            rh = ch
            rw = rh * f_ratio
            ox = (cw - rw) / 2.0
            oy = 0.0
        else:
            rw = cw
            rh = rw / f_ratio
            ox = 0.0
            oy = (ch - rh) / 2.0
        nx = max(0.0, min(1.0, (pos.x() - ox) / max(1.0, rw)))
        ny = max(0.0, min(1.0, (pos.y() - oy) / max(1.0, rh)))
        return nx, ny

    @staticmethod
    def _button_name(btn: Qt.MouseButton) -> str:
        if btn == Qt.MouseButton.RightButton:
            return "right"
        if btn == Qt.MouseButton.MiddleButton:
            return "middle"
        return "left"

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        now = time.monotonic()
        if now - self._last_move_ts >= 0.035:
            self._last_move_ts = now
            nx, ny = self._map_pos(event.position())
            self._dialog.send_input({"event_type": "pointer_move", "x": nx, "y": ny})
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        self.setFocus()
        nx, ny = self._map_pos(event.position())
        self._dialog.send_input(
            {
                "event_type": "mouse_down",
                "x": nx,
                "y": ny,
                "button": self._button_name(event.button()),
            }
        )
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        nx, ny = self._map_pos(event.position())
        self._dialog.send_input(
            {
                "event_type": "mouse_up",
                "x": nx,
                "y": ny,
                "button": self._button_name(event.button()),
            }
        )
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        nx, ny = self._map_pos(event.position())
        btn = self._button_name(event.button())
        self._dialog.send_input({"event_type": "mouse_click", "x": nx, "y": ny, "button": btn})
        self._dialog.send_input({"event_type": "mouse_click", "x": nx, "y": ny, "button": btn})
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        dy = event.angleDelta().y()
        if dy != 0:
            self._dialog.send_input({"event_type": "mouse_scroll", "delta_y": int(dy)})
        super().wheelEvent(event)

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        mods = event.modifiers()
        key = event.key()
        if key == Qt.Key.Key_Escape and not (
            mods
            & (
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.AltModifier
                | Qt.KeyboardModifier.ShiftModifier
            )
        ):
            self._dialog._toggle_fullscreen()
            event.accept()
            return
        special = _QT_KEY_MAP.get(key)
        combo_mods: list[str] = []
        if mods & Qt.KeyboardModifier.ControlModifier:
            combo_mods.append("ctrl")
        if mods & Qt.KeyboardModifier.AltModifier:
            combo_mods.append("alt")
        if mods & Qt.KeyboardModifier.ShiftModifier:
            combo_mods.append("shift")

        if special and (combo_mods or special != "space"):
            spec = "+".join([*combo_mods, special])
            self._dialog.send_input({"event_type": "key_down", "key": spec})
            self._dialog.send_input({"event_type": "key_up", "key": spec})
            return

        if combo_mods and Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            ch = chr(key).lower()
            spec = "+".join([*combo_mods, ch])
            self._dialog.send_input({"event_type": "key_down", "key": spec})
            self._dialog.send_input({"event_type": "key_up", "key": spec})
            return

        txt = event.text()
        if txt:
            self._dialog.send_input({"event_type": "key_text", "text": txt})
            return
        super().keyPressEvent(event)


class RemotePcControlDialog(QDialog):
    """Operate another registered MH Assistant Windows PC (AnyDesk-style full control)."""

    def __init__(
        self,
        relay_url: str,
        target_host_id: str,
        controller_device_id: str,
        token: str,
        target_host_name: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self._controller_device_id = controller_device_id
        self._target_host_id = target_host_id
        self._target_host_name = (target_host_name or target_host_id).strip()
        self._is_fullscreen = False
        self.setWindowTitle(f"MH Assistant • Remote PC: {self._target_host_name}")
        self.resize(1280, 760)
        self.setAcceptDrops(True)
        self.setStyleSheet("background-color: #000000; color: #FFFFFF;")
        self._receive_picker: QDialog | None = None
        self._receive_list: QListWidget | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.top_bar = QWidget(self)
        self.top_bar.setStyleSheet("background-color: #141418; border-bottom: 1px solid #26262E;")
        top_row = QHBoxLayout(self.top_bar)
        top_row.setContentsMargins(12, 4, 8, 4)
        top_row.setSpacing(6)

        self.status_lbl = QLabel(f"Connecting to '{self._target_host_name}'...")
        self.status_lbl.setStyleSheet("color: #D4D4D8; font-size: 12px; font-weight: 500;")
        top_row.addWidget(self.status_lbl)
        top_row.addStretch(1)

        icon_btn_style = (
            "QPushButton { background: transparent; color: #E4E4E7; border: none; "
            "border-radius: 6px; padding: 4px 10px; font-size: 15px; font-weight: 600; }"
            "QPushButton:hover { background: #27272A; color: #FFFFFF; }"
        )
        close_btn_style = (
            "QPushButton { background: transparent; color: #E4E4E7; border: none; "
            "border-radius: 6px; padding: 4px 10px; font-size: 15px; font-weight: 600; }"
            "QPushButton:hover { background: #DC2626; color: #FFFFFF; }"
        )

        self.send_file_btn = QPushButton("📤 Send File")
        self.send_file_btn.setToolTip("Transfer any file to remote PC & copy to clipboard (or drag & drop onto screen)")
        self.send_file_btn.setStyleSheet(icon_btn_style)
        self.send_file_btn.clicked.connect(self._send_file_to_remote)
        top_row.addWidget(self.send_file_btn)

        self.receive_file_btn = QPushButton("📥 Receive File")
        self.receive_file_btn.setToolTip("Browse & download a file from remote PC to this PC")
        self.receive_file_btn.setStyleSheet(icon_btn_style)
        self.receive_file_btn.clicked.connect(self._open_receive_file_dialog)
        top_row.addWidget(self.receive_file_btn)

        self.quality_combo = QComboBox(self)
        self.quality_combo.setToolTip("Remote Display Quality (Auto / 1080p / 720p / 480p)")
        self.quality_combo.addItems(["Auto", "1080p", "720p", "480p"])
        self.quality_combo.setStyleSheet(
            "QComboBox { background: #27272A; color: #E4E4E7; border: 1px solid #3F3F46; "
            "border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600; }"
            "QComboBox QAbstractItemView { background: #18181B; color: #FFFFFF; selection-background-color: #059669; }"
        )
        self.quality_combo.currentTextChanged.connect(self._on_quality_changed)
        top_row.addWidget(self.quality_combo)

        self.min_btn = QPushButton("—")
        self.min_btn.setToolTip("Minimize")
        self.min_btn.setStyleSheet(icon_btn_style)
        self.min_btn.clicked.connect(self.showMinimized)
        top_row.addWidget(self.min_btn)

        self.fs_btn = QPushButton("⛶")
        self.fs_btn.setToolTip("Fullscreen / Exit Fullscreen (Esc)")
        self.fs_btn.setStyleSheet(icon_btn_style)
        self.fs_btn.clicked.connect(self._toggle_fullscreen)
        top_row.addWidget(self.fs_btn)

        self.close_btn = QPushButton("✕")
        self.close_btn.setToolTip("Close Window")
        self.close_btn.setStyleSheet(close_btn_style)
        self.close_btn.clicked.connect(self.close)
        top_row.addWidget(self.close_btn)

        layout.addWidget(self.top_bar)

        self.screen_lbl = _RemoteScreenCanvas(self)
        self.screen_lbl.setStyleSheet("background: #000000; border: none;")
        layout.addWidget(self.screen_lbl, 1)

        # Compact floating pill shown ONLY in fullscreen mode (so taskbar + chrome stay hidden)
        self.fs_pill = QWidget(self)
        self.fs_pill.setStyleSheet(
            "background-color: rgba(20, 20, 24, 215); "
            "border: 1px solid rgba(255, 255, 255, 40); "
            "border-top: none; border-bottom-left-radius: 12px; border-bottom-right-radius: 12px;"
        )
        pill_row = QHBoxLayout(self.fs_pill)
        pill_row.setContentsMargins(14, 4, 8, 5)
        pill_row.setSpacing(6)

        self.fs_pill_lbl = QLabel(f"Connected with '{self._target_host_name}'")
        self.fs_pill_lbl.setStyleSheet("color: #34D399; font-size: 12px; font-weight: 600; background: transparent; border: none;")
        pill_row.addWidget(self.fs_pill_lbl)

        pill_min_btn = QPushButton("—")
        pill_min_btn.setToolTip("Minimize")
        pill_min_btn.setStyleSheet(icon_btn_style)
        pill_min_btn.clicked.connect(self.showMinimized)
        pill_row.addWidget(pill_min_btn)

        pill_restore_btn = QPushButton("🗗")
        pill_restore_btn.setToolTip("Exit Fullscreen (Esc)")
        pill_restore_btn.setStyleSheet(icon_btn_style)
        pill_restore_btn.clicked.connect(self._toggle_fullscreen)
        pill_row.addWidget(pill_restore_btn)

        pill_close_btn = QPushButton("✕")
        pill_close_btn.setToolTip("Close Window")
        pill_close_btn.setStyleSheet(close_btn_style)
        pill_close_btn.clicked.connect(self.close)
        pill_row.addWidget(pill_close_btn)
        self.fs_pill.hide()

        self._worker = _PcRelayWorker(relay_url, target_host_id, controller_device_id, token)
        self._worker.status_changed.connect(self._on_status_changed)
        self._worker.task_update_received.connect(
            lambda msg: self.status_lbl.setText(f"Remote: {msg}")
        )
        self._worker.pc_files_received.connect(self._on_pc_files_received)
        self._worker.file_received.connect(self._on_file_received)
        self._worker.frame_received.connect(self._update_frame)
        self._worker.start()
        self._enter_fullscreen()
        self.screen_lbl.setFocus()

    def _on_status_changed(self, text: str) -> None:
        if text.startswith("Connected to "):
            display_txt = f"Connected with '{self._target_host_name}'"
            self.status_lbl.setText(display_txt)
            self.fs_pill_lbl.setText(display_txt)
        else:
            self.status_lbl.setText(text)
            if "Disconnected" in text or "rejected" in text:
                self.fs_pill_lbl.setText(text)

    def _position_fs_pill(self) -> None:
        if self.fs_pill.isVisible():
            self.fs_pill.adjustSize()
            px = max(0, (self.width() - self.fs_pill.width()) // 2)
            self.fs_pill.move(px, 0)
            self.fs_pill.raise_()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._position_fs_pill()

    def _enter_fullscreen(self) -> None:
        self._is_fullscreen = True
        self.top_bar.hide()
        self.fs_btn.setText("🗗")
        # FramelessWindowHint + WindowStaysOnTopHint ensures Windows taskbar is completely hidden
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            self.setGeometry(screen.geometry())
        self.showFullScreen()
        self.fs_pill.show()
        self._position_fs_pill()

    def _exit_fullscreen(self) -> None:
        self._is_fullscreen = False
        self.fs_pill.hide()
        self.top_bar.show()
        self.fs_btn.setText("⛶")
        self.setWindowFlags(Qt.WindowType.Window)
        self.showMaximized()

    def _on_quality_changed(self, label: str) -> None:
        presets: dict[str, tuple[str, int, int, int]] = {
            "Auto": ("Auto", 1280, 720, 20),
            "1080p": ("1080p", 1920, 1080, 30),
            "720p": ("720p", 1280, 720, 25),
            "480p": ("480p Saver", 854, 480, 10),
        }
        preset_label, w, h, fps = presets.get(label, presets["Auto"])
        self._worker.send_command(
            "stream_quality",
            {"preset": preset_label, "width": w, "height": h, "fps": fps},
        )
        self.status_lbl.setText(f"Display quality: {label}")

    def send_input(self, payload: dict[str, Any]) -> None:
        self._worker.send_command("input", payload)

    def dragEnterEvent(self, event) -> None:  # type: ignore[override]
        if event.mimeData().hasUrls() and any(
            u.isLocalFile() and Path(u.toLocalFile()).is_file()
            for u in event.mimeData().urls()
        ):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event) -> None:  # type: ignore[override]
        paths = [
            Path(u.toLocalFile())
            for u in event.mimeData().urls()
            if u.isLocalFile() and Path(u.toLocalFile()).is_file()
        ]
        if paths:
            self._send_file_paths_to_remote(paths)
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def _send_file_paths_to_remote(self, paths: list[Path]) -> None:
        sent_names: list[str] = []
        for p in paths:
            if not p.is_file():
                continue
            raw = p.read_bytes()
            chunk_size = 192 * 1024
            total = max(1, (len(raw) + chunk_size - 1) // chunk_size)
            tid = f"ft-{uuid.uuid4().hex[:8]}"
            for idx in range(total):
                chunk = raw[idx * chunk_size : (idx + 1) * chunk_size]
                self._worker.send_command(
                    "file_transfer",
                    {
                        "transfer_id": tid,
                        "filename": p.name,
                        "chunk_index": idx,
                        "total_chunks": total,
                        "data_b64": base64.b64encode(chunk).decode("ascii"),
                        "copy_to_clipboard": True,
                    },
                )
            sent_names.append(p.name)
        if sent_names:
            summary = sent_names[0] if len(sent_names) == 1 else f"{len(sent_names)} files"
            msg = f"Sent {summary} to {self._target_host_name} (Ctrl+V ready)"
            self.status_lbl.setText(msg)
            self.fs_pill_lbl.setText(msg)

    def _send_file_to_remote(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Select File(s) to Send to Remote PC", "", "All Files (*.*)"
        )
        if paths:
            self._send_file_paths_to_remote([Path(x) for x in paths])

    def _open_receive_file_dialog(self) -> None:
        if self._receive_picker is not None:
            self._receive_picker.close()
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Receive File from {self._target_host_name}")
        dlg.resize(520, 420)
        dlg.setStyleSheet("background-color: #141418; color: #FFFFFF;")
        v = QVBoxLayout(dlg)

        top = QHBoxLayout()
        folder_box = QComboBox(dlg)
        folder_box.addItems(["Downloads", "Desktop", "Documents", "Pictures", "MH-Transfers", "Clipboard"])
        folder_box.setStyleSheet("background: #27272A; color: #FFFFFF; padding: 6px 10px; border-radius: 6px;")
        top.addWidget(QLabel("Folder:"))
        top.addWidget(folder_box, 1)
        refresh_btn = QPushButton("Refresh", dlg)
        refresh_btn.setStyleSheet("background: #27272A; color: #FFFFFF; padding: 6px 12px; border-radius: 6px;")
        top.addWidget(refresh_btn)
        v.addLayout(top)

        lst = QListWidget(dlg)
        lst.setStyleSheet("background: #09090B; color: #E4E4E7; border: 1px solid #27272A; border-radius: 6px;")
        v.addWidget(lst, 1)

        dl_btn = QPushButton("📥 Receive Selected File", dlg)
        dl_btn.setStyleSheet("background: #059669; color: #FFFFFF; padding: 8px 14px; border-radius: 6px; font-weight: 600;")
        v.addWidget(dl_btn)

        def _req() -> None:
            lst.clear()
            lst.addItem("Loading files from remote PC...")
            self._worker.send_command("list_pc_files", {"folder": folder_box.currentText()})

        def _download_selected() -> None:
            item = lst.currentItem()
            if item is None:
                return
            fpath = item.data(Qt.ItemDataRole.UserRole)
            if not fpath:
                return
            self._worker.send_command("request_file_transfer", {"path": str(fpath)})
            self.status_lbl.setText(f"Receiving {item.text()}...")
            dlg.accept()

        folder_box.currentTextChanged.connect(lambda _: _req())
        refresh_btn.clicked.connect(_req)
        dl_btn.clicked.connect(_download_selected)
        lst.itemDoubleClicked.connect(lambda _: _download_selected())

        self._receive_picker = dlg
        self._receive_list = lst
        _req()
        dlg.exec()

    def _on_pc_files_received(self, payload: dict[str, Any]) -> None:
        if self._receive_list is None:
            return
        self._receive_list.clear()
        files = payload.get("files") or []
        if not files:
            self._receive_list.addItem("(No files found in this folder)")
            return
        for f in files:
            name = str(f.get("name") or "file")
            size = int(f.get("size") or 0)
            size_str = f"{size / (1024 * 1024):.1f} MB" if size >= 1024 * 1024 else f"{max(1, size // 1024)} KB"
            item = QListWidgetItem(f"{name}  ({size_str})")
            item.setData(Qt.ItemDataRole.UserRole, str(f.get("path") or ""))
            self._receive_list.addItem(item)

    def _on_file_received(self, filename: str, _saved_path: str) -> None:
        msg = f"Received {filename} → Downloads/MH-Transfers (Ctrl+V ready)"
        self.status_lbl.setText(msg)
        self.fs_pill_lbl.setText(msg)

    def _update_frame(self, jpeg_bytes: bytes) -> None:
        pix = QPixmap()
        if pix.loadFromData(jpeg_bytes, "JPEG"):
            self.screen_lbl.update_frame_pixmap(pix)

    def _toggle_fullscreen(self) -> None:
        if self._is_fullscreen or self.isFullScreen():
            self._exit_fullscreen()
        else:
            self._enter_fullscreen()

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        if event.key() == Qt.Key.Key_Escape:
            self._toggle_fullscreen()
            event.accept()
            return
        super().keyPressEvent(event)

    def reject(self) -> None:
        if self._is_fullscreen or self.isFullScreen():
            self._exit_fullscreen()
            return
        super().reject()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        try:
            self._worker.send_command("stream_control", {"paused": True})
        except Exception:
            pass
        self._worker.stop()
        if not self._worker.wait(1200):
            self._worker.terminate()
            self._worker.wait(500)
        super().closeEvent(event)
