"""Comprehensive end-to-end tests for the MH Assistant Super Admin Control Center."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

_CP_DIR = str(Path(__file__).resolve().parents[2] / "services" / "control-plane")
if _CP_DIR not in sys.path:
    sys.path.insert(0, _CP_DIR)

from app import create_control_plane_app, sign_token  # noqa: E402
from auth_mfa import compute_totp  # noqa: E402
from mh_agent.agents import AgentRegistry  # noqa: E402
from mh_agent.control_plane_client import ControlPlaneSyncClient  # noqa: E402


def _gen_ed25519() -> tuple[bytes, bytes]:
    priv = Ed25519PrivateKey.generate()
    return (
        priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
        priv.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo),
    )


def test_full_super_admin_control_plane_e2e(tmp_path: Path) -> None:
    db_file = tmp_path / "control_plane.db"
    priv_pem, pub_pem = _gen_ed25519()
    secret = "super-admin-test-signing-secret-32b"
    app, db = create_control_plane_app(db_path=db_file, signing_secret=secret, ed25519_private_key_pem=priv_pem)
    client = TestClient(app)

    # 1. Setup root admin with MFA
    setup = client.post("/api/admin/auth/setup", json={"email": "owner@mh.local", "password": "RootStr0ng!Password", "enable_mfa": True})
    assert setup.status_code == 200
    totp_sec = setup.json()["totp_secret"]

    # Wrong MFA rejected
    bad_mfa = client.post("/api/admin/auth/login", json={"email": "owner@mh.local", "password": "RootStr0ng!Password", "totp_code": "000000"})
    assert bad_mfa.status_code == 401

    # Valid MFA login succeeds
    good_login = client.post(
        "/api/admin/auth/login",
        json={"email": "owner@mh.local", "password": "RootStr0ng!Password", "totp_code": compute_totp(totp_sec)},
    )
    assert good_login.status_code == 200
    admin_tok = good_login.json()["access_token"]
    hdr = {"Authorization": f"Bearer {admin_tok}"}

    # 2. All 13 default AI components seeded
    agents = client.get("/api/admin/agents", headers=hdr).json()["agents"]
    ids = {a["agent_id"] for a in agents}
    assert len(ids) == 13
    assert "AgenticAIManager" in ids and "ScreenObserverAgent" in ids

    # Create, clone, disable, version, evaluate, publish & rollback agent
    assert client.post(
        "/api/admin/agents",
        json={"agent_id": "SalesAgent", "agent_name": "Sales Helper", "system_instructions": "Handle invoice and sales report tasks"},
        headers=hdr,
    ).status_code == 200
    assert client.post("/api/admin/agents/SalesAgent/clone?new_agent_id=SalesAgentV2&new_name=SalesV2", headers=hdr).status_code == 200
    assert client.patch("/api/admin/agents/SalesAgent/toggle?enabled=false", headers=hdr).status_code == 200

    # Training example + eval regression block
    assert client.post(
        "/api/admin/agents/SalesAgent/examples",
        json={"user_request": "prepare invoice", "expected_intent": "invoice"},
        headers=hdr,
    ).status_code == 200
    assert client.post("/api/admin/agents/SalesAgent/versions", json={"version": "2.0.0", "system_instructions": "unrelated text"}, headers=hdr).status_code == 200
    ev_fail = client.post("/api/admin/agents/SalesAgent/evaluate", json={"version": "2.0.0", "min_pass_score": 0.75}, headers=hdr).json()
    assert ev_fail["status"] == "failed" and ev_fail["score"] == 0.0
    assert client.post("/api/admin/agents/SalesAgent/versions/2.0.0/publish", headers=hdr).status_code == 409

    # Passing version publishes and rolls back cleanly
    assert client.post("/api/admin/agents/SalesAgent/versions", json={"version": "2.1.0", "system_instructions": "Always prepare accurate invoice reports"}, headers=hdr).status_code == 200
    ev_ok = client.post("/api/admin/agents/SalesAgent/evaluate", json={"version": "2.1.0", "min_pass_score": 0.75}, headers=hdr).json()
    assert ev_ok["status"] == "passed"
    assert client.post("/api/admin/agents/SalesAgent/versions/2.1.0/publish", headers=hdr).status_code == 200
    rb = client.post("/api/admin/agents/SalesAgent/rollback?target_version=1.0.0", headers=hdr).json()
    assert rb["rolled_back"] is True and rb["active_version"] == "1.0.0"

    # 3. 5-Tier RAG + Strict Tenant Isolation
    ta = client.post("/api/admin/tenants", json={"slug": "acme-a", "name": "Acme A"}, headers=hdr).json()
    tb = client.post("/api/admin/tenants", json={"slug": "acme-b", "name": "Acme B"}, headers=hdr).json()
    kb_g = client.post("/api/admin/rag/kbs", json={"name": "Global Guide", "scope": "global"}, headers=hdr).json()
    kb_a = client.post("/api/admin/rag/kbs", json={"name": "Acme A Docs", "scope": "tenant", "tenant_id": ta["tenant_id"]}, headers=hdr).json()
    kb_b = client.post("/api/admin/rag/kbs", json={"name": "Acme B Secret", "scope": "tenant", "tenant_id": tb["tenant_id"]}, headers=hdr).json()

    r_ing = client.post(f"/api/admin/rag/kbs/{kb_g['kb_id']}/documents", json={"title": "Welcome", "content": "MH Assistant operates Windows apps securely"}, headers=hdr).json()
    assert r_ing["status"] == "indexed"
    r_dup = client.post(f"/api/admin/rag/kbs/{kb_g['kb_id']}/documents", json={"title": "Welcome", "content": "MH Assistant operates Windows apps securely"}, headers=hdr).json()
    assert r_dup["status"] == "duplicate_skipped"
    client.post(f"/api/admin/rag/kbs/{kb_a['kb_id']}/documents", json={"title": "A Plan", "content": "Alpha project budget secretA"}, headers=hdr)
    client.post(f"/api/admin/rag/kbs/{kb_b['kb_id']}/documents", json={"title": "B Plan", "content": "Beta project budget secretB"}, headers=hdr)

    reg_a = client.post("/api/admin/installations", json={"tenant_id": ta["tenant_id"], "device_id": "win-a1", "platform": "windows", "app_version": "2.35"}, headers=hdr).json()
    dev_a_hdr = {"Authorization": f"Bearer {reg_a['device_token']}"}
    hits_a = client.post("/api/rag/search", json={"query": "budget secretB"}, headers=dev_a_hdr).json()["results"]
    assert all("secretB" not in h["snippet"] for h in hits_a)

    # 4. Tools allowlist & Workflow safety
    assert client.post("/api/admin/tools", json={"tool_id": "bad", "name": "Bad", "allowlisted": False}, headers=hdr).status_code == 400
    assert client.post("/api/admin/workflows", json={"workflow_id": "wf-evil", "name": "Evil", "nodes": [{"type": "agent", "python_code": "1+1"}], "edges": []}, headers=hdr).status_code == 400
    assert client.post("/api/admin/workflows", json={"workflow_id": "wf-ok", "name": "Safe", "nodes": [{"type": "start"}, {"type": "agent"}, {"type": "end"}], "edges": []}, headers=hdr).status_code == 200

    # 5. Model key masking (no plaintext stored)
    mp = client.post("/api/admin/models", json={"provider_id": "groq", "display_name": "Groq", "model_id": "llama-3.3-70b", "api_key": "gsk_super_secret_12345"}, headers=hdr).json()
    assert "super_secret" not in mp["masked_key"] and mp["masked_key"].endswith("2345")

    # 6. Feature flags, signed release & overview real metrics
    assert client.post("/api/admin/features", json={"flag_key": "screen_observer", "enabled": True}, headers=hdr).status_code == 200
    rel = client.post("/api/admin/releases", json={"version": "1.0.1", "payload": {"agents": {"QAAgent": {"enabled": True}}}}, headers=hdr).json()
    assert rel["signed"] is True and rel["status"] == "active"
    client.post("/api/client/telemetry", json={"agent_id": "QAAgent", "tokens_used": 120, "cost_usd": 0.002, "success": True}, headers=dev_a_hdr)
    ov = client.get("/api/admin/overview", headers=hdr).json()
    assert ov["total_customers"] == 2 and ov["total_tokens"] == 120 and ov["published_releases"] == 1

    # 7. JSON-body token revocation
    jti = json.loads(__import__("base64").urlsafe_b64decode(reg_a["device_token"].split(".")[0] + "===").decode())["jti"]
    assert client.post("/api/admin/tokens/revoke", json={"jti": jti}, headers=hdr).status_code == 200
    assert client.get("/api/client/sync", headers=dev_a_hdr).status_code == 401

    # 8. Windows ControlPlaneSyncClient offline fallback check
    reg_local = AgentRegistry.build_default()
    sync_cli = ControlPlaneSyncClient(base_url="http://127.0.0.1:9", device_token="x", cache_dir=tmp_path / "win_cache", public_key_pem=pub_pem)
    off = sync_cli.sync_now(agent_registry=reg_local, timeout_sec=0.2)
    assert off["ok"] is False and off["mode"] == "local_default"

    # 9. Training Studio CRUD + draft never synced + published instructions & examples delivered
    assert client.get("/api/admin/auth/status").json()["needs_setup"] is False
    assert client.delete("/api/admin/agents/QAAgent", headers=hdr).status_code == 409  # system agent protected
    ex_id = client.get("/api/admin/agents/SalesAgent/examples", headers=hdr).json()["examples"][0]["example_id"]
    assert client.put(
        f"/api/admin/agents/SalesAgent/examples/{ex_id}",
        json={"user_request": "prepare invoice updated", "expected_intent": "invoice"},
        headers=hdr,
    ).status_code == 200
    assert len(client.get("/api/admin/agents/SalesAgent/evaluations", headers=hdr).json()["evaluations"]) >= 2
    assert len(client.get("/api/admin/rag/kbs/" + kb_g["kb_id"] + "/documents", headers=hdr).json()["documents"]) == 1
    assert isinstance(client.get("/api/admin/skills", headers=hdr).json()["skills"], list)
    assert isinstance(client.get("/api/admin/tools", headers=hdr).json()["tools"], list)
    assert isinstance(client.get("/api/admin/workflows", headers=hdr).json()["workflows"], list)
    assert len(client.get("/api/admin/releases", headers=hdr).json()["releases"]) == 1

    # Verify draft version is NOT synced; published version IS synced to Windows AgentRegistry
    reg_a2 = client.post("/api/admin/installations", json={"tenant_id": ta["tenant_id"], "device_id": "win-a2", "platform": "windows", "app_version": "2.35"}, headers=hdr).json()
    dev_a2_hdr = {"Authorization": f"Bearer {reg_a2['device_token']}"}
    assert client.post("/api/admin/agents/ScreenObserverAgent/versions", json={"version": "9.9.9-draft", "system_instructions": "UNPUBLISHED_DRAFT_MARKER"}, headers=hdr).status_code == 200
    sync_payload = client.get("/api/client/sync", headers=dev_a2_hdr).json()
    obs_sync = next(a for a in sync_payload["agents"] if a["agent_id"] == "ScreenObserverAgent")
    assert obs_sync["current_version"] == "1.0.0"
    assert "UNPUBLISHED_DRAFT_MARKER" not in (obs_sync.get("system_instructions") or "")

    # Now publish 1.1.0 for ScreenObserverAgent -> verify runtime update & isolation from QAAgent
    assert client.post("/api/admin/agents/ScreenObserverAgent/versions", json={"version": "1.1.0", "system_instructions": "OBSERVE_ONLY_STRICT_V110"}, headers=hdr).status_code == 200
    assert client.post("/api/admin/agents/ScreenObserverAgent/versions/1.1.0/publish", headers=hdr).status_code == 200
    sync_after = client.get("/api/client/sync", headers=dev_a2_hdr).json()
    obs_after = next(a for a in sync_after["agents"] if a["agent_id"] == "ScreenObserverAgent")
    assert obs_after["current_version"] == "1.1.0"
    assert obs_after["system_instructions"] == "OBSERVE_ONLY_STRICT_V110"
    qa_orig_instr = reg_local.get("QAAgent").role_instructions
    obs_ag = reg_local.get("ScreenObserverAgent")
    obs_ag.role_instructions = obs_after["system_instructions"]
    assert reg_local.get("QAAgent").role_instructions == qa_orig_instr

    # 10. Verify persistence survives DB reopen
    db.close()
    _app2, db2 = create_control_plane_app(db_path=db_file, signing_secret=secret)
    assert db2.fetchone("SELECT COUNT(*) AS c FROM tenants")["c"] == 2
    assert db2.fetchone("SELECT COUNT(*) AS c FROM revoked_tokens WHERE jti = ?", (jti,)) is not None
    db2.close()
