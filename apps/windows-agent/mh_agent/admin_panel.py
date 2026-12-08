"""Separate Admin Panel Window: Fleet Dashboard, CMS, Dev Code Studio, and Gemini AI Assistant."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.error
import urllib.request
from typing import Any

import keyring
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


DEFAULT_RELAY_URL = "wss://relay.mediazhub.com"
_KEYRING_SERVICE = "MHComputerAssistant"
_KEYRING_GEMINI_KEY = "gemini_api_key"


def _local_data_dir() -> Path:
    d = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cms_config_path() -> Path:
    return _local_data_dir() / "cms_config.json"


def load_cms_config() -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "app_title": "MH Assistant",
        "app_subtitle": "Mediazz Hub • Unified Remote & AI Control",
        "announcement": "",
        "relay_url": DEFAULT_RELAY_URL,
        "allow_remote_input": True,
        "allow_voice_commands": True,
        "allow_app_launch": True,
        "allow_file_access": True,
    }
    p = cms_config_path()
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                defaults.update(raw)
        except Exception:
            pass
    return defaults


def save_cms_config(cfg: dict[str, Any]) -> None:
    cms_config_path().write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def _load_gemini_key() -> str:
    env_k = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_k:
        return env_k
    try:
        k = keyring.get_password(_KEYRING_SERVICE, _KEYRING_GEMINI_KEY)
        if k:
            return k.strip()
    except Exception:
        pass
    kf = _local_data_dir() / "gemini_key.txt"
    if kf.exists():
        return kf.read_text(encoding="utf-8").strip()
    return ""


def _save_gemini_key(api_key: str) -> None:
    cleaned = api_key.strip()
    try:
        if cleaned:
            keyring.set_password(_KEYRING_SERVICE, _KEYRING_GEMINI_KEY, cleaned)
    except Exception:
        pass
    (_local_data_dir() / "gemini_key.txt").write_text(cleaned, encoding="utf-8")
    try:
        pd = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "MH-Assistant"
        pd.mkdir(parents=True, exist_ok=True)
        (pd / "gemini_key.txt").write_text(cleaned, encoding="utf-8")
    except Exception:
        pass


class _FleetProbeWorker(QThread):
    """Probe paired PCs via Cloudflare Relay to check Connected/Disconnected status."""

    result_ready = Signal(dict)  # host_id -> {"online": bool, "lan_url": str}

    def __init__(self, peers: list[dict[str, Any]], relay_url: str) -> None:
        super().__init__()
        self.peers = peers
        self.relay_url = relay_url.rstrip("/")

    def run(self) -> None:
        async def _probe_all() -> dict[str, dict[str, Any]]:
            import websockets

            statuses: dict[str, dict[str, Any]] = {}
            dev_id = f"admin-probe-{int(time.time())}"
            try:
                async with websockets.connect(
                    f"{self.relay_url}/ws/{dev_id}", open_timeout=6, close_timeout=2
                ) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "msg_type": "auth",
                                "sender_id": dev_id,
                                "target_id": "relay",
                                "payload": {"token": dev_id},
                            }
                        )
                    )
                    ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
                    if ack.get("msg_type") != "auth_ok":
                        return statuses

                    for p in self.peers:
                        hid = str(p.get("host_id") or "").strip().lower()
                        if not hid:
                            continue
                        statuses[hid] = {"online": False, "lan_url": ""}
                        await ws.send(
                            json.dumps(
                                {
                                    "msg_type": "stream_control",
                                    "sender_id": dev_id,
                                    "target_id": hid,
                                    "payload": {"paused": True},
                                }
                            )
                        )

                    deadline = time.monotonic() + 3.0
                    while time.monotonic() < deadline:
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=0.5)
                            msg = json.loads(raw)
                            sender = str(msg.get("sender_id") or "").lower()
                            if sender in statuses:
                                statuses[sender]["online"] = True
                                payload = msg.get("payload") or {}
                                if payload.get("lan_url"):
                                    statuses[sender]["lan_url"] = str(payload["lan_url"])
                        except asyncio.TimeoutError:
                            continue
            except Exception:
                pass
            return statuses

        res = asyncio.run(_probe_all())
        self.result_ready.emit(res)


class _FleetUpdateWorker(QThread):
    """Push `remote_update` over Cloudflare Relay to selected hosts using live `update-hub` URL."""

    finished_msg = Signal(str)

    def __init__(self, host_ids: list[str], relay_url: str) -> None:
        super().__init__()
        self.host_ids = host_ids
        self.relay_url = relay_url.rstrip("/")

    def run(self) -> None:
        async def _push() -> str:
            import websockets

            sender = f"admin-upd-{int(time.time())}"
            async with websockets.connect(
                f"{self.relay_url}/ws/{sender}", open_timeout=6, close_timeout=2
            ) as ws:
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
                ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
                if ack.get("msg_type") != "auth_ok":
                    return "Relay auth failed."

                await ws.send(
                    json.dumps(
                        {
                            "msg_type": "update_lookup",
                            "sender_id": sender,
                            "target_id": "update-hub",
                            "payload": {},
                        }
                    )
                )
                exe_url = ""
                apk_url = ""
                for _ in range(5):
                    try:
                        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
                        if msg.get("msg_type") == "update_info":
                            p = msg.get("payload") or {}
                            exe_url = str(p.get("exe_url") or "")
                            apk_url = str(p.get("apk_url") or "")
                            break
                    except asyncio.TimeoutError:
                        break
                if not exe_url and not apk_url:
                    return "No live update-hub found on Cloudflare Relay."

                for hid in self.host_ids:
                    await ws.send(
                        json.dumps(
                            {
                                "msg_type": "remote_update",
                                "sender_id": sender,
                                "target_id": hid,
                                "payload": {"exe_url": exe_url, "apk_url": apk_url},
                            }
                        )
                    )
                return f"Update command sent to {len(self.host_ids)} device(s)."

        try:
            msg = asyncio.run(_push())
        except Exception as exc:  # noqa: BLE001
            msg = f"Update error: {exc}"
        self.finished_msg.emit(msg)


class _CmdRunnerWorker(QThread):
    output_line = Signal(str)
    finished_code = Signal(int)

    def __init__(self, command: str, cwd: Path) -> None:
        super().__init__()
        self.command = command
        self.cwd = cwd

    def run(self) -> None:
        try:
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", self.command],
                cwd=str(self.cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                self.output_line.emit(line.rstrip("\r\n"))
            code = proc.wait()
            self.finished_code.emit(code)
        except Exception as exc:  # noqa: BLE001
            self.output_line.emit(f"[error] {exc}")
            self.finished_code.emit(1)


_DEFAULT_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.5-pro",
    "gemini-3.0-flash",
    "gemini-3.0-pro",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.5-pro",
    "gemini-2.0-flash",
]


class _GeminiModelsWorker(QThread):
    models_ready = Signal(list)

    def __init__(self, api_key: str) -> None:
        super().__init__()
        self.api_key = api_key

    def run(self) -> None:
        if not self.api_key:
            return
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={self.api_key}"
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            found: list[str] = []
            for item in data.get("models") or []:
                methods = item.get("supportedGenerationMethods") or []
                name = str(item.get("name") or "")
                if "generateContent" in methods and "gemini" in name.lower():
                    short = name.removeprefix("models/")
                    if short and short not in found:
                        found.append(short)
            if found:
                # Prefer gemini-3.5-flash-lite first if present
                if "gemini-3.5-flash-lite" in found:
                    found.remove("gemini-3.5-flash-lite")
                    found.insert(0, "gemini-3.5-flash-lite")
                self.models_ready.emit(found)
        except Exception:
            pass


class _GeminiWorker(QThread):
    reply_ready = Signal(bool, str)

    def __init__(self, api_key: str, model: str, history: list[dict[str, Any]]) -> None:
        super().__init__()
        self.api_key = api_key
        self.model = model
        self.history = history

    def run(self) -> None:
        body = json.dumps(
            {
                "contents": self.history,
                "systemInstruction": {
                    "parts": [
                        {
                            "text": (
                                "You are Gemini AI inside the MH Assistant Admin Studio. "
                                "Help the admin write code, design Figma/UI specs, debug "
                                "Python/Flutter/Cloudflare issues, and answer clearly."
                            )
                        }
                    ]
                },
            }
        ).encode("utf-8")
        candidates = [self.model] + [
            m for m in ("gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.0-flash", "gemini-2.5-flash-lite")
            if m != self.model
        ]
        last_err = ""
        for mdl in candidates:
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{mdl}:generateContent?key={self.api_key}"
            )
            req = urllib.request.Request(
                url,
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                cands = data.get("candidates") or []
                if not cands:
                    self.reply_ready.emit(False, json.dumps(data, indent=2))
                    return
                parts = ((cands[0].get("content") or {}).get("parts")) or []
                text = "\n".join(str(p.get("text") or "") for p in parts).strip()
                self.reply_ready.emit(True, text or "(Empty response)")
                return
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                last_err = f"HTTP {exc.code}: {err_body}"
                if exc.code == 404:
                    continue
                self.reply_ready.emit(False, last_err)
                return
            except Exception as exc:  # noqa: BLE001
                self.reply_ready.emit(False, str(exc))
                return
        self.reply_ready.emit(False, last_err or "No compatible Gemini model found.")


class AdminPanelWindow(QMainWindow):
    """Full-featured separate Admin Panel window unlocked via 3-click logo + Admin login."""

    cms_applied = Signal(dict)
    peers_changed = Signal()

    def __init__(self, desktop_window: Any) -> None:
        super().__init__(desktop_window)
        self._desktop = desktop_window
        self._current_file: Path | None = None
        self._gemini_history: list[dict[str, Any]] = []
        self._last_ai_text = ""

        self.setWindowTitle("MH Assistant • Admin Control & Developer Studio")
        self.resize(1220, 780)
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background-color: #0E0E10; color: #FFFFFF; font-family: "Segoe UI", sans-serif; }
            QTabWidget::pane { border: 1px solid #26262E; border-radius: 10px; background: #141418; }
            QTabBar::tab { background: #1A1A20; color: #A1A1AA; padding: 10px 18px; border-top-left-radius: 8px; border-top-right-radius: 8px; margin-right: 4px; font-weight: 600; }
            QTabBar::tab:selected { background: #FFFFFF; color: #0A0A0B; }
            QLineEdit, QPlainTextEdit, QTextEdit, QComboBox {
                background-color: #0B0B0D; color: #F4F4F5; border: 1px solid #2E2E38;
                border-radius: 8px; padding: 7px 10px; font-size: 13px;
            }
            QTableWidget, QListWidget {
                background-color: #0B0B0D; color: #F4F4F5; border: 1px solid #2E2E38;
                border-radius: 8px; gridline-color: #23232B;
            }
            QHeaderView::section { background-color: #1A1A20; color: #D4D4D8; padding: 6px; border: none; font-weight: 600; }
            QPushButton {
                background-color: #24242C; color: #FFFFFF; border: 1px solid #383844;
                border-radius: 8px; padding: 8px 14px; font-weight: 600;
            }
            QPushButton:hover { background-color: #32323E; }
            QPushButton#PrimaryBtn { background-color: #FFFFFF; color: #0A0A0B; border: none; }
            QPushButton#PrimaryBtn:hover { background-color: #E4E4E7; }
            QPushButton#DangerBtn { background-color: #7F1D1D; border: 1px solid #991B1B; }
            """
        )

        tabs = QTabWidget()
        tabs.addTab(self._build_fleet_tab(), "Fleet Dashboard")
        tabs.addTab(self._build_cms_tab(), "CMS & Controls")
        tabs.addTab(self._build_dev_tab(), "Dev & Code Studio")
        tabs.addTab(self._build_gemini_tab(), "Gemini AI Assistant")
        self.setCentralWidget(tabs)

        self._reload_fleet_table()
        self._probe_fleet_status()

    # ------------------------------------------------------------------
    # Tab 1: Fleet Dashboard (Connected/Disconnected, Add/Remove, Update)
    # ------------------------------------------------------------------
    def _build_fleet_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(16, 16, 16, 16)
        v.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("All Connected & Registered Apps / PCs")
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        hdr.addWidget(title)
        hdr.addStretch(1)

        refresh_btn = QPushButton("Refresh Live Status")
        refresh_btn.clicked.connect(self._probe_fleet_status)
        hdr.addWidget(refresh_btn)

        add_btn = QPushButton("+ Add PC / Device")
        add_btn.setObjectName("PrimaryBtn")
        add_btn.clicked.connect(self._add_fleet_device)
        hdr.addWidget(add_btn)

        update_all_btn = QPushButton("Update All Online PCs")
        update_all_btn.clicked.connect(lambda: self._update_fleet(all_hosts=True))
        hdr.addWidget(update_all_btn)
        v.addLayout(hdr)

        self.fleet_table = QTableWidget(0, 5)
        self.fleet_table.setHorizontalHeaderLabels(
            ["Name", "Host / Device ID", "Type", "Status", "Relay / LAN"]
        )
        self.fleet_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.fleet_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        v.addWidget(self.fleet_table, 1)

        actions = QHBoxLayout()
        ctrl_btn = QPushButton("Remote Control Selected")
        ctrl_btn.setObjectName("PrimaryBtn")
        ctrl_btn.clicked.connect(self._remote_control_selected)
        actions.addWidget(ctrl_btn)

        upd_sel_btn = QPushButton("Update Selected PC")
        upd_sel_btn.clicked.connect(lambda: self._update_fleet(all_hosts=False))
        actions.addWidget(upd_sel_btn)

        rem_btn = QPushButton("Remove Selected")
        rem_btn.setObjectName("DangerBtn")
        rem_btn.clicked.connect(self._remove_selected_device)
        actions.addWidget(rem_btn)

        actions.addStretch(1)

        bridge_start_btn = QPushButton("Start Bridge")
        bridge_start_btn.clicked.connect(lambda: (self._desktop.start_bridge(), self.fleet_status_lbl.setText("Bridge started.")))
        actions.addWidget(bridge_start_btn)

        bridge_stop_btn = QPushButton("Stop Bridge")
        bridge_stop_btn.clicked.connect(lambda: (self._desktop.stop_bridge(), self.fleet_status_lbl.setText("Bridge stopped.")))
        actions.addWidget(bridge_stop_btn)
        v.addLayout(actions)

        self.fleet_status_lbl = QLabel("Ready")
        self.fleet_status_lbl.setStyleSheet("color: #A1A1AA;")
        v.addWidget(self.fleet_status_lbl)
        return w

    def _collect_fleet_entries(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        seen: set[str] = set()
        if hasattr(self._desktop, "_load_saved_peers"):
            for p in self._desktop._load_saved_peers():
                hid = str(p.get("host_id") or "").lower()
                if hid and hid not in seen:
                    seen.add(hid)
                    entries.append(
                        {
                            "name": p.get("label") or hid,
                            "host_id": hid,
                            "type": p.get("peer_type") or "Computer (PC)",
                            "relay_url": p.get("relay_url") or DEFAULT_RELAY_URL,
                            "token": p.get("token") or "",
                            "source": "saved_peer",
                        }
                    )
        bridge = getattr(self._desktop, "_bridge_thread", None)
        pairing = getattr(bridge, "pairing", None)
        if pairing is not None:
            for dev_id, cred in pairing._devices.items():
                if dev_id not in seen and not cred.revoked:
                    seen.add(dev_id)
                    entries.append(
                        {
                            "name": cred.device_name or dev_id,
                            "host_id": dev_id,
                            "type": "Paired Client",
                            "relay_url": pairing.relay_url,
                            "token": "",
                            "source": "paired_client",
                        }
                    )
        return entries

    def _reload_fleet_table(self, statuses: dict[str, dict[str, Any]] | None = None) -> None:
        entries = self._collect_fleet_entries()
        self.fleet_table.setRowCount(len(entries))
        for row, item in enumerate(entries):
            hid = item["host_id"]
            st = (statuses or {}).get(hid)
            if st is None:
                st_text = "Checking..." if statuses is None else "Disconnected"
            elif st.get("online"):
                st_text = "Connected (Online)"
            else:
                st_text = "Disconnected"
            lan = (st or {}).get("lan_url") or item["relay_url"]
            for col, val in enumerate((item["name"], hid, item["type"], st_text, lan)):
                cell = QTableWidgetItem(str(val))
                cell.setData(Qt.ItemDataRole.UserRole, item)
                self.fleet_table.setItem(row, col, cell)

    def _probe_fleet_status(self) -> None:
        entries = self._collect_fleet_entries()
        self._reload_fleet_table(None)
        self.fleet_status_lbl.setText("Probing live relay status...")
        self._probe_worker = _FleetProbeWorker(entries, DEFAULT_RELAY_URL)
        self._probe_worker.result_ready.connect(self._on_probe_done)
        self._probe_worker.start()

    def _on_probe_done(self, statuses: dict[str, dict[str, Any]]) -> None:
        self._reload_fleet_table(statuses)
        online = sum(1 for v in statuses.values() if v.get("online"))
        self.fleet_status_lbl.setText(f"Online: {online} / {len(statuses)} device(s)")

    def _add_fleet_device(self) -> None:
        hid, ok = QInputDialog.getText(self, "Add PC / Device", "Enter Host ID (e.g. homepc-pc):")
        if not ok or not hid.strip():
            return
        name, ok2 = QInputDialog.getText(self, "Add PC / Device", "Display Name:", text=hid.strip())
        if not ok2:
            return
        tok, ok3 = QInputDialog.getText(
            self, "Add PC / Device", "Pairing Token (e.g. paired-123456):", text="paired-admin"
        )
        if not ok3:
            return
        if hasattr(self._desktop, "_save_peer"):
            self._desktop._save_peer(
                hid.strip().lower(),
                name.strip() or hid.strip(),
                DEFAULT_RELAY_URL,
                tok.strip() or "paired-admin",
                "Computer (PC)",
            )
        self._probe_fleet_status()
        self.peers_changed.emit()

    def _remove_selected_device(self) -> None:
        row = self.fleet_table.currentRow()
        if row < 0:
            return
        item = self.fleet_table.item(row, 0)
        data = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not isinstance(data, dict):
            return
        hid = data["host_id"]
        if data.get("source") == "saved_peer" and hasattr(self._desktop, "_saved_peers_path"):
            peers = [p for p in self._desktop._load_saved_peers() if p.get("host_id") != hid]
            self._desktop._saved_peers_path.write_text(json.dumps(peers, indent=2), encoding="utf-8")
            self._desktop._refresh_saved_peers_list()
        else:
            bridge = getattr(self._desktop, "_bridge_thread", None)
            if bridge and bridge.pairing:
                bridge.pairing.revoke_device(hid)
        self._probe_fleet_status()
        self.peers_changed.emit()

    def _remote_control_selected(self) -> None:
        row = self.fleet_table.currentRow()
        if row < 0:
            return
        item = self.fleet_table.item(row, 0)
        data = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not isinstance(data, dict):
            return
        from .pc_remote_dialog import RemotePcControlDialog

        dlg = RemotePcControlDialog(
            relay_url=str(data.get("relay_url") or DEFAULT_RELAY_URL),
            target_host_id=str(data["host_id"]),
            controller_device_id=f"admin-ctrl-{int(time.time())}",
            token=str(data.get("token") or "admin"),
            parent=self,
        )
        dlg.exec()

    def _update_fleet(self, *, all_hosts: bool) -> None:
        targets: list[str] = []
        if all_hosts:
            for e in self._collect_fleet_entries():
                if e.get("source") == "saved_peer":
                    targets.append(e["host_id"])
        else:
            row = self.fleet_table.currentRow()
            if row >= 0:
                item = self.fleet_table.item(row, 0)
                data = item.data(Qt.ItemDataRole.UserRole) if item else None
                if isinstance(data, dict):
                    targets.append(str(data["host_id"]))
        if not targets:
            QMessageBox.information(self, "Update Fleet", "Select a PC first (or add PCs to fleet).")
            return
        self.fleet_status_lbl.setText(f"Sending update command to {len(targets)} PC(s)...")
        self._fleet_upd = _FleetUpdateWorker(targets, DEFAULT_RELAY_URL)
        self._fleet_upd.finished_msg.connect(lambda m: (self.fleet_status_lbl.setText(m), QMessageBox.information(self, "Fleet Update", m)))
        self._fleet_upd.start()

    # ------------------------------------------------------------------
    # Tab 2: CMS & Feature Controls
    # ------------------------------------------------------------------
    def _build_cms_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(16, 16, 16, 16)
        v.setSpacing(10)

        cfg = load_cms_config()
        v.addWidget(QLabel("App Title (CMS):"))
        self.cms_title = QLineEdit(str(cfg.get("app_title") or "MH Assistant"))
        v.addWidget(self.cms_title)

        v.addWidget(QLabel("Subtitle / Tagline:"))
        self.cms_sub = QLineEdit(str(cfg.get("app_subtitle") or ""))
        v.addWidget(self.cms_sub)

        v.addWidget(QLabel("Announcement Banner (Optional):"))
        self.cms_banner = QLineEdit(str(cfg.get("announcement") or ""))
        self.cms_banner.setPlaceholderText("Message shown on MH Assistant desktop header...")
        v.addWidget(self.cms_banner)

        v.addWidget(QLabel("Relay URL:"))
        self.cms_relay = QLineEdit(str(cfg.get("relay_url") or DEFAULT_RELAY_URL))
        v.addWidget(self.cms_relay)

        self.cms_chk_input = QCheckBox("Allow Remote Mouse/Keyboard Input")
        self.cms_chk_input.setChecked(bool(cfg.get("allow_remote_input", True)))
        v.addWidget(self.cms_chk_input)

        self.cms_chk_voice = QCheckBox("Allow Remote AI & Voice Commands")
        self.cms_chk_voice.setChecked(bool(cfg.get("allow_voice_commands", True)))
        v.addWidget(self.cms_chk_voice)

        self.cms_chk_apps = QCheckBox("Allow Remote App Launch")
        self.cms_chk_apps.setChecked(bool(cfg.get("allow_app_launch", True)))
        v.addWidget(self.cms_chk_apps)

        self.cms_chk_files = QCheckBox("Allow File Access")
        self.cms_chk_files.setChecked(bool(cfg.get("allow_file_access", True)))
        v.addWidget(self.cms_chk_files)

        pw_row = QHBoxLayout()
        pw_row.addWidget(QLabel("New Admin Password:"))
        self.new_admin_pw = QLineEdit()
        self.new_admin_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.new_admin_pw.setPlaceholderText("Leave empty to keep current password")
        pw_row.addWidget(self.new_admin_pw)
        v.addLayout(pw_row)

        save_btn = QPushButton("Save & Apply CMS Settings Live")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._save_cms)
        v.addWidget(save_btn)
        v.addStretch(1)
        return w

    def _save_cms(self) -> None:
        cfg = {
            "app_title": self.cms_title.text().strip() or "MH Assistant",
            "app_subtitle": self.cms_sub.text().strip(),
            "announcement": self.cms_banner.text().strip(),
            "relay_url": self.cms_relay.text().strip() or DEFAULT_RELAY_URL,
            "allow_remote_input": self.cms_chk_input.isChecked(),
            "allow_voice_commands": self.cms_chk_voice.isChecked(),
            "allow_app_launch": self.cms_chk_apps.isChecked(),
            "allow_file_access": self.cms_chk_files.isChecked(),
        }
        save_cms_config(cfg)
        new_pw = self.new_admin_pw.text().strip()
        if new_pw:
            if hasattr(self._desktop, "_accounts"):
                if self._desktop._accounts.update_password("admin", new_pw):
                    self.new_admin_pw.clear()
                else:
                    QMessageBox.warning(self, "Password", "Password must be at least 4 characters.")
        self.cms_applied.emit(cfg)
        QMessageBox.information(self, "CMS", "CMS settings saved and applied live!")

    # ------------------------------------------------------------------
    # Tab 3: Developer & Code Studio
    # ------------------------------------------------------------------
    def _build_dev_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)

        default_root = Path(r"C:\Antigravity projects\mh-computer-assistant")
        if not default_root.exists():
            default_root = Path.cwd()
        self._dev_root = default_root

        top = QHBoxLayout()
        self.dev_root_lbl = QLineEdit(str(self._dev_root))
        top.addWidget(self.dev_root_lbl, 2)

        browse_btn = QPushButton("Folder...")
        browse_btn.clicked.connect(self._pick_dev_root)
        top.addWidget(browse_btn)

        self.dev_filter = QLineEdit()
        self.dev_filter.setPlaceholderText("Filter files (e.g. desktop_ui, pairing, dart)...")
        self.dev_filter.textChanged.connect(self._refresh_dev_files)
        top.addWidget(self.dev_filter, 1)

        save_file_btn = QPushButton("Save File")
        save_file_btn.setObjectName("PrimaryBtn")
        save_file_btn.clicked.connect(self._save_dev_file)
        top.addWidget(save_file_btn)
        v.addLayout(top)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.dev_file_list = QListWidget()
        self.dev_file_list.itemDoubleClicked.connect(self._open_dev_file)
        split.addWidget(self.dev_file_list)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.dev_editor = QPlainTextEdit()
        self.dev_editor.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        rv.addWidget(self.dev_editor, 3)

        cmd_row = QHBoxLayout()
        self.dev_cmd_input = QLineEdit()
        self.dev_cmd_input.setPlaceholderText("Run PowerShell command in project root...")
        self.dev_cmd_input.returnPressed.connect(lambda: self._run_dev_cmd(self.dev_cmd_input.text()))
        cmd_row.addWidget(self.dev_cmd_input, 2)

        run_btn = QPushButton("Run")
        run_btn.clicked.connect(lambda: self._run_dev_cmd(self.dev_cmd_input.text()))
        cmd_row.addWidget(run_btn)

        pytest_btn = QPushButton("Pytest")
        pytest_btn.clicked.connect(lambda: self._run_dev_cmd(r".\.venv\Scripts\python.exe -m pytest -q"))
        cmd_row.addWidget(pytest_btn)

        build_exe_btn = QPushButton("Build EXE")
        build_exe_btn.clicked.connect(
            lambda: self._run_dev_cmd(
                r".\.venv\Scripts\pyinstaller.exe --noconfirm --distpath .\dist --workpath .\build\pyinstaller .\build\MH-Assistant.spec"
            )
        )
        cmd_row.addWidget(build_exe_btn)
        rv.addLayout(cmd_row)

        self.dev_console = QPlainTextEdit()
        self.dev_console.setReadOnly(True)
        self.dev_console.setStyleSheet("font-family: Consolas, monospace; font-size: 11px; color: #A1A1AA;")
        rv.addWidget(self.dev_console, 1)

        split.addWidget(right)
        split.setSizes([280, 900])
        v.addWidget(split, 1)

        self._refresh_dev_files()
        return w

    def _pick_dev_root(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Project Folder", str(self._dev_root))
        if folder:
            self._dev_root = Path(folder)
            self.dev_root_lbl.setText(folder)
            self._refresh_dev_files()

    def _refresh_dev_files(self) -> None:
        self.dev_file_list.clear()
        root = Path(self.dev_root_lbl.text().strip())
        if not root.exists():
            return
        q = self.dev_filter.text().strip().lower()
        skip = {".venv", "build", "dist", ".dart_tool", ".git", "node_modules", "__pycache__", ".pytest_cache"}
        exts = {".py", ".dart", ".js", ".json", ".ps1", ".md", ".spec", ".toml", ".yaml"}
        count = 0
        for p in root.rglob("*"):
            if count >= 400:
                break
            if any(part in skip for part in p.parts):
                continue
            if p.is_file() and p.suffix.lower() in exts:
                rel = str(p.relative_to(root))
                if not q or q in rel.lower():
                    self.dev_file_list.addItem(rel)
                    count += 1

    def _open_dev_file(self, item: Any) -> None:
        root = Path(self.dev_root_lbl.text().strip())
        p = root / item.text()
        if p.exists():
            self._current_file = p
            self.dev_editor.setPlainText(p.read_text(encoding="utf-8", errors="replace"))
            self.dev_console.appendPlainText(f"[opened] {p}")

    def _save_dev_file(self) -> None:
        if self._current_file is None:
            QMessageBox.information(self, "Dev Studio", "Open a file first.")
            return
        self._current_file.write_text(self.dev_editor.toPlainText(), encoding="utf-8")
        self.dev_console.appendPlainText(f"[saved] {self._current_file}")

    def _run_dev_cmd(self, cmd: str) -> None:
        cmd = cmd.strip()
        if not cmd:
            return
        root = Path(self.dev_root_lbl.text().strip())
        self.dev_console.appendPlainText(f"\n> {cmd}")
        self._cmd_worker = _CmdRunnerWorker(cmd, root)
        self._cmd_worker.output_line.connect(self.dev_console.appendPlainText)
        self._cmd_worker.finished_code.connect(
            lambda c: self.dev_console.appendPlainText(f"[exit code: {c}]")
        )
        self._cmd_worker.start()

    # ------------------------------------------------------------------
    # Tab 4: Gemini AI Assistant
    # ------------------------------------------------------------------
    def _build_gemini_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(16, 16, 16, 16)
        v.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("Gemini API Key:"))
        self.gemini_key_input = QLineEdit(_load_gemini_key())
        self.gemini_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.gemini_key_input.setPlaceholderText("Paste AIza... Gemini API Key")
        top.addWidget(self.gemini_key_input, 2)

        save_k_btn = QPushButton("Save Key")
        save_k_btn.clicked.connect(self._save_and_refresh_gemini_key)
        top.addWidget(save_k_btn)

        self.gemini_model = QComboBox()
        self.gemini_model.setEditable(True)
        self.gemini_model.addItems(_DEFAULT_GEMINI_MODELS)
        top.addWidget(self.gemini_model)

        refresh_m_btn = QPushButton("↻ Models")
        refresh_m_btn.clicked.connect(self._refresh_gemini_models)
        top.addWidget(refresh_m_btn)
        v.addLayout(top)
        if self.gemini_key_input.text().strip():
            self._refresh_gemini_models()

        self.gemini_chat = QTextEdit()
        self.gemini_chat.setReadOnly(True)
        v.addWidget(self.gemini_chat, 1)

        quick = QHBoxLayout()
        for label, prompt in (
            ("Generate Code", "Write clean production code for: "),
            ("Figma UI Spec", "Create a detailed Figma UI layout, colors, spacing & component spec for: "),
            ("Insert Code -> Dev Editor", "__INSERT__"),
            ("Clear Chat", "__CLEAR__"),
        ):
            b = QPushButton(label)
            if prompt == "__INSERT__":
                b.clicked.connect(self._insert_ai_code_to_editor)
            elif prompt == "__CLEAR__":
                b.clicked.connect(lambda: (self._gemini_history.clear(), self.gemini_chat.clear()))
            else:
                b.clicked.connect(lambda _, p=prompt: (self.gemini_input.setText(p), self.gemini_input.setFocus()))
            quick.addWidget(b)
        v.addLayout(quick)

        bottom = QHBoxLayout()
        self.gemini_input = QLineEdit()
        self.gemini_input.setPlaceholderText("Ask Gemini anything (code, Figma design, features, debugging)...")
        self.gemini_input.returnPressed.connect(self._send_gemini)
        bottom.addWidget(self.gemini_input, 1)

        self.gemini_send_btn = QPushButton("Send to Gemini")
        self.gemini_send_btn.setObjectName("PrimaryBtn")
        self.gemini_send_btn.clicked.connect(self._send_gemini)
        bottom.addWidget(self.gemini_send_btn)
        v.addLayout(bottom)
        return w

    def _save_and_refresh_gemini_key(self) -> None:
        _save_gemini_key(self.gemini_key_input.text())
        self._refresh_gemini_models()
        QMessageBox.information(self, "Gemini", "API Key saved & models refreshed.")

    def _refresh_gemini_models(self) -> None:
        key = self.gemini_key_input.text().strip()
        if not key:
            return
        self._gem_models_worker = _GeminiModelsWorker(key)
        self._gem_models_worker.models_ready.connect(self._on_gemini_models)
        self._gem_models_worker.start()

    def _on_gemini_models(self, models: list[str]) -> None:
        if not models:
            return
        current = self.gemini_model.currentText().strip()
        self.gemini_model.blockSignals(True)
        self.gemini_model.clear()
        self.gemini_model.addItems(models)
        if current and current in models:
            self.gemini_model.setCurrentText(current)
        self.gemini_model.blockSignals(False)

    def _send_gemini(self) -> None:
        key = self.gemini_key_input.text().strip()
        if not key:
            QMessageBox.warning(self, "Gemini API Key", "Please enter your Gemini API Key first.")
            return
        _save_gemini_key(key)
        prompt = self.gemini_input.text().strip()
        if not prompt:
            return
        self.gemini_input.clear()
        self.gemini_chat.append(f"<b>You:</b> {prompt}<br>")
        self._gemini_history.append({"role": "user", "parts": [{"text": prompt}]})
        self.gemini_send_btn.setEnabled(False)
        self.gemini_send_btn.setText("Thinking...")

        self._gem_worker = _GeminiWorker(key, self.gemini_model.currentText(), list(self._gemini_history))
        self._gem_worker.reply_ready.connect(self._on_gemini_reply)
        self._gem_worker.start()

    def _on_gemini_reply(self, ok: bool, text: str) -> None:
        self.gemini_send_btn.setEnabled(True)
        self.gemini_send_btn.setText("Send to Gemini")
        if ok:
            self._last_ai_text = text
            self._gemini_history.append({"role": "model", "parts": [{"text": text}]})
            self.gemini_chat.append(f"<b>Gemini:</b><br><pre>{text}</pre><br>")
        else:
            self.gemini_chat.append(f"<b>Gemini Error:</b> {text}<br>")

    def _insert_ai_code_to_editor(self) -> None:
        if not self._last_ai_text:
            return
        m = re.search(r"```[a-zA-Z0-9_]*\n([\s\S]*?)```", self._last_ai_text)
        code = m.group(1) if m else self._last_ai_text
        self.dev_editor.setPlainText(code)
        QMessageBox.information(self, "Dev Studio", "Code inserted into Dev & Code Studio editor!")
