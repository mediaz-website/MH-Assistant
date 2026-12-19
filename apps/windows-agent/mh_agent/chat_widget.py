"""Futuristic Glassmorphism Chat Section Widget for MH Assistant AI Operator."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QMimeData, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


def copy_files_to_clipboard(paths: list[str]) -> bool:
    """Copy existing local file(s) and their paths to the OS clipboard for Ctrl+V pasting."""
    existing = [str(Path(p)) for p in paths if p and Path(p).exists()]
    if not existing:
        return False
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(p) for p in existing])
    mime.setText("\n".join(existing))
    QApplication.clipboard().setMimeData(mime)
    return True


def _infer_task_card(text: str) -> tuple[str, str, str] | None:
    """Detect PC task execution context from AI reply for a compact task status card."""
    low = text.lower()
    if any(k in low for k in ("error", "dikkat", "not found", "failed", "nahi ho paya", "blocked")):
        return ("PC Task Execution", "Needs Attention", "error")
    if any(k in low for k in ("open ho", "opened", "khol ", "launch", "foreground", "creative cloud", "photoshop", "chrome", "notepad")):
        return ("Application Control", "Executed", "success")
    if any(k in low for k in ("folder", "file", "desktop", "downloads", "documents", "created", "deleted", "moved")):
        return ("File & Folder Manager", "Completed", "success")
    if any(k in low for k in ("ram", "cpu", "battery", "chal rah", "status", "windows", "system")):
        return ("Live PC Diagnostics", "Verified", "success")
    if any(k in low for k in ("command", "powershell", "cmd", "script", "executed", "run ")):
        return ("Terminal & Automation", "Completed", "success")
    return None


class _ChatMessageRow(QWidget):
    """Single message row: right-aligned gradient user bubble or left-aligned glass AI card."""

    def __init__(
        self,
        role: str,
        text: str,
        ts: str = "",
        on_speak: Callable[[str], None] | None = None,
        on_regenerate: Callable[[], None] | None = None,
        on_reply: Callable[[str], None] | None = None,
        on_edit: Callable[[str], None] | None = None,
        is_processing: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._text = text
        self._is_user = role == "user"
        self._is_processing = is_processing
        is_user = self._is_user
        stamp = ts or time.strftime("%H:%M")

        outer = QHBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 4)
        outer.setSpacing(10)

        if is_user:
            outer.addStretch(1)

        # Avatar
        avatar = QLabel("You" if is_user else "AI")
        avatar.setFixedSize(30, 30)
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if is_user:
            avatar.setStyleSheet(
                "background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #38BDF8, stop:1 #7C3AED);"
                "color:#FFFFFF; border-radius:15px; font-size:10px; font-weight:800;"
                "border: 1px solid rgba(255,255,255,0.28);"
            )
        else:
            avatar.setStyleSheet(
                "background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #0F172A, stop:1 #1E293B);"
                "color:#38BDF8; border-radius:15px; font-size:10px; font-weight:800;"
                "border: 1px solid rgba(56,189,248,0.55);"
            )

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)

        # Sender + subtle timestamp
        sender_name = "You"
        display_text = text
        if is_user and text.startswith("[Mobile]"):
            sender_name = "You • Mobile"
            display_text = text.removeprefix("[Mobile]").strip()
        elif not is_user:
            sender_name = "MH Assistant"

        meta = QLabel(f"{sender_name}  •  {stamp}")
        meta.setStyleSheet("color: #64748B; font-size: 10px; font-weight: 600;")
        meta.setAlignment(Qt.AlignmentFlag.AlignRight if is_user else Qt.AlignmentFlag.AlignLeft)
        col.addWidget(meta)

        # Bubble / Glass Card — always expands cleanly so ZERO text is ever clipped
        bubble = QFrame()
        self._bubble = bubble
        bubble.setMaximumWidth(640)
        bubble.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.MinimumExpanding)
        bl = QVBoxLayout(bubble)
        bl.setContentsMargins(14, 10, 14, 10)
        bl.setSpacing(8)

        if is_user:
            bubble.setStyleSheet(
                "QFrame {"
                "  background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #0EA5E9, stop:0.55 #3B82F6, stop:1 #7C3AED);"
                "  border: 1px solid rgba(255,255,255,0.22);"
                "  border-top-left-radius: 16px; border-top-right-radius: 16px;"
                "  border-bottom-left-radius: 16px; border-bottom-right-radius: 4px;"
                "}"
            )
        else:
            border_col = "rgba(56,189,248,0.34)" if not is_processing else "rgba(245,158,11,0.45)"
            bubble.setStyleSheet(
                "QFrame {"
                "  background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 rgba(19,27,46,242), stop:1 rgba(13,19,34,242));"
                f"  border: 1px solid {border_col};"
                "  border-top-left-radius: 4px; border-top-right-radius: 16px;"
                "  border-bottom-left-radius: 16px; border-bottom-right-radius: 16px;"
                "}"
            )

        shadow = QGraphicsDropShadowEffect(bubble)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(14, 165, 233, 45) if is_user else QColor(0, 0, 0, 110))
        bubble.setGraphicsEffect(shadow)

        msg_lbl = QLabel(display_text)
        self._msg_lbl = msg_lbl
        msg_font = msg_lbl.font()
        msg_font.setPixelSize(13)
        msg_lbl.setFont(msg_font)
        msg_lbl.setWordWrap(True)
        msg_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        msg_lbl.setStyleSheet(
            "color: #F8FAFC; font-size: 13px; background: transparent; border: none;"
        )
        msg_lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.MinimumExpanding)
        fm = msg_lbl.fontMetrics()
        text_rect = fm.boundingRect(QRect(0, 0, 560, 100000), Qt.TextFlag.TextWordWrap, display_text or " ")
        target_w = min(580, max(48, text_rect.width() + 24))
        msg_lbl.setMinimumWidth(target_w)
        msg_lbl.setMaximumWidth(580)
        msg_lbl.setMinimumHeight(text_rect.height() + 8)
        bl.addWidget(msg_lbl)

        # Optional Task Execution Card inside AI response
        if not is_user and not is_processing:
            task_info = _infer_task_card(display_text)
            if task_info is not None:
                task_title, task_badge, status_kind = task_info
                tcard = QFrame()
                badge_bg, badge_fg, dot_char = {
                    "success": ("rgba(16,185,129,0.16)", "#34D399", "●"),
                    "error": ("rgba(239,68,68,0.16)", "#F87171", "●"),
                    "processing": ("rgba(56,189,248,0.16)", "#38BDF8", "◌"),
                }.get(status_kind, ("rgba(56,189,248,0.16)", "#38BDF8", "●"))
                tcard.setStyleSheet(
                    "QFrame { background: rgba(8,12,22,190); border: 1px solid rgba(148,163,184,0.16); border-radius: 10px; }"
                )
                tl = QHBoxLayout(tcard)
                tl.setContentsMargins(10, 6, 10, 6)
                tl.setSpacing(8)
                t_lbl = QLabel(f"⚡ {task_title}")
                t_lbl.setStyleSheet("color: #CBD5E1; font-size: 11px; font-weight: 600; border: none; background: transparent;")
                tl.addWidget(t_lbl, 1)
                b_lbl = QLabel(f"{dot_char} {task_badge}")
                b_lbl.setStyleSheet(
                    f"background: {badge_bg}; color: {badge_fg}; border-radius: 8px; padding: 2px 8px; font-size: 10px; font-weight: 700; border: none;"
                )
                tl.addWidget(b_lbl)
                bl.addWidget(tcard)

        col.addWidget(bubble, alignment=Qt.AlignmentFlag.AlignRight if is_user else Qt.AlignmentFlag.AlignLeft)

        # Action bar BELOW the message bubble: Copy, Reply, Edit (+ Speak/Regenerate on AI)
        if not is_processing:
            act_row = QHBoxLayout()
            act_row.setContentsMargins(2, 2, 2, 0)
            act_row.setSpacing(6)
            act_style = (
                "QPushButton { background: rgba(148,163,184,0.10); color: #94A3B8; "
                "border: 1px solid rgba(148,163,184,0.18); border-radius: 7px; padding: 2px 8px; font-size: 10px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(56,189,248,0.18); color: #F8FAFC; border-color: rgba(56,189,248,0.45); }"
            )

            if is_user:
                act_row.addStretch(1)

            copy_btn = QPushButton("📋 Copy")
            copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            copy_btn.setStyleSheet(act_style)

            def _do_copy() -> None:
                QApplication.clipboard().setText(display_text)
                copy_btn.setText("✓ Copied")

            copy_btn.clicked.connect(_do_copy)
            act_row.addWidget(copy_btn)

            reply_btn = QPushButton("↩ Reply")
            reply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            reply_btn.setStyleSheet(act_style)
            if on_reply is not None:
                reply_btn.clicked.connect(lambda: on_reply(display_text))
            act_row.addWidget(reply_btn)

            edit_btn = QPushButton("✏ Edit")
            edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            edit_btn.setStyleSheet(act_style)
            if on_edit is not None:
                edit_btn.clicked.connect(lambda: on_edit(display_text))
            act_row.addWidget(edit_btn)

            if not is_user and on_speak is not None:
                spk_btn = QPushButton("🔊 Speak")
                spk_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                spk_btn.setStyleSheet(act_style)
                spk_btn.clicked.connect(lambda: on_speak(display_text))
                act_row.addWidget(spk_btn)

            if not is_user and on_regenerate is not None:
                reg_btn = QPushButton("↻ Regenerate")
                reg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                reg_btn.setStyleSheet(act_style)
                reg_btn.clicked.connect(on_regenerate)
                act_row.addWidget(reg_btn)

            if not is_user:
                act_row.addStretch(1)

            col.addLayout(act_row)

        if is_user:
            outer.addLayout(col)
            outer.addWidget(avatar, alignment=Qt.AlignmentFlag.AlignTop)
        else:
            outer.addWidget(avatar, alignment=Qt.AlignmentFlag.AlignTop)
            outer.addLayout(col)
            outer.addStretch(1)

    def apply_theme(self, is_light: bool) -> None:
        if self._is_user:
            self._msg_lbl.setStyleSheet(
                "color: #FFFFFF; font-size: 13px; line-height: 1.45; background: transparent; border: none;"
            )
            return
        border_col = (
            "rgba(37,99,235,0.28)" if is_light else ("rgba(56,189,248,0.34)" if not self._is_processing else "rgba(245,158,11,0.45)")
        )
        if is_light:
            self._bubble.setStyleSheet(
                "QFrame {"
                "  background: #FFFFFF;"
                f"  border: 1px solid {border_col};"
                "  border-top-left-radius: 4px; border-top-right-radius: 16px;"
                "  border-bottom-left-radius: 16px; border-bottom-right-radius: 16px;"
                "}"
            )
            self._msg_lbl.setStyleSheet(
                "color: #0F172A; font-size: 13px; line-height: 1.45; background: transparent; border: none;"
            )
        else:
            self._bubble.setStyleSheet(
                "QFrame {"
                "  background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 rgba(19,27,46,242), stop:1 rgba(13,19,34,242));"
                f"  border: 1px solid {border_col};"
                "  border-top-left-radius: 4px; border-top-right-radius: 16px;"
                "  border-bottom-left-radius: 16px; border-bottom-right-radius: 16px;"
                "}"
            )
            self._msg_lbl.setStyleSheet(
                "color: #F8FAFC; font-size: 13px; line-height: 1.45; background: transparent; border: none;"
            )


class _TaskTrackerCard(QFrame):
    """Inline collapsible task progress & View/Correction card inside chat history."""

    def __init__(
        self,
        task_id: str,
        task_name: str,
        on_view: Callable[[str, str], None],
        on_correct: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.task_id = task_id
        self._on_view = on_view
        self._on_correct = on_correct
        self._expanded = False
        self._started_at = time.time()
        self._ended_at = 0.0
        self._files_affected: list[str] = []
        self._base_status_text = "Waiting to start"
        self._is_animated = False
        self._anim_phase = 0
        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._tick_anim)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.MinimumExpanding)
        self.setMaximumWidth(680)
        self.setStyleSheet(
            "QFrame { background: rgba(17, 24, 39, 0.88); border: 1px solid rgba(148,163,184,0.18); border-radius: 10px; }"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 9, 12, 9)
        root.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.stage_lbl = QLabel("○ Waiting")
        self.stage_lbl.setStyleSheet("background: rgba(148,163,184,0.14); color: #94A3B8; border-radius: 6px; padding: 2px 7px; font-size: 11px; font-weight: 700; border: none;")
        self.title_lbl = QLabel(task_name[:75])
        self.title_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.title_lbl.setStyleSheet("color: #F1F5F9; font-size: 12px; font-weight: 700; border: none;")
        self.toggle_btn = QPushButton("▸ Details")
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.setStyleSheet("background: transparent; color: #94A3B8; font-size: 11px; font-weight: 600; border: 1px solid rgba(148,163,184,0.22); border-radius: 6px; padding: 2px 8px;")
        self.toggle_btn.clicked.connect(self._toggle)
        top.addWidget(self.stage_lbl)
        top.addWidget(self.title_lbl, 1)
        top.addWidget(self.toggle_btn)
        root.addLayout(top)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(8)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(3)
        self.progress_bar.setStyleSheet(
            "QProgressBar { background: rgba(148,163,184,0.14); border-radius: 2px; border: none; }"
            "QProgressBar::chunk { background: #38BDF8; border-radius: 2px; }"
        )
        root.addWidget(self.progress_bar)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)
        self.progress_lbl = QLabel("0 / 0 steps")
        self.progress_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.progress_lbl.setStyleSheet("color: #CBD5E1; font-size: 11px; font-weight: 600; border: none;")
        self.meta_lbl = QLabel("Preparing plan…")
        self.meta_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.meta_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; border: none;")
        self.meta_lbl.setWordWrap(True)
        meta_row.addWidget(self.progress_lbl)
        meta_row.addWidget(self.meta_lbl, 1)
        root.addLayout(meta_row)

        self.task_id_lbl = QLabel(f"Task ID: {task_id}")
        self.task_id_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.task_id_lbl.setStyleSheet("color: #475569; font-size: 10px; border: none;")

        # Antigravity-style inline live step checklist (always crisp & color-coded)
        self.steps_lbl = QLabel("Waiting for steps...")
        self.steps_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.steps_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.steps_lbl.setStyleSheet("color: #CBD5E1; font-size: 11px; padding: 2px 0px; border: none;")
        self.steps_lbl.setWordWrap(True)
        root.addWidget(self.steps_lbl)

        self.body_widget = QWidget()
        self.body_widget.hide()
        bl = QVBoxLayout(self.body_widget)
        bl.setContentsMargins(0, 4, 0, 2)
        bl.setSpacing(4)
        self.time_lbl = QLabel(f"Started: {time.strftime('%H:%M:%S')}")
        self.time_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.time_lbl.setStyleSheet("color: #64748B; font-size: 10px; border: none;")
        self.ver_lbl = QLabel("")
        self.ver_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.ver_lbl.setStyleSheet("color: #34D399; font-size: 11px; border: none;")
        self.ver_lbl.setWordWrap(True)
        self.ver_lbl.hide()
        self.err_lbl = QLabel("")
        self.err_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.err_lbl.setStyleSheet("color: #F87171; font-size: 11px; border: none;")
        self.err_lbl.setWordWrap(True)
        self.err_lbl.hide()
        bl.addWidget(self.task_id_lbl)
        bl.addWidget(self.time_lbl)
        bl.addWidget(self.ver_lbl)
        bl.addWidget(self.err_lbl)
        root.addWidget(self.body_widget)

        self.actions_row = QHBoxLayout()
        self.actions_row.setSpacing(6)
        root.addLayout(self.actions_row)

    def _tick_anim(self) -> None:
        if not self._is_animated:
            self._anim_timer.stop()
            return
        self._anim_phase = (self._anim_phase + 1) % 4
        dots = "." * self._anim_phase
        pulse = "◉" if self._anim_phase % 2 == 0 else "◎"
        self.stage_lbl.setText(f"{pulse} {self._base_status_text}{dots}")

    def stop_animation(self) -> None:
        self._is_animated = False
        self._anim_timer.stop()

    def _toggle(self) -> None:
        self._expanded = not self._expanded
        self.body_widget.setVisible(self._expanded)
        self.toggle_btn.setText("▾ Details" if self._expanded else "▸ Details")

    def apply_detail_record(self, detail: dict[str, Any]) -> None:
        st = str(detail.get("status") or "completed").lower()
        subtasks = list(detail.get("subtasks") or detail.get("plan") or [])
        agents = sorted({str(s.get("subagent") or s.get("specialist") or "") for s in subtasks if s.get("subagent") or s.get("specialist")})
        ev = {
            "task_id": detail.get("task_id"),
            "status": st,
            "subagents": agents,
            "plan_steps": subtasks,
            "completed_count": sum(1 for s in subtasks if str(s.get("status") or "").lower() in {"completed", "verified"}),
            "total_count": len(subtasks),
            "error": "; ".join(str(e) for e in (detail.get("errors") or []) if e),
        }
        self.update_from_event(ev)
        files = [str(f) for f in (detail.get("files_affected") or []) if f]
        ver = detail.get("verification") or {}
        if files or ver:
            self.ver_lbl.setText(
                f"Outputs ({len(files)}): {', '.join(Path(f).name for f in files[:6])} | Verified: {ver.get('verified', st in {'completed', 'verified'})}"
            )
            self.ver_lbl.show()
        if files:
            self.attach_result({
                "task_id": detail.get("task_id"),
                "status": st,
                "files_created": files,
                "summary": detail.get("summary") or "",
            })

    def update_from_event(self, ev: dict[str, Any]) -> None:
        st = str(ev.get("stage") or ev.get("status") or "running").strip().lower()
        subs = ev.get("subagents") or []
        plan_steps = ev.get("plan_steps") or []
        active_agent = next(
            (str(s.get("subagent") or "") for s in plan_steps if str(s.get("status") or "").lower() == "running"),
            str(subs[-1]) if subs else "",
        )
        active_action = next(
            (str(s.get("action") or "") for s in plan_steps if str(s.get("status") or "").lower() == "running"),
            str(ev.get("current_action") or ""),
        )

        if st in {"not_started", "pending"}:
            self._base_status_text = "Waiting to start"
            self._is_animated = False
            bg, color = "rgba(148,163,184,0.16)", "#94A3B8"
            prefix = "○"
        elif st in {"starting", "planning"}:
            self._base_status_text = "Starting task"
            self._is_animated = True
            bg, color = "rgba(56,189,248,0.16)", "#38BDF8"
            prefix = "◉"
        elif st in {"executing", "running", "verifying"}:
            self._base_status_text = active_agent if active_agent else "Working"
            self._is_animated = True
            bg, color = "rgba(56,189,248,0.16)", "#38BDF8"
            prefix = "◉"
        elif st in {"debugging", "retrying"}:
            self._base_status_text = "Retrying"
            self._is_animated = True
            bg, color = "rgba(245,158,11,0.16)", "#FBBF24"
            prefix = "◉"
        elif st in {"paused", "waiting_handoff", "waiting_for_user"}:
            self._base_status_text = "Paused"
            self._is_animated = False
            bg, color = "rgba(245,158,11,0.16)", "#FBBF24"
            prefix = "⏸"
        elif st == "partial":
            self._base_status_text = "Partial ⚠"
            self._is_animated = False
            bg, color = "rgba(245,158,11,0.18)", "#FBBF24"
            prefix = "⚠"
        elif st in {"verified", "completed", "complete"}:
            self._base_status_text = "Completed ✓"
            self._is_animated = False
            bg, color = "rgba(16,185,129,0.16)", "#34D399"
            prefix = "✓"
        elif st in {"failed", "error", "cancelled"}:
            self._base_status_text = "Cancelled" if st == "cancelled" else "Failed ✕"
            self._is_animated = False
            bg, color = "rgba(239,68,68,0.16)", "#F87171"
            prefix = "✕"
        else:
            self._base_status_text = st.title()
            self._is_animated = False
            bg, color = "rgba(56,189,248,0.16)", "#38BDF8"
            prefix = "●"

        self.stage_lbl.setStyleSheet(f"background: {bg}; color: {color}; border-radius: 8px; padding: 2px 8px; font-size: 11px; font-weight: 700; border: none;")
        if self._is_animated:
            self.stage_lbl.setText(f"{prefix} {self._base_status_text}...")
            if not self._anim_timer.isActive():
                self._anim_timer.start(350)
        else:
            self._anim_timer.stop()
            self.stage_lbl.setText(f"{prefix} {self._base_status_text}")

        subs_txt = ", ".join(str(s) for s in subs) if subs else "MainAgent"
        done_c = int(ev.get("completed_count") or 0)
        tot_c = int(ev.get("total_count") or len(plan_steps))
        if st in {"verified", "completed", "complete"} and tot_c > 0 and done_c == 0:
            done_c = tot_c
        pct = int(ev.get("progress") or (100 if st in {"verified", "completed", "complete"} else 15))
        self.progress_bar.setValue(max(5, min(100, pct)))
        bar_col = (
            "#EF4444"
            if st in {"failed", "error", "cancelled"}
            else ("#F59E0B" if st in {"partial", "paused", "debugging", "retrying"} else ("#10B981" if st in {"verified", "completed", "complete"} else "#38BDF8"))
        )
        self.progress_bar.setStyleSheet(f"QProgressBar {{ background:#0B101B; border-radius:3px; border:none; }} QProgressBar::chunk {{ background:{bar_col}; border-radius:3px; }}")
        self.progress_lbl.setText(f"{max(0, min(100, pct))}%  •  {done_c}/{tot_c} steps")
        msg = str(ev.get("detail") or ev.get("message") or "")
        self.meta_lbl.setText(f"Agents: {subs_txt}  •  Subtasks: {done_c}/{tot_c}" + (f"  •  {msg}" if msg else ""))

        if plan_steps:
            import html as _html

            html_lines: list[str] = []
            for s in plan_steps:
                sst = str(s.get("status") or "pending").lower()
                if sst in {"completed", "verified"}:
                    icon, col = "✓", "#34D399"
                elif sst == "running":
                    icon, col = "●", "#38BDF8"
                elif sst == "failed":
                    icon, col = "✕", "#F87171"
                else:
                    icon, col = "○", "#64748B"
                ag = _html.escape(str(s.get("subagent") or "Agent"))
                act_txt = _html.escape(str(s.get("action") or ""))
                res_txt = _html.escape(str(s.get("result") or s.get("rationale") or "")[:60])
                detail = f" <span style='color:#64748B;'>— {res_txt}</span>" if res_txt else ""
                html_lines.append(
                    f"<div style='margin:2px 0;'><span style='color:{col}; font-weight:700;'>{icon}</span> "
                    f"<span style='color:#E2E8F0; font-weight:600;'>{act_txt}</span> "
                    f"<span style='color:#7DD3FC;'>({ag})</span>{detail}</div>"
                )
            self.steps_lbl.setText("".join(html_lines))
            self.steps_lbl.show()
        elif st in {"verified", "completed", "complete", "failed", "error", "cancelled"}:
            self.steps_lbl.setText("")
            self.steps_lbl.hide()

        err = str(ev.get("error") or "").strip()
        if err:
            self.err_lbl.setText(f"Error / Retry: {err}")
            self.err_lbl.show()

    def attach_result(self, artifact: dict[str, Any]) -> None:
        while self.actions_row.count():
            item = self.actions_row.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()
        btn_style = (
            "QPushButton { background: rgba(56,189,248,0.16); color: #E0F2FE; border: 1px solid rgba(56,189,248,0.45); "
            "border-radius: 7px; padding: 4px 10px; font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(56,189,248,0.28); }"
        )
        for act in (artifact.get("view_actions") or []):
            if not act.get("enabled", True):
                continue
            b = QPushButton(str(act.get("label") or "View"))
            b.setStyleSheet(btn_style)
            at = str(act.get("action_type") or "view_file")
            tg = str(act.get("target") or "")
            b.clicked.connect(lambda _c=False, a=at, t=tg: self._on_view(a, t))
            self.actions_row.addWidget(b)
        if artifact.get("summary") or artifact.get("files_created") or artifact.get("files_modified"):
            all_saved = [str(p) for p in [*(artifact.get("files_created") or []), *(artifact.get("files_modified") or [])] if p]
            info_parts: list[str] = []
            if artifact.get("summary"):
                info_parts.append(str(artifact["summary"]).strip())
            if all_saved:
                info_parts.append("Saved path: " + " | ".join(all_saved))
            self.ver_lbl.setText("\n".join(info_parts))
            self.ver_lbl.show()
            self.body_widget.setVisible(True)
            self._expanded = True
            self.toggle_btn.setText("▾ Details")
        if artifact.get("files_created") or artifact.get("files_modified"):
            cb = QPushButton("✎ Correct / Modify")
            cb.setStyleSheet(btn_style)
            cb.clicked.connect(lambda _c=False, tid=self.task_id: self._on_correct(tid))
            self.actions_row.addWidget(cb)

            all_files = [str(p) for p in [*(artifact.get("files_created") or []), *(artifact.get("files_modified") or [])] if p]
            cfb = QPushButton("📄 Copy File(s)")
            cfb.setStyleSheet(btn_style)

            def _copy_files() -> None:
                if copy_files_to_clipboard(all_files):
                    cfb.setText("✓ Files Copied")

            cfb.clicked.connect(_copy_files)
            self.actions_row.addWidget(cfb)

        copy_txt_btn = QPushButton("📋 Copy Text")
        copy_txt_btn.setStyleSheet(btn_style)

        def _copy_details_txt() -> None:
            parts = [
                self.title_lbl.text(),
                self.task_id_lbl.text(),
                self.meta_lbl.text(),
                self.steps_lbl.text(),
            ]
            if self.ver_lbl.text():
                parts.append(self.ver_lbl.text())
            if self.err_lbl.text():
                parts.append(self.err_lbl.text())
            QApplication.clipboard().setText("\n".join(p for p in parts if p))
            copy_txt_btn.setText("✓ Text Copied")

        copy_txt_btn.clicked.connect(_copy_details_txt)
        self.actions_row.addWidget(copy_txt_btn)
        self.actions_row.addStretch(1)


class ChatSectionWidget(QWidget):
    """Drop-in futuristic Chat Section + rounded composer for the AI Operator screen."""

    send_requested = Signal(str)
    mic_requested = Signal()
    speak_requested = Signal(str)
    regenerate_requested = Signal()
    cancel_requested = Signal()
    pause_requested = Signal()
    resume_requested = Signal()
    view_action_requested = Signal(str, str)
    correction_requested = Signal(str)
    memory_manage_requested = Signal()
    agent_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._processing_row: _ChatMessageRow | None = None
        self._trackers: dict[str, _TaskTrackerCard] = {}
        self._active_tracker_tid: str = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Compact Agent Activity & Execution Plan Bar
        self._activity_bar = QFrame()
        self._activity_bar.setStyleSheet(
            "QFrame { background: #0C1322; border: 1px solid rgba(56,189,248,0.22); border-radius: 12px; }"
        )
        ab_v = QVBoxLayout(self._activity_bar)
        ab_v.setContentsMargins(12, 6, 12, 6)
        ab_v.setSpacing(6)

        ab_top = QHBoxLayout()
        ab_top.setSpacing(8)
        self._stage_pill = QLabel("● Agent Ready")
        self._stage_pill.setStyleSheet(
            "background: rgba(16,185,129,0.14); color: #34D399; border-radius: 8px; padding: 2px 8px; font-size: 10px; font-weight: 700; border: none;"
        )
        ab_top.addWidget(self._stage_pill)

        self._subagent_lbl = QLabel("Sub-Agents: Idle")
        self._subagent_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; border: none; background: transparent;")
        ab_top.addWidget(self._subagent_lbl, 1)

        from .floating_mini_ui import AgentSelectorWidget

        self.agent_selector = AgentSelectorWidget(parent=self)
        self.agent_selector.currentIndexChanged.connect(
            lambda: self.agent_changed.emit(self.agent_selector.selected_agent_id())
        )
        ab_top.addWidget(self.agent_selector)

        combo_style = (
            "QComboBox { background: #090F1D; color: #E2E8F0; border: 1px solid rgba(56,189,248,0.22); "
            "border-radius: 7px; padding: 2px 8px; font-size: 10px; font-weight: 600; min-width: 85px; }"
            "QComboBox QAbstractItemView { background: #0E1526; color: #F8FAFC; selection-background-color: #2563EB; }"
        )

        self._provider_combo = QComboBox()
        self._provider_combo.setStyleSheet(combo_style)
        self._provider_combo.setToolTip("Switch AI API Provider (add new API keys in Credentials Manager)")
        self._provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        ab_top.addWidget(self._provider_combo)

        self._model_combo = QComboBox()
        self._model_combo.setStyleSheet(combo_style)
        self._model_combo.setToolTip("Switch AI Model for selected provider")
        ab_top.addWidget(self._model_combo)

        self._voice_combo = QComboBox()
        self._voice_combo.setStyleSheet(combo_style)
        self._voice_combo.addItem("👩 Indian Female", "female")
        self._voice_combo.addItem("👨 Indian Male", "male")
        self._voice_combo.setToolTip("Select Human Neural Indian Voice")
        ab_top.addWidget(self._voice_combo)

        self.refresh_providers()

        self._plan_toggle_btn = QPushButton("📋 Task Details")
        self._plan_toggle_btn.setObjectName("Mh3DBtn")
        self._plan_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._plan_toggle_btn.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #202634, stop:1 #161B26); color: #E5E7EB; border: 1px solid rgba(255,255,255,0.13); border-bottom: 2px solid #0B0E14; border-radius: 8px; padding: 4px 10px; font-size: 10px; font-weight: 600; }"
            "QPushButton:hover { border-color: #60A5FA; color: #FFFFFF; }"
            "QPushButton:pressed { padding-top: 5px; border-bottom-width: 1px; }"
        )
        self._plan_toggle_btn.clicked.connect(self._toggle_plan_panel)
        ab_top.addWidget(self._plan_toggle_btn)

        self._memory_btn = QPushButton("🧠 Memory")
        self._memory_btn.setObjectName("Mh3DBtn")
        self._memory_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._memory_btn.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #1B293E, stop:1 #131E2E); color: #93C5FD; border: 1px solid rgba(59,130,246,0.35); border-bottom: 2px solid #0F172A; border-radius: 8px; padding: 4px 10px; font-size: 10px; font-weight: 600; }"
            "QPushButton:hover { border-color: #60A5FA; color: #FFFFFF; }"
            "QPushButton:pressed { padding-top: 5px; border-bottom-width: 1px; }"
        )
        self._memory_btn.clicked.connect(self.memory_manage_requested.emit)
        ab_top.addWidget(self._memory_btn)

        self._pause_task_btn = QPushButton("⏸ Pause")
        self._pause_task_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pause_task_btn.setStyleSheet(
            "QPushButton { background: rgba(245,158,11,0.16); color: #FCD34D; border: 1px solid rgba(245,158,11,0.40); border-radius: 7px; padding: 3px 9px; font-size: 10px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(245,158,11,0.32); color: #FFFFFF; }"
        )
        self._pause_task_btn.clicked.connect(self.pause_requested.emit)
        self._pause_task_btn.hide()
        ab_top.addWidget(self._pause_task_btn)

        self._resume_task_btn = QPushButton("▶ Resume")
        self._resume_task_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._resume_task_btn.setStyleSheet(
            "QPushButton { background: rgba(16,185,129,0.16); color: #6EE7B7; border: 1px solid rgba(16,185,129,0.40); border-radius: 7px; padding: 3px 9px; font-size: 10px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(16,185,129,0.32); color: #FFFFFF; }"
        )
        self._resume_task_btn.clicked.connect(self.resume_requested.emit)
        self._resume_task_btn.hide()
        ab_top.addWidget(self._resume_task_btn)

        self._cancel_task_btn = QPushButton("⏹ Cancel Task")
        self._cancel_task_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_task_btn.setStyleSheet(
            "QPushButton { background: rgba(239,68,68,0.16); color: #FCA5A5; border: 1px solid rgba(239,68,68,0.40); border-radius: 7px; padding: 3px 9px; font-size: 10px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(239,68,68,0.32); color: #FFFFFF; }"
        )
        self._cancel_task_btn.clicked.connect(self.cancel_requested.emit)
        self._cancel_task_btn.hide()
        ab_top.addWidget(self._cancel_task_btn)
        ab_v.addLayout(ab_top)

        self._plan_logs_box = QTextEdit()
        self._plan_logs_box.setReadOnly(True)
        self._plan_logs_box.setMaximumHeight(110)
        self._plan_logs_box.setStyleSheet(
            "QTextEdit { background: #070B13; color: #94A3B8; border: 1px solid rgba(255,255,255,0.08); border-radius: 8px; font-family: Consolas, monospace; font-size: 11px; padding: 6px; }"
        )
        self._plan_logs_box.hide()
        ab_v.addWidget(self._plan_logs_box)
        root.addWidget(self._activity_bar)

        # Glass chat viewport container
        chat_frame = QFrame()
        chat_frame.setStyleSheet(
            "QFrame { background: #090D16; border: 1px solid rgba(56,189,248,0.16); border-radius: 16px; }"
        )
        cf_l = QVBoxLayout(chat_frame)
        cf_l.setContentsMargins(8, 8, 8, 8)
        cf_l.setSpacing(0)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        self._container = QWidget()
        self._container.setStyleSheet("background: transparent;")
        self._msg_layout = QVBoxLayout(self._container)
        self._msg_layout.setContentsMargins(6, 6, 6, 6)
        self._msg_layout.setSpacing(8)
        self._msg_layout.addStretch(1)

        self.scroll.setWidget(self._container)
        cf_l.addWidget(self.scroll, 1)
        root.addWidget(chat_frame, 1)

        # Modern Rounded Bottom Input Composer
        composer = QFrame()
        composer.setStyleSheet(
            "QFrame {"
            "  background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #0E1526, stop:1 #121B30);"
            "  border: 1px solid rgba(56,189,248,0.30);"
            "  border-radius: 24px;"
            "}"
        )
        comp_shadow = QGraphicsDropShadowEffect(composer)
        comp_shadow.setBlurRadius(20)
        comp_shadow.setOffset(0, 4)
        comp_shadow.setColor(QColor(59, 130, 246, 45))
        composer.setGraphicsEffect(comp_shadow)

        comp_l = QHBoxLayout(composer)
        comp_l.setContentsMargins(16, 6, 8, 6)
        comp_l.setSpacing(8)

        self.input_box = QLineEdit()
        self.input_box.setPlaceholderText("Ask MH Assistant anything, or tap Mic (Hindi, Hinglish, English)...")
        self.input_box.setStyleSheet(
            "QLineEdit { background: transparent; border: none; color: #F8FAFC; font-size: 13px; padding: 6px 2px; }"
        )
        self.input_box.returnPressed.connect(self._emit_send)
        comp_l.addWidget(self.input_box, 1)

        self._attached_file: str = ""
        self.attach_btn = QPushButton("📎")
        self.attach_btn.setObjectName("Mh3DBtn")
        self.attach_btn.setFixedSize(36, 36)
        self.attach_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.attach_btn.setToolTip("Attach image or document")
        self.attach_btn.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #232A38, stop:1 #161B25); color: #E5E7EB; border: 1px solid rgba(255,255,255,0.15); border-bottom: 3px solid #0B0E14; border-radius: 18px; font-size: 15px; }"
            "QPushButton:hover { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #2C3547, stop:1 #1D2432); border-color: #60A5FA; }"
            "QPushButton:pressed { padding-top: 2px; border-bottom-width: 1px; }"
        )
        self.attach_btn.clicked.connect(self._pick_attachment)
        comp_l.addWidget(self.attach_btn)

        self.mic_btn = QPushButton("🎤")
        self.mic_btn.setObjectName("Mh3DBtn")
        self.mic_btn.setFixedSize(36, 36)
        self.mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mic_btn.setToolTip("Start / Stop Voice Input")
        self.mic_btn.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #232A38, stop:1 #161B25); color: #E5E7EB; border: 1px solid rgba(255,255,255,0.15); border-bottom: 3px solid #0B0E14; border-radius: 18px; font-size: 15px; }"
            "QPushButton:hover { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #2C3547, stop:1 #1D2432); border-color: #60A5FA; }"
            "QPushButton:pressed { padding-top: 2px; border-bottom-width: 1px; }"
        )
        self.mic_btn.clicked.connect(self.mic_requested.emit)
        comp_l.addWidget(self.mic_btn)

        self.send_btn = QPushButton("Ask AI  →")
        self.send_btn.setObjectName("PrimaryBtn")
        self.send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_btn.setStyleSheet(
            "QPushButton {"
            "  background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #3B82F6, stop:1 #2563EB);"
            "  color: #FFFFFF; border: 1px solid rgba(147,197,253,0.45); border-bottom: 3px solid #1E40AF; border-radius: 18px; padding: 8px 18px; font-weight: 700; font-size: 12px;"
            "}"
            "QPushButton:hover {"
            "  background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #60A5FA, stop:1 #3B82F6);"
            "}"
            "QPushButton:pressed { background: #1D4ED8; border-bottom-width: 1px; padding-top: 10px; }"
            "QPushButton:disabled { background: #1E2430; color: #6B7280; border-bottom-width: 1px; }"
        )
        self.send_btn.clicked.connect(self._emit_send)
        comp_l.addWidget(self.send_btn)

        root.addWidget(composer)

    def refresh_agents(self, agent_registry: Any) -> None:
        self.agent_selector.refresh_agents(agent_registry)

    def selected_agent(self) -> str:
        return self.agent_selector.selected_agent_id()

    def set_selected_agent(self, agent_id: str) -> None:
        self.agent_selector.set_selected_agent_id(agent_id)

    def _pick_attachment(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        fp, _ = QFileDialog.getOpenFileName(
            self,
            "Attach Image or Document",
            "",
            "All Supported (*.png *.jpg *.jpeg *.pdf *.docx *.xlsx *.txt *.csv);;All Files (*.*)",
        )
        if fp:
            self._attached_file = fp
            self.input_box.setPlaceholderText(f"Attached: {Path(fp).name} — type instruction...")

    def consume_attachment(self) -> str:
        fp = self._attached_file
        self._attached_file = ""
        if fp:
            self.input_box.setPlaceholderText("Ask MH Assistant anything, or tap Mic (Hindi, Hinglish, English)...")
        return fp

    def refresh_providers(self) -> None:
        """Populate provider dropdown from configured keys in CredentialsManager."""
        prev = self._provider_combo.currentData()
        self._provider_combo.blockSignals(True)
        self._provider_combo.clear()
        self._provider_combo.addItem("⚡ Auto (Groq → Gemini)", "auto")
        try:
            from .credentials_manager import CredentialsManager

            for st in CredentialsManager().list_statuses():
                if st.get("configured"):
                    pid = str(st.get("provider_id") or "")
                    name = str(st.get("display_name") or pid).split("(")[0].strip()
                    self._provider_combo.addItem(name, pid)
        except Exception:
            self._provider_combo.addItem("Groq AI", "groq")
            self._provider_combo.addItem("Google Gemini", "gemini")
        idx = self._provider_combo.findData(prev)
        if idx >= 0:
            self._provider_combo.setCurrentIndex(idx)
        self._provider_combo.blockSignals(False)
        self._on_provider_changed()

    def _on_provider_changed(self) -> None:
        pid = str(self._provider_combo.currentData() or "auto")
        self._model_combo.clear()
        models_map = {
            "auto": ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "gemini-3.5-flash", "gemini-3.6-flash"],
            "groq": ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"],
            "gemini": ["gemini-3.5-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"],
            "openai": ["gpt-4o-mini", "gpt-4o"],
            "anthropic": ["claude-3-5-haiku-latest", "claude-3-5-sonnet-latest"],
            "custom_ai": ["local-default"],
        }
        for m in models_map.get(pid, models_map["auto"]):
            self._model_combo.addItem(m, m)

    def selected_provider(self) -> str:
        return str(self._provider_combo.currentData() or "auto")

    def selected_model(self) -> str:
        return str(self._model_combo.currentData() or "openai/gpt-oss-120b")

    def selected_voice_gender(self) -> str:
        return str(self._voice_combo.currentData() or "female")

    def _toggle_plan_panel(self) -> None:
        self._plan_logs_box.setVisible(not self._plan_logs_box.isVisible())

    def update_agent_activity(
        self,
        stage: str,
        detail: str = "",
        plan_steps: list[dict[str, Any]] | None = None,
        subagents: list[str] | None = None,
        logs: list[str] | None = None,
    ) -> None:
        st = (stage or "ready").strip().lower()
        is_active = st in {"pending", "planning", "executing", "running", "debugging", "verifying"}
        is_paused = st in {"paused", "waiting_handoff", "waiting_for_user"}
        self._pause_task_btn.setVisible(is_active)
        self._resume_task_btn.setVisible(is_paused)
        self._cancel_task_btn.setVisible(is_active or is_paused)
        if st in {"complete", "completed", "verified", "ready"}:
            bg, fg = "rgba(16,185,129,0.14)", "#34D399"
        elif st in {"failed", "error", "cancelled"}:
            bg, fg = "rgba(239,68,68,0.16)", "#F87171"
        else:
            bg, fg = "rgba(56,189,248,0.16)", "#38BDF8"
        self._stage_pill.setStyleSheet(
            f"background: {bg}; color: {fg}; border-radius: 8px; padding: 2px 8px; font-size: 10px; font-weight: 700; border: none;"
        )
        self._stage_pill.setText(f"● {st.title()}")
        subs = ", ".join(subagents or []) or "Idle"
        self._subagent_lbl.setText(f"{detail[:70]}  •  Sub-Agents: {subs}" if detail else f"Sub-Agents: {subs}")
        lines: list[str] = []
        for s in (plan_steps or []):
            lines.append(f"[{s.get('status', 'pending')}] {s.get('subagent', 'Agent')} -> {s.get('action', '')} ({s.get('rationale', '')})")
        if logs:
            if lines:
                lines.append("--- Technical Logs ---")
            lines.extend(logs[-12:])
        if lines:
            self._plan_logs_box.setPlainText("\n".join(lines))

    def upsert_task_tracker(self, ev: dict[str, Any], task_name: str = "") -> None:
        tid = str(ev.get("task_id") or "active-task")
        st = str(ev.get("stage") or ev.get("status") or "").strip().lower()
        plan_steps = ev.get("plan_steps") or []
        tot_c = int(ev.get("total_count") or len(plan_steps))

        card = self._trackers.get(tid)
        # Single-card guarantee: reuse active turn's card even if task_id changes (e.g. ag-... -> coord-...)
        if card is None and self._active_tracker_tid:
            card = self._trackers.get(self._active_tracker_tid)
            if card is not None:
                self._trackers[tid] = card

        # Hide live tracker card once task completes — final details belong cleanly in the chat reply!
        if st in {"verified", "completed", "complete"}:
            if card is not None:
                card.stop_animation()
                card.hide()
            return

        # Never show a card for simple chat/understanding with 0 actual subtasks
        if card is None and tot_c == 0 and st in {"", "understanding", "pending", "not_started"}:
            return

        if card is None:
            card = _TaskTrackerCard(
                task_id=tid,
                task_name=task_name or str(ev.get("message") or tid),
                on_view=lambda a, t: self.view_action_requested.emit(a, t),
                on_correct=lambda t_id: self.correction_requested.emit(t_id),
                parent=self._container,
            )
            self._trackers[tid] = card
            self._active_tracker_tid = tid
            self._msg_layout.insertWidget(self._msg_layout.count() - 1, card)
            self.scroll_to_bottom()
        card.show()
        card.update_from_event(ev)

    def load_task_detail_record(self, detail: dict[str, Any]) -> None:
        tid = str(detail.get("task_id") or "")
        if not tid:
            return
        card = self._trackers.get(tid)
        if card is None:
            card = _TaskTrackerCard(
                task_id=tid,
                task_name=str(detail.get("command") or tid),
                on_view=lambda a, t: self.view_action_requested.emit(a, t),
                on_correct=lambda t_id: self.correction_requested.emit(t_id),
                parent=self._container,
            )
            self._trackers[tid] = card
            self._msg_layout.insertWidget(self._msg_layout.count() - 1, card)
        card.apply_detail_record(detail)

    def attach_task_result(self, task_id: str, artifact: dict[str, Any]) -> None:
        card = self._trackers.get(task_id)
        if card is not None:
            card.attach_result(artifact)
            self.scroll_to_bottom()

    def _emit_send(self) -> None:
        self.send_requested.emit(self.input_box.text())

    def clear(self) -> None:
        self._clear_processing()
        self._active_tracker_tid = ""
        self._trackers.clear()
        while self._msg_layout.count() > 1:
            item = self._msg_layout.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

    def _clear_processing(self) -> None:
        if self._processing_row is not None:
            self._msg_layout.removeWidget(self._processing_row)
            self._processing_row.deleteLater()
            self._processing_row = None

    def show_processing(self, text: str = "Working on your PC...") -> None:
        self._clear_processing()
        row = _ChatMessageRow("ai", text, is_processing=True, parent=self._container)
        self._processing_row = row
        self._msg_layout.insertWidget(self._msg_layout.count() - 1, row)
        self.scroll_to_bottom()

    def _reply_to_message(self, msg_text: str) -> None:
        snippet = " ".join((msg_text or "").split())
        if len(snippet) > 60:
            snippet = snippet[:57] + "..."
        self.input_box.setText(f'Reply to "{snippet}": ')
        self.input_box.setFocus()
        self.input_box.setCursorPosition(len(self.input_box.text()))

    def _edit_message(self, msg_text: str) -> None:
        self.input_box.setText(msg_text or "")
        self.input_box.setFocus()
        self.input_box.setCursorPosition(len(self.input_box.text()))

    def add_message(self, role: str, text: str, ts: str = "") -> None:
        if role == "user":
            self._active_tracker_tid = ""
        else:
            self._clear_processing()
            # Hide the live progress card once the assistant posts the final reply bubble
            if self._active_tracker_tid:
                active_card = self._trackers.get(self._active_tracker_tid)
                if active_card is not None:
                    active_card.stop_animation()
                    active_card.hide()
        row = _ChatMessageRow(
            role=role,
            text=text,
            ts=ts,
            on_speak=(lambda t: self.speak_requested.emit(t)) if role != "user" else None,
            on_regenerate=(lambda: self.regenerate_requested.emit()) if role != "user" else None,
            on_reply=self._reply_to_message,
            on_edit=self._edit_message,
            parent=self._container,
        )
        row.apply_theme(getattr(self, "_is_light_theme", False))
        self._msg_layout.insertWidget(self._msg_layout.count() - 1, row)
        self.scroll_to_bottom()

    def apply_theme(self, theme_id: str) -> None:
        is_light = str(theme_id or "dark").strip().lower() == "light"
        self._is_light_theme = is_light
        for row in self.findChildren(_ChatMessageRow):
            row.apply_theme(is_light)

    def scroll_to_bottom(self) -> None:
        if hasattr(self, "scroll"):
            sb = self.scroll.verticalScrollBar()
            sb.setValue(sb.maximum())

    def move_controls_to_sidebar(self, target_layout: QVBoxLayout) -> None:
        """Move model/voice/plan/pause/cancel controls into the right sidebar cleanly."""
        self._activity_bar.hide()
        for w in (
            self._stage_pill,
            self._subagent_lbl,
            self._provider_combo,
            self._model_combo,
            self._voice_combo,
            self._plan_toggle_btn,
            self._pause_task_btn,
            self._resume_task_btn,
            self._cancel_task_btn,
            self._plan_logs_box,
        ):
            target_layout.addWidget(w)

    def attach_approval_card(
        self,
        *,
        approval_id: str,
        action_name: str,
        reason: str,
        changes: str,
        risk: str,
        on_decision: Any = None,
    ) -> QFrame:
        """Render an inline in-chat approval card with Approve / Deny buttons."""
        card = QFrame(self._container)
        card.setStyleSheet(
            "QFrame { background:#18141E; border:1px solid #F59E0B; border-radius:10px; padding:10px; }"
        )
        lay = QVBoxLayout(card)
        lay.setSpacing(6)
        title = QLabel(f"Approval Required: {action_name}  [{risk}]", card)
        title.setStyleSheet("color:#FCD34D; font-weight:700; font-size:13px;")
        body = QLabel(f"Reason: {reason}\nChanges: {changes}", card)
        body.setWordWrap(True)
        body.setStyleSheet("color:#E5E7EB; font-size:12px;")
        lay.addWidget(title)
        lay.addWidget(body)
        btn_row = QHBoxLayout()
        btn_app = QPushButton("Approve", card)
        btn_den = QPushButton("Deny", card)
        btn_app.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #10B981, stop:1 #059669); color:#07130F; font-weight:700; padding:6px 14px; border:1px solid #34D399; border-bottom:3px solid #065F46; border-radius:8px; }"
            "QPushButton:pressed { padding-top:8px; border-bottom-width:1px; }"
            "QPushButton:disabled { background:#1F2937; color:#6B7280; border-color:#374151; border-bottom-width:1px; }"
        )
        btn_den.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #EF4444, stop:1 #DC2626); color:#FFF; font-weight:700; padding:6px 14px; border:1px solid #F87171; border-bottom:3px solid #7F1D1D; border-radius:8px; }"
            "QPushButton:pressed { padding-top:8px; border-bottom-width:1px; }"
            "QPushButton:disabled { background:#1F2937; color:#6B7280; border-color:#374151; border-bottom-width:1px; }"
        )
        status_lbl = QLabel("", card)
        status_lbl.setStyleSheet("color:#9CA3AF; font-size:11px;")

        def _decide(ok: bool) -> None:
            btn_app.setEnabled(False)
            btn_den.setEnabled(False)
            status_lbl.setText("Approved ✓" if ok else "Denied ✕")
            if callable(on_decision):
                on_decision(approval_id, ok)

        btn_app.clicked.connect(lambda: _decide(True))
        btn_den.clicked.connect(lambda: _decide(False))
        btn_row.addWidget(btn_app)
        btn_row.addWidget(btn_den)
        btn_row.addWidget(status_lbl)
        btn_row.addStretch()
        lay.addLayout(btn_row)
        self._msg_layout.insertWidget(self._msg_layout.count() - 1, card)
        self.scroll_to_bottom()
        return card

    def attach_manual_intervention(
        self,
        *,
        title: str,
        problem: str,
        steps: list[str],
        on_continue: Any = None,
    ) -> QFrame:
        """Render an inline manual-intervention card with step-by-step instructions and Continue/Retry."""
        card = QFrame(self._container)
        card.setStyleSheet(
            "QFrame { background:#1A1416; border:1px solid #F97316; border-radius:10px; padding:10px; }"
        )
        lay = QVBoxLayout(card)
        lay.setSpacing(6)
        hdr = QLabel(f"Manual Action Needed: {title}", card)
        hdr.setStyleSheet("color:#FDBA74; font-weight:700; font-size:13px;")
        steps_txt = "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
        body = QLabel(f"{problem}\n\n{steps_txt}", card)
        body.setWordWrap(True)
        body.setStyleSheet("color:#E5E7EB; font-size:12px;")
        btn = QPushButton("Continue / Retry", card)
        btn.setObjectName("PrimaryBtn")
        btn.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #3B82F6, stop:1 #2563EB); color:#FFF; font-weight:700; padding:7px 14px; border:1px solid #60A5FA; border-bottom:3px solid #1E40AF; border-radius:8px; }"
            "QPushButton:pressed { padding-top:9px; border-bottom-width:1px; }"
            "QPushButton:disabled { background:#1F2937; color:#6B7280; border-bottom-width:1px; }"
        )
        btn.clicked.connect(lambda: (btn.setEnabled(False), callable(on_continue) and on_continue()))
        lay.addWidget(hdr)
        lay.addWidget(body)
        lay.addWidget(btn)
        self._msg_layout.insertWidget(self._msg_layout.count() - 1, card)
        self.scroll_to_bottom()
        return card
