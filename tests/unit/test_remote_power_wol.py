"""Unit and API tests for Wake-on-LAN & Remote Power ON."""

import pytest
from fastapi.testclient import TestClient

from mh_agent.live_host import build_live_host_app
from mh_agent.pairing import InMemorySecretBackend
from mh_agent.wol import WakeManager, build_magic_packet, normalize_mac
from mh_protocol.pairing import PairingRequest
from mh_protocol.wake import WakeCapability, WakeStatus


def test_normalize_mac_and_magic_packet_format():
    assert normalize_mac("50-e0-85-59-74-b9") == "50:E0:85:59:74:B9"
    pkt = build_magic_packet("50-E0-85-59-74-B9")
    assert len(pkt) == 102
    assert pkt[:6] == b"\xff" * 6
    expected_mac = bytes.fromhex("50E0855974B9")
    assert pkt[6:] == expected_mac * 16

    with pytest.raises(ValueError):
        normalize_mac("invalid-mac")


def test_wake_manager_auth_and_dispatch():
    sent: list[tuple[str, str, int]] = []
    audits: list[str] = []

    mgr = WakeManager(
        is_authorized_device=lambda dev_id: dev_id == "phone-ok",
        sender=lambda mac, ip, port: sent.append((mac, ip, port)) or 102,
        audit_fn=audits.append,
        cooldown_seconds=5.0,
    )

    with pytest.raises(PermissionError):
        mgr.dispatch_wake(
            device_id="hp-pc",
            host_id="hp-pc",
            mac_address="00-68-EB-62-1B-61",
            requested_by_device_id="rogue-phone",
        )

    req = mgr.dispatch_wake(
        device_id="hp-pc",
        host_id="hp-pc",
        mac_address="00-68-EB-62-1B-61",
        requested_by_device_id="phone-ok",
        wol_capability=WakeCapability.SLEEP_ONLY,
    )
    assert req.status == WakeStatus.WAITING_FOR_HOST
    assert sent == [("00:68:EB:62:1B:61", "255.255.255.255", 9)]
    assert any("wake_dispatched" in entry for entry in audits)

    # Cooldown rejects immediate duplicate
    with pytest.raises(RuntimeError):
        mgr.dispatch_wake(
            device_id="hp-pc",
            host_id="hp-pc",
            mac_address="00-68-EB-62-1B-61",
            requested_by_device_id="phone-ok",
        )


def test_live_host_wake_endpoints_require_auth():
    app, pairing, _service, _qr = build_live_host_app(
        host_id="hp-test",
        secret_backend=InMemorySecretBackend(),
    )
    payload = pairing.create_pairing_code()
    assert pairing.submit_pairing_request(
        PairingRequest(
            device_id="android-1",
            device_name="Narzo 30",
            pairing_code=payload.pairing_code,
        )
    )
    token = pairing.confirm_pairing("android-1", approved=True)
    assert token is not None

    client = TestClient(app)

    # Power profile endpoint returns valid schema
    prof = client.get(
        "/api/power-profile",
        headers={
            "X-MH-Device-Id": "android-1",
            "Authorization": f"Bearer {token}",
        },
    )
    assert prof.status_code == 200
    assert prof.json()["host_id"] == "hp-test"

    # Unauthenticated wake is rejected
    unauth = client.post(
        "/devices/hp-test/wake",
        json={"mac_address": "00:68:EB:62:1B:61"},
    )
    assert unauth.status_code == 401

    # Authenticated wake succeeds (mock sender so no real UDP broadcast during unit test)
    sent_calls: list[str] = []
    app.state.wake_manager._sender = lambda mac, ip, port: sent_calls.append(mac) or 102

    ok = client.post(
        "/devices/hp-test/wake",
        headers={
            "X-MH-Device-Id": "android-1",
            "Authorization": f"Bearer {token}",
        },
        json={"mac_address": "00:68:EB:62:1B:61"},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["status"] == "waiting_for_host"
    assert sent_calls == ["00:68:EB:62:1B:61"]

    # Poll wake request status
    poll = client.get(
        f"/wake-requests/{body['request_id']}",
        headers={
            "X-MH-Device-Id": "android-1",
            "Authorization": f"Bearer {token}",
        },
    )
    assert poll.status_code == 200
    assert poll.json()["request_id"] == body["request_id"]
