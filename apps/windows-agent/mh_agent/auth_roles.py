"""Hardened Role-Based Local Desktop Authentication (Stage 1).

- No hardcoded default passwords in source code.
- First-run admin setup with strong password policy.
- Memory-hard scrypt password hashing (backward-compatible legacy SHA-256 upgrade).
- Login rate limiting (lockout after repeated failures).
- Cryptographic session token management.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path

_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_MAX_FAILED_ATTEMPTS = 5
_LOCKOUT_SECONDS = 60.0
_SESSION_TTL_SECONDS = 8 * 3600.0


def validate_strong_password(password: str) -> tuple[bool, str]:
    """Enforce strong password rules for admin and user accounts."""
    pw = password or ""
    if len(pw) < 10:
        return False, "Password must be at least 10 characters long."
    if not re.search(r"[A-Z]", pw):
        return False, "Password must contain at least one uppercase letter."
    if not re.search(r"[a-z]", pw):
        return False, "Password must contain at least one lowercase letter."
    if not re.search(r"[0-9]", pw):
        return False, "Password must contain at least one digit."
    if not re.search(r"[^A-Za-z0-9]", pw):
        return False, "Password must contain at least one special character."
    return True, ""


def _hash_pw_scrypt(password: str, salt: bytes) -> str:
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return (
        f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}$"
        f"{base64.b64encode(salt).decode('ascii')}${base64.b64encode(dk).decode('ascii')}"
    )


def _verify_pw_scrypt(password: str, encoded: str) -> bool:
    try:
        alg, n_s, r_s, p_s, salt_b64, dk_b64 = encoded.split("$")
        if alg != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(expected),
        )
        return secrets.compare_digest(actual, expected)
    except Exception:
        return False


def _legacy_hash_pw(password: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{password}".encode("utf-8")).hexdigest()


class DesktopAccountStore:
    """Stores scrypt-hashed credentials for local 'admin' and 'user' roles with rate limiting."""

    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant"
            base.mkdir(parents=True, exist_ok=True)
            path = base / "accounts.json"
        self.path = path
        self._data: dict[str, dict[str, str]] = self._load()
        self._failed_attempts: dict[str, list[float]] = {}
        self._sessions: dict[str, dict[str, object]] = {}

    def _load(self) -> dict[str, dict[str, str]]:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                return raw if isinstance(raw, dict) else {}
            except Exception:
                return {}
        return {}

    def _save(self, data: dict[str, dict[str, str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def needs_admin_setup(self) -> bool:
        """Return True on first run when no admin account has been configured yet."""
        return not any(v.get("role") == "admin" for v in self._data.values())

    def setup_initial_admin(self, username: str, password: str) -> tuple[bool, str]:
        """Configure the initial administrator account (only allowed if none exists)."""
        if not self.needs_admin_setup():
            return False, "Administrator account already exists."
        user_key = (username or "").strip().lower()
        if len(user_key) < 3:
            return False, "Username must be at least 3 characters."
        ok, err = validate_strong_password(password)
        if not ok:
            return False, err
        salt = secrets.token_bytes(16)
        self._data[user_key] = {
            "role": "admin",
            "alg": "scrypt",
            "hash": _hash_pw_scrypt(password, salt),
            "created_at": str(int(time.time())),
        }
        self._save(self._data)
        return True, ""

    def create_user(self, username: str, password: str, *, role: str = "user") -> tuple[bool, str]:
        """Create a new local account with strong password validation."""
        user_key = (username or "").strip().lower()
        if not user_key or len(user_key) < 3:
            return False, "Username must be at least 3 characters."
        if role not in {"admin", "user"}:
            return False, "Invalid role."
        ok, err = validate_strong_password(password)
        if not ok:
            return False, err
        salt = secrets.token_bytes(16)
        self._data[user_key] = {
            "role": role,
            "alg": "scrypt",
            "hash": _hash_pw_scrypt(password, salt),
            "created_at": str(int(time.time())),
        }
        self._save(self._data)
        return True, ""

    def is_locked_out(self, username: str) -> bool:
        key = (username or "").strip().lower()
        now = time.time()
        attempts = [t for t in self._failed_attempts.get(key, []) if (now - t) < _LOCKOUT_SECONDS]
        self._failed_attempts[key] = attempts
        return len(attempts) >= _MAX_FAILED_ATTEMPTS

    def _record_failure(self, username: str) -> None:
        key = (username or "").strip().lower()
        now = time.time()
        attempts = [t for t in self._failed_attempts.get(key, []) if (now - t) < _LOCKOUT_SECONDS]
        attempts.append(now)
        self._failed_attempts[key] = attempts

    def authenticate(self, username: str, password: str) -> str | None:
        """Verify credentials with rate limiting; auto-upgrades legacy SHA-256 hashes."""
        key = (username or "").strip().lower()
        if self.is_locked_out(key):
            return None
        rec = self._data.get(key)
        if not rec:
            self._record_failure(key)
            return None

        stored_hash = str(rec.get("hash") or "")
        verified = False
        needs_upgrade = False

        if stored_hash.startswith("scrypt$"):
            verified = _verify_pw_scrypt(password, stored_hash)
        elif rec.get("salt"):
            # Legacy salted SHA-256 verification with transparent upgrade to scrypt
            candidate = _legacy_hash_pw(password, rec["salt"])
            verified = secrets.compare_digest(candidate, stored_hash)
            needs_upgrade = verified

        if not verified:
            self._record_failure(key)
            return None

        self._failed_attempts.pop(key, None)
        if needs_upgrade:
            salt = secrets.token_bytes(16)
            self._data[key] = {
                "role": rec.get("role", "user"),
                "alg": "scrypt",
                "hash": _hash_pw_scrypt(password, salt),
                "upgraded_at": str(int(time.time())),
            }
            self._save(self._data)
        return str(rec.get("role") or "user")

    def create_session(self, username: str, role: str) -> str:
        tok = secrets.token_urlsafe(32)
        self._sessions[tok] = {
            "username": (username or "").strip().lower(),
            "role": role,
            "exp": time.time() + _SESSION_TTL_SECONDS,
        }
        return tok

    def verify_session(self, token: str) -> dict[str, object] | None:
        sess = self._sessions.get(token)
        if not sess:
            return None
        if float(sess.get("exp", 0.0)) <= time.time():
            self._sessions.pop(token, None)
            return None
        return dict(sess)

    def revoke_session(self, token: str) -> None:
        self._sessions.pop(token, None)

    def update_password(self, username: str, new_password: str) -> bool:
        key = (username or "").strip().lower()
        if key not in self._data and key == "admin":
            key = next((k for k, v in self._data.items() if v.get("role") == "admin"), key)
        if key not in self._data:
            return False
        ok, _ = validate_strong_password(new_password)
        if not ok:
            return False
        salt = secrets.token_bytes(16)
        self._data[key] = {
            "role": self._data[key].get("role", "user"),
            "alg": "scrypt",
            "hash": _hash_pw_scrypt(new_password, salt),
            "updated_at": str(int(time.time())),
        }
        self._save(self._data)
        return True
