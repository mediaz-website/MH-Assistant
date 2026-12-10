"""Real-world End-to-End tests (Scenarios A-J) for MH Assistant Autonomous AI Agent."""

import asyncio
from pathlib import Path

from mh_protocol import AccessMode, ActionRequest, ActionStatus
from mh_agent.ai_agent import AutonomousAIAgent, classify_subagent
from mh_agent.ai_memory import PersistentAIMemory, redact_secrets
from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.mcp_server import MCPServer


def test_e2e_folder_file_backup_and_organize(tmp_path: Path) -> None:
    """Scenario B: Create folder, write file, overwrite with backup, move & verify."""
    cfg = AgentConfig(approved_directories=[str(tmp_path)], log_file=str(tmp_path / "audit.jsonl"))
    audit = AuditLogger(Path(cfg.log_file))
    router = CommandRouter(cfg, audit)
    router.set_access_mode(AccessMode.FULL_OWNER)

    async def _run() -> None:
        r1 = await router.execute(ActionRequest(request_id="b1", action="create_folder", params={"path": str(tmp_path / "proj")}, approved=True))
        assert r1.status == ActionStatus.COMPLETED

        f1 = tmp_path / "proj" / "notes.txt"
        r2 = await router.execute(ActionRequest(request_id="b2", action="file_write", params={"path": str(f1), "content": "v1"}, approved=True))
        assert r2.status == ActionStatus.COMPLETED and f1.read_text() == "v1"

        r3 = await router.execute(ActionRequest(request_id="b3", action="file_write", params={"path": str(f1), "content": "v2"}, approved=True))
        assert r3.status == ActionStatus.COMPLETED and f1.read_text() == "v2"
        assert "backup_path" in r3.data and Path(r3.data["backup_path"]).is_file()

        dst = tmp_path / "archive_notes.txt"
        r4 = await router.execute(ActionRequest(request_id="b4", action="file_move", params={"src": str(f1), "dst": str(dst)}, approved=True))
        assert r4.status == ActionStatus.COMPLETED and dst.is_file()

    asyncio.run(_run())


def test_e2e_python_bug_inspect_fix_and_verify(tmp_path: Path) -> None:
    """Scenario C: Read Python file with bug, fix it, run Python test & verify."""
    cfg = AgentConfig(approved_directories=[str(tmp_path)], log_file=str(tmp_path / "audit.jsonl"))
    audit = AuditLogger(Path(cfg.log_file))
    router = CommandRouter(cfg, audit)
    router.set_access_mode(AccessMode.FULL_OWNER)

    buggy = tmp_path / "calc.py"
    buggy.write_text("def add(a, b):\n    return a - b  # bug\n", encoding="utf-8")

    async def _run() -> None:
        r_read = await router.execute(ActionRequest(request_id="c1", action="file_read", params={"path": str(buggy)}, approved=True))
        assert "a - b" in r_read.data["content"]

        r_fail = await router.execute(
            ActionRequest(
                request_id="c2",
                action="run_terminal",
                params={"shell": "python", "command": f"import sys; sys.path.insert(0, r'{tmp_path}'); import calc; assert calc.add(2, 3) == 5"},
                approved=True,
            )
        )
        assert r_fail.data["returncode"] != 0

        await router.execute(
            ActionRequest(
                request_id="c3",
                action="file_write",
                params={"path": str(buggy), "content": "def add(a, b):\n    return a + b\n"},
                approved=True,
            )
        )
        r_pass = await router.execute(
            ActionRequest(
                request_id="c4",
                action="run_terminal",
                params={"shell": "python", "command": f"import sys; sys.path.insert(0, r'{tmp_path}'); import calc; assert calc.add(2, 3) == 5; print('OK')"},
                approved=True,
            )
        )
        assert r_pass.data["returncode"] == 0 and "OK" in r_pass.data["stdout"]

    asyncio.run(_run())


def test_e2e_permissions_approval_cancel_and_memory(tmp_path: Path) -> None:
    """Scenarios F, H, I, J: Sub-agent roles, OBSERVER block, approval gate, cancel, memory & MCP."""
    cfg = AgentConfig(approved_directories=[str(tmp_path)], log_file=str(tmp_path / "audit.jsonl"))
    audit = AuditLogger(Path(cfg.log_file))
    router = CommandRouter(cfg, audit)
    mem = PersistentAIMemory(tmp_path / "mem.json")

    assert classify_subagent("file_read") == "CodingAgent"
    assert classify_subagent("browser_open") == "BrowserAgent"
    assert classify_subagent("system_status") == "SystemMonitoringAgent"
    assert "[REDACTED]" in redact_secrets("key=gsk_1234567890abcdef1234567890")

    mem.record_task("Check RAM", "complete", "RAM 50%")
    assert len(mem.search("RAM")) == 1

    async def _run() -> None:
        # Observer blocks file_write
        router.set_access_mode(AccessMode.OBSERVER)
        denied = await router.execute(ActionRequest(request_id="i1", action="file_write", params={"path": str(tmp_path / "x.txt"), "content": "hi"}, approved=True))
        assert denied.status == ActionStatus.DENIED

        # Risky file_delete requires approval
        router.set_access_mode(AccessMode.FULL_OWNER)
        f = tmp_path / "del.txt"
        f.write_text("bye", encoding="utf-8")
        wait_app = await router.execute(ActionRequest(request_id="i2", action="file_delete", params={"path": str(f)}, approved=False))
        assert wait_app.status == ActionStatus.WAITING_APPROVAL and f.exists()

        # Cancel autonomous agent mid-flight via on_progress
        agent = AutonomousAIAgent(router, audit, memory=mem)

        async def _cancel_on_start(_stage: str, _detail: str) -> None:
            agent.cancel()

        res = await agent.run("Do something", on_progress=_cancel_on_start)
        assert res.status == "cancelled"

        # MCP discovery & execution
        mcp = MCPServer(router)
        init_res = await mcp.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert "mh-assistant-mcp" in init_res["result"]["serverInfo"]["name"]
        tools = mcp.list_tools()
        assert any(t["name"] == "system_status" for t in tools)

    asyncio.run(_run())


def test_e2e_live_autonomous_agent_multi_step(tmp_path: Path) -> None:
    """Scenario D & G: Live AutonomousAIAgent executes real PC status & terminal check via Groq/Gemini."""
    cfg = AgentConfig(approved_directories=[str(tmp_path)], log_file=str(tmp_path / "audit.jsonl"))
    audit = AuditLogger(Path(cfg.log_file))
    router = CommandRouter(cfg, audit)
    router.set_access_mode(AccessMode.FULL_OWNER)
    mem = PersistentAIMemory(tmp_path / "mem.json")
    agent = AutonomousAIAgent(router, audit, memory=mem)

    async def _run() -> None:
        res = await agent.run(
            "Check my PC CPU and RAM status and list open windows",
            pc_context="OS: Windows 11",
            conversation_id="e2e-mobile-1",
        )
        assert res.status == "complete"
        assert len(res.spoken_reply.strip()) > 3

    asyncio.run(_run())
