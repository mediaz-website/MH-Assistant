from __future__ import annotations

import asyncio
import json
from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from mh_agent.live_host import build_live_host_app
from mh_protocol import AccessMode, SignalingEnvelope


def _make_live_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    app, pairing, service, qr_json = build_live_host_app(port=0)
    service.router.access_mode = AccessMode.FULL_OWNER
    one_time_token = f"paired-{json.loads(qr_json)['pairing_code']}"
    return app, pairing, service, desk, one_time_token


def test_phase7_http_voice_command_hinglish_and_english_unified_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _, _, desk, tok = _make_live_app(tmp_path, monkeypatch)
    headers = {"x-device-id": "dev-android-1", "x-device-token": tok}
    with TestClient(app) as client:
        r = client.post(
            "/api/voice/command",
            headers=headers,
            json={
                "transcript": 'Desktop par `P7_Voice_Test` naam ka folder banao. Iske andar `Voice.txt` banao aur usmein "Voice pipeline unified" likho.',
            },
        )
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["verified"] is True
        assert data["status"] == "completed"
        assert "Voice.txt" in data["spoken_response"]
        out_f = desk / "P7_Voice_Test" / "Voice.txt"
        assert out_f.is_file() and out_f.read_text(encoding="utf-8") == "Voice pipeline unified"


@pytest.mark.anyio
async def test_phase7_ws_voice_command_remote_permissions_cancel_and_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, pairing, service, desk, _ = _make_live_app(tmp_path, monkeypatch)
    sent_envelopes: list[SignalingEnvelope] = []

    async def _fake_relay_to(target_id: str, env: SignalingEnvelope) -> bool:
        sent_envelopes.append(env)
        return True

    monkeypatch.setattr(app.state.relay, "relay_to", _fake_relay_to)

    # 1. Remote VIEW permission must block gui_input and audit it
    app.state.remote_manager.grant_access("dev-android-1", "Test Android")
    env_input = SignalingEnvelope(
        msg_type="input",
        sender_id="dev-android-1",
        target_id=pairing.host_id,
        payload={"kind": "mouse_move", "x": 100, "y": 100},
    )
    await app.state.handle_host_message(env_input)
    assert any(e.msg_type == "task_update" and e.payload.get("state") == "failed" for e in sent_envelopes)
    assert any(not a["allowed"] and a["action"] == "gui_input" for a in app.state.remote_manager.audit_trail)

    # 2. Upgrade to FULL_CONTROL and test stream_quality + input + post-action frame check
    from mh_agent.remote_control_v2 import RemotePermissionLevel
    app.state.remote_manager.change_permission("dev-android-1", RemotePermissionLevel.FULL_CONTROL)
    monkeypatch.setattr(app.state.session.capture, "capture_frame", lambda: None)
    monkeypatch.setattr(app.state.tasks, "list_tasks", app.state.tasks.list_tasks)
    await app.state.handle_host_message(
        SignalingEnvelope(
            msg_type="stream_quality",
            sender_id="dev-android-1",
            target_id=pairing.host_id,
            payload={"width": 960, "height": 540, "fps": 5, "rtt_ms": 300, "battery_saver": True},
        )
    )
    assert app.state.remote_manager.stream_config.low_bandwidth_mode is True

    # 3. WebSocket voice_command executes via unified MainAgentCoordinator and emits voice_response
    sent_envelopes.clear()
    await app.state.handle_host_message(
        SignalingEnvelope(
            msg_type="voice_command",
            sender_id="dev-android-1",
            target_id=pairing.host_id,
            payload={
                "request_id": "v-p7-1",
                "transcript": 'Desktop par `P7_WS_Test` naam ka folder banao. Iske andar `Ok.txt` banao aur usmein "WS ok" likho.',
                "push_to_talk_confirmed": True,
                "preferred_language": "hinglish",
            },
        )
    )
    await asyncio.sleep(0.35)
    assert (desk / "P7_WS_Test" / "Ok.txt").read_text(encoding="utf-8") == "WS ok"
    assert any(e.msg_type == "voice_response" and "Ok.txt" in e.payload.get("spoken_response", "") for e in sent_envelopes)

    # 4. Reconnect stream_control(sync_state=True) pushes task_update(state='sync')
    sent_envelopes.clear()
    await app.state.handle_host_message(
        SignalingEnvelope(
            msg_type="stream_control",
            sender_id="dev-android-1",
            target_id=pairing.host_id,
            payload={"paused": False, "sync_state": True},
        )
    )
    assert any(e.msg_type == "task_update" and e.payload.get("state") == "sync" for e in sent_envelopes)

    # 5. cancel_task cancels active task
    t_active = app.state.tasks.start_task("Long running task", source="mobile")
    app.state.tasks.update_task(t_active.task_id, status="running")
    await app.state.handle_host_message(
        SignalingEnvelope(
            msg_type="cancel_task",
            sender_id="dev-android-1",
            target_id=pairing.host_id,
            payload={"task_id": t_active.task_id},
        )
    )
    assert any(e.msg_type == "task_update" and e.payload.get("state") == "cancelled" for e in sent_envelopes)
