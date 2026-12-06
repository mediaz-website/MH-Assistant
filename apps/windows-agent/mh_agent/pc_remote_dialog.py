"""PC-to-PC Remote Control viewer & app launcher dialog for MH Assistant Desktop."""

from __future__ import annotations

import asyncio
import base64
import json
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


class _PcRelayWorker(QThread):
    frame_received = Signal(bytes)
    apps_received = Signal(list)
    status_changed = Signal(str)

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
                self.status_changed.emit(f"Connected to {self.target_host_id}")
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


class RemotePcControlDialog(QDialog):
    """Operate another registered MH Assistant Windows PC (screen, mouse/keys, apps)."""

    def __init__(
        self,
        relay_url: str,
        target_host_id: str,
        controller_device_id: str,
        token: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"MH Assistant • Remote PC: {target_host_id}")
        self.resize(1040, 680)
        self.setStyleSheet("background-color: #0E0E10; color: #FFFFFF;")

        layout = QVBoxLayout(self)
        top_row = QHBoxLayout()
        self.status_lbl = QLabel("Connecting...")
        self.type_input = QLineEdit()
        self.type_input.setPlaceholderText("Type text to send to remote PC...")
        self.type_input.returnPressed.connect(self._send_text)
        send_btn = QPushButton("Type")
        send_btn.clicked.connect(self._send_text)
        top_row.addWidget(self.status_lbl, 1)
        top_row.addWidget(self.type_input, 2)
        top_row.addWidget(send_btn)
        layout.addLayout(top_row)

        mid_row = QHBoxLayout()
        self.screen_lbl = QLabel("Waiting for remote desktop frames...")
        self.screen_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.screen_lbl.setMinimumSize(720, 480)
        self.screen_lbl.setStyleSheet("background: #000000; border: 1px solid #2C2C32;")
        self.screen_lbl.mousePressEvent = self._on_screen_click  # type: ignore[method-assign]
        mid_row.addWidget(self.screen_lbl, 3)

        right_col = QVBoxLayout()
        right_col.addWidget(QLabel("Remote Installed Apps (Double-click to launch):"))
        self.apps_list = QListWidget()
        self.apps_list.itemDoubleClicked.connect(self._launch_selected_app)
        right_col.addWidget(self.apps_list, 1)
        mid_row.addLayout(right_col, 1)
        layout.addLayout(mid_row, 1)

        self._worker = _PcRelayWorker(relay_url, target_host_id, controller_device_id, token)
        self._worker.status_changed.connect(self.status_lbl.setText)
        self._worker.frame_received.connect(self._update_frame)
        self._worker.apps_received.connect(self._update_apps)
        self._worker.start()

    def _update_frame(self, jpeg_bytes: bytes) -> None:
        pix = QPixmap()
        if pix.loadFromData(jpeg_bytes, "JPEG"):
            scaled = pix.scaled(
                self.screen_lbl.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.screen_lbl.setPixmap(scaled)

    def _update_apps(self, apps: list[dict[str, Any]]) -> None:
        self.apps_list.clear()
        for app in apps:
            item = QListWidgetItem(str(app.get("name") or "App"))
            item.setData(Qt.ItemDataRole.UserRole, str(app.get("app_id") or ""))
            self.apps_list.addItem(item)

    def _on_screen_click(self, event) -> None:
        w = max(1, self.screen_lbl.width())
        h = max(1, self.screen_lbl.height())
        nx = max(0.0, min(1.0, event.position().x() / w))
        ny = max(0.0, min(1.0, event.position().y() / h))
        btn = "right" if event.button() == Qt.MouseButton.RightButton else "left"
        self._worker.send_command(
            "input",
            {"event_type": "mouse_click", "x": nx, "y": ny, "button": btn},
        )

    def _send_text(self) -> None:
        txt = self.type_input.text()
        if txt:
            self._worker.send_command("input", {"event_type": "type_text", "text": txt})
            self.type_input.clear()

    def _launch_selected_app(self, item: QListWidgetItem) -> None:
        app_id = item.data(Qt.ItemDataRole.UserRole)
        if app_id:
            self._worker.send_command("launch_app", {"app_id": app_id})

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._worker.stop()
        self._worker.wait(1500)
        super().closeEvent(event)
