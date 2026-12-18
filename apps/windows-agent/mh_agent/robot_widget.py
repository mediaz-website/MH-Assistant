"""3D Animated Futuristic MH Assistant Robot widget (code-drawn, reference-inspired)."""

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
    """Smooth 3D-shaded animated futuristic MH Assistant robot with arms, legs, dance & wink."""

    clicked = Signal()
    double_clicked = Signal()

    def __init__(
        self,
        compact: bool = False,
        mini: bool = False,
        dance: bool = False,
        splash_blink: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._compact = compact
        self._mini = mini
        self._always_dance = dance
        self._splash_blink = splash_blink
        self._hovering = False
        self._press_pos = None
        self._dragged = False
        self._state = "idle"
        self._phase = 0.0
        self._wink_frames = 0
        self._bounce_frames = 0
        self._dance_frames = 0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setToolTip("Hover / Click: Dance & Wink  •  Double-click: Switch Theme")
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

    def set_dancing(self, dancing: bool) -> None:
        """Enable or disable continuous dance animation (e.g. on Splash screen)."""
        self._always_dance = bool(dancing)
        self.update()

    def stop(self) -> None:
        """Stop animation timer cleanly (used by splash screen on close)."""
        if self._timer.isActive():
            self._timer.stop()

    def trigger_wink(self) -> None:
        """Animate a cheerful wink + dance bounce."""
        self._wink_frames = 22
        self._bounce_frames = 20
        self._dance_frames = 45
        self.update()

    def _on_single_click_confirmed(self) -> None:
        self.trigger_wink()
        self.clicked.emit()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovering = True
        if self._wink_frames == 0:
            self._wink_frames = 14
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovering = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            self._dragged = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._press_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            if (event.globalPosition().toPoint() - self._press_pos).manhattanLength() > 5:
                self._dragged = True
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and not self._dragged:
            self._click_timer.start()
        self._press_pos = None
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

    def _is_dancing(self) -> bool:
        return self._always_dance or self._hovering or self._dance_frames > 0

    def _tick(self) -> None:
        dancing = self._is_dancing()
        speed = 0.22 if dancing else {
            "idle": 0.06,
            "listening": 0.14,
            "thinking": 0.17,
            "speaking": 0.19,
            "error": 0.09,
        }.get(self._state, 0.06)
        self._phase = (self._phase + speed) % (math.tau * 100)
        if self._wink_frames > 0:
            self._wink_frames -= 1
        if self._bounce_frames > 0:
            self._bounce_frames -= 1
        if self._dance_frames > 0:
            self._dance_frames -= 1
        self.update()

    def _accent_color(self) -> QColor:
        return {
            "idle": QColor("#38BDF8"),
            "listening": QColor("#10B981"),
            "thinking": QColor("#F59E0B"),
            "speaking": QColor("#60A5FA"),
            "error": QColor("#EF4444"),
        }.get(self._state, QColor("#38BDF8"))

    def _status_text(self) -> str:
        if self._is_dancing():
            return "Dancing & Ready!"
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
        dancing = self._is_dancing()
        cx = w / 2.0
        cy = h * (0.46 if self._mini else (0.42 if self._compact else 0.40))
        denom = 175.0 if self._mini else (215.0 if self._compact else 290.0)
        scale = min(w, h) / denom

        dance_sway = math.sin(self._phase * 1.4) * (6.0 * scale if dancing else 0.0)
        extra_bounce = (
            math.sin((20 - self._bounce_frames) * 0.45) * 6.5 * scale
            if self._bounce_frames > 0
            else 0.0
        )
        bob = math.sin(self._phase) * (7.5 if dancing else 4.0) * scale - abs(extra_bounce)
        accent = self._accent_color()
        violet = QColor("#A855F7")
        copper = QColor("#F97316")

        # 1 & 2. Ambient glow + orbital rings (skip in mini mode so floating robot has zero background)
        if not self._mini:
            glow = QRadialGradient(cx + dance_sway * 0.3, cy + bob * 0.4, 130 * scale)
            glow.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 75))
            glow.setColorAt(0.5, QColor(139, 92, 246, 36))
            glow.setColorAt(1.0, QColor(8, 11, 18, 0))
            p.fillRect(self.rect(), glow)

            for idx, radius in enumerate((84 * scale, 110 * scale)):
                pulse = math.sin(self._phase * 0.7 - idx * 0.9) * 14
                alpha = max(16, min(85, int(44 - idx * 12 + pulse)))
                pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), alpha), 1.1)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(cx, cy), radius, radius)

        rcx = cx + dance_sway * 0.5
        rcy = cy + bob

        # 3. Articulated Legs & Futuristic Boots (animated kick/tap when dancing)
        for side in (-1, 1):
            leg_swing = math.sin(self._phase * 1.6 + (0 if side == -1 else math.pi)) * (8.0 * scale if dancing else 1.2 * scale)
            lx = rcx + side * 20 * scale
            ly_top = rcy + 74 * scale
            ly_bot = ly_top + 26 * scale - abs(leg_swing) * 0.55

            # Thigh/shin metallic cylinder
            leg_grad = QLinearGradient(lx - 8 * scale, ly_top, lx + 8 * scale, ly_bot)
            leg_grad.setColorAt(0.0, QColor("#E2E8F0"))
            leg_grad.setColorAt(1.0, QColor("#475569"))
            p.setPen(QPen(QColor(15, 23, 42, 160), 1.0))
            p.setBrush(QBrush(leg_grad))
            p.drawRoundedRect(QRectF(lx - 8 * scale, ly_top, 16 * scale, max(12 * scale, ly_bot - ly_top)), 7 * scale, 7 * scale)

            # Knee joint ring
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#1E293B"))
            p.drawEllipse(QPointF(lx, ly_top + 8 * scale), 5.5 * scale, 4.5 * scale)

            # Futuristic boot/foot with copper toe accent (ref image 1)
            boot_rect = QRectF(lx - 11 * scale, ly_bot - 4 * scale, 22 * scale, 12 * scale)
            boot_grad = QLinearGradient(boot_rect.topLeft(), boot_rect.bottomRight())
            boot_grad.setColorAt(0.0, QColor("#CBD5E1"))
            boot_grad.setColorAt(1.0, QColor("#334155"))
            p.setPen(QPen(accent, 0.9 * scale))
            p.setBrush(QBrush(boot_grad))
            p.drawRoundedRect(boot_rect, 6 * scale, 6 * scale)
            # Copper toe stripe
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(copper)
            p.drawRoundedRect(QRectF(lx + side * 4 * scale - 3 * scale, ly_bot + 1 * scale, 6 * scale, 3 * scale), 1.5 * scale, 1.5 * scale)

        # 4. Articulated Arms & Hands (waving/dancing!)
        for side in (-1, 1):
            arm_wave = math.sin(self._phase * 1.8 + (0.0 if side == -1 else math.pi * 0.85))
            lift = (arm_wave * 18.0 * scale) if dancing else (arm_wave * 3.0 * scale)
            sx = rcx + side * 44 * scale
            sy = rcy + 36 * scale
            hx = sx + side * (16 * scale + (6 * scale if dancing else 0))
            hy = sy + 20 * scale - lift

            # Shoulder joint
            p.setPen(QPen(violet, 1.1 * scale))
            p.setBrush(QColor("#1E293B"))
            p.drawEllipse(QPointF(sx, sy), 8 * scale, 8 * scale)

            # Arm segment
            arm_pen = QPen(QColor("#CBD5E1"), 9.5 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(arm_pen)
            p.drawLine(QPointF(sx, sy), QPointF(hx, hy))

            # Hand / 3D palm + glowing knuckle
            p.setPen(QPen(accent, 1.1 * scale))
            p.setBrush(QColor("#F8FAFC"))
            p.drawEllipse(QPointF(hx, hy), 7.5 * scale, 7.5 * scale)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(accent)
            p.drawEllipse(QPointF(hx, hy), 2.8 * scale, 2.8 * scale)

        # 5. Torso / Chest Plate (3D metallic pearlescent gradient)
        torso_rect = QRectF(rcx - 42 * scale, rcy + 28 * scale, 84 * scale, 52 * scale)
        torso_grad = QLinearGradient(torso_rect.left(), torso_rect.top(), torso_rect.right(), torso_rect.bottom())
        torso_grad.setColorAt(0.0, QColor("#F8FAFC"))
        torso_grad.setColorAt(0.5, QColor("#CBD5E1"))
        torso_grad.setColorAt(1.0, QColor("#64748B"))
        p.setPen(QPen(QColor(255, 255, 255, 90), 1.0))
        p.setBrush(QBrush(torso_grad))
        torso_path = QPainterPath()
        torso_path.addRoundedRect(torso_rect, 24 * scale, 24 * scale)
        p.drawPath(torso_path)

        # Chest glowing MH core (ref image 2)
        core_center = QPointF(rcx, rcy + 52 * scale)
        core_glow = QRadialGradient(core_center, 18 * scale)
        core_glow.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 220))
        core_glow.setColorAt(0.65, QColor(37, 99, 235, 120))
        core_glow.setColorAt(1.0, QColor(15, 23, 42, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(core_glow)
        p.drawEllipse(core_center, 18 * scale, 18 * scale)

        p.setBrush(QColor("#0B1220"))
        p.setPen(QPen(accent, 1.9 * scale))
        p.drawEllipse(core_center, 12.0 * scale, 12.0 * scale)

        p.setPen(QColor("#E0F2FE"))
        p.setFont(QFont("Segoe UI", max(6, int(8.0 * scale)), QFont.Weight.Bold))
        p.drawText(
            QRectF(rcx - 14 * scale, rcy + 42 * scale, 28 * scale, 20 * scale),
            Qt.AlignmentFlag.AlignCenter,
            "MH",
        )

        # 6. Neck
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#1E293B"))
        p.drawRoundedRect(QRectF(rcx - 11 * scale, rcy + 20 * scale, 22 * scale, 12 * scale), 5 * scale, 5 * scale)

        # 7. Copper Headphone Cables + Antenna (ref image 1)
        p.setPen(QPen(copper, max(1.4, 2.0 * scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for side in (-1, 1):
            cable = QPainterPath()
            cable.moveTo(rcx + side * 46 * scale, rcy - 22 * scale)
            cable.quadTo(
                rcx + side * 34 * scale,
                rcy - 52 * scale,
                rcx + side * 14 * scale,
                rcy - 46 * scale,
            )
            p.drawPath(cable)

        p.setPen(QPen(QColor("#CBD5E1"), 2.2 * scale))
        p.drawLine(QPointF(rcx, rcy - 46 * scale), QPointF(rcx, rcy - 62 * scale))
        ant_glow = QRadialGradient(QPointF(rcx, rcy - 65 * scale), 9 * scale)
        ant_glow.setColorAt(0.0, accent)
        ant_glow.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ant_glow)
        p.drawEllipse(QPointF(rcx, rcy - 65 * scale), 9 * scale, 9 * scale)
        p.setBrush(QColor("#E0F2FE"))
        p.drawEllipse(QPointF(rcx, rcy - 65 * scale), 3.8 * scale, 3.8 * scale)

        # 8. Side Headphones / Ear Pods with Purple+Cyan Glow (ref image 1 & 2)
        for side in (-1, 1):
            ear_rect = QRectF(
                rcx + side * 49 * scale - 9 * scale,
                rcy - 22 * scale,
                18 * scale,
                34 * scale,
            )
            ear_grad = QLinearGradient(ear_rect.topLeft(), ear_rect.bottomRight())
            ear_grad.setColorAt(0.0, QColor("#E2E8F0"))
            ear_grad.setColorAt(1.0, QColor("#334155"))
            p.setPen(QPen(violet, 1.5 * scale))
            p.setBrush(QBrush(ear_grad))
            p.drawRoundedRect(ear_rect, 8 * scale, 8 * scale)

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(violet)
            p.drawRoundedRect(
                QRectF(rcx + side * 51 * scale - 2.5 * scale, rcy - 12 * scale, 5 * scale, 15 * scale),
                2.5 * scale,
                2.5 * scale,
            )

        # 9. Head Shell (3D metallic pearlescent capsule)
        head_rect = QRectF(rcx - 48 * scale, rcy - 46 * scale, 96 * scale, 72 * scale)
        head_grad = QRadialGradient(rcx - 16 * scale, rcy - 30 * scale, 82 * scale)
        head_grad.setColorAt(0.0, QColor("#FFFFFF"))
        head_grad.setColorAt(0.55, QColor("#DCE4F0"))
        head_grad.setColorAt(1.0, QColor("#64748B"))
        p.setPen(QPen(QColor(255, 255, 255, 130), 1.2))
        p.setBrush(QBrush(head_grad))
        p.drawRoundedRect(head_rect, 33 * scale, 33 * scale)

        # 10. Dark Glass Visor with Glowing Rim (ref image 2)
        visor_rect = QRectF(rcx - 37 * scale, rcy - 32 * scale, 74 * scale, 47 * scale)
        visor_grad = QLinearGradient(visor_rect.topLeft(), visor_rect.bottomRight())
        visor_grad.setColorAt(0.0, QColor("#040812"))
        visor_grad.setColorAt(1.0, QColor("#0F172A"))
        p.setPen(QPen(accent, 1.8 * scale))
        p.setBrush(QBrush(visor_grad))
        p.drawRoundedRect(visor_rect, 21 * scale, 21 * scale)

        # 11. Glowing Eyes (Warm White blink on splash, Cyan ring + wink otherwise)
        if self._splash_blink:
            blink_cycle = int(self._phase * 8) % 28
            blink = 0.14 if blink_cycle in (0, 1, 2) else 1.0
        else:
            blink = 0.25 if (int(self._phase * 2) % 97 == 0) else 1.0
        winking = (not self._splash_blink) and (self._wink_frames > 0)
        eye_ring_color = QColor("#FEF3C7") if self._splash_blink else QColor("#38BDF8")
        eye_glow_color = QColor("#FFF7E6") if self._splash_blink else accent
        for side in (-1, 1):
            ex = rcx + side * 16 * scale
            ey = rcy - 12 * scale
            if winking and side == 1:
                wink_pen = QPen(QColor("#E0F2FE"), max(1.8, 3.0 * scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                p.setPen(wink_pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                wink_rect = QRectF(ex - 9 * scale, ey - 3 * scale, 18 * scale, 10 * scale)
                p.drawArc(wink_rect, 20 * 16, 140 * 16)
                continue

            eg = QRadialGradient(QPointF(ex, ey), 14 * scale)
            eg.setColorAt(0.0, QColor(eye_glow_color.red(), eye_glow_color.green(), eye_glow_color.blue(), 160))
            eg.setColorAt(1.0, QColor(eye_glow_color.red(), eye_glow_color.green(), eye_glow_color.blue(), 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(eg)
            p.drawEllipse(QPointF(ex, ey), 13 * scale, 13 * scale * blink)

            # Outer glowing ring
            p.setPen(QPen(eye_ring_color, max(1.6, 2.8 * scale)))
            p.setBrush(QColor("#1F1A12") if self._splash_blink else QColor("#060D1A"))
            p.drawEllipse(QPointF(ex, ey), 8.2 * scale, 8.2 * scale * blink)

            # Specular highlight dot
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#FFFBEB") if self._splash_blink else QColor("#E0F2FE"))
            p.drawEllipse(QPointF(ex - 2.4 * scale, ey - 2.4 * scale * blink), 2.1 * scale, 2.1 * scale * blink)

        # 12. Visor Voice Waveform / Smile Mouth
        bar_count = 7
        bar_w = 2.4 * scale
        gap = 4.4 * scale
        start_x = rcx - ((bar_count - 1) * gap) / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        for i in range(bar_count):
            amp = 0.85 if dancing else (0.35 if self._state == "idle" else 0.95)
            bh = (3.0 + abs(math.sin(self._phase * 1.8 + i * 0.85)) * 7.0 * amp) * scale
            bx = start_x + i * gap - bar_w / 2.0
            by = rcy + 5 * scale - bh / 2.0
            p.drawRoundedRect(QRectF(bx, by, bar_w, bh), 1.2 * scale, 1.2 * scale)

        # 13. Floating Status Pill at bottom (full mode only)
        if not self._compact and not self._mini:
            pill_w = min(w - 20, 212 * scale)
            pill_h = 34 * scale
            pill_rect = QRectF(cx - pill_w / 2.0, h - pill_h - 4, pill_w, pill_h)
            p.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
            p.setBrush(QColor(11, 16, 28, 232))
            p.drawRoundedRect(pill_rect, 11 * scale, 11 * scale)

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

            p.setBrush(accent)
            for i in range(4):
                mh = (4.0 + abs(math.sin(self._phase * 2.0 + i * 1.1)) * 9.0) * scale
                mx = pill_rect.right() - (26 - i * 5) * scale
                my = pill_rect.center().y() - mh / 2.0
                p.drawRoundedRect(QRectF(mx, my, 2.5 * scale, mh), 1.2 * scale, 1.2 * scale)
