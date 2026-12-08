"""Phase 2 security & integration tests: pairing, revocation, and authenticated relay."""

from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from mh_agent.pairing import InMemorySecretBackend, PairingManager
from mh_protocol import PairingRequest, SignalingEnvelope
from mh_relay import create_relay_app


def test_pairing_confirmation_and_revocation() -> None:
    backend = InMemorySecretBackend()
    pm = PairingManager(
        host_id="host-1",
        host_name="Test-PC",
        relay_url="ws://127.0.0.1:8765/ws",
        secret_backend=backend,
    )

    payload = pm.create_pairing_code(ttl_seconds=120)
    qr_bytes = pm.render_qr_png(payload)
    assert qr_bytes.startswith(b"\x89PNG")

    # Wrong code rejected
    assert not pm.submit_pairing_request(
        PairingRequest(device_id="phone-1", device_name="Pixel", pairing_code="WRONG000")
    )

    # Valid one-time code accepted, but token not issued until host confirms
    assert pm.submit_pairing_request(
        PairingRequest(
            device_id="phone-1",
            device_name="Pixel",
            pairing_code=payload.pairing_code,
        )
    )
    # Reusing same code fails
    assert not pm.submit_pairing_request(
        PairingRequest(
            device_id="phone-2",
            device_name="Other",
            pairing_code=payload.pairing_code,
        )
    )

    token = pm.confirm_pairing("phone-1", approved=True)
    assert token is not None
    assert pm.verify_token("phone-1", token)
    assert not pm.verify_token("phone-2", token)  # Wrong device rejected

    # Revoke device -> immediately rejected
    assert pm.revoke_device("phone-1")
    assert not pm.verify_token("phone-1", token)


def test_expired_pairing_code_and_expired_credential() -> None:
    pm = PairingManager(
        host_id="host-1",
        host_name="Test-PC",
        relay_url="ws://127.0.0.1:8765/ws",
        secret_backend=InMemorySecretBackend(),
    )
    payload = pm.create_pairing_code(ttl_seconds=-1)
    assert not pm.submit_pairing_request(
        PairingRequest(device_id="phone-1", device_name="Pixel", pairing_code=payload.pairing_code)
    )

    payload2 = pm.create_pairing_code(ttl_seconds=60)
    assert pm.submit_pairing_request(
        PairingRequest(device_id="phone-1", device_name="Pixel", pairing_code=payload2.pairing_code)
    )
    token = pm.confirm_pairing("phone-1", approved=True, credential_ttl_days=1)
    assert token is not None
    pm._devices["phone-1"].expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    assert not pm.verify_token("phone-1", token)


def test_authenticated_relay_signaling_and_rejection() -> None:
    pm = PairingManager(
        host_id="host-1",
        host_name="Test-PC",
        relay_url="ws://127.0.0.1:8765/ws",
        secret_backend=InMemorySecretBackend(),
    )
    payload = pm.create_pairing_code(ttl_seconds=60)
    pm.submit_pairing_request(
        PairingRequest(device_id="phone-1", device_name="Pixel", pairing_code=payload.pairing_code)
    )
    phone_token = pm.confirm_pairing("phone-1", approved=True)
    host_token = "host-secret-token"

    def verify(peer_id: str, token: str) -> bool:
        if peer_id == "host-1":
            return token == host_token
        return pm.verify_token(peer_id, token)

    app = create_relay_app(verify_token=verify)
    client = TestClient(app)

    # Unpaired device rejected
    with client.websocket_connect("/ws/rogue-phone") as ws_bad:
        ws_bad.send_text(
            SignalingEnvelope(
                msg_type="auth",
                sender_id="rogue-phone",
                payload={"token": "fake"},
            ).model_dump_json()
        )
        resp = SignalingEnvelope.model_validate_json(ws_bad.receive_text())
        assert resp.msg_type == "auth_error"

    # Paired phone <-> host relay signaling
    with client.websocket_connect("/ws/host-1") as ws_host, client.websocket_connect(
        "/ws/phone-1"
    ) as ws_phone:
        ws_host.send_text(
            SignalingEnvelope(
                msg_type="auth", sender_id="host-1", payload={"token": host_token}
            ).model_dump_json()
        )
        assert (
            SignalingEnvelope.model_validate_json(ws_host.receive_text()).msg_type == "auth_ok"
        )

        ws_phone.send_text(
            SignalingEnvelope(
                msg_type="auth", sender_id="phone-1", payload={"token": phone_token}
            ).model_dump_json()
        )
        assert (
            SignalingEnvelope.model_validate_json(ws_phone.receive_text()).msg_type == "auth_ok"
        )

        # Phone sends WebRTC offer to host
        ws_phone.send_text(
            SignalingEnvelope(
                msg_type="offer",
                sender_id="phone-1",
                target_id="host-1",
                payload={"sdp": "v=0..."},
            ).model_dump_json()
        )
        relayed = SignalingEnvelope.model_validate_json(ws_host.receive_text())
        assert relayed.msg_type == "offer"
        assert relayed.payload["sdp"] == "v=0..."


def test_pair_lookup_and_pair_info_envelope() -> None:
    lookup = SignalingEnvelope.model_validate_json(
        '{"msg_type":"pair_lookup","sender_id":"pair-1","target_id":"code-652694","payload":{"code":"652694"}}'
    )
    assert lookup.msg_type == "pair_lookup"
    assert lookup.payload["code"] == "652694"

    info = SignalingEnvelope(
        msg_type="pair_info",
        sender_id="code-652694",
        target_id="pair-1",
        payload={"host_id": "laptop", "token": "paired-652694"},
    )
    assert SignalingEnvelope.model_validate_json(info.model_dump_json()).msg_type == "pair_info"
