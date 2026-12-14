"""Integration & security tests for MH Assistant v2.03 Universal AI Computer Operator."""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from mh_agent.ai_tools import AIToolsManager
from mh_agent.approval_manager import ApprovalManager, classify_voice_confirmation
from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import APP_VERSION, AgentConfig
from mh_agent.credentials_manager import CredentialsManager
from mh_agent.live_host import build_live_host_app
from mh_agent.mcp_server import MCPServer
from mh_agent.pairing import PairingManager
from mh_agent.remote_session import RemoteSessionManager
from mh_agent.service import AgentService
from mh_agent.task_manager import TaskManager
from mh_protocol import ActionRequest, ActionStatus


def test_credentials_manager_works_without_folder_and_encrypts(tmp_path: Path, monkeypatch) -> None:
    for env_k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CUSTOM_AI_API_KEY"):
        monkeypatch.delenv(env_k, raising=False)
    cred_dir = tmp_path / "credentials"
    mgr = CredentialsManager(credentials_dir=cred_dir)
    # Must work cleanly when folder and keys do not exist.
    assert mgr.get_secret("gemini") is None
    statuses = mgr.list_statuses()
    assert len(statuses) >= 3
    assert all(not s["configured"] for s in statuses)

    # Save credential -> stored encrypted, UI status only shows masked preview.
    saved = mgr.set_credential("openai", "sk-test-secret-9876543210")
    assert saved["configured"] is True
    assert "9876543210" not in saved["masked"]
    assert saved["masked"].endswith("3210")
    assert mgr.get_secret("openai") == "sk-test-secret-9876543210"
    raw_vault = (cred_dir / "vault.enc").read_bytes()
    assert b"sk-test-secret-9876543210" not in raw_vault

    # Delete removes credential cleanly.
    deleted = mgr.delete_credential("openai")
    assert deleted["configured"] is False
    assert mgr.get_secret("openai") is None


def test_ai_tools_works_without_api_keys(tmp_path: Path, monkeypatch) -> None:
    for env_k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CUSTOM_AI_API_KEY"):
        monkeypatch.delenv(env_k, raising=False)
    monkeypatch.setattr("webbrowser.open", lambda _url: True)
    creds = CredentialsManager(credentials_dir=tmp_path / "missing_creds")
    ai_tools = AIToolsManager(creds)
    tools = ai_tools.list_tools()
    assert {t["tool_id"] for t in tools} == {"gemini", "chatgpt", "claude"}
    assert all(not t["api_configured"] for t in tools)

    res = ai_tools.consult("chatgpt", "Explain laptop status", open_browser_fallback=True)
    assert res["mode"] == "browser_fallback"
    assert res["api_used"] is False


def test_voice_approval_strict_parser_and_queue(tmp_path: Path) -> None:
    assert classify_voice_confirmation("haan approve") == "approve"
    assert classify_voice_confirmation("yes kar do") == "approve"
    assert classify_voice_confirmation("nahi cancel") == "deny"
    assert classify_voice_confirmation("mat karo") == "deny"
    # Ambiguous responses must NEVER approve.
    assert classify_voice_confirmation("maybe dekhte hain") == "ambiguous"
    assert classify_voice_confirmation("hmm") == "ambiguous"
    assert classify_voice_confirmation("") == "ambiguous"

    mgr = ApprovalManager(default_timeout_sec=60.0)
    req = ActionRequest(request_id="req-1", action="file_delete", params={"path": "Desktop/test.txt"})
    item = mgr.create(req, summary="Delete test.txt", reason="Irreversible", risk_level="L2")
    assert len(mgr.list_pending()) == 1

    outcome, _ = mgr.resolve(item.approval_id, "maybe later")
    assert outcome == "ambiguous"
    assert len(mgr.list_pending()) == 1

    outcome2, resolved = mgr.resolve(item.approval_id, "haan approve", resolved_by="voice")
    assert outcome2 == "approved"
    assert resolved is not None and resolved.status == "approved"
    assert len(mgr.list_pending()) == 0


def test_mcp_server_and_task_dedup_and_live_host_endpoints(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("webbrowser.open", lambda _url: True)
    from mh_agent.pairing import InMemorySecretBackend
    from mh_protocol import PairingRequest

    app, pairing, service, _qr = build_live_host_app(
        host_id="host-v203",
        port=8765,
        secret_backend=InMemorySecretBackend(),
    )

    # Verify version is 2.31.
    assert APP_VERSION == "2.31"

    # TaskManager duplicate guard.
    tm = app.state.tasks
    assert tm.is_duplicate("open chrome", source="mobile") is False
    assert tm.is_duplicate("open chrome", source="mobile") is True

    # MCP JSON-RPC 2.0 checks.
    mcp: MCPServer = app.state.mcp
    init_resp = asyncio.run(mcp.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "initialize"}))
    assert init_resp["result"]["serverInfo"]["name"] == "mh-assistant-mcp"

    call_resp = asyncio.run(
        mcp.handle_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "system_status", "arguments": {}}})
    )
    assert call_resp["result"]["isError"] is False

    bad_resp = asyncio.run(
        mcp.handle_jsonrpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_terminal", "arguments": {}}})
    )
    assert "error" in bad_resp

    # Pair a test device so HTTP endpoints can be called with auth headers.
    pairing.submit_pairing_request(
        PairingRequest(
            device_id="test-device",
            device_name="Test Device",
            pairing_code=pairing._active_code.pairing_code,
        )
    )
    raw_token = pairing.confirm_pairing("test-device", True)
    auth_headers = {
        "X-MH-Device-ID": "test-device",
        "Authorization": f"Bearer {raw_token}",
    }

    # HTTP endpoints on live_host (all require auth).
    client = TestClient(app)
    assert client.get("/api/system-health", headers=auth_headers).status_code == 200
    assert client.get("/api/ai-tools", headers=auth_headers).status_code == 200
    assert client.get("/api/approvals", headers=auth_headers).status_code == 200
    assert client.get("/api/tasks", headers=auth_headers).status_code == 200
    assert client.get("/api/credentials", headers=auth_headers).status_code == 200
    assert client.get("/api/logs", headers=auth_headers).status_code == 200
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 10, "method": "tools/list"}, headers=auth_headers).status_code == 200

    # Unauthenticated requests must be rejected.
    assert client.get("/api/system-health").status_code == 401
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 11, "method": "tools/list"}).status_code == 401

    # Universal browser_open action executes cleanly.
    res = asyncio.run(
        service.execute_action(ActionRequest(request_id="b-1", action="browser_open", params={"site": "google"}, approved=True))
    )
    assert res.status == ActionStatus.COMPLETED
    assert res.data["opened"] is True
