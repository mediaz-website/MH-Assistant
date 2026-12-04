"""Live Windows host bridge combining mh_relay, screen streaming, input, and voice."""

import argparse
import asyncio
import contextlib
import socket
import sys
from pathlib import Path
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from mh_protocol import (
    ActionRequest,
    InputEvent,
    IntentRouteType,
    PairingRequest,
    SignalingEnvelope,
    VoiceCommandRequest,
)
from mh_relay.server import create_relay_app
from .config import AgentConfig
from .pairing import PairingManager, SecretBackend, hash_token
from .remote_session import RemoteSessionManager
from .service import AgentService
from .voice_router import VoiceIntentRouter


def get_lan_ip() -> str:
    """Return the primary LAN IPv4 address of this Windows machine."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return str(s.getsockname()[0])
    except OSError:
        return "127.0.0.1"


def build_live_host_app(
    host_id: str | None = None,
    port: int = 8765,
    secret_backend: SecretBackend | None = None,
    session_manager: RemoteSessionManager | None = None,
) -> tuple[FastAPI, PairingManager, AgentService, str]:
    """Build a FastAPI relay app wired to the local Windows agent and screen stream."""
    cfg = AgentConfig()
    resolved_host_id = host_id or cfg.host_name.lower().replace(" ", "-")
    service = AgentService(cfg)
    service.start()
    session = session_manager or RemoteSessionManager(service)
    voice_router = VoiceIntentRouter()

    lan_ip = get_lan_ip()
    relay_url = f"ws://{lan_ip}:{port}"
    pairing = PairingManager(
        host_id=resolved_host_id,
        host_name=cfg.host_name,
        relay_url=relay_url,
        secret_backend=secret_backend,
    )
    active_payload = pairing.create_pairing_code(ttl_seconds=3600)

    def verify_or_enroll(peer_id: str, token: str) -> bool:
        if pairing.verify_token(peer_id, token):
            return True
        # Support first-time enrollment from Android PairingScreen ('paired-<CODE>')
        expected_one_time = f"paired-{active_payload.pairing_code}"
        if token == expected_one_time:
            submitted = pairing.submit_pairing_request(
                PairingRequest(
                    device_id=peer_id,
                    device_name=peer_id,
                    pairing_code=active_payload.pairing_code,
                )
            )
            if not submitted:
                return False
            # Store the exact token the phone holds so future reconnects succeed
            from datetime import datetime, timedelta, timezone
            from mh_protocol import DeviceCredential

            pairing._devices[peer_id] = DeviceCredential(
                device_id=peer_id,
                device_name=peer_id,
                token_hash=hash_token(token),
                expires_at=datetime.now(timezone.utc) + timedelta(days=30),
                revoked=False,
            )
            pairing._save_devices()
            return True
        return False

    async def handle_host_message(env: SignalingEnvelope) -> None:
        session.start_session(env.sender_id)
        if env.msg_type == "input":
            event = InputEvent.model_validate(env.payload)
            session.process_control_event(event)
        elif env.msg_type == "stream_control":
            session.capture.set_backgrounded(bool(env.payload.get("paused", False)))
        elif env.msg_type == "stream_quality":
            p = session.capture.profile
            p.width = int(env.payload.get("width", p.width))
            p.height = int(env.payload.get("height", p.height))
            p.fps = max(1, min(30, int(env.payload.get("fps", p.fps))))
        elif env.msg_type == "voice_command":
            vreq = VoiceCommandRequest.model_validate(env.payload)
            vintent = voice_router.parse(vreq)
            if vintent.route == IntentRouteType.LOCAL_ACTION and vintent.action:
                await service.execute_action(
                    ActionRequest(
                        request_id=vreq.request_id,
                        action=vintent.action,
                        params=vintent.params,
                        approved=True,
                    )
                )

    app = create_relay_app(
        verify_token=verify_or_enroll,
        host_id=resolved_host_id,
        on_host_message=handle_host_message,
    )
    app.state.session = session
    app.state.service = service
    app.state.pairing = pairing

    def _find_apk_path() -> Path | None:
        candidates = [
            Path(r"C:\Antigravity projects\mh-computer-assistant\release\MH-Computer-Assistant-v1.0.0\Android\MH-Computer-Assistant-debug.apk"),
            Path(r"C:\Antigravity projects\mh-computer-assistant\apps\android\build\app\outputs\flutter-apk\app-debug.apk"),
        ]
        if getattr(sys, "frozen", False):
            candidates.insert(0, Path(sys.executable).parent / "MH-Computer-Assistant-debug.apk")
        for p in candidates:
            if p.exists():
                return p
        return None

    @app.get("/api/app-version")
    async def app_version() -> dict[str, object]:
        apk = _find_apk_path()
        return {
            "version": "1.0.0+2",
            "available": apk is not None,
            "size_bytes": apk.stat().st_size if apk else 0,
            "apk_path": "/api/app-update.apk",
        }

    @app.get("/api/app-update.apk")
    async def app_update_apk() -> FileResponse:
        apk = _find_apk_path()
        if apk is None:
            raise HTTPException(status_code=404, detail="APK update file not found on host.")
        return FileResponse(
            path=str(apk),
            media_type="application/vnd.android.package-archive",
            filename="MH-Computer-Assistant-debug.apk",
        )

    return app, pairing, service, active_payload.model_dump_json()


async def stream_loop(app: FastAPI) -> None:
    """Continuously capture frames and push them to connected authenticated phones."""
    relay = app.state.relay
    session: RemoteSessionManager = app.state.session
    while True:
        fps = max(1, session.capture.profile.fps)
        peers = list(relay.connections.keys())
        if peers:
            for peer_id in peers:
                try:
                    env = await asyncio.to_thread(session.build_frame_envelope, peer_id)
                    if env is not None:
                        await relay.relay_to(peer_id, env)
                except Exception:  # noqa: BLE001
                    pass
        await asyncio.sleep(1.0 / fps)


async def run_server(host: str, port: int, host_id: str | None) -> None:
    app, pairing, service, qr_json = build_live_host_app(host_id=host_id, port=port)
    lan_ip = get_lan_ip()
    print("\n" + "=" * 60)
    print("MH COMPUTER ASSISTANT — LIVE HOST BRIDGE RUNNING")
    print(f"Host ID      : {pairing.host_id}")
    print(f"Relay URL    : ws://{lan_ip}:{port}")
    print(f"Pairing Code : {pairing._active_code.pairing_code if pairing._active_code else 'N/A'}")
    print(f"QR JSON      : {qr_json}")
    print("=" * 60 + "\n")

    streamer = asyncio.create_task(stream_loop(app))
    config = uvicorn.Config(app, host=host, port=port, log_level="info")
    server = uvicorn.Server(config)
    try:
        await server.serve()
    finally:
        streamer.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await streamer
        service.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run MH Live Host Bridge")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host-id", default=None)
    args = parser.parse_args()
    asyncio.run(run_server(args.host, args.port, args.host_id))


if __name__ == "__main__":
    main()
