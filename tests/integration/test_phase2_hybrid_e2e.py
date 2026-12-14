"""End-to-end integration tests for Phase 2 Hybrid Engine wired into Live Host & Desktop."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import HybridTaskState, RouteKind, build_default_hybrid_engine
from mh_agent.live_host import build_live_host_app
from mh_agent.pairing import InMemorySecretBackend


def test_live_host_hybrid_endpoints_auth_and_execution() -> None:
    import json

    app, pairing, _service, qr_json = build_live_host_app(
        host_id="host-hyb",
        port=8765,
        secret_backend=InMemorySecretBackend(),
    )
    code = json.loads(qr_json)["pairing_code"]
    client = TestClient(app)

    # Unauthenticated request rejected
    unauth = client.post("/api/hybrid/execute", json={"command": "pc status"})
    assert unauth.status_code == 401

    headers = {"x-device-id": "dev-1", "x-device-token": f"paired-{code}"}
    res = client.post("/api/hybrid/execute", json={"command": "pc status"}, headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["task"]["state"] == "completed"
    assert body["task"]["route"] == "direct_local"
    assert body["usage"]["api_calls"] == 0
    assert body["usage"]["local_hits"] == 1

    tid = body["task"]["task_id"]
    st = client.get(f"/api/hybrid/status/{tid}", headers=headers)
    assert st.status_code == 200
    assert st.json()["state"] == "completed"

    usage = client.get("/api/hybrid/usage", headers=headers)
    assert usage.status_code == 200
    assert usage.json()["local_hits"] >= 1


@pytest.mark.anyio
async def test_default_hybrid_engine_with_phase3_skills_and_clarify(tmp_path: Path) -> None:
    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    audit = AuditLogger(tmp_path / "audit.jsonl")
    router = CommandRouter(cfg, audit)
    eng = build_default_hybrid_engine(router, audit)

    # Direct local
    ctx_local = await eng.submit_and_run("pc status")
    assert ctx_local.state == HybridTaskState.COMPLETED
    assert ctx_local.route == RouteKind.DIRECT_LOCAL

    # Clarify ambiguous command
    ctx_clarify = await eng.submit_and_run("fix this")
    assert ctx_clarify.state == HybridTaskState.WAITING_CLARIFICATION
    assert ctx_clarify.clarification_question

    # Phase 3 reusable skill wired into LocalActionEngine
    csv_f = tmp_path / "data.csv"
    csv_f.write_text("item,qty\npen,4\nbook,6\n", encoding="utf-8")
    skill_res = await eng.local_engine.execute_action("run_skill", {"skill": "analyze_csv", "path": str(csv_f)})
    assert skill_res.status.value == "completed"
    assert skill_res.data["numeric_totals"]["qty"] == 10.0
