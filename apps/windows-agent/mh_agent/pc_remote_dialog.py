"""PC-to-PC AnyDesk-style Remote Control viewer, input forwarder & command runner for MH Assistant Desktop."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any

import websockets
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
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
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)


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
        self.setStyleSheet("background: #000000; border: 1px solid #2C2C32;")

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
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._controller_device_id = controller_device_id
        self.setWindowTitle(f"MH Assistant • Remote PC: {target_host_id}")
        self.resize(1160, 740)
        self.setStyleSheet("background-color: #0E0E10; color: #FFFFFF;")

        layout = QVBoxLayout(self)
        top_row = QHBoxLayout()
        self.status_lbl = QLabel("Connecting...")

        self.cmd_input = QLineEdit()
        self.cmd_input.setPlaceholderText("Run command on remote PC (e.g. open chrome, system status batao)...")
        self.cmd_input.returnPressed.connect(self._send_voice_command)
        cmd_btn = QPushButton("Run Command")
        cmd_btn.clicked.connect(self._send_voice_command)

        self.type_input = QLineEdit()
        self.type_input.setPlaceholderText("Type text to remote PC...")
        self.type_input.returnPressed.connect(self._send_text)
        send_btn = QPushButton("Type")
        send_btn.clicked.connect(self._send_text)

        self.fs_btn = QPushButton("Fullscreen")
        self.fs_btn.clicked.connect(self._toggle_fullscreen)

        top_row.addWidget(self.status_lbl, 2)
        top_row.addWidget(self.cmd_input, 2)
        top_row.addWidget(cmd_btn)
        top_row.addWidget(self.type_input, 1)
        top_row.addWidget(send_btn)
        top_row.addWidget(self.fs_btn)
        layout.addLayout(top_row)

        mid_row = QHBoxLayout()
        self.screen_lbl = _RemoteScreenCanvas(self)
        mid_row.addWidget(self.screen_lbl, 4)

        right_col = QVBoxLayout()
        apps_hdr = QHBoxLayout()
        apps_hdr.addWidget(QLabel("Remote Installed Apps:"))
        refresh_apps_btn = QPushButton("Refresh")
        refresh_apps_btn.clicked.connect(
            lambda: self._worker.send_command("list_apps", {"refresh": True})
        )
        apps_hdr.addWidget(refresh_apps_btn)
        right_col.addLayout(apps_hdr)

        self.apps_list = QListWidget()
        self.apps_list.itemDoubleClicked.connect(self._launch_selected_app)
        right_col.addWidget(self.apps_list, 1)
        mid_row.addLayout(right_col, 1)
        layout.addLayout(mid_row, 1)

        self._worker = _PcRelayWorker(relay_url, target_host_id, controller_device_id, token)
        self._worker.status_changed.connect(self.status_lbl.setText)
        self._worker.task_update_received.connect(
            lambda msg: self.status_lbl.setText(f"Remote: {msg}")
        )
        self._worker.frame_received.connect(self._update_frame)
        self._worker.apps_received.connect(self._update_apps)
        self._worker.start()

    def send_input(self, payload: dict[str, Any]) -> None:
        self._worker.send_command("input", payload)

    def _update_frame(self, jpeg_bytes: bytes) -> None:
        pix = QPixmap()
        if pix.loadFromData(jpeg_bytes, "JPEG"):
            self.screen_lbl.update_frame_pixmap(pix)

    def _update_apps(self, apps: list[dict[str, Any]]) -> None:
        self.apps_list.clear()
        for app in apps:
            item = QListWidgetItem(str(app.get("name") or "App"))
            item.setData(Qt.ItemDataRole.UserRole, str(app.get("app_id") or ""))
            self.apps_list.addItem(item)

    def _send_text(self) -> None:
        txt = self.type_input.text()
        if txt:
            self.send_input({"event_type": "key_text", "text": txt})
            self.type_input.clear()

    def _send_voice_command(self) -> None:
        txt = self.cmd_input.text().strip()
        if not txt:
            return
        self._worker.send_command(
            "voice_command",
            {
                "request_id": f"pc-cmd-{int(time.time() * 1000)}",
                "transcript": txt,
                "push_to_talk_confirmed": True,
            },
        )
        self.cmd_input.clear()

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
            self.fs_btn.setText("Fullscreen")
        else:
            self.showFullScreen()
            self.fs_btn.setText("Exit Fullscreen")

    def _launch_selected_app(self, item: QListWidgetItem) -> None:
        app_id = item.data(Qt.ItemDataRole.UserRole)
        if app_id:
            self._worker.send_command("launch_app", {"app_id": app_id})

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._worker.stop()
        self._worker.wait(1500)
        super().closeEvent(event)
