"""Agent Center View & Task Monitoring Center View for MH Assistant."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .figma_theme import get_short_agent_name


class AgentCenterView(QWidget):
    """Displays all registered specialist agents, live capabilities, measured metrics & detail inspector."""

    def __init__(self, agent_registry: Any = None, db: Any = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._registry = agent_registry
        self._db = db

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        hdr_row = QHBoxLayout()
        title = QLabel("Agent Center — Modular Specialists")
        title.setObjectName("TitleLabel")
        self._refresh_btn = QPushButton("↻ Refresh")
        self._refresh_btn.setObjectName("SecondaryBtn")
        self._refresh_btn.clicked.connect(self.refresh)
        hdr_row.addWidget(title, 1)
        hdr_row.addWidget(self._refresh_btn)
        root.addLayout(hdr_row)

        body = QHBoxLayout()
        body.setSpacing(14)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._grid_host = QWidget()
        self._grid = QGridLayout(self._grid_host)
        self._grid.setSpacing(10)
        self._scroll.setWidget(self._grid_host)
        body.addWidget(self._scroll, 3)

        self._detail_card = QFrame(self)
        self._detail_card.setObjectName("MhCard")
        dl = QVBoxLayout(self._detail_card)
        dl.setContentsMargins(14, 14, 14, 14)
        dl.setSpacing(8)
        self._detail_title = QLabel("Select an Agent")
        self._detail_title.setStyleSheet("font-size: 15px; font-weight: 700; color: #F3F4F6;")
        self._detail_body = QTextEdit()
        self._detail_body.setReadOnly(True)
        self._detail_body.setObjectName("LogBox")
        dl.addWidget(self._detail_title)
        dl.addWidget(self._detail_body, 1)
        body.addWidget(self._detail_card, 2)

        root.addLayout(body, 1)
        self.refresh()

    def set_backend(self, agent_registry: Any, db: Any = None) -> None:
        self._registry = agent_registry
        if db is not None:
            self._db = db
        self.refresh()

    def refresh(self) -> None:
        while self._grid.count():
            it = self._grid.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()

        perf_map: dict[str, dict[str, Any]] = {}
        if self._db is not None and hasattr(self._db, "list_agent_performance"):
            try:
                for p in self._db.list_agent_performance():
                    perf_map[str(p["agent_id"])] = p
            except Exception:
                pass

        agents = self._registry.list_agents() if (self._registry is not None and hasattr(self._registry, "list_agents")) else []
        for idx, ag in enumerate(agents):
            aid = str(ag.get("agent_id") or "")
            card = QFrame(self._grid_host)
            card.setObjectName("MhCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 10, 12, 10)
            cl.setSpacing(5)

            short_name = get_short_agent_name(aid, str(ag.get("agent_name") or aid))
            name_lbl = QLabel(f"🤖 {short_name}")
            name_lbl.setStyleSheet("font-weight: 700; font-size: 13px; color: #F3F4F6;")
            desc_lbl = QLabel(str(ag.get("description") or ""))
            desc_lbl.setWordWrap(True)
            desc_lbl.setStyleSheet("color: #9CA3AF; font-size: 11px;")

            pinfo = perf_map.get(aid)
            if pinfo and int(pinfo.get("runs") or 0) > 0:
                runs = int(pinfo["runs"])
                succ = int(pinfo["successes"])
                rate = round((succ / runs) * 100, 1)
                stat_txt = f"Status: {'Online' if ag.get('availability') else 'Unavailable'}  •  Measured: {succ}/{runs} ({rate}%)"
            else:
                stat_txt = f"Status: {'Online' if ag.get('availability') else 'Unavailable'}  •  Runs: 0 (No measured runs yet)"
            stat_lbl = QLabel(stat_txt)
            stat_lbl.setStyleSheet("color: #93C5FD; font-size: 10px; font-weight: 600;")

            btn = QPushButton("Inspect Agent")
            btn.setObjectName("SecondaryBtn")
            btn.clicked.connect(lambda _=False, a=ag, p=pinfo: self._show_detail(a, p))

            cl.addWidget(name_lbl)
            cl.addWidget(desc_lbl)
            cl.addWidget(stat_lbl)
            cl.addWidget(btn)
            self._grid.addWidget(card, idx // 2, idx % 2)

    def _show_detail(self, ag: dict[str, Any], perf: dict[str, Any] | None) -> None:
        self._detail_title.setText(str(ag.get("agent_name") or ag.get("agent_id")))
        lines = [
            f"Agent ID: {ag.get('agent_id')}",
            f"Version: {ag.get('version', '1.0.0')}",
            f"Health: {ag.get('health_status', 'healthy')} (Available: {ag.get('availability', True)})",
            "",
            f"Description:\n{ag.get('description', '')}",
            "",
            "Capabilities:",
            *[f"  - {c}" for c in (ag.get("capabilities") or [])],
            "",
            "Allowed Tools:",
            *[f"  - {t}" for t in (ag.get("allowed_permissions") or [])],
            "",
        ]
        if perf and int(perf.get("runs") or 0) > 0:
            lines.append(
                f"Measured Performance: {perf.get('successes', 0)}/{perf.get('runs', 0)} passed | Avg {perf.get('avg_duration_ms', 0)} ms"
            )
            if perf.get("last_error"):
                lines.append(f"Last Error: {perf['last_error']}")
        else:
            lines.append("Measured Performance: No completed runs recorded yet.")
        self._detail_body.setPlainText("\n".join(lines))


class TaskMonitorView(QWidget):
    """Tasks & Activity monitoring center with real Cancel, Retry, View Output & Open Folder actions."""

    def __init__(
        self,
        db: Any = None,
        *,
        on_retry_command: Callable[[str], None] | None = None,
        on_cancel_task: Callable[[str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._db = db
        self._on_retry = on_retry_command
        self._on_cancel = on_cancel_task
        self._selected_task: dict[str, Any] | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("Tasks & Activity Monitor")
        title.setObjectName("TitleLabel")
        ref_btn = QPushButton("↻ Refresh")
        ref_btn.setObjectName("SecondaryBtn")
        ref_btn.clicked.connect(self.refresh)
        hdr.addWidget(title, 1)
        hdr.addWidget(ref_btn)
        root.addLayout(hdr)

        split = QHBoxLayout()
        split.setSpacing(12)
        self._list = QListWidget()
        self._list.itemClicked.connect(self._on_item_clicked)
        split.addWidget(self._list, 2)

        det = QFrame()
        det.setObjectName("MhCard")
        dl = QVBoxLayout(det)
        dl.setContentsMargins(12, 12, 12, 12)
        dl.setSpacing(8)
        self._det_box = QTextEdit()
        self._det_box.setReadOnly(True)
        self._det_box.setObjectName("LogBox")
        dl.addWidget(self._det_box, 1)

        btn_row = QHBoxLayout()
        self._view_btn = QPushButton("View Output")
        self._view_btn.setObjectName("SecondaryBtn")
        self._view_btn.clicked.connect(self._open_first_file)
        self._folder_btn = QPushButton("Open Folder")
        self._folder_btn.setObjectName("SecondaryBtn")
        self._folder_btn.clicked.connect(self._open_first_folder)
        self._retry_btn = QPushButton("Retry")
        self._retry_btn.setObjectName("PrimaryBtn")
        self._retry_btn.clicked.connect(self._retry_selected)
        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setObjectName("DangerBtn")
        self._cancel_btn.clicked.connect(self._cancel_selected)
        btn_row.addWidget(self._view_btn)
        btn_row.addWidget(self._folder_btn)
        btn_row.addWidget(self._retry_btn)
        btn_row.addWidget(self._cancel_btn)
        dl.addLayout(btn_row)
        split.addWidget(det, 3)

        root.addLayout(split, 1)
        self.refresh()

    def set_db(self, db: Any) -> None:
        self._db = db
        self.refresh()

    def refresh(self) -> None:
        self._list.clear()
        if self._db is None or not hasattr(self._db, "list_chat_task_details"):
            return
        rows = self._db.list_chat_task_details(chat_id="", limit=60)
        for r in rows:
            st = str(r.get("status") or "pending").upper()
            cmd = str(r.get("command") or "").replace("\n", " ")[:70]
            it = QListWidgetItem(f"[{st}] {cmd}")
            it.setData(Qt.ItemDataRole.UserRole, r)
            self._list.addItem(it)

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        r = item.data(Qt.ItemDataRole.UserRole) or {}
        self._selected_task = r
        lines = [
            f"Task ID: {r.get('task_id')}",
            f"Chat ID: {r.get('chat_id')}",
            f"Status: {r.get('status')}",
            f"Command:\n{r.get('command')}",
            "",
            f"Summary: {r.get('summary')}",
            f"Files Affected: {r.get('files_affected', [])}",
            f"Errors: {r.get('errors', [])}",
            f"Verification: {r.get('verification', {})}",
        ]
        self._det_box.setPlainText("\n".join(lines))

    def _open_first_file(self) -> None:
        if not self._selected_task:
            return
        for fp in self._selected_task.get("files_affected") or []:
            p = Path(str(fp))
            if p.exists() and p.is_file():
                os.startfile(str(p))  # noqa: S606
                return

    def _open_first_folder(self) -> None:
        if not self._selected_task:
            return
        for fp in self._selected_task.get("files_affected") or []:
            p = Path(str(fp))
            target = p if p.is_dir() else p.parent
            if target.exists():
                subprocess.Popen(["explorer", str(target)], shell=False)  # noqa: S603
                return

    def _retry_selected(self) -> None:
        if self._selected_task and callable(self._on_retry):
            cmd = str(self._selected_task.get("command") or "").strip()
            if cmd:
                self._on_retry(cmd)

    def _cancel_selected(self) -> None:
        if self._selected_task and callable(self._on_cancel):
            tid = str(self._selected_task.get("task_id") or "").strip()
            if tid:
                self._on_cancel(tid)
