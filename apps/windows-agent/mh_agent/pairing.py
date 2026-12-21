"""Secure one-time pairing, revocable credentials, and OS secure storage (Phase 2)."""

import hashlib
import io
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol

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
        # request_id -> {device_id, device_name, nonce_hash, requested_at, expires_at, status}
        self._pending_meta: dict[str, dict[str, Any]] = {}
        # device_id -> {nonce_hash, token, approved_at, expires_at, acknowledged}
        # Kept strictly in memory (never written raw to disk) for idempotent delivery after network drops.
        self._approved_delivery: dict[str, dict[str, Any]] = {}
        self._rejected_devices: dict[str, float] = {}
        self._blocked_ids: set[str] = set()
        self._history: dict[str, dict[str, Any]] = {}
        self._devices: dict[str, DeviceCredential] = self._load_devices()

    def _store_paths(self) -> list[Path]:
        safe_id = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in self.host_id)
        return [
            Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "MH-Assistant" / f"pairing_store_{safe_id}.json",
            Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant" / f"pairing_store_{safe_id}.json",
        ]

    def _load_devices(self) -> dict[str, DeviceCredential]:
        if isinstance(self.secrets, KeyringSecretBackend):
            for p in self._store_paths():
                try:
                    if p.is_file():
                        data = json.loads(p.read_text(encoding="utf-8"))
                        self._blocked_ids = set(data.get("blocked_ids") or [])
                        self._history = dict(data.get("history") or {})
                        self._pending_meta = dict(data.get("pending_meta") or {})
                        devs = data.get("devices") or {}
                        return {k: DeviceCredential.model_validate(v) for k, v in devs.items()}
                except Exception:
                    continue
        try:
            raw = self.secrets.get_secret(f"devices:{self.host_id}")
            if raw:
                data = json.loads(raw)
                return {k: DeviceCredential.model_validate(v) for k, v in data.items()}
        except Exception:
            pass
        return {}

    def _save_devices(self) -> None:
        serialized = {k: v.model_dump(mode="json") for k, v in self._devices.items()}
        try:
            self.secrets.set_secret(f"devices:{self.host_id}", json.dumps(serialized))
        except Exception:
            pass
        if isinstance(self.secrets, KeyringSecretBackend):
            payload = json.dumps(
                {
                    "devices": serialized,
                    "blocked_ids": sorted(self._blocked_ids),
                    "history": self._history,
                    "pending_meta": self._pending_meta,
                },
                indent=2,
            )
            for p in self._store_paths():
                try:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(payload, encoding="utf-8")
                except Exception:
                    continue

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

    def _prune_expired(self) -> None:
        now = datetime.now(timezone.utc)
        now_ts = now.timestamp()
        expired_ids = [
            did
            for did, meta in list(self._pending_meta.items())
            if float(meta.get("expires_ts") or 0) > 0 and now_ts > float(meta.get("expires_ts") or 0)
        ]
        for did in expired_ids:
            self._pending_requests.pop(did, None)
            self._pending_meta.pop(did, None)
        for did, entry in list(self._approved_delivery.items()):
            if now_ts > float(entry.get("expires_ts") or 0):
                self._approved_delivery.pop(did, None)
        for did, ts in list(self._rejected_devices.items()):
            if now_ts > ts:
                self._rejected_devices.pop(did, None)

    @staticmethod
    def mask_device_id(device_id: str) -> str:
        s = str(device_id or "").strip()
        if len(s) <= 8:
            return s[:2] + "•••"
        return f"{s[:4]}•••{s[-4:]}"

    def submit_pairing_request(
        self,
        req: PairingRequest,
        *,
        request_nonce: str = "",
        pending_ttl_seconds: int = 300,
        persistent_qr: bool = True,
    ) -> bool:
        """Validate pairing code and queue request (fixed/persistent QR stays valid unless disabled)."""
        self._prune_expired()
        if self.is_blocked(req.device_id):
            return False
        if self._active_code is None:
            return False
        now = datetime.now(timezone.utc)
        if not persistent_qr and now > self._active_code.expires_at:
            self._active_code = None
            return False
        if not secrets.compare_digest(req.pairing_code.upper(), self._active_code.pairing_code):
            return False
        # Only consume code when persistent_qr is disabled
        if not persistent_qr:
            self._active_code = None
        self._rejected_devices.pop(req.device_id, None)
        self._pending_requests[req.device_id] = req
        self._pending_meta[req.device_id] = {
            "device_id": req.device_id,
            "device_name": req.device_name or req.device_id,
            "nonce_hash": hash_token(request_nonce) if request_nonce else "",
            "requested_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=pending_ttl_seconds)).isoformat(),
            "expires_ts": now.timestamp() + pending_ttl_seconds,
            "status": "awaiting_approval",
        }
        self._save_devices()
        return True

    def list_pending_requests(self) -> list[dict[str, Any]]:
        """Return currently valid pending pairing requests for desktop approval UI."""
        self._prune_expired()
        items: list[dict[str, Any]] = []
        for did, meta in self._pending_meta.items():
            if self.is_blocked(did):
                continue
            items.append(
                {
                    "device_id": did,
                    "masked_device_id": self.mask_device_id(did),
                    "device_name": meta.get("device_name") or did,
                    "requested_at": meta.get("requested_at") or "",
                    "expires_at": meta.get("expires_at") or "",
                    "status": "awaiting_approval",
                }
            )
        return sorted(items, key=lambda x: str(x.get("requested_at") or ""), reverse=True)

    def confirm_pairing(
        self,
        device_id: str,
        approved: bool,
        credential_ttl_days: int = 3650,
        delivery_ttl_seconds: int = 180,
    ) -> str | None:
        """Confirm or reject a pending pairing request. Returns raw token if approved."""
        self._prune_expired()
        req = self._pending_requests.pop(device_id, None)
        meta = self._pending_meta.pop(device_id, None)
        if req is None and meta is not None and not self.is_blocked(device_id):
            # Reconstructed after Windows restart while approval was pending
            req = PairingRequest(
                device_id=device_id,
                device_name=str(meta.get("device_name") or device_id),
                pairing_code="RESTORED",
            )
        if req is None:
            self._save_devices()
            return None
        if not approved or self.is_blocked(req.device_id):
            self._rejected_devices[req.device_id] = datetime.now(timezone.utc).timestamp() + 180
            self._approved_delivery.pop(req.device_id, None)
            self.record_history(req.device_id, req.device_name, status="rejected")
            return None
        raw_token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        cred = DeviceCredential(
            device_id=req.device_id,
            device_name=req.device_name,
            token_hash=hash_token(raw_token),
            expires_at=now + timedelta(days=credential_ttl_days),
            revoked=False,
        )
        self._devices[req.device_id] = cred
        # Transient in-memory delivery slot bound to the requesting client's nonce hash.
        self._approved_delivery[req.device_id] = {
            "nonce_hash": (meta or {}).get("nonce_hash") or "",
            "token": raw_token,
            "approved_at": now.isoformat(),
            "expires_ts": now.timestamp() + delivery_ttl_seconds,
            "acknowledged": False,
        }
        self.record_history(req.device_id, req.device_name, status="paired", paired_at=now.isoformat())
        self._save_devices()
        return raw_token

    def get_pairing_status(self, device_id: str, request_nonce: str = "") -> dict[str, Any]:
        """Return pairing status for a device; deliver approved token ONLY to matching nonce."""
        self._prune_expired()
        if self.is_blocked(device_id):
            return {"status": "blocked", "device_id": device_id}
        if device_id in self._pending_meta:
            meta = self._pending_meta[device_id]
            expected_hash = str(meta.get("nonce_hash") or "")
            if expected_hash and not secrets.compare_digest(expected_hash, hash_token(request_nonce)):
                return {"status": "forbidden", "device_id": device_id}
            return {
                "status": "awaiting_approval",
                "device_id": device_id,
                "host_id": self.host_id,
                "host_name": self.host_name,
                "expires_at": meta.get("expires_at") or "",
            }
        if device_id in self._rejected_devices:
            return {"status": "rejected", "device_id": device_id}
        delivery = self._approved_delivery.get(device_id)
        if delivery is not None:
            expected_hash = str(delivery.get("nonce_hash") or "")
            if expected_hash and (
                not request_nonce
                or not secrets.compare_digest(expected_hash, hash_token(request_nonce))
            ):
                return {"status": "forbidden", "device_id": device_id}
            return {
                "status": "approved",
                "device_id": device_id,
                "host_id": self.host_id,
                "host_name": self.host_name,
                "relay_url": self.relay_url,
                "token": delivery["token"],
            }
        return {"status": "expired_or_unknown", "device_id": device_id}

    def acknowledge_pairing_delivery(self, device_id: str, request_nonce: str = "") -> bool:
        """Clear transient approved token once Android confirms secure credential storage."""
        self._prune_expired()
        delivery = self._approved_delivery.get(device_id)
        if delivery is None:
            return False
        expected_hash = str(delivery.get("nonce_hash") or "")
        if expected_hash and (
            not request_nonce
            or not secrets.compare_digest(expected_hash, hash_token(request_nonce))
        ):
            return False
        self._approved_delivery.pop(device_id, None)
        return True

    def is_blocked(self, device_id: str) -> bool:
        return device_id in self._blocked_ids

    def record_history(
        self,
        device_id: str,
        device_name: str,
        status: str = "paired",
        location: str = "",
        paired_at: str | None = None,
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        existing = self._history.get(device_id) or {}
        self._history[device_id] = {
            "device_id": device_id,
            "device_name": device_name or existing.get("device_name") or device_id,
            "status": "blocked" if device_id in self._blocked_ids else status,
            "location": location or existing.get("location") or self.relay_url,
            "paired_at": paired_at or existing.get("paired_at") or now_iso,
            "last_seen": now_iso,
            "blocked": device_id in self._blocked_ids,
        }
        self._save_devices()

    def verify_token(self, device_id: str, raw_token: str) -> bool:
        """Verify device identity, token hash, expiry, block & revocation status."""
        if self.is_blocked(device_id):
            return False
        cred = self._devices.get(device_id)
        if cred is None or cred.revoked:
            return False
        if datetime.now(timezone.utc) > cred.expires_at:
            return False
        ok = secrets.compare_digest(cred.token_hash, hash_token(raw_token))
        if ok:
            self.record_history(device_id, cred.device_name, status="paired")
        return ok

    def revoke_device(self, device_id: str) -> bool:
        """Immediately revoke/unpair a paired device so it can no longer connect."""
        cred = self._devices.get(device_id)
        if cred is None:
            return False
        cred.revoked = True
        self.record_history(device_id, cred.device_name, status="unpaired")
        self._save_devices()
        return True

    def unpair_device(self, device_id: str) -> bool:
        return self.revoke_device(device_id)

    def block_device(self, device_id: str) -> bool:
        """Block a device permanently until manually unblocked."""
        self._blocked_ids.add(device_id)
        cred = self._devices.get(device_id)
        if cred is not None:
            cred.revoked = True
        self.record_history(device_id, cred.device_name if cred else device_id, status="blocked")
        self._save_devices()
        return True

    def unblock_device(self, device_id: str) -> bool:
        self._blocked_ids.discard(device_id)
        existing = self._history.get(device_id)
        if existing:
            existing["blocked"] = False
            existing["status"] = "unpaired"
        self._save_devices()
        return True

    def delete_history(self, device_id: str) -> bool:
        """Permanently delete a device entry from pairing history."""
        self._blocked_ids.discard(device_id)
        self._devices.pop(device_id, None)
        self._history.pop(device_id, None)
        self._save_devices()
        return True

    def list_history(self) -> list[dict[str, Any]]:
        """Return pairing history across sessions and updates."""
        for dev_id, cred in self._devices.items():
            if dev_id not in self._history:
                self._history[dev_id] = {
                    "device_id": dev_id,
                    "device_name": cred.device_name,
                    "status": "blocked" if dev_id in self._blocked_ids else ("unpaired" if cred.revoked else "paired"),
                    "location": self.relay_url,
                    "paired_at": "",
                    "last_seen": "",
                    "blocked": dev_id in self._blocked_ids,
                }
        return sorted(
            self._history.values(),
            key=lambda x: str(x.get("last_seen") or x.get("paired_at") or ""),
            reverse=True,
        )

    def list_devices(self) -> list[DeviceCredential]:
        """List all paired/revoked devices."""
        return list(self._devices.values())
