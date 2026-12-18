"""Stage 1 OTA Release & Signed Intelligence Bundle Verification (Ed25519 + SHA-256).

Enforces cryptographic verification before activating any OTA artifact or remote
configuration bundle. Retains last-known-good bundle for atomic rollback.
Never executes arbitrary remote Python code.
"""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


def canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sign_manifest(manifest_body: dict[str, Any], private_key_pem: bytes) -> dict[str, Any]:
    """Produce a signed manifest envelope using an Ed25519 private key (server/CI only)."""
    key = serialization.load_pem_private_key(private_key_pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("Expected an Ed25519 private key.")
    payload = {k: v for k, v in manifest_body.items() if k != "signature"}
    sig = key.sign(canonical_json_bytes(payload))
    return {
        **payload,
        "signature": base64.b64encode(sig).decode("ascii"),
        "signature_alg": "Ed25519",
    }


def verify_manifest_signature(manifest: dict[str, Any], public_key_pem: bytes) -> tuple[bool, str]:
    """Verify Ed25519 signature over canonical manifest JSON (fails closed on missing/invalid)."""
    sig_b64 = str(manifest.get("signature") or "").strip()
    if not sig_b64:
        return False, "Unsigned manifest rejected (missing signature)."
    if manifest.get("signature_alg") not in {None, "Ed25519"}:
        return False, f"Unsupported signature algorithm: {manifest.get('signature_alg')}"
    try:
        pub = serialization.load_pem_public_key(public_key_pem)
        if not isinstance(pub, Ed25519PublicKey):
            return False, "Expected an Ed25519 public key."
        payload = {k: v for k, v in manifest.items() if k != "signature" and k != "signature_alg"}
        sig_bytes = base64.b64decode(sig_b64, validate=True)
        pub.verify(sig_bytes, canonical_json_bytes(payload))
        return True, ""
    except (InvalidSignature, ValueError, TypeError) as exc:
        return False, f"Invalid manifest signature: {exc}"


def verify_release_artifact(
    manifest: dict[str, Any],
    artifact_bytes: bytes,
    public_key_pem: bytes,
) -> tuple[bool, str]:
    """Verify both Ed25519 manifest signature AND SHA-256 checksum of an OTA artifact."""
    ok, err = verify_manifest_signature(manifest, public_key_pem)
    if not ok:
        return False, err
    expected_sha = str(manifest.get("sha256") or "").strip().lower()
    if not expected_sha or len(expected_sha) != 64:
        return False, "Manifest missing valid SHA-256 checksum."
    actual_sha = sha256_bytes(artifact_bytes).lower()
    if actual_sha != expected_sha:
        return False, f"Artifact SHA-256 mismatch (expected {expected_sha[:12]}..., got {actual_sha[:12]}...)."
    return True, ""


def _parse_version(ver: str) -> tuple[int, ...]:
    nums: list[int] = []
    for part in str(ver or "0").strip().split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        nums.append(int(digits) if digits else 0)
    return tuple(nums or [0])


@dataclass
class BundleActivationResult:
    ok: bool
    activated_version: str = ""
    rolled_back: bool = False
    error: str = ""
    warnings: list[str] = field(default_factory=list)


class IntelligenceBundleManager:
    """Safely verifies, activates, caches, and rolls back signed AI intelligence bundles."""

    def __init__(self, cache_dir: Path, public_key_pem: bytes) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.public_key_pem = public_key_pem
        self.active_path = self.cache_dir / "active_bundle.json"
        self.previous_path = self.cache_dir / "previous_bundle.json"

    def load_active(self) -> dict[str, Any] | None:
        if not self.active_path.exists():
            return None
        try:
            data = json.loads(self.active_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def activate_bundle(
        self,
        bundle: dict[str, Any],
        *,
        current_app_version: str = "2.35",
        simulate_activation_failure: bool = False,
    ) -> BundleActivationResult:
        """Verify signature, checksum, and compatibility, then activate atomically with rollback."""
        ok, err = verify_manifest_signature(bundle, self.public_key_pem)
        if not ok:
            return BundleActivationResult(ok=False, error=err)

        payload_data = bundle.get("payload")
        if not isinstance(payload_data, dict):
            return BundleActivationResult(ok=False, error="Bundle missing JSON 'payload' object.")

        # Block any attempt to ship executable Python code inside config packages
        if any(k in payload_data for k in ("python_code", "exec", "shell_script", "eval")):
            return BundleActivationResult(ok=False, error="Executable code fields are forbidden in intelligence bundles.")

        expected_sha = str(bundle.get("payload_sha256") or "").strip().lower()
        actual_sha = sha256_bytes(canonical_json_bytes(payload_data)).lower()
        if not expected_sha or actual_sha != expected_sha:
            return BundleActivationResult(ok=False, error="Bundle payload SHA-256 mismatch.")

        min_ver = str(bundle.get("min_app_version") or "").strip()
        if min_ver and _parse_version(current_app_version) < _parse_version(min_ver):
            return BundleActivationResult(
                ok=False,
                error=f"Incompatible bundle: requires app >= {min_ver}, running {current_app_version}.",
            )

        ver = str(bundle.get("package_version") or "unknown")
        had_active = self.active_path.exists()
        if had_active:
            shutil.copy2(self.active_path, self.previous_path)

        tmp_path = self.cache_dir / f".tmp_bundle_{int(time.time() * 1000)}.json"
        try:
            tmp_path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
            if simulate_activation_failure:
                raise RuntimeError("Simulated activation failure.")
            tmp_path.replace(self.active_path)
            return BundleActivationResult(ok=True, activated_version=ver)
        except Exception as exc:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            # Roll back to last-known-good
            if had_active and self.previous_path.exists():
                shutil.copy2(self.previous_path, self.active_path)
                prev = self.load_active() or {}
                return BundleActivationResult(
                    ok=False,
                    activated_version=str(prev.get("package_version") or ""),
                    rolled_back=True,
                    error=str(exc),
                )
            return BundleActivationResult(ok=False, rolled_back=False, error=str(exc))
