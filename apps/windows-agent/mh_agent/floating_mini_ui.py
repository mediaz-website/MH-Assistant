"""Always-on Floating Mini Assistant, AgentSelectorWidget & WindowPositionManager."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .figma_theme import get_short_agent_name
from .robot_widget import Robot3DWidget


def default_mini_prefs_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant"
    base.mkdir(parents=True, exist_ok=True)
    return base / "mini_assistant_prefs.json"


class WindowPositionManager:
    """Persists & clamps Mini Assistant geometry, opacity, startup & context preferences across monitors."""

    DEFAULTS: dict[str, Any] = {
        "enabled_on_startup": True,
        "collapsed": True,
        "x": -1,
        "y": -1,
        "width": 390,
        "height": 470,
        "opacity": 0.97,
        "global_shortcut": "Ctrl+Alt+M",
        "auto_minimize": False,
        "use_current_screen": False,
        "default_agent": "auto",
    }

    def __init__(self, prefs_path: Path | None = None) -> None:
        self.prefs_path = prefs_path or default_mini_prefs_path()
        self.data: dict[str, Any] = dict(self.DEFAULTS)
        self.load()

    def load(self) -> dict[str, Any]:
        if self.prefs_path.exists():
            try:
                loaded = json.loads(self.prefs_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self.data.update(loaded)
            except Exception:
                pass
        return dict(self.data)

    def save(self) -> None:
        try:
            self.prefs_path.parent.mkdir(parents=True, exist_ok=True)
            self.prefs_path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        except Exception:
            pass

    @staticmethod
    def clamp_to_work_area(x: int, y: int, w: int, h: int) -> QRect:
        screen = QGuiApplication.screenAt(QPoint(max(0, x), max(0, y))) or QGuiApplication.primaryScreen()
        if screen is None:
            return QRect(max(0, x), max(0, y), w, h)
        avail = screen.availableGeometry()
        cw = max(140, min(w, avail.width() - 16))
        ch = max(44, min(h, avail.height() - 16))
        if x < avail.left() or y < avail.top():
            cx = avail.right() - cw - 20
            cy = avail.bottom() - ch - 24
        else:
            cx = max(avail.left(), min(x, avail.right() - cw))
            cy = max(avail.top(), min(y, avail.bottom() - ch))
        return QRect(cx, cy, cw, ch)


class AgentSelectorWidget(QComboBox):
    """Shared Agent Selector populated from the real backend AgentRegistry."""

    def __init__(self, agent_registry: Any = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._registry = agent_registry
        self.setMinimumWidth(195)
        self.setToolTip("Select Agentic AI Manager (Auto) or a specific Specialist Agent")
        self.setStyleSheet(
            "QComboBox { background: #151A24; color: #F3F4F6; border: 1px solid rgba(96,165,250,0.35); "
            "border-radius: 8px; padding: 4px 10px; font-size: 11px; font-weight: 600; }"
            "QComboBox:hover { border-color: #60A5FA; }"
            "QComboBox QAbstractItemView { background: #10131A; color: #F3F4F6; border: 1px solid #3B82F6; selection-background-color: #1D4ED8; }"
        )
        self.refresh_agents(agent_registry)

    def refresh_agents(self, agent_registry: Any = None) -> None:
        if agent_registry is not None:
            self._registry = agent_registry
        prev = self.currentData() or "auto"
        self.blockSignals(True)
        self.clear()
        self.addItem("🤖 Agentic AI Manager (Auto)", "auto")
        self.setItemData(0, "Understands objective, plans, delegates & verifies across specialists.", Qt.ItemDataRole.ToolTipRole)

        if self._registry is not None and hasattr(self._registry, "list_agents"):
            for idx, ag in enumerate(self._registry.list_agents(), start=1):
                aid = str(ag.get("agent_id") or "")
                raw_name = str(ag.get("agent_name") or aid)
                name = get_short_agent_name(aid, raw_name)
                avail = bool(ag.get("availability", True))
                caps = ", ".join(ag.get("capabilities") or [])
                label = f"● {name}" if avail else f"○ {name} (Unavailable)"
                self.addItem(label, aid)
                tip = f"{ag.get('description', '')}\nCapabilities: {caps}"
                self.setItemData(idx, tip.strip(), Qt.ItemDataRole.ToolTipRole)
                if not avail:
                    model_idx = self.model().index(idx, 0)
                    item = self.model().itemFromIndex(model_idx) if hasattr(self.model(), "itemFromIndex") else None
                    if item is not None:
                        item.setEnabled(False)
        else:
            fallback_agents = [
                ("BrowserResearchAgent", "Browser"),
                ("ComputerOperatorAgent", "Operator"),
                ("FilesDocumentsAgent", "Files & Docs"),
                ("DataExcelAgent", "Data & Excel"),
                ("MediaAgent", "Media"),
                ("CodingAgent", "Coding"),
                ("SystemAgent", "System"),
                ("KnowledgeManagementAgent", "Knowledge"),
                ("QAAgent", "QA Check"),
                ("RecoveryAgent", "Recovery"),
                ("APIIntegrationAgent", "API Tools"),
                ("ScreenObserverAgent", "Observer"),
            ]
            for aid, label in fallback_agents:
                self.addItem(f"● {label}", aid)

        pos = self.findData(prev)
        self.setCurrentIndex(pos if pos >= 0 else 0)
        self.blockSignals(False)

    def selected_agent_id(self) -> str:
        return str(self.currentData() or "auto")

    def set_selected_agent_id(self, agent_id: str) -> None:
        pos = self.findData(agent_id or "auto")
        if pos >= 0 and pos != self.currentIndex():
            self.blockSignals(True)
            self.setCurrentIndex(pos)
            self.blockSignals(False)


class FloatingMiniAssistant(QWidget):
    """Always-on-top frameless Mini Assistant synchronized with Main Chat & AgentRegistry."""

    command_submitted = Signal(str, str, str, bool)  # text, agent_id, attachment_path, use_screen
    agent_changed = Signal(str)
    expand_main_requested = Signal()
    mic_requested = Signal()
    visibility_changed = Signal(bool)
    theme_cycle_requested = Signal()
    observer_toggled = Signal(bool)

    def __init__(
        self,
        *,
        agent_registry: Any = None,
        pos_manager: WindowPositionManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.pos_manager = pos_manager or WindowPositionManager()
        self._drag_offset: QPoint | None = None
        self._collapsed = bool(self.pos_manager.data.get("collapsed", True))
        self._attachment_path: str = ""

        self.setObjectName("FloatingMiniRoot")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setStyleSheet("QWidget#FloatingMiniRoot { background: transparent; border: none; }")
        self.setWindowOpacity(float(self.pos_manager.data.get("opacity", 0.97)))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # --- COLLAPSED: ONLY 3D ROBOT (transparent, zero white border) ---
        self._pill = QFrame(self)
        self._pill.setStyleSheet("QFrame { background: transparent; border: none; }")
        pill_l = QHBoxLayout(self._pill)
        pill_l.setContentsMargins(2, 2, 2, 2)
        pill_l.setSpacing(0)
        self._pill_robot = Robot3DWidget(compact=True, mini=True, parent=self._pill)
        self._pill_robot.setFixedSize(60, 60)
        self._pill_robot.clicked.connect(lambda: self.set_collapsed(False))
        self._pill_robot.double_clicked.connect(self.theme_cycle_requested.emit)
        self._pill_dot = QLabel("●", self._pill)
        self._pill_dot.hide()
        self._pill_lbl = QLabel("MH AI", self._pill)
        self._pill_lbl.hide()
        self._pill_open_btn = QPushButton("▲", self._pill)
        self._pill_open_btn.hide()
        pill_l.addWidget(self._pill_robot)
        outer.addWidget(self._pill)

        # --- EXPANDED PANEL ---
        self._panel = QFrame(self)
        self._panel.setStyleSheet(
            "QFrame { background: #0D1119; border: 1px solid rgba(59,130,246,0.45); border-radius: 14px; }"
        )
        pv = QVBoxLayout(self._panel)
        pv.setContentsMargins(10, 8, 10, 8)
        pv.setSpacing(6)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self._hdr_robot = Robot3DWidget(compact=True, mini=True, parent=self._panel)
        self._hdr_robot.setFixedSize(32, 32)
        self._hdr_robot.double_clicked.connect(self.theme_cycle_requested.emit)
        self._hdr_title = QLabel("MH Assistant")
        self._hdr_title.setStyleSheet("color: #F3F4F6; font-weight: 700; font-size: 12px; border: none;")
        self._status_badge = QLabel("Ready")
        self._status_badge.setStyleSheet(
            "background: rgba(16,185,129,0.16); color: #6EE7B7; border: 1px solid rgba(16,185,129,0.4); "
            "border-radius: 8px; padding: 2px 7px; font-size: 10px; font-weight: 700;"
        )
        hdr.addWidget(self._hdr_robot)
        hdr.addWidget(self._hdr_title)
        hdr.addWidget(self._status_badge)
        hdr.addStretch(1)

        for txt, tip, cb in (
            ("⤢", "Expand to Main App", self.expand_main_requested.emit),
            ("—", "Minimize to floating icon", lambda: self.set_collapsed(True)),
            ("✕", "Hide Mini Assistant", self.hide_mini),
        ):
            b = QPushButton(txt)
            b.setFixedSize(24, 24)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton { background: #1A2130; color: #CBD5E1; border: 1px solid rgba(255,255,255,0.12); border-radius: 6px; font-weight: 700; font-size: 11px; }"
                "QPushButton:hover { border-color: #60A5FA; color: #FFF; }"
            )
            b.clicked.connect(cb)
            hdr.addWidget(b)
        pv.addLayout(hdr)

        # Agent Selector + Screen Context Opt-In
        ag_row = QHBoxLayout()
        ag_row.setSpacing(6)
        self.agent_selector = AgentSelectorWidget(agent_registry, self)
        self.agent_selector.currentIndexChanged.connect(lambda: self.agent_changed.emit(self.agent_selector.selected_agent_id()))
        self.screen_ctx_chk = QCheckBox("Use Screen")
        self.screen_ctx_chk.setChecked(bool(self.pos_manager.data.get("use_current_screen", False)))
        self.screen_ctx_chk.setToolTip("Optional: Share active window/screen context only when checked.")
        self.screen_ctx_chk.setStyleSheet("color: #9CA3AF; font-size: 10px; border: none;")
        self.screen_ctx_chk.toggled.connect(self._on_screen_chk_toggled)
        ag_row.addWidget(self.agent_selector, 1)
        ag_row.addWidget(self.screen_ctx_chk)
        pv.addLayout(ag_row)

        # Screen Observer Permission & Live Status Bar (OFF by default)
        obs_row = QHBoxLayout()
        obs_row.setSpacing(6)
        self.observer_chk = QCheckBox("👁 Observer")
        self.observer_chk.setChecked(False)
        self.observer_chk.setToolTip(
            "Explicit permission toggle: Allow ScreenObserverAgent to observe active window & errors "
            "(read-only; no screenshots saved to disk; secure/UAC screens blocked)."
        )
        self.observer_chk.setStyleSheet("color: #93C5FD; font-size: 10px; font-weight: 700; border: none;")
        self.observer_chk.toggled.connect(self.observer_toggled.emit)
        self._observer_status_lbl = QLabel("Permission: OFF")
        self._observer_status_lbl.setStyleSheet(
            "background: rgba(148,163,184,0.14); color: #94A3B8; border-radius: 6px; "
            "padding: 2px 6px; font-size: 10px; font-weight: 600; border: none;"
        )
        self._observer_app_lbl = QLabel("Active: —")
        self._observer_app_lbl.setStyleSheet("color: #64748B; font-size: 10px; border: none;")
        obs_row.addWidget(self.observer_chk)
        obs_row.addWidget(self._observer_status_lbl)
        obs_row.addWidget(self._observer_app_lbl, 1)
        pv.addLayout(obs_row)

        # Live Progress Banner
        self._live_lbl = QLabel("Idle — Ready for command")
        self._live_lbl.setWordWrap(True)
        self._live_lbl.setStyleSheet(
            "background: #131924; color: #93C5FD; border: 1px solid rgba(59,130,246,0.22); "
            "border-radius: 8px; padding: 5px 8px; font-size: 11px;"
        )
        pv.addWidget(self._live_lbl)

        # Synchronized Chat Feed
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea { border: 1px solid rgba(255,255,255,0.06); border-radius: 8px; background: #090C12; }")
        self._feed = QWidget()
        self._feed_l = QVBoxLayout(self._feed)
        self._feed_l.setContentsMargins(6, 6, 6, 6)
        self._feed_l.setSpacing(6)
        self._feed_l.addStretch(1)
        self._scroll.setWidget(self._feed)
        pv.addWidget(self._scroll, 1)

        # Attachment badge
        self._attach_lbl = QLabel("")
        self._attach_lbl.setStyleSheet("color: #FCD34D; font-size: 10px; border: none;")
        self._attach_lbl.hide()
        pv.addWidget(self._attach_lbl)

        # Input bar + Resize grip
        inp_row = QHBoxLayout()
        inp_row.setSpacing(5)
        self.input_box = QLineEdit()
        self.input_box.setPlaceholderText("Apna command likhein...")
        self.input_box.setStyleSheet(
            "QLineEdit { background: #141A24; color: #F3F4F6; border: 1px solid rgba(255,255,255,0.12); border-radius: 8px; padding: 6px 8px; font-size: 12px; }"
            "QLineEdit:focus { border-color: #3B82F6; }"
        )
        self.input_box.returnPressed.connect(self._emit_send)

        self.mic_btn = QPushButton("🎤")
        self.mic_btn.setFixedSize(30, 30)
        self.mic_btn.setToolTip("Voice Input")
        self.mic_btn.setStyleSheet("QPushButton { background: #1C2331; color: #E5E7EB; border: 1px solid rgba(255,255,255,0.14); border-bottom: 2px solid #0B0E14; border-radius: 8px; }")
        self.mic_btn.clicked.connect(self.mic_requested.emit)

        self.attach_btn = QPushButton("📎")
        self.attach_btn.setFixedSize(30, 30)
        self.attach_btn.setToolTip("Attach image or document")
        self.attach_btn.setStyleSheet("QPushButton { background: #1C2331; color: #E5E7EB; border: 1px solid rgba(255,255,255,0.14); border-bottom: 2px solid #0B0E14; border-radius: 8px; }")
        self.attach_btn.clicked.connect(self._pick_attachment)

        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("PrimaryBtn")
        self.send_btn.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #3B82F6, stop:1 #2563EB); color: #FFF; "
            "border: 1px solid #60A5FA; border-bottom: 3px solid #1E40AF; border-radius: 8px; padding: 5px 12px; font-weight: 700; font-size: 11px; }"
            "QPushButton:pressed { padding-top: 7px; border-bottom-width: 1px; }"
        )
        self.send_btn.clicked.connect(self._emit_send)

        inp_row.addWidget(self.input_box, 1)
        inp_row.addWidget(self.mic_btn)
        inp_row.addWidget(self.attach_btn)
        inp_row.addWidget(self.send_btn)
        inp_row.addWidget(QSizeGrip(self))
        pv.addLayout(inp_row)

        outer.addWidget(self._panel)
        self.set_collapsed(self._collapsed, save=False)

    def _on_screen_chk_toggled(self, checked: bool) -> None:
        self.pos_manager.data["use_current_screen"] = bool(checked)
        self.pos_manager.save()

    def _pick_attachment(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self,
            "Attach File or Screenshot",
            "",
            "All Supported (*.png *.jpg *.jpeg *.pdf *.docx *.xlsx *.txt *.csv);;All Files (*.*)",
        )
        if fp:
            self._attachment_path = fp
            self._attach_lbl.setText(f"Attached: {Path(fp).name}")
            self._attach_lbl.show()

    def _emit_send(self) -> None:
        txt = self.input_box.text().strip()
        if not txt and not self._attachment_path:
            return
        self.input_box.clear()
        att = self._attachment_path
        self._attachment_path = ""
        self._attach_lbl.hide()
        self.command_submitted.emit(
            txt,
            self.agent_selector.selected_agent_id(),
            att,
            self.screen_ctx_chk.isChecked(),
        )

    def add_message(self, role: str, text: str) -> None:
        lbl = QLabel(text)
        lbl.setTextFormat(Qt.TextFormat.PlainText)
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        max_w = max(220, self._scroll.viewport().width() - 28) if self._scroll.viewport().width() > 60 else 300
        lbl.setMaximumWidth(max_w)
        is_user = role == "user"
        is_light = getattr(self, "_theme_id", "dark") == "light"
        fg = "#FFFFFF" if is_user else ("#0F172A" if is_light else "#F8FAFC")
        bg = "#1D4ED8" if is_user else ("#E2E8F0" if is_light else "#182132")
        bd = "rgba(96,165,250,0.45)" if is_user else ("rgba(15,23,42,0.16)" if is_light else "rgba(56,189,248,0.24)")
        lbl.setStyleSheet(
            f"QLabel {{ background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
            "border-radius: 10px; padding: 8px 10px; font-size: 12px; }}"
        )
        lbl.adjustSize()
        self._feed_l.insertWidget(
            self._feed_l.count() - 1,
            lbl,
            0,
            Qt.AlignmentFlag.AlignRight if is_user else Qt.AlignmentFlag.AlignLeft,
        )
        sb = self._scroll.verticalScrollBar()
        sb.setValue(sb.maximum())

    def apply_theme(self, theme_id: str) -> None:
        """Synchronize mini assistant colors with the active desktop theme."""
        tid = str(theme_id or "dark").strip().lower()
        self._theme_id = tid
        palette = {
            "dark": ("#111622", "#1B2436", "#0D1119", "#F3F4F6", "#3B82F6", "#090C12"),
            "black": ("#050608", "#0D111A", "#040507", "#F8FAFC", "#38BDF8", "#000000"),
            "light": ("#FFFFFF", "#E2E8F0", "#F8FAFC", "#0F172A", "#2563EB", "#FFFFFF"),
            "midnight": ("#111836", "#1D264D", "#0D1229", "#EEF2FF", "#818CF8", "#090D1F"),
            "emerald": ("#0A1A15", "#122922", "#091713", "#ECFDF5", "#10B981", "#06110E"),
        }.get(tid, ("#111622", "#1B2436", "#0D1119", "#F3F4F6", "#3B82F6", "#090C12"))
        p0, p1, panel_bg, fg, accent, feed_bg = palette
        self._pill.setStyleSheet("QFrame { background: transparent; border: none; }")
        self._panel.setStyleSheet(f"QFrame {{ background: {panel_bg}; border: 1px solid {accent}; border-radius: 14px; }}")
        self._hdr_title.setStyleSheet(f"color: {fg}; font-weight: 700; font-size: 12px; border: none;")
        self._scroll.setStyleSheet(f"QScrollArea {{ border: 1px solid rgba(128,128,128,0.18); border-radius: 8px; background: {feed_bg}; }}")

    def clear_messages(self) -> None:
        while self._feed_l.count() > 1:
            item = self._feed_l.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def update_live_status(self, stage: str, message: str) -> None:
        st_low = (stage or "").lower()
        self._live_lbl.setText(message or stage or "Working...")
        self._status_badge.setText(stage.title()[:18] if stage else "Ready")
        if st_low in {"failed", "blocked"}:
            self._pill_dot.setStyleSheet("color: #EF4444; font-size: 10px; border: none; background: transparent;")
            self._pill_robot.set_state("error")
            self._hdr_robot.set_state("error")
        elif st_low in {"executing", "planning", "understanding", "researching", "verifying"}:
            self._pill_dot.setStyleSheet("color: #38BDF8; font-size: 10px; border: none; background: transparent;")
            self._pill_robot.set_state("thinking")
            self._hdr_robot.set_state("thinking")
        else:
            self._pill_dot.setStyleSheet("color: #10B981; font-size: 10px; border: none; background: transparent;")
            self._pill_robot.set_state("idle")
            self._hdr_robot.set_state("idle")

    def update_observer_status(
        self,
        *,
        enabled: bool,
        active_app: str = "",
        state: str = "",
        error_text: str = "",
    ) -> None:
        """Update Screen Observer permission badge, active app & error state in Mini Assistant."""
        if not enabled:
            self._observer_status_lbl.setText("Permission: OFF")
            self._observer_status_lbl.setStyleSheet(
                "background: rgba(148,163,184,0.14); color: #94A3B8; border-radius: 6px; "
                "padding: 2px 6px; font-size: 10px; font-weight: 600; border: none;"
            )
            self._observer_app_lbl.setText("Active: —")
            return

        if state == "secure_blocked":
            self._observer_status_lbl.setText("UAC Blocked")
            self._observer_status_lbl.setStyleSheet(
                "background: rgba(245,158,11,0.18); color: #FCD34D; border-radius: 6px; "
                "padding: 2px 6px; font-size: 10px; font-weight: 700; border: none;"
            )
        elif state == "error_dialog":
            self._observer_status_lbl.setText("Error Detected")
            self._observer_status_lbl.setStyleSheet(
                "background: rgba(239,68,68,0.18); color: #FCA5A5; border-radius: 6px; "
                "padding: 2px 6px; font-size: 10px; font-weight: 700; border: none;"
            )
        else:
            self._observer_status_lbl.setText("● Observing")
            self._observer_status_lbl.setStyleSheet(
                "background: rgba(16,185,129,0.16); color: #6EE7B7; border-radius: 6px; "
                "padding: 2px 6px; font-size: 10px; font-weight: 700; border: none;"
            )
        short_app = (active_app or "Desktop")[:22]
        self._observer_app_lbl.setText(f"Active: {short_app}")
        if error_text:
            self._live_lbl.setText(f"👁 Observer: {error_text}")

    def set_collapsed(self, collapsed: bool, *, save: bool = True) -> None:
        self._collapsed = bool(collapsed)
        self._pill.setVisible(self._collapsed)
        self._panel.setVisible(not self._collapsed)
        if self._collapsed:
            self.setMinimumSize(64, 64)
            self.setMaximumSize(74, 74)
            rect = WindowPositionManager.clamp_to_work_area(
                int(self.pos_manager.data.get("x", -1)),
                int(self.pos_manager.data.get("y", -1)),
                66,
                66,
            )
            self.setGeometry(rect)
        else:
            self.setMinimumSize(340, 380)
            self.setMaximumSize(640, 760)
            w = int(self.pos_manager.data.get("width", 390))
            h = int(self.pos_manager.data.get("height", 470))
            rect = WindowPositionManager.clamp_to_work_area(
                int(self.pos_manager.data.get("x", -1)),
                int(self.pos_manager.data.get("y", -1)),
                w,
                h,
            )
            self.setGeometry(rect)
        if save:
            self.pos_manager.data["collapsed"] = self._collapsed
            self.pos_manager.save()

    def hide_mini(self) -> None:
        self.hide()
        self.visibility_changed.emit(False)

    def show_mini(self) -> None:
        self.show()
        self.raise_()
        self.visibility_changed.emit(True)

    def toggle_visible(self) -> None:
        if self.isVisible():
            self.hide_mini()
        else:
            self.show_mini()

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            target = event.globalPosition().toPoint() - self._drag_offset
            rect = WindowPositionManager.clamp_to_work_area(target.x(), target.y(), self.width(), self.height())
            self.move(rect.topLeft())
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_offset is not None:
            self._drag_offset = None
            self.pos_manager.data["x"] = self.x()
            self.pos_manager.data["y"] = self.y()
            if not self._collapsed:
                self.pos_manager.data["width"] = self.width()
                self.pos_manager.data["height"] = self.height()
            self.pos_manager.save()
