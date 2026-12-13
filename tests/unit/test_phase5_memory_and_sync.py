"""Automated tests for Phase 05 Memory, Learning & Encrypted Multi-Device Sync."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from mh_agent.memory_engine import LocalMemoryEngine


def test_preferences_secret_exclusion_and_user_controls(tmp_path: Path) -> None:
    mem = LocalMemoryEngine(tmp_path / "mem.db")
    assert mem.set_preference("language", "Hinglish") is True
    assert mem.set_preference("preferred_editor", "VS Code", category="working_style") is True

    # Sensitive credentials must be rejected from general learning memory
    with pytest.raises(ValueError):
        mem.set_preference("gemini_api_key", "AIzaSyDummySecretValue1234567890")
    with pytest.raises(ValueError):
        mem.set_preference("my_note", "password=supersecret")

    snap = mem.inspect_memory()
    assert snap["entries"]["user_preferences"]["language"]["value"] == "Hinglish"

    assert mem.edit_entry("user_preferences", "language", "English") is True
    assert mem.get_entry("user_preferences", "language") == "English"
    assert '"English"' in mem.export_memory()
    assert mem.delete_entry("user_preferences", "language") is True
    assert mem.get_entry("user_preferences", "language") is None


def test_daily_learning_only_promotes_verified_successful_workflows(tmp_path: Path) -> None:
    mem = LocalMemoryEngine(tmp_path / "mem.db")
    steps = [{"action": "system_status", "params": {}}]
    # Failed / unverified runs must NEVER be promoted
    mem.record_task_run("check health", steps, status="failed", verified=False)
    mem.record_task_run("check health", steps, status="completed", verified=False)
    assert mem.run_daily_learning_cycle(min_success_repeats=2) == []

    # Two verified completed runs promote into reusable workflow
    mem.record_task_run("check health", steps, status="completed", verified=True, app_dependency="windows")
    mem.record_task_run("check health", steps, status="completed", verified=True, app_dependency="windows")
    promoted = mem.run_daily_learning_cycle(min_success_repeats=2)
    assert len(promoted) == 1

    wf = mem.inspect_memory()["workflows"][0]
    assert wf["goal_pattern"] == "check health"
    assert wf["version"] == 1
    assert wf["success_count"] == 2
    assert wf["success_rate"] == 1.0


def test_encrypted_multi_device_sync_and_conflict_merge(tmp_path: Path) -> None:
    src = LocalMemoryEngine(tmp_path / "src.db")
    dst = LocalMemoryEngine(tmp_path / "dst.db")

    src.set_preference("language", "Hinglish")
    src.set_preference("theme", "dark")
    src.register_device("pc-2", "Office Laptop")

    # Wrong OTP fails
    with pytest.raises(PermissionError):
        src.create_encrypted_sync_bundle(
            source_device_id="pc-1",
            target_device_id="pc-2",
            categories=["user_preferences"],
            account_password="pw1",
            otp_code="000000",
            expected_otp="123456",
            source_confirmed=True,
            destination_confirmed=True,
        )

    pkg = src.create_encrypted_sync_bundle(
        source_device_id="pc-1",
        target_device_id="pc-2",
        categories=["user_preferences"],
        account_password="pw1",
        otp_code="123456",
        expected_otp="123456",
        source_confirmed=True,
        destination_confirmed=True,
    )

    # Pre-seed newer conflicting value on dst -> must NOT be silently overwritten
    dst.set_preference("language", "English")
    time.sleep(0.01)
    # Re-touch language so dst timestamp is strictly newer than pkg
    dst.edit_entry("user_preferences", "language", "English-Newer")

    res = dst.apply_encrypted_sync_bundle(pkg, account_password="pw1", otp_code="123456")
    assert "user_preferences.language" in res["conflicts"]
    assert dst.get_entry("user_preferences", "language") == "English-Newer"
    assert dst.get_entry("user_preferences", "theme") == "dark"
    assert len(dst.list_transfer_history()) == 1

    # Revoking device blocks further sync
    assert src.revoke_device("pc-2") is True
    with pytest.raises(PermissionError):
        src.create_encrypted_sync_bundle(
            source_device_id="pc-1",
            target_device_id="pc-2",
            categories=["user_preferences"],
            account_password="pw1",
            otp_code="123456",
            expected_otp="123456",
            source_confirmed=True,
            destination_confirmed=True,
        )
