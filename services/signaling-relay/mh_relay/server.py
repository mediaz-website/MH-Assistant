"""Authenticated WebSocket signaling & relay fallback service (Phase 2)."""

from collections.abc import Awaitable, Callable
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from mh_protocol import SignalingEnvelope


TokenVerifier = Callable[[str, str], bool]
HostMessageHandler = Callable[[SignalingEnvelope], Awaitable[None]]


class RelayState:
    """Tracks authenticated active WebSocket peers by peer_id."""

    def __init__(self, verify_token: TokenVerifier | None = None) -> None:
        self.verify_token = verify_token or (lambda _peer_id, _token: False)
        self.connections: dict[str, WebSocket] = {}

    async def register(self, peer_id: str, ws: WebSocket) -> None:
        self.connections[peer_id] = ws

    def unregister(self, peer_id: str) -> None:
        self.connections.pop(peer_id, None)

    async def relay_to(self, target_id: str, envelope: SignalingEnvelope) -> bool:
        ws = self.connections.get(target_id)
        if ws is None:
            return False
        await ws.send_text(envelope.model_dump_json())
        return True


def create_relay_app(
    verify_token: TokenVerifier | None = None,
    host_id: str | None = None,
    on_host_message: HostMessageHandler | None = None,
) -> FastAPI:
    """Create the FastAPI signaling & relay application."""
    app = FastAPI(title="MH Signaling & Relay Service", version="0.3.0")
    state = RelayState(verify_token=verify_token)
    app.state.relay = state

    @app.get("/health")
    async def health() -> dict[str, object]:
        return {"status": "ok", "connected_peers": len(state.connections)}

    @app.websocket("/ws/{peer_id}")
    async def websocket_endpoint(websocket: WebSocket, peer_id: str) -> None:
        await websocket.accept()
        authenticated = False
        try:
            # First frame MUST be an authenticated 'auth' envelope
            raw_auth = await websocket.receive_text()
            auth_env = SignalingEnvelope.model_validate_json(raw_auth)
            token = str(auth_env.payload.get("token", "")).strip()
            if (
                auth_env.msg_type != "auth"
                or auth_env.sender_id != peer_id
                or not token
                or token.startswith("paired-")
                or token.startswith("host-")
                or not state.verify_token(peer_id, token)
            ):
                err = SignalingEnvelope(
                    msg_type="auth_error",
                    sender_id="relay",
                    target_id=peer_id,
                    payload={"reason": "Invalid, expired, or revoked credentials."},
                )
                await websocket.send_text(err.model_dump_json())
                await websocket.close(code=4001)
                return

            authenticated = True
            await state.register(peer_id, websocket)
            ok = SignalingEnvelope(
                msg_type="auth_ok",
                sender_id="relay",
                target_id=peer_id,
                payload={"peer_id": peer_id},
            )
            await websocket.send_text(ok.model_dump_json())

            while True:
                raw_msg = await websocket.receive_text()
                env = SignalingEnvelope.model_validate_json(raw_msg)
                if env.sender_id != peer_id:
                    continue  # Prevent sender spoofing
                if env.msg_type == "disconnect":
                    break
                if env.msg_type == "heartbeat":
                    await websocket.send_text(
                        SignalingEnvelope(
                            msg_type="heartbeat",
                            sender_id="relay",
                            target_id=peer_id,
                            payload={"ack": True},
                        ).model_dump_json()
                    )
                    continue
                if env.target_id:
                    if host_id and env.target_id == host_id and on_host_message is not None:
                        await on_host_message(env)
                    else:
                        await state.relay_to(env.target_id, env)
        except WebSocketDisconnect:
            pass
        finally:
            if authenticated:
                state.unregister(peer_id)

    return app
