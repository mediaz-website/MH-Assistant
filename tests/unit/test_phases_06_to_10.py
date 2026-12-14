"""Comprehensive automated tests for Phases 06-10 + UI/UX audit."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from mh_agent.commercial_plans import COMMERCIAL_PLANS, RazorpayBillingService
from mh_agent.customer_platform import AutonomyMode, CustomerPlatformStore, EncryptedKeyVault
from mh_agent.launch_audit import LaunchReadinessAuditor
from mh_agent.recovery_engine import (
    ErrorCategory,
    RecoveryAndVerificationEngine,
    SuccessCriteria,
    classify_error,
)
from mh_agent.remote_control_v2 import MhToMhRemoteManager, RemotePermissionLevel
from mh_protocol import ActionResult, ActionStatus


@pytest.mark.anyio
async def test_phase06_error_recovery_and_output_verification(tmp_path: Path) -> None:
    assert classify_error("Access is denied") == ErrorCategory.PERMISSION
    assert classify_error("Connection timed out") == ErrorCategory.NETWORK

    eng = RecoveryAndVerificationEngine(max_attempts=2)
    out_file = tmp_path / "report.txt"
    calls = 0

    async def _flaky_network_then_ok() -> ActionResult:
        nonlocal calls
        calls += 1
        if calls == 1:
            return ActionResult(request_id="r1", action="file_write", status=ActionStatus.FAILED, error="network timeout")
        out_file.write_text("VERIFIED_REPORT_OK", encoding="utf-8")
        return ActionResult(request_id="r1", action="file_write", status=ActionStatus.COMPLETED)

    res, rep = await eng.execute_with_recovery(
        _flaky_network_then_ok,
        SuccessCriteria(
            expected_result="Report written",
            required_files=[str(out_file)],
            must_contain_text="VERIFIED_REPORT_OK",
        ),
    )
    assert res.status == ActionStatus.COMPLETED
    assert rep.verified is True
    assert calls == 2

    bak = eng.create_backup(out_file, tmp_path / "backups")
    assert bak.exists()


def test_phase07_mh_to_mh_permissions_and_audit() -> None:
    mgr = MhToMhRemoteManager("pc-owner")
    mgr.grant_access("pc-guest", "Guest PC", RemotePermissionLevel.VIEW)

    ok_view, _ = mgr.authorize_action("pc-guest", "read_screen")
    ok_input, msg = mgr.authorize_action("pc-guest", "gui_input")
    assert ok_view is True
    assert ok_input is False and "requires higher permission" in msg

    assert mgr.change_permission("pc-guest", RemotePermissionLevel.EDIT) is True
    assert mgr.authorize_action("pc-guest", "edit_workflow")[0] is True
    assert mgr.authorize_action("pc-guest", "gui_input")[0] is False

    assert mgr.change_permission("pc-guest", RemotePermissionLevel.FULL_CONTROL) is True
    assert mgr.authorize_action("pc-guest", "gui_input")[0] is True

    assert mgr.revoke_access("pc-guest") is True
    assert mgr.authorize_action("pc-guest", "read_screen")[0] is False
    assert len(mgr.audit_trail) >= 7

    mgr.stream_config.apply_network_profile(rtt_ms=300, battery_saver=True)
    assert mgr.stream_config.low_bandwidth_mode is True
    assert mgr.stream_config.fps == 5


def test_phase08_auth_vault_autonomy_and_isolation(tmp_path: Path) -> None:
    store = CustomerPlatformStore(tmp_path / "cust.db")

    # 1. Mobile + OTP
    otp = store.send_mobile_otp("+919876543210")
    s_mob = store.verify_mobile_otp("+919876543210", otp, display_name="MobileUser")
    assert s_mob.auth_method == "mobile_otp"
    assert s_mob.autonomy_mode == AutonomyMode.MAXIMUM

    # 2. Email + Password
    s_ep = store.register_email_password("user@example.com", "StrongPass#1", "EmailUser")
    s_ep_login = store.login_email_password("user@example.com", "StrongPass#1")
    assert s_ep_login.customer_id == s_ep.customer_id

    # 3. Direct Email
    s_dir = store.continue_with_direct_email("quick@example.com", "QuickUser")
    assert s_dir.auth_method == "direct_email"

    # Autonomy & sensitive policy
    assert store.requires_approval(AutonomyMode.MAXIMUM, "payment") is True
    assert store.requires_approval(AutonomyMode.MAXIMUM, "file_write", is_destructive=True) is False
    assert store.requires_approval(AutonomyMode.BALANCED, "file_write", is_destructive=True) is True
    assert store.requires_approval(AutonomyMode.APPROVAL_BASED, "read_screen") is True

    # Customer isolation
    store.save_customer_record(s_mob.customer_id, {"secret_note": "only_mob"})
    assert store.list_customer_records(s_ep.customer_id) == []
    assert len(store.list_customer_records(s_mob.customer_id)) == 1

    # Encrypted Key Vault
    vault = EncryptedKeyVault(tmp_path / "vault.json")
    vault.set_secret(s_ep.customer_id, "mh_api", "mh-live-secret-999")
    assert "mh-live-secret-999" not in (tmp_path / "vault.json").read_text(encoding="utf-8")
    assert vault.get_secret(s_ep.customer_id, "mh_api") == "mh-live-secret-999"
    assert vault.revoke_secret(s_ep.customer_id, "mh_api") is True
    assert vault.get_secret(s_ep.customer_id, "mh_api") is None


def test_phase09_commercial_plans_and_razorpay() -> None:
    assert set(COMMERCIAL_PLANS.keys()) == {"free_trial", "paid", "pro"}
    rzp = RazorpayBillingService()

    free_sub = rzp.activate_free_trial("cust-1")
    assert free_sub["plan_id"] == "free_trial"

    order = rzp.create_order("cust-2", "paid", payment_method="upi")
    assert order.amount_paise == 49900
    sig = rzp.compute_signature(order.order_id, "pay_abc123")

    with pytest.raises(PermissionError):
        rzp.verify_and_activate(order.order_id, "pay_abc123", "bad_sig")

    sub = rzp.verify_and_activate(order.order_id, "pay_abc123", sig)
    assert sub["status"] == "active"
    assert sub["invoice_id"].startswith("INV-")


def test_phase10_launch_audit_and_ui_smoke(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from mh_agent.desktop_ui import MHDesktopWindow
    from mh_agent.onboarding_ui import FullScreen3DRobotSplash, OnboardingWizardDialog

    app = QApplication.instance() or QApplication([])
    splash = FullScreen3DRobotSplash(duration_ms=100)
    splash.resize(1280, 720)
    splash.canvas.repaint()
    splash.canvas.stop()
    splash._prog_timer.stop()
    splash.close()

    wiz = OnboardingWizardDialog()
    wiz.close()

    win = MHDesktopWindow(start_bridge_on_init=False, skip_os_hooks=True)
    # Progressive UI: secondary nav buttons hidden by default, admin_panel removed
    assert all(not b.isVisible() for b in win._secondary_nav_buttons)
    assert win._admin_panel is None
    win.shutdown()
    win.deleteLater()
    splash.deleteLater()
    wiz.deleteLater()
    app.processEvents()
    import gc

    del win, splash, wiz
    gc.collect()

    auditor = LaunchReadinessAuditor()
    auditor.add_check("product", "Phases 01-10 modules", True, "All modules verified")
    auditor.add_check("security", "Auth + Vault + Permissions", True, "Tests passing")
    auditor.add_check("billing", "Razorpay Checkout", True, "Signature verified")
    summary = auditor.summary()
    assert summary["ready_for_launch"] is True
    assert summary["task_library_count"] == 6
