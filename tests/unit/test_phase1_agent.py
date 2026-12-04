"""Phase 1 tests: Windows agent lifecycle, allowlist, approval, timeout, cancel, redaction."""

import asyncio
from pathlib import Path

from mh_agent import AgentConfig, AgentService, CommandRouter, redact_dict
from mh_protocol import ActionRequest, ActionStatus


def test_agent_lifecycle_and_config_roundtrip(tmp_path: Path) -> None:
    cfg = AgentConfig(
        host_name="TEST-HOST",
        approved_directories=[str(tmp_path)],
        log_file=str(tmp_path / "audit.jsonl"),
    )
    exported = tmp_path / "config.json"
    cfg.export_json(exported)
    loaded = AgentConfig.import_json(exported)
    assert loaded.host_name == "TEST-HOST"

    svc = AgentService(loaded)
    assert not svc.running
    svc.start()
    assert svc.running
    assert svc.status()["host_name"] == "TEST-HOST"
    svc.stop()
    assert not svc.running


def test_allowlisted_system_status_and_file_ops(tmp_path: Path) -> None:
    sample = tmp_path / "hello.txt"
    sample.write_text("hi", encoding="utf-8")

    cfg = AgentConfig(
        approved_directories=[str(tmp_path)],
        log_file=str(tmp_path / "audit.jsonl"),
    )
    svc = AgentService(cfg)
    svc.start()

    async def _run() -> None:
        res_status = await svc.execute_action(
            ActionRequest(request_id="r1", action="system_status")
        )
        assert res_status.status == ActionStatus.COMPLETED
        assert "cpu_percent" in res_status.data

        res_list = await svc.execute_action(
            ActionRequest(request_id="r2", action="file_list", params={"path": str(tmp_path)})
        )
        assert res_list.status == ActionStatus.COMPLETED
        assert any(item["name"] == "hello.txt" for item in res_list.data["items"])

        # L2 file_rename without approval must pause for approval
        res_unapproved = await svc.execute_action(
            ActionRequest(
                request_id="r3",
                action="file_rename",
                params={"path": str(sample), "new_name": "renamed.txt"},
                approved=False,
            )
        )
        assert res_unapproved.status == ActionStatus.WAITING_APPROVAL

        # With approval it succeeds
        res_approved = await svc.execute_action(
            ActionRequest(
                request_id="r4",
                action="file_rename",
                params={"path": str(sample), "new_name": "renamed.txt"},
                approved=True,
            )
        )
        assert res_approved.status == ActionStatus.COMPLETED
        assert (tmp_path / "renamed.txt").exists()

    asyncio.run(_run())


def test_blocks_arbitrary_shell_and_path_traversal(tmp_path: Path) -> None:
    cfg = AgentConfig(
        approved_directories=[str(tmp_path)],
        log_file=str(tmp_path / "audit.jsonl"),
    )
    svc = AgentService(cfg)
    svc.start()

    async def _run() -> None:
        res_shell = await svc.execute_action(
            ActionRequest(request_id="s1", action="run_powershell", params={"cmd": "whoami"})
        )
        assert res_shell.status == ActionStatus.DENIED

        res_app = await svc.execute_action(
            ActionRequest(request_id="s2", action="launch_app", params={"app": "powershell"})
        )
        assert res_app.status == ActionStatus.DENIED

        outside = tmp_path.parent / "secret.txt"
        res_trav = await svc.execute_action(
            ActionRequest(request_id="s3", action="file_list", params={"path": str(outside)})
        )
        assert res_trav.status == ActionStatus.DENIED

    asyncio.run(_run())


def test_action_timeout_and_cancellation(tmp_path: Path) -> None:
    cfg = AgentConfig(
        approved_directories=[str(tmp_path)],
        log_file=str(tmp_path / "audit.jsonl"),
    )
    svc = AgentService(cfg)
    svc.start()

    # Inject a slow handler on the router to test timeout and cancellation deterministically
    def slow_handler(_params: dict) -> dict:
        import time

        time.sleep(0.5)
        return {"ok": True}

    svc.router._handle_slow_test = slow_handler  # type: ignore[attr-defined]
    from mh_protocol import ALLOWLISTED_ACTIONS, ActionDefinition, RiskLevel

    ALLOWLISTED_ACTIONS["slow_test"] = ActionDefinition(
        name="slow_test",
        risk_level=RiskLevel.L0_READ_ONLY,
        description="Test slow action",
        default_timeout_sec=0.1,
    )
    try:
        async def _run() -> None:
            res_to = await svc.execute_action(
                ActionRequest(request_id="t1", action="slow_test", timeout_sec=0.05)
            )
            assert res_to.status == ActionStatus.FAILED
            assert "timed out" in (res_to.error or "").lower()

            task = asyncio.create_task(
                svc.execute_action(
                    ActionRequest(request_id="c1", action="slow_test", timeout_sec=5.0)
                )
            )
            await asyncio.sleep(0.05)
            assert svc.cancel_action("c1") is True
            res_cancel = await task
            assert res_cancel.status == ActionStatus.CANCELLED

        asyncio.run(_run())
    finally:
        ALLOWLISTED_ACTIONS.pop("slow_test", None)


def test_audit_redaction() -> None:
    redacted = redact_dict({"token": "abc", "nested": {"password": "123", "ok": "yes"}})
    assert redacted["token"] == "[REDACTED]"
    assert redacted["nested"]["password"] == "[REDACTED]"
    assert redacted["nested"]["ok"] == "yes"
