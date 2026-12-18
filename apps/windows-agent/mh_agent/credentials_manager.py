"""Encrypted credentials/ folder & environment integration manager (Phase 4)."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def resolve_credentials_dir(base_dir: Path | None = None) -> Path:
    """Resolve the application's credentials/ directory without failing if absent."""
    if base_dir is not None:
        return Path(base_dir)
    env_dir = os.environ.get("MH_CREDENTIALS_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    if getattr(sys, "frozen", False):
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant" / "credentials"
    return Path(__file__).resolve().parents[3] / "credentials"


@dataclass(frozen=True)
class CredentialProviderSpec:
    """Metadata for a supported external integration."""

    provider_id: str
    display_name: str
    env_vars: tuple[str, ...]
    description: str
    optional_mode_note: str


SUPPORTED_PROVIDERS: dict[str, CredentialProviderSpec] = {
    "groq": CredentialProviderSpec(
        provider_id="groq",
        display_name="Groq AI (Primary Fast Agent)",
        env_vars=("GROQ_API_KEY",),
        description="Ultra-fast primary LLM for autonomous AI Computer Operator.",
        optional_mode_note="Falls back to Google Gemini or local/browser mode if unset.",
    ),
    "gemini": CredentialProviderSpec(
        provider_id="gemini",
        display_name="Google Gemini",
        env_vars=("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        description="Direct Gemini API planning & voice intelligence.",
        optional_mode_note="Works via browser (gemini.google.com) without API key.",
    ),
    "openai": CredentialProviderSpec(
        provider_id="openai",
        display_name="ChatGPT / OpenAI",
        env_vars=("OPENAI_API_KEY",),
        description="Direct ChatGPT / OpenAI API consultation.",
        optional_mode_note="Works via browser (chatgpt.com) without API key.",
    ),
    "anthropic": CredentialProviderSpec(
        provider_id="anthropic",
        display_name="Claude / Anthropic",
        env_vars=("ANTHROPIC_API_KEY",),
        description="Direct Claude API consultation.",
        optional_mode_note="Works via browser (claude.ai) without API key.",
    ),
    "custom_ai": CredentialProviderSpec(
        provider_id="custom_ai",
        display_name="Custom OpenAI-Compatible AI",
        env_vars=("CUSTOM_AI_API_KEY",),
        description="Optional custom/local LLM endpoint token.",
        optional_mode_note="Optional; local/browser fallback always active.",
    ),
}


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _dpapi_protect(raw: bytes) -> bytes:
    """Encrypt bytes using Windows DPAPI; fail closed if secure encryption is unavailable."""
    if os.name != "nt":
        raise RuntimeError("Secure Windows DPAPI encryption is unavailable on this platform.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    in_blob = _DATA_BLOB(len(raw), in_buf)
    out_blob = _DATA_BLOB()
    if crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "MH-Assistant-Credential",
        None,
        None,
        None,
        0x01,  # CRYPTPROTECT_UI_FORBIDDEN
        ctypes.byref(out_blob),
    ):
        try:
            encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
            return b"DPAPI:" + base64.b64encode(encrypted)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    raise RuntimeError("Windows DPAPI encryption failed — refusing to store credentials insecurely.")


def _dpapi_unprotect(blob: bytes) -> bytes:
    """Decrypt DPAPI envelope; reject insecure B64: legacy envelopes (fail closed)."""
    if blob.startswith(b"B64:"):
        raise RuntimeError("Insecure B64: credential envelope rejected. Re-save credential using Windows DPAPI.")
    if blob.startswith(b"DPAPI:") and os.name == "nt":
        payload = base64.b64decode(blob[6:])
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        in_buf = (ctypes.c_ubyte * len(payload)).from_buffer_copy(payload)
        in_blob = _DATA_BLOB(len(payload), in_buf)
        out_blob = _DATA_BLOB()
        if crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            0x01,
            ctypes.byref(out_blob),
        ):
            try:
                return ctypes.string_at(out_blob.pbData, out_blob.cbData)
            finally:
                kernel32.LocalFree(out_blob.pbData)
        raise RuntimeError("DPAPI decryption failed.")
    raise RuntimeError("Unsupported or insecure credential envelope format.")


def mask_secret(secret: str) -> str:
    """Return a non-sensitive masked preview for UI display; never expose full key."""
    cleaned = secret.strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 4:
        return "••••"
    return f"{'•' * min(8, len(cleaned) - 4)}{cleaned[-4:]}"


class CredentialsManager:
    """Manages optional encrypted credentials/ storage and environment fallbacks."""

    def __init__(self, credentials_dir: Path | None = None) -> None:
        self.credentials_dir = resolve_credentials_dir(credentials_dir)

    def _vault_file(self) -> Path:
        return self.credentials_dir / "vault.enc"

    def _load_vault(self) -> dict[str, str]:
        vault = self._vault_file()
        if not vault.is_file():
            return {}
        try:
            raw = _dpapi_unprotect(vault.read_bytes())
            data = json.loads(raw.decode("utf-8"))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items() if str(v).strip()}
        except Exception:
            return {}
        return {}

    def _save_vault(self, data: dict[str, str]) -> None:
        self.credentials_dir.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(data, sort_keys=True).encode("utf-8")
        self._vault_file().write_bytes(_dpapi_protect(raw))

    def set_credential(self, provider_id: str, secret_value: str) -> dict[str, Any]:
        """Store or update a credential securely inside credentials/vault.enc."""
        key = provider_id.strip().lower()
        if key not in SUPPORTED_PROVIDERS:
            raise ValueError(f"Unsupported credential provider: {provider_id}")
        cleaned = secret_value.strip()
        if not cleaned:
            raise ValueError("Credential value cannot be empty.")
        vault = self._load_vault()
        vault[key] = cleaned
        self._save_vault(vault)
        return self.get_provider_status(key)

    def delete_credential(self, provider_id: str) -> dict[str, Any]:
        """Remove a stored credential from credentials/vault.enc."""
        key = provider_id.strip().lower()
        vault = self._load_vault()
        if key in vault:
            vault.pop(key, None)
            if vault:
                self._save_vault(vault)
            elif self._vault_file().exists():
                self._vault_file().unlink()
        return self.get_provider_status(key)

    def get_secret(self, provider_id: str) -> str | None:
        """Return secret for internal API callers (vault first, then env vars). Never log!"""
        key = provider_id.strip().lower()
        vault = self._load_vault()
        if key in vault and vault[key].strip():
            return vault[key].strip()
        spec = SUPPORTED_PROVIDERS.get(key)
        if spec:
            for env_name in spec.env_vars:
                val = os.environ.get(env_name, "").strip()
                if val:
                    return val
        return None

    def get_provider_status(self, provider_id: str) -> dict[str, Any]:
        """Return safe, masked integration status for UI and health checks."""
        key = provider_id.strip().lower()
        spec = SUPPORTED_PROVIDERS.get(key)
        if not spec:
            return {"provider_id": key, "configured": False, "source": "unknown"}

        vault = self._load_vault()
        if key in vault and vault[key].strip():
            return {
                "provider_id": key,
                "display_name": spec.display_name,
                "configured": True,
                "source": "credentials_vault",
                "masked": mask_secret(vault[key]),
                "mode": "api_active",
                "description": spec.description,
            }
        for env_name in spec.env_vars:
            val = os.environ.get(env_name, "").strip()
            if val:
                return {
                    "provider_id": key,
                    "display_name": spec.display_name,
                    "configured": True,
                    "source": f"env:{env_name}",
                    "masked": mask_secret(val),
                    "mode": "api_active",
                    "description": spec.description,
                }
        return {
            "provider_id": key,
            "display_name": spec.display_name,
            "configured": False,
            "source": "none",
            "masked": "",
            "mode": "browser_or_local",
            "description": spec.optional_mode_note,
        }

    def list_statuses(self) -> list[dict[str, Any]]:
        """Return masked status for all supported integrations."""
        return [self.get_provider_status(pid) for pid in SUPPORTED_PROVIDERS]
