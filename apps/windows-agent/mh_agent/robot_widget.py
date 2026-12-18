"""3D Animated MH Assistant Robot widget matching the Mediazz Hub Figma design."""

from __future__ import annotations

import math
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget


class Robot3DWidget(QWidget):
    """Smooth 3D-shaded animated MH Assistant robot with orbital rings & live status pill."""

    clicked = Signal()
    double_clicked = Signal()

    def __init__(self, compact: bool = False, mini: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._compact = compact
        self._mini = mini
        self._state = "idle"
        self._phase = 0.0
        self._wink_frames = 0
        self._bounce_frames = 0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click: Wink & Animate  •  Double-click: Switch Theme")
        if mini:
            self.setMinimumSize(36, 36)
        elif compact:
            self.setMinimumSize(170, 170)
        else:
            self.setMinimumSize(250, 260)

        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.setInterval(210)
        self._click_timer.timeout.connect(self._on_single_click_confirmed)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(33)

    def trigger_wink(self) -> None:
        """Animate a cheerful wink + bounce."""
        self._wink_frames = 20
        self._bounce_frames = 18
        self.update()

    def _on_single_click_confirmed(self) -> None:
        self.trigger_wink()
        self.clicked.emit()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_timer.start()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_timer.stop()
            self._bounce_frames = 14
            self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)

    def set_state(self, state: str) -> None:
        norm = (state or "idle").strip().lower()
        if norm in {"idle", "listening", "thinking", "speaking", "error"}:
            self._state = norm
        else:
            self._state = "idle"
        self.update()

    def _tick(self) -> None:
        speed = {
            "idle": 0.05,
            "listening": 0.13,
            "thinking": 0.16,
            "speaking": 0.18,
            "error": 0.08,
        }.get(self._state, 0.05)
        self._phase = (self._phase + speed) % (math.tau * 100)
        if self._wink_frames > 0:
            self._wink_frames -= 1
        if self._bounce_frames > 0:
            self._bounce_frames -= 1
        self.update()

    def _accent_color(self) -> QColor:
        return {
            "idle": QColor("#38BDF8"),
            "listening": QColor("#10B981"),
            "thinking": QColor("#F59E0B"),
            "speaking": QColor("#3B82F6"),
            "error": QColor("#EF4444"),
        }.get(self._state, QColor("#38BDF8"))

    def _status_text(self) -> str:
        return {
            "idle": "Ready to assist",
            "listening": "Listening...",
            "thinking": "Thinking...",
            "speaking": "Speaking...",
            "error": "Needs attention",
        }.get(self._state, "Ready to assist")

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = float(self.width()), float(self.height())
        cx = w / 2.0
        cy = h * (0.50 if self._mini else (0.48 if self._compact else 0.46))
        denom = 152.0 if self._mini else (190.0 if self._compact else 270.0)
        scale = min(w, h) / denom
        extra_bounce = (
            math.sin((18 - self._bounce_frames) * 0.45) * 6.5 * scale
            if self._bounce_frames > 0
            else 0.0
        )
        bob = math.sin(self._phase) * 4.5 * scale - abs(extra_bounce)
        accent = self._accent_color()

        # 1. Ambient radial glow behind robot
        glow = QRadialGradient(cx, cy + bob * 0.4, 128 * scale)
        glow.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 68))
        glow.setColorAt(0.55, QColor(37, 99, 235, 28))
        glow.setColorAt(1.0, QColor(8, 11, 18, 0))
        p.fillRect(self.rect(), glow)

        # 2. Concentric orbital rings
        for idx, radius in enumerate((76 * scale, 102 * scale, 126 * scale)):
            pulse = math.sin(self._phase * 0.7 - idx * 0.9) * 14
            alpha = max(18, min(90, int(48 - idx * 10 + pulse)))
            pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), alpha), 1.2)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), radius, radius)

        # Orbiting cyan dots
        for i, r_dot in enumerate((102 * scale, 126 * scale)):
            ang = self._phase * (0.35 if i == 0 else -0.25) + i * 2.1
            dx = cx + math.cos(ang) * r_dot
            dy = cy + math.sin(ang) * r_dot
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 190))
            p.drawEllipse(QPointF(dx, dy), 3.0 * scale, 3.0 * scale)

        rcy = cy + bob

        # 3. Torso / Shoulders (3D metallic gradient)
        torso_rect = QRectF(cx - 50 * scale, rcy + 34 * scale, 100 * scale, 56 * scale)
        torso_grad = QLinearGradient(torso_rect.left(), torso_rect.top(), torso_rect.right(), torso_rect.bottom())
        torso_grad.setColorAt(0.0, QColor("#F8FAFC"))
        torso_grad.setColorAt(0.45, QColor("#CBD5E1"))
        torso_grad.setColorAt(1.0, QColor("#64748B"))
        p.setPen(QPen(QColor(255, 255, 255, 70), 1.0))
        p.setBrush(QBrush(torso_grad))
        torso_path = QPainterPath()
        torso_path.addRoundedRect(torso_rect, 28 * scale, 28 * scale)
        p.drawPath(torso_path)

        # Chest glowing MH core
        core_center = QPointF(cx, rcy + 58 * scale)
        core_glow = QRadialGradient(core_center, 18 * scale)
        core_glow.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 220))
        core_glow.setColorAt(0.65, QColor(37, 99, 235, 130))
        core_glow.setColorAt(1.0, QColor(15, 23, 42, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(core_glow)
        p.drawEllipse(core_center, 18 * scale, 18 * scale)

        p.setBrush(QColor("#0B1220"))
        p.setPen(QPen(accent, 1.8 * scale))
        p.drawEllipse(core_center, 12.5 * scale, 12.5 * scale)

        p.setPen(QColor("#E0F2FE"))
        p.setFont(QFont("Segoe UI", max(7, int(8.5 * scale)), QFont.Weight.Bold))
        p.drawText(
            QRectF(cx - 14 * scale, rcy + 48 * scale, 28 * scale, 20 * scale),
            Qt.AlignmentFlag.AlignCenter,
            "MH",
        )

        # 4. Neck shadow
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#1E293B"))
        p.drawRoundedRect(QRectF(cx - 12 * scale, rcy + 24 * scale, 24 * scale, 14 * scale), 5 * scale, 5 * scale)

        # 5. Antenna
        p.setPen(QPen(QColor("#CBD5E1"), 2.4 * scale))
        p.drawLine(QPointF(cx, rcy - 44 * scale), QPointF(cx, rcy - 62 * scale))
        ant_glow = QRadialGradient(QPointF(cx, rcy - 65 * scale), 10 * scale)
        ant_glow.setColorAt(0.0, accent)
        ant_glow.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ant_glow)
        p.drawEllipse(QPointF(cx, rcy - 65 * scale), 10 * scale, 10 * scale)
        p.setBrush(QColor("#E0F2FE"))
        p.drawEllipse(QPointF(cx, rcy - 65 * scale), 4.2 * scale, 4.2 * scale)

        # 6. Side Ear Pods
        for side in (-1, 1):
            ear_rect = QRectF(
                cx + side * 50 * scale - 9 * scale,
                rcy - 20 * scale,
                18 * scale,
                34 * scale,
            )
            ear_grad = QLinearGradient(ear_rect.topLeft(), ear_rect.bottomRight())
            ear_grad.setColorAt(0.0, QColor("#E2E8F0"))
            ear_grad.setColorAt(1.0, QColor("#475569"))
            p.setPen(QPen(accent, 1.2 * scale))
            p.setBrush(QBrush(ear_grad))
            p.drawRoundedRect(ear_rect, 8 * scale, 8 * scale)

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(accent)
            p.drawRoundedRect(
                QRectF(cx + side * 52 * scale - 2.5 * scale, rcy - 11 * scale, 5 * scale, 16 * scale),
                2.5 * scale,
                2.5 * scale,
            )

        # 7. Head Shell (3D metallic rounded capsule)
        head_rect = QRectF(cx - 50 * scale, rcy - 44 * scale, 100 * scale, 74 * scale)
        head_grad = QRadialGradient(cx - 18 * scale, rcy - 28 * scale, 85 * scale)
        head_grad.setColorAt(0.0, QColor("#FFFFFF"))
        head_grad.setColorAt(0.5, QColor("#DCE4F0"))
        head_grad.setColorAt(1.0, QColor("#64748B"))
        p.setPen(QPen(QColor(255, 255, 255, 110), 1.2))
        p.setBrush(QBrush(head_grad))
        p.drawRoundedRect(head_rect, 34 * scale, 34 * scale)

        # 8. Dark Glass Visor
        visor_rect = QRectF(cx - 38 * scale, rcy - 30 * scale, 76 * scale, 48 * scale)
        visor_grad = QLinearGradient(visor_rect.topLeft(), visor_rect.bottomRight())
        visor_grad.setColorAt(0.0, QColor("#060B14"))
        visor_grad.setColorAt(1.0, QColor("#0F172A"))
        p.setPen(QPen(QColor(56, 189, 248, 95), 1.2))
        p.setBrush(QBrush(visor_grad))
        p.drawRoundedRect(visor_rect, 22 * scale, 22 * scale)

        # 9. Glowing Cyan Eyes (with single-click wink support)
        blink = 0.25 if (int(self._phase * 2) % 97 == 0) else 1.0
        winking = self._wink_frames > 0
        for side in (-1, 1):
            ex = cx + side * 16 * scale
            ey = rcy - 10 * scale
            if winking and side == 1:
                # Cute glowing wink arc on right eye
                wink_pen = QPen(QColor("#E0F2FE"), max(1.8, 3.0 * scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                p.setPen(wink_pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                wink_rect = QRectF(ex - 9 * scale, ey - 3 * scale, 18 * scale, 10 * scale)
                p.drawArc(wink_rect, 20 * 16, 140 * 16)
                continue
            eg = QRadialGradient(QPointF(ex, ey), 14 * scale)
            eg.setColorAt(0.0, QColor("#E0F2FE"))
            eg.setColorAt(0.4, accent)
            eg.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(eg)
            p.drawEllipse(QPointF(ex, ey), 13 * scale, 13 * scale * blink)
            p.setBrush(QColor("#F0F9FF"))
            p.drawEllipse(QPointF(ex, ey), 5.8 * scale, 6.2 * scale * blink)

        # 10. Visor Voice Waveform Mouth
        bar_count = 7
        bar_w = 2.6 * scale
        gap = 4.6 * scale
        start_x = cx - ((bar_count - 1) * gap) / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        for i in range(bar_count):
            amp = 0.35 if self._state == "idle" else 0.95
            bh = (3.5 + abs(math.sin(self._phase * 1.8 + i * 0.85)) * 8.5 * amp) * scale
            bx = start_x + i * gap - bar_w / 2.0
            by = rcy + 7 * scale - bh / 2.0
            p.drawRoundedRect(QRectF(bx, by, bar_w, bh), 1.3 * scale, 1.3 * scale)

        # 11. Floating Status Pill at bottom (full mode only)
        if not self._compact and not self._mini:
            pill_w = min(w - 20, 212 * scale)
            pill_h = 36 * scale
            pill_rect = QRectF(cx - pill_w / 2.0, h - pill_h - 6, pill_w, pill_h)
            p.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
            p.setBrush(QColor(11, 16, 28, 232))
            p.drawRoundedRect(pill_rect, 11 * scale, 11 * scale)

            # Green/Accent status dot
            dot_x = pill_rect.left() + 14 * scale
            dot_y = pill_rect.center().y() + 4 * scale
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(accent)
            p.drawEllipse(QPointF(dot_x, dot_y), 3.6 * scale, 3.6 * scale)

            p.setPen(QColor("#64748B"))
            p.setFont(QFont("Segoe UI", max(6, int(7 * scale)), QFont.Weight.Bold))
            p.drawText(
                QRectF(pill_rect.left() + 14 * scale, pill_rect.top() + 3 * scale, pill_w - 50 * scale, 12 * scale),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "CURRENT STATUS",
            )
            p.setPen(QColor("#F8FAFC"))
            p.setFont(QFont("Segoe UI", max(8, int(9.5 * scale)), QFont.Weight.DemiBold))
            p.drawText(
                QRectF(pill_rect.left() + 23 * scale, pill_rect.top() + 14 * scale, pill_w - 60 * scale, 18 * scale),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                self._status_text(),
            )

            # Mini waveform on right side of pill
            p.setBrush(accent)
            for i in range(4):
                mh = (4.0 + abs(math.sin(self._phase * 2.0 + i * 1.1)) * 9.0) * scale
                mx = pill_rect.right() - (26 - i * 5) * scale
                my = pill_rect.center().y() - mh / 2.0
                p.drawRoundedRect(QRectF(mx, my, 2.5 * scale, mh), 1.2 * scale, 1.2 * scale)
