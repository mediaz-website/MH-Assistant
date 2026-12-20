"""Full-Screen 3D Animated Robot Splash, New-User Onboarding, Multi-Auth & Razorpay UI."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .commercial_plans import COMMERCIAL_PLANS, RazorpayBillingService
from .customer_platform import CustomerPlatformStore, CustomerSession


def _session_file_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant"
    base.mkdir(parents=True, exist_ok=True)
    return base / "customer_session.json"


def _customer_db_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant"
    base.mkdir(parents=True, exist_ok=True)
    return base / "customers.db"


def load_saved_customer_session() -> dict[str, Any] | None:
    p = _session_file_path()
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("customer_id"):
            return data
    except Exception:
        pass
    return None


def save_customer_session(session: CustomerSession, device_label: str = "", language: str = "Hinglish") -> None:
    payload = {
        "customer_id": session.customer_id,
        "email": session.email,
        "phone": session.phone,
        "display_name": session.display_name,
        "auth_method": session.auth_method,
        "plan_tier": session.plan_tier,
        "autonomy_mode": session.autonomy_mode.value,
        "device_label": device_label,
        "language": language,
    }
    _session_file_path().write_text(json.dumps(payload, indent=2), encoding="utf-8")


class Robot3DCanvas(QWidget):
    """Lightweight 3D perspective-projected animated robot & orbiting rings using QPainter."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._angle = 0.0
        self._pulse = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(24)  # ~42 FPS, low CPU

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        self._angle += 0.045
        self._pulse += 0.08
        self.update()

    @staticmethod
    def _project(x: float, y: float, z: float, yaw: float, pitch: float, cx: float, cy: float, scale: float) -> QPointF:
        # Rotate around Y (yaw) then X (pitch)
        x1 = x * math.cos(yaw) - z * math.sin(yaw)
        z1 = x * math.sin(yaw) + z * math.cos(yaw)
        y2 = y * math.cos(pitch) - z1 * math.sin(pitch)
        z2 = y * math.sin(pitch) + z1 * math.cos(pitch)
        depth = 4.2 + z2
        factor = scale / max(1.2, depth)
        return QPointF(cx + x1 * factor, cy + y2 * factor)

    def paintEvent(self, _event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        cx, cy = w / 2.0, h / 2.0
        scale = min(w, h) * 0.55

        # Deep space dark gradient
        bg = QRadialGradient(cx, cy, max(w, h) * 0.65)
        bg.setColorAt(0.0, QColor("#111B33"))
        bg.setColorAt(0.5, QColor("#0B0D14"))
        bg.setColorAt(1.0, QColor("#050507"))
        p.fillRect(self.rect(), bg)

        yaw = math.sin(self._angle * 0.7) * 0.55
        pitch = math.cos(self._angle * 0.5) * 0.22 + math.sin(self._pulse) * 0.04
        bob_y = math.sin(self._pulse) * 0.08

        # Orbiting 3D tech rings
        for ring_r, tilt, color in ((1.65, 0.45, "#2563EB"), (1.95, -0.35, "#38BDF8")):
            pen = QPen(QColor(color), 1.6)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            pts: list[QPointF] = []
            for i in range(49):
                t = (i / 48.0) * math.tau
                rx = math.cos(t) * ring_r
                rz = math.sin(t) * ring_r
                ry = math.sin(t + self._angle) * tilt + bob_y
                pts.append(self._project(rx, ry, rz, self._angle * 0.5, 0.28, cx, cy, scale))
            for i in range(len(pts) - 1):
                p.drawLine(pts[i], pts[i + 1])

        # 3D Robot Head Cube vertices
        hw, hh, hd = 0.78, 0.62, 0.65
        verts = [
            (-hw, -hh + bob_y, -hd), (hw, -hh + bob_y, -hd),
            (hw, hh + bob_y, -hd), (-hw, hh + bob_y, -hd),
            (-hw, -hh + bob_y, hd), (hw, -hh + bob_y, hd),
            (hw, hh + bob_y, hd), (-hw, hh + bob_y, hd),
        ]
        proj = [self._project(vx, vy, vz, yaw, pitch, cx, cy, scale) for vx, vy, vz in verts]
        edges = [
            (0, 1), (1, 2), (2, 3), (3, 0),
            (4, 5), (5, 6), (6, 7), (7, 4),
            (0, 4), (1, 5), (2, 6), (3, 7),
        ]
        # Glowing back + front wireframe
        p.setPen(QPen(QColor(59, 130, 246, 120), 2.0))
        for a, b in edges[4:]:
            p.drawLine(proj[a], proj[b])
        p.setPen(QPen(QColor("#60A5FA"), 2.6))
        for a, b in edges[:4]:
            p.drawLine(proj[a], proj[b])

        # 3D Antenna
        ant_base = self._project(0.0, -hh + bob_y, 0.0, yaw, pitch, cx, cy, scale)
        ant_tip = self._project(0.0, -hh - 0.36 + bob_y, 0.0, yaw, pitch, cx, cy, scale)
        p.setPen(QPen(QColor("#93C5FD"), 2.4))
        p.drawLine(ant_base, ant_tip)
        glow_alpha = int(160 + 95 * math.sin(self._pulse * 2.0))
        p.setBrush(QColor(56, 189, 248, max(60, min(255, glow_alpha))))
        p.drawEllipse(ant_tip, 7, 7)

        # 3D Glowing Visor Eyes on front face (z = -hd)
        eye_y = -0.05 + bob_y
        for ex in (-0.30, 0.30):
            ep = self._project(ex, eye_y, -hd - 0.04, yaw, pitch, cx, cy, scale)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(56, 189, 248, 90))
            p.drawEllipse(ep, 16, 16)
            p.setBrush(QColor("#E0F2FE"))
            p.drawEllipse(ep, 7, 7)

        # 3D Smile / Voice Wave
        p.setPen(QPen(QColor("#38BDF8"), 2.5))
        wave_pts: list[QPointF] = []
        for i in range(9):
            wx = -0.34 + (i / 8.0) * 0.68
            wy = 0.28 + bob_y + math.sin(self._pulse * 2.5 + i) * 0.04
            wave_pts.append(self._project(wx, wy, -hd - 0.03, yaw, pitch, cx, cy, scale))
        for i in range(len(wave_pts) - 1):
            p.drawLine(wave_pts[i], wave_pts[i + 1])

        # 3D Torso & Animated Typing Robot Arms
        torso_pts = [
            self._project(-0.55, hh + 0.08 + bob_y, -0.35, yaw, pitch, cx, cy, scale),
            self._project(0.55, hh + 0.08 + bob_y, -0.35, yaw, pitch, cx, cy, scale),
            self._project(0.45, hh + 0.72 + bob_y, -0.35, yaw, pitch, cx, cy, scale),
            self._project(-0.45, hh + 0.72 + bob_y, -0.35, yaw, pitch, cx, cy, scale),
        ]
        p.setPen(QPen(QColor("#3B82F6"), 2.0))
        for i in range(4):
            p.drawLine(torso_pts[i], torso_pts[(i + 1) % 4])

        # Animated Left & Right Arms typing on holographic keyboard
        for side, phase_off in ((-1.0, 0.0), (1.0, math.pi)):
            shoulder = self._project(side * 0.62, hh + 0.16 + bob_y, -0.30, yaw, pitch, cx, cy, scale)
            elbow = self._project(
                side * 0.85,
                hh + 0.48 + bob_y + math.sin(self._pulse * 4.5 + phase_off) * 0.05,
                -0.65,
                yaw,
                pitch,
                cx,
                cy,
                scale,
            )
            hand = self._project(
                side * 0.34 + math.cos(self._pulse * 5.5 + phase_off) * 0.08,
                hh + 0.56 + bob_y + math.sin(self._pulse * 7.0 + phase_off) * 0.06,
                -1.08,
                yaw,
                pitch,
                cx,
                cy,
                scale,
            )
            p.setPen(QPen(QColor("#60A5FA"), 3.0))
            p.drawLine(shoulder, elbow)
            p.drawLine(elbow, hand)
            p.setBrush(QColor("#38BDF8"))
            p.drawEllipse(hand, 5, 5)

        # 3D Holographic Computer Screen & Keyboard in front of Robot
        scr_y_top = hh + 0.02
        scr_y_bot = hh + 0.58
        scr_z = -1.25
        scr_verts = [
            self._project(-0.88, scr_y_top, scr_z, yaw * 0.5, pitch * 0.5, cx, cy, scale),
            self._project(0.88, scr_y_top, scr_z, yaw * 0.5, pitch * 0.5, cx, cy, scale),
            self._project(0.88, scr_y_bot, scr_z, yaw * 0.5, pitch * 0.5, cx, cy, scale),
            self._project(-0.88, scr_y_bot, scr_z, yaw * 0.5, pitch * 0.5, cx, cy, scale),
        ]
        p.setPen(QPen(QColor("#38BDF8"), 2.2))
        p.setBrush(QColor(14, 165, 233, 28))
        p.drawPolygon(scr_verts)

        # Animated Code / Task Lines inside 3D Monitor
        for row in range(5):
            ly = scr_y_top + 0.09 + row * 0.095
            line_w = 0.45 + 0.25 * math.sin(self._pulse * 2.2 + row * 1.1)
            p1 = self._project(-0.72, ly, scr_z, yaw * 0.5, pitch * 0.5, cx, cy, scale)
            p2 = self._project(-0.72 + line_w * 1.5, ly, scr_z, yaw * 0.5, pitch * 0.5, cx, cy, scale)
            p.setPen(QPen(QColor("#10B981") if row % 2 == 0 else QColor("#93C5FD"), 2.0))
            p.drawLine(p1, p2)

        # Sweeping Laser Scan Line on 3D Monitor
        scan_y = scr_y_top + ((math.sin(self._pulse * 1.8) + 1.0) * 0.5) * (scr_y_bot - scr_y_top)
        sp1 = self._project(-0.86, scan_y, scr_z, yaw * 0.5, pitch * 0.5, cx, cy, scale)
        sp2 = self._project(0.86, scan_y, scr_z, yaw * 0.5, pitch * 0.5, cx, cy, scale)
        p.setPen(QPen(QColor(56, 189, 248, 210), 2.5))
        p.drawLine(sp1, sp2)

        # Floating Holographic Keyboard Base
        kb_verts = [
            self._project(-0.72, scr_y_bot + 0.08, -0.95, yaw * 0.5, pitch * 0.5, cx, cy, scale),
            self._project(0.72, scr_y_bot + 0.08, -0.95, yaw * 0.5, pitch * 0.5, cx, cy, scale),
            self._project(0.82, scr_y_bot + 0.18, -1.24, yaw * 0.5, pitch * 0.5, cx, cy, scale),
            self._project(-0.82, scr_y_bot + 0.18, -1.24, yaw * 0.5, pitch * 0.5, cx, cy, scale),
        ]
        p.setPen(QPen(QColor("#60A5FA"), 1.6))
        p.setBrush(QColor(37, 99, 235, 36))
        p.drawPolygon(kb_verts)

        # Orbiting Data Packets from Robot to Computer Screen
        for i in range(4):
            t_pkt = (self._pulse * 0.6 + i * 0.25) % 1.0
            px_3d = math.sin(t_pkt * math.tau + i) * 0.35
            py_3d = (0.1 + bob_y) * (1.0 - t_pkt) + (scr_y_top + 0.2) * t_pkt
            pz_3d = (-hd) * (1.0 - t_pkt) + scr_z * t_pkt
            pt = self._project(px_3d, py_3d, pz_3d, yaw * 0.7, pitch * 0.7, cx, cy, scale)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#38BDF8"))
            p.drawEllipse(pt, 4, 4)


class FullScreen3DRobotSplash(QDialog):
    """Full-screen 3D animated robot splash screen shown on startup."""

    finished_splash = Signal()

    def __init__(self, duration_ms: int = 2400, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setStyleSheet("background-color: #050507; color: #FFFFFF;")
        self._progress = 0
        self._step_ms = max(20, duration_ms // 50)

        root = QVBoxLayout(self)
        root.setContentsMargins(40, 32, 40, 40)
        root.setSpacing(6)
        root.addStretch(1)

        from .robot_widget import Robot3DWidget

        self.canvas = Robot3DWidget(compact=True, dance=False, splash_blink=True, parent=self)
        self.canvas.setFixedSize(200, 200)
        root.addWidget(self.canvas, 0, Qt.AlignmentFlag.AlignCenter)

        ready_lbl = QLabel("Ready to assist")
        ready_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ready_lbl.setStyleSheet("color: #94A3B8; font-size: 8px; font-weight: 500; background: transparent;")
        root.addWidget(ready_lbl)

        title = QLabel("MH ASSISTANT")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        title.setStyleSheet("color: #E2E8F0; letter-spacing: 2px; background: transparent;")
        root.addWidget(title)

        sub = QLabel("Loading...")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet("color: #64748B; font-size: 8px; font-weight: 500; background: transparent;")
        root.addWidget(sub)

        bar_row = QHBoxLayout()
        bar_row.addStretch(1)
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(200)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet(
            "QProgressBar { background:#16161D; border:1px solid #2563EB; border-radius:4px; height:5px; }"
            "QProgressBar::chunk { background:#38BDF8; border-radius:3px; }"
        )
        bar_row.addWidget(self.progress_bar)
        bar_row.addStretch(1)
        root.addLayout(bar_row)
        root.addStretch(1)

        self._prog_timer = QTimer(self)
        self._prog_timer.timeout.connect(self._advance)
        self._prog_timer.start(self._step_ms)

    def _advance(self) -> None:
        self._progress += 2
        self.progress_bar.setValue(min(100, self._progress))
        if self._progress >= 100:
            self._prog_timer.stop()
            self.canvas.stop()
            self.accept()
            self.finished_splash.emit()


class OnboardingWizardDialog(QDialog):
    """Post-splash short form + Multi-Auth (Mobile OTP / Email+Pass / Direct Email) + Plan + Razorpay."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Welcome to MH Assistant — Quick Setup")
        self.setMinimumSize(680, 560)
        self.setStyleSheet(
            "QDialog { background:#0B0B0F; color:#FFFFFF; }"
            "QLabel { color:#E5E7EB; font-size:13px; }"
            "QLineEdit, QComboBox { background:#14141B; color:#FFF; border:1px solid rgba(255,255,255,0.18); border-radius:8px; padding:10px; font-size:13px; }"
            "QPushButton#PrimaryBtn { background:#2563EB; color:#FFF; border-radius:8px; padding:10px 16px; font-weight:700; }"
            "QPushButton#PrimaryBtn:hover { background:#3B82F6; }"
            "QPushButton#SecondaryBtn { background:#1F2029; color:#E5E7EB; border:1px solid rgba(255,255,255,0.16); border-radius:8px; padding:10px 14px; }"
        )
        self.store = CustomerPlatformStore(_customer_db_path())
        self.billing = RazorpayBillingService()
        self.session: CustomerSession | None = None
        self._generated_otp = ""
        self._selected_plan = "free_trial"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        hdr = QLabel("MH Assistant Quick Setup")
        hdr.setFont(QFont("Segoe UI", 20, QFont.Weight.Bold))
        layout.addWidget(hdr)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_profile_step())
        self.stack.addWidget(self._build_auth_step())
        self.stack.addWidget(self._build_plan_step())
        layout.addWidget(self.stack, 1)

    def _build_profile_step(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(10)
        v.addWidget(QLabel("Step 1 of 3 — Short Profile"))
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Your Name (e.g. Mohd Hasan)")
        self.device_input = QLineEdit()
        self.device_input.setPlaceholderText("Device Name (e.g. My Laptop)")
        self.lang_combo = QComboBox()
        self.lang_combo.addItems(["Hinglish", "English", "Hindi"])
        v.addWidget(self.name_input)
        v.addWidget(self.device_input)
        v.addWidget(self.lang_combo)
        v.addStretch(1)
        nxt = QPushButton("Continue to Sign In →")
        nxt.setObjectName("PrimaryBtn")
        nxt.clicked.connect(lambda: self.stack.setCurrentIndex(1))
        v.addWidget(nxt)
        return w

    def _build_auth_step(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(10)
        v.addWidget(QLabel("Step 2 of 3 — Sign In (Mobile OTP, Email+Password, or Direct Email)"))

        tabs = QTabWidget()
        tabs.setStyleSheet(
            "QTabBar::tab { background:#16161D; color:#9CA3AF; padding:8px 14px; border-radius:6px; margin-right:4px; }"
            "QTabBar::tab:selected { background:#2563EB; color:#FFF; font-weight:700; }"
        )

        # Tab 1: Mobile + OTP
        t_mob = QWidget()
        vm = QVBoxLayout(t_mob)
        self.phone_input = QLineEdit()
        self.phone_input.setPlaceholderText("Mobile Number (e.g. +919876543210)")
        send_otp_btn = QPushButton("Send OTP")
        send_otp_btn.setObjectName("SecondaryBtn")
        send_otp_btn.clicked.connect(self._send_otp)
        self.otp_input = QLineEdit()
        self.otp_input.setPlaceholderText("Enter 6-digit OTP")
        self.otp_hint_lbl = QLabel("")
        verify_otp_btn = QPushButton("Verify OTP & Continue")
        verify_otp_btn.setObjectName("PrimaryBtn")
        verify_otp_btn.clicked.connect(self._verify_otp)
        for widget in (self.phone_input, send_otp_btn, self.otp_input, self.otp_hint_lbl, verify_otp_btn):
            vm.addWidget(widget)
        vm.addStretch(1)
        tabs.addTab(t_mob, "Mobile + OTP")

        # Tab 2: Email + Password
        t_ep = QWidget()
        vep = QVBoxLayout(t_ep)
        self.email_pw_input = QLineEdit()
        self.email_pw_input.setPlaceholderText("Email ID")
        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("Password")
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        login_ep_btn = QPushButton("Login / Create Account")
        login_ep_btn.setObjectName("PrimaryBtn")
        login_ep_btn.clicked.connect(self._auth_email_password)
        for widget in (self.email_pw_input, self.password_input, login_ep_btn):
            vep.addWidget(widget)
        vep.addStretch(1)
        tabs.addTab(t_ep, "Email + Password")

        # Tab 3: Direct Email
        t_de = QWidget()
        vde = QVBoxLayout(t_de)
        self.direct_email_input = QLineEdit()
        self.direct_email_input.setPlaceholderText("Enter Email ID to continue directly")
        direct_btn = QPushButton("Continue with Email")
        direct_btn.setObjectName("PrimaryBtn")
        direct_btn.clicked.connect(self._auth_direct_email)
        vde.addWidget(self.direct_email_input)
        vde.addWidget(direct_btn)
        vde.addStretch(1)
        tabs.addTab(t_de, "Direct Email")

        v.addWidget(tabs, 1)
        self.auth_status_lbl = QLabel("")
        v.addWidget(self.auth_status_lbl)
        return w

    def _build_plan_step(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(10)
        v.addWidget(QLabel("Step 3 of 3 — Select Plan (Razorpay Checkout for Paid / Pro)"))

        row = QHBoxLayout()
        for pid in ("free_trial", "paid", "pro"):
            plan = COMMERCIAL_PLANS[pid]
            card = QFrame()
            card.setStyleSheet("background:#15151E; border:1px solid rgba(255,255,255,0.16); border-radius:10px; padding:10px;")
            cv = QVBoxLayout(card)
            cv.addWidget(QLabel(f"<b>{plan.title}</b>"))
            cv.addWidget(QLabel(f"₹{plan.price_inr} / {plan.billing_cycle}"))
            for hl in plan.highlights:
                cv.addWidget(QLabel(f"• {hl}"))
            btn = QPushButton("Select")
            btn.setObjectName("PrimaryBtn" if pid == "paid" else "SecondaryBtn")
            btn.clicked.connect(lambda _c=False, p_id=pid: self._select_plan(p_id))
            cv.addWidget(btn)
            row.addWidget(card)
        v.addLayout(row)

        self.rzp_box = QFrame()
        self.rzp_box.setStyleSheet("background:#111827; border:1px solid #2563EB; border-radius:10px; padding:12px;")
        rv = QVBoxLayout(self.rzp_box)
        self.rzp_title = QLabel("Razorpay Checkout")
        self.rzp_method = QComboBox()
        self.rzp_method.addItems(["upi", "card", "netbanking"])
        self.rzp_pay_btn = QPushButton("Pay with Razorpay & Activate")
        self.rzp_pay_btn.setObjectName("PrimaryBtn")
        self.rzp_pay_btn.clicked.connect(self._complete_razorpay)
        rv.addWidget(self.rzp_title)
        rv.addWidget(self.rzp_method)
        rv.addWidget(self.rzp_pay_btn)
        self.rzp_box.hide()
        v.addWidget(self.rzp_box)

        self.plan_status_lbl = QLabel("")
        v.addWidget(self.plan_status_lbl)
        return w

    def _send_otp(self) -> None:
        try:
            self._generated_otp = self.store.send_mobile_otp(self.phone_input.text())
            self.otp_hint_lbl.setText(f"OTP sent! (Demo verification OTP: {self._generated_otp})")
        except Exception as exc:  # noqa: BLE001
            self.auth_status_lbl.setText(str(exc))

    def _verify_otp(self) -> None:
        try:
            self.session = self.store.verify_mobile_otp(
                self.phone_input.text(),
                self.otp_input.text(),
                display_name=self.name_input.text(),
            )
            self.stack.setCurrentIndex(2)
        except Exception as exc:  # noqa: BLE001
            self.auth_status_lbl.setText(str(exc))

    def _auth_email_password(self) -> None:
        email = self.email_pw_input.text().strip()
        pw = self.password_input.text()
        try:
            try:
                self.session = self.store.login_email_password(email, pw)
            except PermissionError:
                self.session = self.store.register_email_password(email, pw, self.name_input.text())
            self.stack.setCurrentIndex(2)
        except Exception as exc:  # noqa: BLE001
            self.auth_status_lbl.setText(str(exc))

    def _auth_direct_email(self) -> None:
        try:
            self.session = self.store.continue_with_direct_email(
                self.direct_email_input.text(),
                display_name=self.name_input.text(),
            )
            self.stack.setCurrentIndex(2)
        except Exception as exc:  # noqa: BLE001
            self.auth_status_lbl.setText(str(exc))

    def _select_plan(self, plan_id: str) -> None:
        self._selected_plan = plan_id
        if self.session is None:
            return
        if plan_id == "free_trial":
            self.billing.activate_free_trial(self.session.customer_id)
            self.session.plan_tier = "free_trial"
            self.store.set_plan_tier(self.session.customer_id, "free_trial")
            save_customer_session(self.session, self.device_input.text(), self.lang_combo.currentText())
            self.accept()
            return
        plan = COMMERCIAL_PLANS[plan_id]
        self.rzp_title.setText(f"Razorpay Checkout — {plan.title} (₹{plan.price_inr})")
        self.rzp_box.show()

    def _complete_razorpay(self) -> None:
        if self.session is None:
            return
        method = self.rzp_method.currentText()
        order = self.billing.create_order(self.session.customer_id, self._selected_plan, payment_method=method)
        pay_id = f"pay_{order.order_id[-10:]}"
        sig = self.billing.compute_signature(order.order_id, pay_id)
        sub = self.billing.verify_and_activate(order.order_id, pay_id, sig)
        self.session.plan_tier = self._selected_plan
        self.store.set_plan_tier(self.session.customer_id, self._selected_plan)
        save_customer_session(self.session, self.device_input.text(), self.lang_combo.currentText())
        self.plan_status_lbl.setText(f"Activated {self._selected_plan} (Invoice: {sub['invoice_id']})")
        self.accept()
