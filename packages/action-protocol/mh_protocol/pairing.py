"""Pairing, device credentials, and WebRTC/relay signaling schemas."""

from datetime import datetime, timezone
from typing import Any, Literal
from pydantic import BaseModel, Field


class PairingCodePayload(BaseModel):
    """One-time pairing payload encoded in QR / short code."""

    host_id: str
    host_name: str
    pairing_code: str
    relay_url: str
    expires_at: datetime


class PairingRequest(BaseModel):
    """Client request to pair with a Windows host using a one-time code."""

    device_id: str = Field(..., min_length=3)
    device_name: str = Field(..., min_length=1)
    pairing_code: str = Field(..., min_length=6)
    public_key_b64: str | None = None


class DeviceCredential(BaseModel):
    """Revocable credential issued to a confirmed Android device."""

    device_id: str
    device_name: str
    token_hash: str
    issued_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime
    revoked: bool = False


class SignalingEnvelope(BaseModel):
    """Authenticated signaling or encrypted relay message."""

    msg_type: Literal[
        "auth",
        "auth_ok",
        "auth_error",
        "offer",
        "answer",
        "ice_candidate",
        "control",
        "input",
        "stream_control",
        "stream_quality",
        "voice_command",
        "voice_response",
        "cancel_task",
        "task_update",
        "task_approval",
        "frame",
        "heartbeat",
        "disconnect",
        "wake_request",
        "wake_status",
        "list_apps",
        "apps_list",
        "launch_app",
        "pair_lookup",
        "pair_info",
        "update_lookup",
        "update_info",
        "remote_update",
        "request_app_update",
        "file_transfer",
        "list_pc_files",
        "pc_files_list",
        "request_file_transfer",
        "file_transfer_download",
    ]
    sender_id: str
    target_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
