"""Unit and API tests for Installed Apps Discovery & PC-to-PC Remote Control."""

from fastapi.testclient import TestClient
import pytest

from mh_agent.apps_discovery import discover_installed_apps, launch_discovered_app
from mh_agent.live_host import build_live_host_app
from mh_agent.pairing import InMemorySecretBackend
from mh_protocol.pairing import PairingRequest


def test_discover_installed_apps_and_reject_unknown_launch():
    apps = discover_installed_apps(limit=50)
    names = [a.name for a in apps]
    assert "Notepad" in names
    assert "Calculator" in names

    with pytest.raises(ValueError):
        launch_discovered_app("arbitrary-malicious-binary-xyz", apps=apps)


def test_installed_apps_http_endpoints_require_auth():
    app, pairing, _service, _qr = build_live_host_app(
        host_id="hp-apps-test",
        secret_backend=InMemorySecretBackend(),
    )
    payload = pairing.create_pairing_code()
    assert pairing.submit_pairing_request(
        PairingRequest(
            device_id="pc-controller-1",
            device_name="Office PC",
            pairing_code=payload.pairing_code,
        )
    )
    token = pairing.confirm_pairing("pc-controller-1", approved=True)
    assert token is not None

    client = TestClient(app)

    unauth = client.get("/api/installed-apps")
    assert unauth.status_code == 401

    ok = client.get(
        "/api/installed-apps",
        headers={
            "X-MH-Device-Id": "pc-controller-1",
            "Authorization": f"Bearer {token}",
        },
    )
    assert ok.status_code == 200
    apps_list = ok.json()["apps"]
    assert any(a["name"] == "Notepad" for a in apps_list)

    bad_launch = client.post(
        "/api/installed-apps/launch",
        headers={
            "X-MH-Device-Id": "pc-controller-1",
            "Authorization": f"Bearer {token}",
        },
        json={"app_id": "nonexistent-app-xyz"},
    )
    assert bad_launch.status_code == 404
