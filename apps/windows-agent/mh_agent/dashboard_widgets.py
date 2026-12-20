"""Animated 3D Mediazz Hub cards and functional operator dialogs (Phase 7)."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any, Callable

import psutil
from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from mh_protocol import ActionRequest, ActionStatus
from .ai_tools import AIToolsManager
from .approval_manager import ApprovalManager
from .command_router import CommandRouter
from .config import APP_VERSION
from .credentials_manager import SUPPORTED_PROVIDERS, CredentialsManager
from .mcp_server import MCPServer
from .task_manager import TaskManager


_DIALOG_STYLE = """
QDialog { background-color: #0b0d12; color: #f3f4f6; }
QLabel { color: #e5e7eb; }
QLineEdit, QTextEdit, QComboBox, QListWidget {
    background-color: #141821; color: #f9fafb;
    border: 1px solid #2d3548; border-radius: 8px; padding: 6px 10px;
}
QPushButton {
    background-color: #1e293b; color: #f8fafc;
    border: 1px solid #3b82f6; border-radius: 8px; padding: 8px 14px; font-weight: 600;
}
QPushButton:hover { background-color: #2563eb; border-color: #60a5fa; }
"""


class AnimatedCardButton(QPushButton):
    """3D-elevated animated dashboard card button with smooth shadow hover effect."""

    def __init__(self, icon_text: str, title: str, subtitle: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(86)
        self.setText(f"{icon_text}  {title}\n{subtitle}")
        self.setStyleSheet(
            """
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #151922, stop:1 #0e1118);
                color: #f8fafc;
                border: 1px solid #2a3244;
                border-bottom: 3px solid #3b82f6;
                border-radius: 12px;
                padding: 10px 12px;
                text-align: left;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1d2433, stop:1 #141926);
                border: 1px solid #60a5fa;
                border-bottom: 3px solid #93c5fd;
            }
            QPushButton:pressed {
                background-color: #0b0e14;
                border-bottom: 1px solid #3b82f6;
                padding-top: 12px;
            }
            """
        )
        self._shadow = QGraphicsDropShadowEffect(self)
        self._shadow.setBlurRadius(16)
        self._shadow.setOffset(0, 4)
        self._shadow.setColor(QColor(0, 0, 0, 160))
        self.setGraphicsEffect(self._shadow)

        self._anim = QPropertyAnimation(self._shadow, b"blurRadius", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def enterEvent(self, event: Any) -> None:  # noqa: N802
        self._anim.stop()
        self._anim.setStartValue(self._shadow.blurRadius())
        self._anim.setEndValue(28)
        self._shadow.setColor(QColor(59, 130, 246, 150))
        self._anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self._anim.stop()
        self._anim.setStartValue(self._shadow.blurRadius())
        self._anim.setEndValue(16)
        self._shadow.setColor(QColor(0, 0, 0, 160))
        self._anim.start()
        super().leaveEvent(event)


def attach_logo_pulse(widget: QWidget) -> QTimer:
    """Attach a lightweight 3D glow pulse to the Mediazz Hub logo widget."""
    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setOffset(0, 0)
    shadow.setBlurRadius(14)
    shadow.setColor(QColor(96, 165, 250, 120))
    widget.setGraphicsEffect(shadow)
    state = {"blur": 14, "dir": 1}

    def _tick() -> None:
        state["blur"] += state["dir"]
        if state["blur"] >= 26:
            state["dir"] = -1
        elif state["blur"] <= 12:
            state["dir"] = 1
        shadow.setBlurRadius(state["blur"])

    timer = QTimer(widget)
    timer.timeout.connect(_tick)
    timer.start(80)
    return timer


class BrowserControlDialog(QDialog):
    """Real browser & website automation dialog."""

    def __init__(self, router: CommandRouter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.router = router
        self.setWindowTitle("Browser & Website Automation — Mediazz Hub")
        self.resize(560, 380)
        self.setStyleSheet(_DIALOG_STYLE)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Open URL / Search / Web App (Chrome, Edge, WhatsApp Web, AI Tools):"))

        row = QHBoxLayout()
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("https://web.whatsapp.com or search query...")
        open_btn = QPushButton("Open / Search")
        open_btn.clicked.connect(self._open_url)
        row.addWidget(self.url_input, 1)
        row.addWidget(open_btn)
        layout.addLayout(row)

        presets = QHBoxLayout()
        for label, site in (("WhatsApp Web", "whatsapp"), ("Gmail", "gmail"), ("YouTube", "youtube"), ("Google", "google")):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, s=site: self._run_action("browser_open", {"site": s}))
            presets.addWidget(b)
        layout.addLayout(presets)

        layout.addWidget(QLabel("Active Browser Tab Controls:"))
        ops = QGridLayout()
        for idx, (label, op) in enumerate(
            (
                ("New Tab", "new_tab"),
                ("Close Tab", "close_tab"),
                ("Refresh", "refresh"),
                ("Back", "back"),
                ("Address Bar", "address_bar"),
                ("Find on Page", "find"),
            )
        ):
            btn = QPushButton(label)
            btn.clicked.connect(lambda _=False, o=op: self._run_action("browser_automate", {"operation": o}))
            ops.addWidget(btn, idx // 3, idx % 3)
        layout.addLayout(ops)

        self.status_box = QTextEdit()
        self.status_box.setReadOnly(True)
        layout.addWidget(self.status_box, 1)

    def _open_url(self) -> None:
        txt = self.url_input.text().strip()
        if not txt:
            return
        params = {"url": txt} if ("." in txt and " " not in txt) or txt.startswith("http") else {"query": txt}
        self._run_action("browser_open", params)

    def _run_action(self, action: str, params: dict[str, Any]) -> None:
        res = asyncio.run(self.router.execute(ActionRequest(request_id=f"ui-{action}", action=action, params=params, approved=True)))
        self.status_box.append(f"[{res.status.value}] {json.dumps(res.data or res.error, ensure_ascii=False)}")


class FileManagerDialog(QDialog):
    """Approved Windows File Manager & Search dialog."""

    def __init__(self, router: CommandRouter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.router = router
        self.setWindowTitle("File Manager (Approved Directories) — Mediazz Hub")
        self.resize(620, 440)
        self.setStyleSheet(_DIALOG_STYLE)

        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.path_combo = QComboBox()
        self.path_combo.setEditable(True)
        self.path_combo.addItems(["Desktop", "Documents", "Downloads"])
        browse_btn = QPushButton("List Folder")
        browse_btn.clicked.connect(self._list_dir)
        top.addWidget(self.path_combo, 1)
        top.addWidget(browse_btn)
        layout.addLayout(top)

        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search filename across Desktop/Documents/Downloads...")
        search_btn = QPushButton("Search")
        search_btn.clicked.connect(self._search)
        self.folder_input = QLineEdit()
        self.folder_input.setPlaceholderText("New folder name on Desktop...")
        mk_btn = QPushButton("Create Folder")
        mk_btn.clicked.connect(self._mkdir)
        search_row.addWidget(self.search_input, 1)
        search_row.addWidget(search_btn)
        search_row.addWidget(self.folder_input, 1)
        search_row.addWidget(mk_btn)
        layout.addLayout(search_row)

        self.list_widget = QListWidget()
        layout.addWidget(self.list_widget, 1)
        self._list_dir()

    def _list_dir(self) -> None:
        self.list_widget.clear()
        res = asyncio.run(self.router.execute(ActionRequest(request_id="ui-flist", action="file_list", params={"path": self.path_combo.currentText()})))
        if res.status == ActionStatus.COMPLETED:
            for item in res.data.get("entries", []):
                tag = "[DIR]" if item.get("is_dir") else "[FILE]"
                self.list_widget.addItem(f"{tag} {item.get('name')}")
        else:
            self.list_widget.addItem(f"Error: {res.error}")

    def _search(self) -> None:
        q = self.search_input.text().strip()
        if not q:
            return
        self.list_widget.clear()
        res = asyncio.run(self.router.execute(ActionRequest(request_id="ui-fsearch", action="search_files", params={"query": q})))
        for m in res.data.get("matches", []):
            self.list_widget.addItem(str(m))
        if not res.data.get("matches"):
            self.list_widget.addItem("No matching files found.")

    def _mkdir(self) -> None:
        name = self.folder_input.text().strip()
        if not name:
            return
        res = asyncio.run(self.router.execute(ActionRequest(request_id="ui-mkdir", action="create_folder", params={"path": f"Desktop/{name}"})))
        QMessageBox.information(self, "Folder", f"Status: {res.status.value}\n{res.data or res.error}")
        self._list_dir()


class AIToolsDialog(QDialog):
    """ChatGPT, Gemini & Claude integration dialog (works with or without API keys)."""

    def __init__(self, ai_tools: AIToolsManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ai_tools = ai_tools
        self.setWindowTitle("AI Tools (ChatGPT / Gemini / Claude) — Mediazz Hub")
        self.resize(620, 440)
        self.setStyleSheet(_DIALOG_STYLE)

        layout = QVBoxLayout(self)
        self.status_list = QListWidget()
        self.status_list.setMaximumHeight(110)
        layout.addWidget(QLabel("Available AI Integrations (No paid API required for browser mode):"))
        layout.addWidget(self.status_list)

        row = QHBoxLayout()
        self.tool_combo = QComboBox()
        self.tool_combo.addItems(["gemini", "chatgpt", "claude"])
        open_btn = QPushButton("Open in Browser")
        open_btn.clicked.connect(self._open_browser)
        row.addWidget(self.tool_combo)
        row.addWidget(open_btn)
        layout.addLayout(row)

        self.prompt_input = QLineEdit()
        self.prompt_input.setPlaceholderText("Ask ChatGPT / Gemini / Claude...")
        ask_btn = QPushButton("Consult AI Tool")
        ask_btn.clicked.connect(self._consult)
        ask_row = QHBoxLayout()
        ask_row.addWidget(self.prompt_input, 1)
        ask_row.addWidget(ask_btn)
        layout.addLayout(ask_row)

        self.output = QTextEdit()
        self.output.setReadOnly(True)
        layout.addWidget(self.output, 1)
        self._refresh()

    def _refresh(self) -> None:
        self.status_list.clear()
        for t in self.ai_tools.list_tools():
            self.status_list.addItem(f"{t['name']}  —  {t['mode']}  {t['masked_key']}")

    def _open_browser(self) -> None:
        res = self.ai_tools.open_in_browser(self.tool_combo.currentText())
        self.output.append(res.get("message", "Opened."))

    def _consult(self) -> None:
        prompt = self.prompt_input.text().strip()
        if not prompt:
            return
        res = self.ai_tools.consult(self.tool_combo.currentText(), prompt, open_browser_fallback=True)
        self.output.append(f"[{res.get('name')} | {res.get('mode')}]\n{res.get('reply')}\n")


class MCPServerDialog(QDialog):
    """MCP JSON-RPC 2.0 Server Inspector & Tool Tester."""

    def __init__(self, mcp: MCPServer, port: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.mcp = mcp
        self.setWindowTitle("MCP Server — Mediazz Hub")
        self.resize(620, 440)
        self.setStyleSheet(_DIALOG_STYLE)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"MCP Endpoint (Authorized Local Tools Only): http://127.0.0.1:{port}/mcp"))
        self.tools_list = QListWidget()
        for t in mcp.list_tools():
            self.tools_list.addItem(f"{t['name']} — {t['description']}")
        layout.addWidget(self.tools_list, 1)

        test_btn = QPushButton("Run Live MCP tools/call (system_status)")
        test_btn.clicked.connect(self._test_call)
        layout.addWidget(test_btn)

        self.out = QTextEdit()
        self.out.setReadOnly(True)
        self.out.setMaximumHeight(130)
        layout.addWidget(self.out)

    def _test_call(self) -> None:
        resp = asyncio.run(
            self.mcp.handle_jsonrpc(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "system_status", "arguments": {}}}
            )
        )
        self.out.setPlainText(json.dumps(resp, indent=2, ensure_ascii=False))


class CredentialsManagerDialog(QDialog):
    """Encrypted credentials/ folder manager (zero plaintext exposure)."""

    def __init__(self, creds: CredentialsManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.creds = creds
        self.setWindowTitle("Credentials Manager — Mediazz Hub")
        self.resize(600, 420)
        self.setStyleSheet(_DIALOG_STYLE)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"Encrypted Vault Folder: {creds.credentials_dir}"))
        self.status_list = QListWidget()
        layout.addWidget(self.status_list, 1)

        form = QHBoxLayout()
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(list(SUPPORTED_PROVIDERS.keys()))
        self.secret_input = QLineEdit()
        self.secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.secret_input.setPlaceholderText("Paste API key (stored encrypted)...")
        save_btn = QPushButton("Save Encrypted")
        save_btn.clicked.connect(self._save)
        del_btn = QPushButton("Remove")
        del_btn.clicked.connect(self._delete)
        form.addWidget(self.provider_combo)
        form.addWidget(self.secret_input, 1)
        form.addWidget(save_btn)
        form.addWidget(del_btn)
        layout.addLayout(form)
        self._refresh()

    def _refresh(self) -> None:
        self.status_list.clear()
        for st in self.creds.list_statuses():
            badge = f"ACTIVE ({st['source']}) {st['masked']}" if st["configured"] else "NOT CONFIGURED (Browser/Local Mode Active)"
            self.status_list.addItem(f"{st['display_name']}: {badge}")

    def _save(self) -> None:
        secret = self.secret_input.text().strip()
        if not secret:
            return
        self.creds.set_credential(self.provider_combo.currentText(), secret)
        self.secret_input.clear()
        self._refresh()

    def _delete(self) -> None:
        self.creds.delete_credential(self.provider_combo.currentText())
        self._refresh()


class ApprovalCenterDialog(QDialog):
    """Pending Risky Action & Voice Approval Center."""

    def __init__(self, approvals: ApprovalManager, router: CommandRouter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.approvals = approvals
        self.router = router
        self.setWindowTitle("Approval Center — Mediazz Hub")
        self.resize(600, 400)
        self.setStyleSheet(_DIALOG_STYLE)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Pending & Recent Risky Action Approvals (Voice or Owner Confirmed):"))
        self.list_widget = QListWidget()
        layout.addWidget(self.list_widget, 1)

        btns = QHBoxLayout()
        app_btn = QPushButton("Approve Selected")
        app_btn.clicked.connect(lambda: self._decide("yes approve"))
        deny_btn = QPushButton("Deny / Cancel Selected")
        deny_btn.clicked.connect(lambda: self._decide("no cancel"))
        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self._refresh)
        btns.addWidget(app_btn)
        btns.addWidget(deny_btn)
        btns.addWidget(ref_btn)
        layout.addLayout(btns)
        self._refresh()

    def _refresh(self) -> None:
        self.list_widget.clear()
        self._ids: list[str] = []
        for item in self.approvals.list_all(limit=30):
            self._ids.append(item["approval_id"])
            self.list_widget.addItem(
                f"[{item['status'].upper()}] {item['approval_id']} | {item['action']} — {item['summary']}"
            )

    def _decide(self, text: str) -> None:
        row = self.list_widget.currentRow()
        if row < 0 or row >= len(self._ids):
            return
        aid = self._ids[row]
        outcome, item = self.approvals.resolve(aid, text, resolved_by="desktop_owner")
        if outcome == "approved" and item is not None:
            asyncio.run(self.router.execute(item.request.model_copy(update={"approved": True})))
        self._refresh()


class TasksAndHistoryDialog(QDialog):
    """Task Manager & Automation Execution History."""

    def __init__(self, tasks: TaskManager, title: str = "Task Manager & History", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tasks = tasks
        self.setWindowTitle(f"{title} — Mediazz Hub")
        self.resize(640, 420)
        self.setStyleSheet(_DIALOG_STYLE)

        layout = QVBoxLayout(self)
        self.list_widget = QListWidget()
        layout.addWidget(self.list_widget, 1)
        ref = QPushButton("Refresh")
        ref.clicked.connect(self._refresh)
        layout.addWidget(ref)
        self._refresh()

    def _refresh(self) -> None:
        self.list_widget.clear()
        for t in self.tasks.list_tasks(limit=50):
            self.list_widget.addItem(f"[{t['status'].upper()} {t['progress']}%] {t['command']} — {t['result_summary'] or t['active_operation']}")


class SystemHealthDialog(QDialog):
    """Live System Health & Optimization Monitor."""

    def __init__(self, router: CommandRouter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.router = router
        self.setWindowTitle("System Health — Mediazz Hub")
        self.resize(520, 340)
        self.setStyleSheet(_DIALOG_STYLE)

        layout = QVBoxLayout(self)
        self.info = QTextEdit()
        self.info.setReadOnly(True)
        layout.addWidget(self.info, 1)
        ref = QPushButton("Refresh Metrics")
        ref.clicked.connect(self._refresh)
        layout.addWidget(ref)
        self._refresh()

    def _refresh(self) -> None:
        res = asyncio.run(self.router.execute(ActionRequest(request_id="ui-health", action="system_status", params={})))
        disk = psutil.disk_usage(os.path.abspath(os.sep))
        lines = [
            f"MH Assistant Version: v{APP_VERSION}",
            f"Access Mode: {self.router.access_mode.value}",
            f"CPU Usage: {res.data.get('cpu_percent', '?')}%",
            f"RAM Usage: {res.data.get('memory_percent', '?')}%",
            f"Disk Usage: {disk.percent}% ({round(disk.free / (1024 ** 3), 2)} GB free)",
            f"Battery: {res.data.get('battery_percent', 'AC')}",
            f"Active Window: {res.data.get('active_window', 'N/A')}",
        ]
        self.info.setPlainText("\n".join(lines))


class LogsReportDialog(QDialog):
    """Audit Logs & Exportable Execution Report."""

    def __init__(self, log_path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.log_path = log_path
        self.setWindowTitle("Logs & Reports — Mediazz Hub")
        self.resize(640, 420)
        self.setStyleSheet(_DIALOG_STYLE)

        layout = QVBoxLayout(self)
        self.view = QTextEdit()
        self.view.setReadOnly(True)
        layout.addWidget(self.view, 1)
        btns = QHBoxLayout()
        exp = QPushButton("Export Report (.txt)")
        exp.clicked.connect(self._export)
        btns.addWidget(exp)
        layout.addLayout(btns)
        if log_path.is_file():
            self.view.setPlainText("\n".join(log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-100:]))
        else:
            self.view.setPlainText("No audit logs recorded yet.")

    def _export(self) -> None:
        out, _ = QFileDialog.getSaveFileName(self, "Export Report", "mh_assistant_report.txt", "Text Files (*.txt)")
        if out:
            Path(out).write_text(self.view.toPlainText(), encoding="utf-8")
            QMessageBox.information(self, "Exported", f"Report saved to {out}")


class PairingHistoryDialog(QDialog):
    """Persistent Pairing History with live Pending Approvals, Reconnect, Unpair, Delete, Block, and Unblock controls."""

    def __init__(self, pairing: Any, parent: QWidget | None = None, on_reconnect: Any = None) -> None:
        super().__init__(parent)
        self.pairing = pairing
        self._on_reconnect = on_reconnect
        self.setWindowTitle("Device Connections & Pairing History — Mediazz Hub")
        self.resize(740, 560)
        self.setStyleSheet(_DIALOG_STYLE)

        layout = QVBoxLayout(self)

        # --- Live Pending Pairing Approvals section ---
        pend_hdr = QLabel("Pending Pairing Requests (Approve or Reject):")
        pend_hdr.setStyleSheet("color: #FBBF24; font-size: 13px; font-weight: 700;")
        layout.addWidget(pend_hdr)

        self.pending_list = QListWidget()
        self.pending_list.setMaximumHeight(120)
        self.pending_list.setStyleSheet(
            "QListWidget { background: #1A1812; color: #FEF3C7; border: 1px solid rgba(251,191,36,0.35); border-radius: 10px; padding: 6px; }"
            "QListWidget::item { padding: 6px; border-bottom: 1px solid rgba(251,191,36,0.12); }"
            "QListWidget::item:selected { background: #B45309; color: #FFFFFF; border-radius: 6px; }"
        )
        layout.addWidget(self.pending_list)

        pend_row = QHBoxLayout()
        allow_once_btn = QPushButton("Allow Once (24h)")
        allow_once_btn.setStyleSheet("background: #2563EB; color: #FFFFFF; border-radius: 8px; padding: 7px 14px; font-weight: 700;")
        allow_once_btn.clicked.connect(lambda: self._approve_pending(mode="allow_once"))
        keep_conn_btn = QPushButton("Keep Connected")
        keep_conn_btn.setStyleSheet("background: #059669; color: #FFFFFF; border-radius: 8px; padding: 7px 14px; font-weight: 700;")
        keep_conn_btn.clicked.connect(lambda: self._approve_pending(mode="keep_connected"))
        reject_btn = QPushButton("Reject")
        reject_btn.setStyleSheet("background: #DC2626; color: #FFFFFF; border-radius: 8px; padding: 7px 14px; font-weight: 700;")
        reject_btn.clicked.connect(self._reject_pending)
        self.approval_status_lbl = QLabel("")
        self.approval_status_lbl.setStyleSheet("color: #94A3B8; font-size: 12px;")
        pend_row.addWidget(allow_once_btn)
        pend_row.addWidget(keep_conn_btn)
        pend_row.addWidget(reject_btn)
        pend_row.addWidget(self.approval_status_lbl, 1)
        layout.addLayout(pend_row)

        hdr = QLabel("Always-Paired Devices & Previous Pairing History (Persists Across Updates):")
        hdr.setStyleSheet("color: #F8FAFC; font-size: 13px; font-weight: 600; margin-top: 8px;")
        layout.addWidget(hdr)
        self.list_widget = QListWidget()
        self.list_widget.setStyleSheet(
            "QListWidget { background: #141418; color: #F8FAFC; border: 1px solid rgba(255,255,255,0.14); border-radius: 10px; padding: 6px; }"
            "QListWidget::item { padding: 8px; border-bottom: 1px solid rgba(255,255,255,0.06); }"
            "QListWidget::item:selected { background: #2563EB; color: #FFFFFF; border-radius: 6px; }"
        )
        layout.addWidget(self.list_widget, 1)

        row = QHBoxLayout()
        reconnect_btn = QPushButton("Always Connected")
        reconnect_btn.setStyleSheet("background: #059669; color: #FFFFFF; border-radius: 8px; padding: 7px 14px; font-weight: 700;")
        reconnect_btn.clicked.connect(self._reconnect)
        unpair_btn = QPushButton("Remove Access")
        unpair_btn.clicked.connect(self._unpair)
        delete_btn = QPushButton("Delete")
        delete_btn.setStyleSheet("background: #DC2626; color: #FFFFFF; border-radius: 8px; padding: 7px 14px; font-weight: 700;")
        delete_btn.clicked.connect(self._delete)
        block_btn = QPushButton("Block")
        block_btn.clicked.connect(self._block)
        unblock_btn = QPushButton("Unblock")
        unblock_btn.clicked.connect(self._unblock)
        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self._refresh)
        for b in (reconnect_btn, unpair_btn, delete_btn, block_btn, unblock_btn, ref_btn):
            row.addWidget(b)
        layout.addLayout(row)

        self._pending_ids: list[str] = []
        self._refresh()
        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._refresh_pending)
        self._poll_timer.start(2000)

    def _refresh_pending(self) -> None:
        selected = self._selected_pending_id()
        self.pending_list.clear()
        self._pending_ids = []
        pending = (
            self.pairing.list_pending_requests()
            if self.pairing is not None and hasattr(self.pairing, "list_pending_requests")
            else []
        )
        restore_row = -1
        for idx, p in enumerate(pending):
            did = str(p.get("device_id") or "")
            masked = str(p.get("masked_device_id") or did)
            name = str(p.get("device_name") or did)
            req_at = str(p.get("requested_at") or "")[:19]
            self._pending_ids.append(did)
            self.pending_list.addItem(f"[AWAITING APPROVAL] {name} ({masked}) | Requested: {req_at}")
            if selected and did == selected:
                restore_row = idx
        if not pending:
            self.pending_list.addItem("No pending pairing requests.")
        elif restore_row >= 0:
            self.pending_list.setCurrentRow(restore_row)

    def _selected_pending_id(self) -> str | None:
        row = self.pending_list.currentRow()
        if row < 0 or row >= len(self._pending_ids):
            return None
        return self._pending_ids[row]

    def _approve_pending(self, mode: str = "keep_connected") -> None:
        did = self._selected_pending_id()
        if not did or self.pairing is None:
            self.approval_status_lbl.setText("Select a pending device first.")
            return
        ttl_days = 1 if mode == "allow_once" else 3650
        tok = self.pairing.confirm_pairing(did, approved=True, credential_ttl_days=ttl_days)
        if tok:
            msg = "Allowed once (24h session)." if mode == "allow_once" else "Approved! Device set to Keep Connected."
            self.approval_status_lbl.setText(msg)
            self.approval_status_lbl.setStyleSheet("color: #34D399; font-size: 12px; font-weight: 600;")
        else:
            self.approval_status_lbl.setText("Request expired, already processed, or blocked.")
            self.approval_status_lbl.setStyleSheet("color: #F87171; font-size: 12px;")
        self._refresh()

    def _reject_pending(self) -> None:
        did = self._selected_pending_id()
        if not did or self.pairing is None:
            self.approval_status_lbl.setText("Select a pending device first.")
            return
        self.pairing.confirm_pairing(did, approved=False)
        self.approval_status_lbl.setText("Pairing request rejected.")
        self.approval_status_lbl.setStyleSheet("color: #F87171; font-size: 12px; font-weight: 600;")
        self._refresh()

    def _refresh(self) -> None:
        self._refresh_pending()
        self.list_widget.clear()
        self._ids: list[str] = []
        items = self.pairing.list_history() if self.pairing is not None else []
        for it in items:
            did = str(it.get("device_id") or "")
            self._ids.append(did)
            st = str(it.get("status") or "paired").upper()
            loc = str(it.get("location") or "")
            seen = str(it.get("last_seen") or it.get("paired_at") or "")[:19]
            self.list_widget.addItem(f"[{st}] {it.get('device_name', did)} ({did}) | {loc} | {seen}")
        if not items:
            self.list_widget.addItem("No pairing history recorded yet.")

    def _selected_id(self) -> str | None:
        row = self.list_widget.currentRow()
        if row < 0 or row >= len(self._ids):
            return None
        return self._ids[row]

    def _reconnect(self) -> None:
        did = self._selected_id()
        if did and self.pairing:
            self.pairing.unblock_device(did)
            if self._on_reconnect is not None:
                self._on_reconnect(did)
            self._refresh()

    def _unpair(self) -> None:
        did = self._selected_id()
        if did and self.pairing:
            self.pairing.unpair_device(did)
            self._refresh()

    def _delete(self) -> None:
        did = self._selected_id()
        if did and self.pairing and hasattr(self.pairing, "delete_history"):
            self.pairing.delete_history(did)
            self._refresh()

    def _block(self) -> None:
        did = self._selected_id()
        if did and self.pairing:
            self.pairing.block_device(did)
            self._refresh()

    def _unblock(self) -> None:
        did = self._selected_id()
        if did and self.pairing:
            self.pairing.unblock_device(did)
            self._refresh()
