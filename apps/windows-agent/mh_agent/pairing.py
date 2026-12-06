"""Secure one-time pairing, revocable credentials, and OS secure storage (Phase 2)."""

import hashlib
import io
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Protocol

import keyring
import qrcode

from mh_protocol import DeviceCredential, PairingCodePayload, PairingRequest


SERVICE_NAME = "MHComputerAssistant"


class SecretBackend(Protocol):
    """Abstract secure storage backend (Windows Credential Manager or test store)."""

    def get_secret(self, key: str) -> str | None: ...
    def set_secret(self, key: str, value: str) -> None: ...
    def delete_secret(self, key: str) -> None: ...


class KeyringSecretBackend:
    """OS secure storage backed by Python keyring (Windows Credential Manager)."""

    def get_secret(self, key: str) -> str | None:
        return keyring.get_password(SERVICE_NAME, key)

    def set_secret(self, key: str, value: str) -> None:
        keyring.set_password(SERVICE_NAME, key, value)

    def delete_secret(self, key: str) -> None:
        try:
            keyring.delete_password(SERVICE_NAME, key)
        except keyring.errors.PasswordDeleteError:
            pass


class InMemorySecretBackend:
    """In-memory secret backend for isolated unit/integration tests."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}

    def get_secret(self, key: str) -> str | None:
        return self._store.get(key)

    def set_secret(self, key: str, value: str) -> None:
        self._store[key] = value

    def delete_secret(self, key: str) -> None:
        self._store.pop(key, None)


def hash_token(raw_token: str) -> str:
    """Return SHA-256 hex digest of a device bearer token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class PairingManager:
    """Manages one-time pairing codes, host confirmation, and device revocation."""

    def __init__(
        self,
        host_id: str,
        host_name: str,
        relay_url: str,
        secret_backend: SecretBackend | None = None,
    ) -> None:
        self.host_id = host_id
        self.host_name = host_name
        self.relay_url = relay_url
        self.secrets: SecretBackend = secret_backend or KeyringSecretBackend()
        self._active_code: PairingCodePayload | None = None
        self._pending_requests: dict[str, PairingRequest] = {}
        self._devices: dict[str, DeviceCredential] = self._load_devices()

    def _load_devices(self) -> dict[str, DeviceCredential]:
        raw = self.secrets.get_secret(f"devices:{self.host_id}")
        if not raw:
            return {}
        data = json.loads(raw)
        return {k: DeviceCredential.model_validate(v) for k, v in data.items()}

    def _save_devices(self) -> None:
        serialized = {k: v.model_dump(mode="json") for k, v in self._devices.items()}
        self.secrets.set_secret(f"devices:{self.host_id}", json.dumps(serialized))

    def create_pairing_code(self, ttl_seconds: int = 300) -> PairingCodePayload:
        """Generate a one-time 6-digit pairing code and QR payload."""
        code = f"{secrets.randbelow(900000) + 100000}"
        payload = PairingCodePayload(
            host_id=self.host_id,
            host_name=self.host_name,
            pairing_code=code,
            relay_url=self.relay_url,
            expires_at=datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds),
        )
        self._active_code = payload
        return payload

    def render_qr_png(self, payload: PairingCodePayload) -> bytes:
        """Render the pairing payload as a PNG QR code for Android scanning."""
        img = qrcode.make(payload.model_dump_json())
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def submit_pairing_request(self, req: PairingRequest) -> bool:
        """Validate one-time code and queue request for explicit host confirmation."""
        if self._active_code is None:
            return False
        now = datetime.now(timezone.utc)
        if now > self._active_code.expires_at:
            self._active_code = None
            return False
        if not secrets.compare_digest(req.pairing_code.upper(), self._active_code.pairing_code):
            return False
        # One-time code consumed upon valid submission
        self._active_code = None
        self._pending_requests[req.device_id] = req
        return True

    def confirm_pairing(
        self, device_id: str, approved: bool, credential_ttl_days: int = 30
    ) -> str | None:
        """Confirm or reject a pending pairing request. Returns raw token if approved."""
        req = self._pending_requests.pop(device_id, None)
        if req is None or not approved:
            return None
        raw_token = secrets.token_urlsafe(32)
        cred = DeviceCredential(
            device_id=req.device_id,
            device_name=req.device_name,
            token_hash=hash_token(raw_token),
            expires_at=datetime.now(timezone.utc) + timedelta(days=credential_ttl_days),
            revoked=False,
        )
        self._devices[req.device_id] = cred
        self._save_devices()
        return raw_token

    def verify_token(self, device_id: str, raw_token: str) -> bool:
        """Verify device identity, token hash, expiry, and revocation status."""
        cred = self._devices.get(device_id)
        if cred is None or cred.revoked:
            return False
        if datetime.now(timezone.utc) > cred.expires_at:
            return False
        return secrets.compare_digest(cred.token_hash, hash_token(raw_token))

    def revoke_device(self, device_id: str) -> bool:
        """Immediately revoke a paired device so it can no longer connect."""
        cred = self._devices.get(device_id)
        if cred is None:
            return False
        cred.revoked = True
        self._save_devices()
        return True

    def list_devices(self) -> list[DeviceCredential]:
        """List all paired/revoked devices."""
        return list(self._devices.values())
