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
from mh_agent.pairing import InMemorySecretBackend, PairingManager


def test_real_qr_pairing_endpoints_security_and_lifecycle(tmp_path: Path) -> None:
    app, pairing, _service, _resolved_host_id = build_live_host_app(
        host_id="host-test-1",
        public_relay_url="ws://127.0.0.1:8765",
    )
    app.state.auto_approve_qr = False
    app.state.persistent_qr = False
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


def test_nonce_bound_pending_approval_idempotent_delivery_ack_and_refresh() -> None:
    app, pairing, _service, _resolved_host_id = build_live_host_app(
        host_id="host-test-2",
        public_relay_url="ws://127.0.0.1:8765",
        secret_backend=InMemorySecretBackend(),
    )
    app.state.auto_approve_qr = False
    app.state.persistent_qr = False
    client = TestClient(app)

    # 1. Refresh generates persistent/fixed (10-year TTL) QR payload
    r_ref = client.post("/api/pairing/code/refresh")
    assert r_ref.status_code == 200
    ref_data = r_ref.json()
    code = ref_data["pairing_code"]
    assert len(code) == 6
    exp = datetime.fromisoformat(ref_data["expires_at"])
    ttl = (exp - datetime.now(timezone.utc)).total_seconds()
    assert ttl > 3600 * 24 * 365

    # 2. Android submits pairing request with CSPRNG request_nonce
    nonce = "nonce-secret-abc-123"
    r_req = client.post(
        "/api/pairing/request",
        json={
            "device_id": "android-pixel-9",
            "device_name": "Pixel 9",
            "pairing_code": code,
            "request_nonce": nonce,
        },
    )
    assert r_req.status_code == 200
    assert r_req.json()["status"] == "awaiting_approval"

    # 3. Windows UI pending list exposes masked device_id and NO token
    r_pend = client.get("/api/pairing/pending")
    assert r_pend.status_code == 200
    pend = r_pend.json()["pending"]
    assert len(pend) == 1
    assert pend[0]["device_name"] == "Pixel 9"
    assert "•••" in pend[0]["masked_device_id"]
    assert "token" not in pend[0]

    # 4. Wrong device / wrong nonce CANNOT read status (403)
    assert client.get("/api/pairing/status/android-pixel-9", params={"request_nonce": "wrong"}).status_code == 403

    # 5. Correct nonce sees awaiting_approval
    r_wait = client.get("/api/pairing/status/android-pixel-9", params={"request_nonce": nonce})
    assert r_wait.status_code == 200
    assert r_wait.json()["status"] == "awaiting_approval"

    # 6. Host approves request (one-time token issued)
    r_ok = client.post("/api/pairing/confirm", json={"device_id": "android-pixel-9", "approved": True})
    assert r_ok.status_code == 200
    issued = r_ok.json()["token"]
    assert issued and not issued.startswith("paired-")

    # 7. Duplicate approval fails (404) and issues NO second token
    assert client.post("/api/pairing/confirm", json={"device_id": "android-pixel-9", "approved": True}).status_code == 404

    # 8. Wrong nonce CANNOT steal approved token (403)
    assert client.get("/api/pairing/status/android-pixel-9", params={"request_nonce": "attacker"}).status_code == 403

    # 9. Correct nonce retrieves token idempotently across simulated network drop
    s1 = client.get("/api/pairing/status/android-pixel-9", params={"request_nonce": nonce})
    s2 = client.get("/api/pairing/status/android-pixel-9", params={"request_nonce": nonce})
    assert s1.status_code == 200 and s2.status_code == 200
    assert s1.json()["token"] == issued
    assert s2.json()["token"] == issued

    # 10. History never leaks raw token
    history_json = json.dumps(pairing.list_history())
    assert issued not in history_json

    # 11. Android ack clears transient delivery slot
    r_ack = client.post("/api/pairing/ack", json={"device_id": "android-pixel-9", "request_nonce": nonce})
    assert r_ack.status_code == 200 and r_ack.json()["ok"] is True
    r_after = client.get("/api/pairing/status/android-pixel-9", params={"request_nonce": nonce})
    assert r_after.status_code == 200 and r_after.json()["status"] == "expired_or_unknown"

    # 12. Real credential still verifies cleanly after ack
    assert client.post("/api/pairing/verify", json={"device_id": "android-pixel-9", "token": issued}).status_code == 200

    # 13. Rate limiting triggers 429 on excessive invalid attempts
    for i in range(10):
        client.post("/api/pairing/request", json={"device_id": "flood-dev", "pairing_code": "111111"})
    r_lim = client.post("/api/pairing/request", json={"device_id": "flood-dev", "pairing_code": "111111"})
    assert r_lim.status_code == 429


def test_real_relay_websocket_auth_ok_spoof_weak_token_and_revocation() -> None:
    """Full end-to-end: HTTP Pairing -> Approval -> Token Delivery -> Relay WS auth_ok -> Revoke -> Reject."""
    app, pairing, _service, _resolved_host_id = build_live_host_app(
        host_id="host-ws-1",
        public_relay_url="ws://127.0.0.1:8765",
    )
    app.state.auto_approve_qr = False
    app.state.persistent_qr = False
    client = TestClient(app)

    # 1. Pair device through the complete secure handshake
    ref = client.post("/api/pairing/code/refresh").json()
    nonce = "ws-nonce-xyz-987"
    assert client.post(
        "/api/pairing/request",
        json={
            "device_id": "android-ws-1",
            "device_name": "Galaxy S24",
            "pairing_code": ref["pairing_code"],
            "request_nonce": nonce,
        },
    ).status_code == 200
    assert client.post("/api/pairing/confirm", json={"device_id": "android-ws-1", "approved": True}).status_code == 200
    token = client.get("/api/pairing/status/android-ws-1", params={"request_nonce": nonce}).json()["token"]
    assert client.post("/api/pairing/ack", json={"device_id": "android-ws-1", "request_nonce": nonce}).status_code == 200

    # 2. Valid token over Relay WebSocket returns genuine server-side `auth_ok`
    with client.websocket_connect("/ws/android-ws-1") as ws:
        ws.send_text(json.dumps({
            "msg_type": "auth",
            "sender_id": "android-ws-1",
            "target_id": "relay",
            "payload": {"token": token},
        }))
        resp = json.loads(ws.receive_text())
        assert resp["msg_type"] == "auth_ok"
        assert resp["payload"]["peer_id"] == "android-ws-1"

    # 3. Spoofed device_id with valid token for another device is REJECTED (`auth_error`)
    with client.websocket_connect("/ws/attacker-dev") as ws:
        ws.send_text(json.dumps({
            "msg_type": "auth",
            "sender_id": "attacker-dev",
            "target_id": "relay",
            "payload": {"token": token},
        }))
        resp = json.loads(ws.receive_text())
        assert resp["msg_type"] == "auth_error"

    # 4. Weak fabricated tokens (`paired-*`, `host-*`) are REJECTED (`auth_error`)
    for weak in ("paired-123456", "host-ws-1", ""):
        with client.websocket_connect("/ws/android-ws-1") as ws:
            ws.send_text(json.dumps({
                "msg_type": "auth",
                "sender_id": "android-ws-1",
                "target_id": "relay",
                "payload": {"token": weak},
            }))
            resp = json.loads(ws.receive_text())
            assert resp["msg_type"] == "auth_error"

    # 5. Revoking the device immediately rejects subsequent Relay WebSocket auth
    assert pairing.revoke_device("android-ws-1") is True
    with client.websocket_connect("/ws/android-ws-1") as ws:
        ws.send_text(json.dumps({
            "msg_type": "auth",
            "sender_id": "android-ws-1",
            "target_id": "relay",
            "payload": {"token": token},
        }))
        resp = json.loads(ws.receive_text())
        assert resp["msg_type"] == "auth_error"


def test_direct_qr_auto_approve_and_ws_auth_ok() -> None:
    """Default host policy: scanning valid QR immediately issues real CSPRNG token and authenticates WS."""
    app, pairing, _service, _resolved_host_id = build_live_host_app(
        host_id="host-direct-1",
        public_relay_url="ws://127.0.0.1:8765",
    )
    assert app.state.auto_approve_qr is True
    client = TestClient(app)

    ref = client.post("/api/pairing/code/refresh").json()
    nonce = "direct-qr-nonce-001"
    r_req = client.post(
        "/api/pairing/request",
        json={
            "device_id": "android-direct-1",
            "device_name": "OnePlus 12",
            "pairing_code": ref["pairing_code"],
            "request_nonce": nonce,
        },
    )
    assert r_req.status_code == 200
    body = r_req.json()
    assert body["status"] == "approved"
    token = body["token"]
    assert token and not token.startswith("paired-") and len(token) >= 32

    # Real Relay WebSocket auth_ok succeeds immediately
    with client.websocket_connect("/ws/android-direct-1") as ws:
        ws.send_text(json.dumps({
            "msg_type": "auth",
            "sender_id": "android-direct-1",
            "target_id": "relay",
            "payload": {"token": token},
        }))
        resp = json.loads(ws.receive_text())
        assert resp["msg_type"] == "auth_ok"
        assert resp["payload"]["peer_id"] == "android-direct-1"

    # Persistent fixed QR stays valid across repeated scans (never expires)
    r_reuse = client.post(
        "/api/pairing/request",
        json={
            "device_id": "android-direct-2",
            "device_name": "Second Phone",
            "pairing_code": ref["pairing_code"],
            "request_nonce": "other",
        },
    )
    assert r_reuse.status_code == 200
    assert r_reuse.json()["status"] == "approved"
    assert r_reuse.json()["token"] != token

    # Blocked device is still rejected
    pairing.block_device("android-blocked-direct")
    ref2 = client.post("/api/pairing/code/refresh").json()
    assert client.post(
        "/api/pairing/request",
        json={
            "device_id": "android-blocked-direct",
            "pairing_code": ref2["pairing_code"],
        },
    ).status_code == 403
