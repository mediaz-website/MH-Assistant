"""Real integration tests for Windows <-> Android QR pairing endpoints & PairingManager."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "windows-agent"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "action-protocol"))
sys.path.insert(0, str(REPO_ROOT / "services" / "signaling-relay"))

from mh_agent.live_host import build_live_host_app
from mh_agent.pairing import PairingManager


def test_real_qr_pairing_endpoints_security_and_lifecycle(tmp_path: Path) -> None:
    app, pairing, _service, _resolved_host_id = build_live_host_app(
        host_id="host-test-1",
        public_relay_url="ws://127.0.0.1:8765",
    )
    client = TestClient(app)

    # 1. Generate valid QR payload
    payload = pairing.create_pairing_code(ttl_seconds=300)
    parsed = json.loads(payload.model_dump_json())
    assert {"host_id", "host_name", "pairing_code", "relay_url", "expires_at"}.issubset(parsed.keys())
    code = payload.pairing_code

    # 2. Incorrect pairing code rejected (401)
    r_bad = client.post("/api/pairing/request", json={"device_id": "dev-1", "device_name": "Phone", "pairing_code": "000000"})
    assert r_bad.status_code == 401

    # 3. Valid pairing request queued (awaiting_approval)
    r_req = client.post("/api/pairing/request", json={"device_id": "dev-1", "device_name": "Phone", "pairing_code": code})
    assert r_req.status_code == 200
    assert r_req.json()["status"] == "awaiting_approval"

    # 4. Reused one-time code rejected (401)
    r_reuse = client.post("/api/pairing/request", json={"device_id": "dev-2", "device_name": "Phone2", "pairing_code": code})
    assert r_reuse.status_code == 401

    # 5. Host rejection issues NO token
    r_rej = client.post("/api/pairing/confirm", json={"device_id": "dev-1", "approved": False})
    assert r_rej.status_code == 200
    assert r_rej.json()["ok"] is False and r_rej.json()["status"] == "rejected"
    assert "token" not in r_rej.json()

    # 6. Fake 'paired-<CODE>' token ALWAYS rejected (401)
    r_fake = client.post("/api/pairing/verify", json={"device_id": "dev-1", "token": f"paired-{code}"})
    assert r_fake.status_code == 401

    # 7. New code -> request -> approve -> real cryptographic token issued
    p2 = pairing.create_pairing_code(ttl_seconds=300)
    assert client.post("/api/pairing/request", json={"device_id": "dev-ok", "device_name": "MyPhone", "pairing_code": p2.pairing_code}).status_code == 200
    r_ok = client.post("/api/pairing/confirm", json={"device_id": "dev-ok", "approved": True})
    assert r_ok.status_code == 200
    tok = r_ok.json()["token"]
    assert tok and not tok.startswith("paired-") and len(tok) >= 32

    # 8. Real token authenticates cleanly
    r_ver = client.post("/api/pairing/verify", json={"device_id": "dev-ok", "token": tok})
    assert r_ver.status_code == 200 and r_ver.json()["status"] == "authenticated"

    # 9. Wrong token rejected
    assert client.post("/api/pairing/verify", json={"device_id": "dev-ok", "token": "wrong-token-123"}).status_code == 401

    # 10. Expired code rejected (401)
    p_exp = pairing.create_pairing_code(ttl_seconds=300)
    pairing._active_code = p_exp.model_copy(update={"expires_at": datetime.now(timezone.utc) - timedelta(seconds=10)})
    assert client.post("/api/pairing/request", json={"device_id": "dev-exp", "device_name": "Old", "pairing_code": p_exp.pairing_code}).status_code == 401

    # 11. Revocation invalidates token immediately
    assert pairing.unpair_device("dev-ok") is True
    assert client.post("/api/pairing/verify", json={"device_id": "dev-ok", "token": tok}).status_code == 401

    # 12. Blocked device rejected everywhere (403)
    assert pairing.block_device("dev-bad") is True
    p3 = pairing.create_pairing_code(ttl_seconds=300)
    assert client.post("/api/pairing/request", json={"device_id": "dev-bad", "device_name": "Bad", "pairing_code": p3.pairing_code}).status_code == 403
    assert client.post("/api/pairing/confirm", json={"device_id": "dev-bad", "approved": True}).status_code == 403
    assert client.post("/api/pairing/verify", json={"device_id": "dev-bad", "token": tok}).status_code == 403
