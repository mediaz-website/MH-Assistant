"""End-to-end tests for AI Computer Operator, 6 Access Modes, and PC Execution."""

import asyncio
from pathlib import Path
from mh_protocol import AccessMode, ActionRequest, ActionStatus
from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig


def test_six_access_modes_and_real_pc_operations(tmp_path: Path) -> None:
    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    audit = AuditLogger(log_path=tmp_path / "audit.log")
    router = CommandRouter(cfg, audit)

    # 1. Observer mode blocks file/folder creation
    router.set_access_mode(AccessMode.OBSERVER)
    denied = asyncio.run(
        router.execute(
            ActionRequest(request_id="op1", action="create_folder", params={"path": str(tmp_path / "Client Projects")})
        )
    )
    assert denied.status == ActionStatus.DENIED

    # 2. Standard mode creates folder, writes, renames, moves, and searches files
    router.set_access_mode(AccessMode.STANDARD)
    created = asyncio.run(
        router.execute(
            ActionRequest(request_id="op2", action="create_folder", params={"path": str(tmp_path / "Client Projects")})
        )
    )
    assert created.status == ActionStatus.COMPLETED
    assert (tmp_path / "Client Projects").is_dir()

    f1 = tmp_path / "Client Projects" / "notes.txt"
    written = asyncio.run(
        router.execute(
            ActionRequest(
                request_id="op3",
                action="file_write",
                params={"path": str(f1), "content": "Hello MH Operator"},
                approved=True,
            )
        )
    )
    assert written.status == ActionStatus.COMPLETED
    assert f1.read_text(encoding="utf-8") == "Hello MH Operator"

    renamed = asyncio.run(
        router.execute(
            ActionRequest(
                request_id="op4",
                action="file_rename",
                params={"path": str(f1), "new_name": "plan.txt"},
                approved=True,
            )
        )
    )
    assert renamed.status == ActionStatus.COMPLETED
    assert (tmp_path / "Client Projects" / "plan.txt").is_file()

    found = asyncio.run(
        router.execute(
            ActionRequest(request_id="op5", action="search_files", params={"query": "plan.txt"})
        )
    )
    assert found.status == ActionStatus.COMPLETED
    assert any("plan.txt" in p for p in found.data["matches"])

    # Standard mode blocks terminal execution
    term_denied = asyncio.run(
        router.execute(
            ActionRequest(
                request_id="op6",
                action="run_terminal",
                params={"shell": "python", "command": "print(6*7)"},
                approved=True,
            )
        )
    )
    assert term_denied.status == ActionStatus.DENIED

    # 3. Advanced / Full Owner executes terminal command and verifies output
    router.set_access_mode(AccessMode.ADVANCED)
    term_ok = asyncio.run(
        router.execute(
            ActionRequest(
                request_id="op7",
                action="run_terminal",
                params={"shell": "python", "command": "print(6*7)"},
                approved=True,
            )
        )
    )
    assert term_ok.status == ActionStatus.COMPLETED
    assert term_ok.data["stdout"] == "42"

    # 4. Error detection when launching non-existent app
    missing_app = asyncio.run(
        router.execute(
            ActionRequest(request_id="op8", action="launch_app", params={"app": "nonexistent_app_xyz"})
        )
    )
    assert missing_app.status == ActionStatus.DENIED

    # Restore default mode
    router.set_access_mode(AccessMode.FULL_OWNER)
