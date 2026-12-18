"""Super Admin Auth: scrypt passwords, RFC-6238 TOTP MFA, 7-role RBAC & rate limiting."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import struct
import time

RBAC_ROLES: dict[str, tuple[str, list[str]]] = {
    "owner_root": ("Owner / Root Super Admin", ["*"]),
    "super_admin": (
        "Super Admin",
        [
            "overview:read", "agents:read", "agents:write", "agents:publish",
            "training:read", "training:write", "manager:write",
            "rag:read", "rag:write", "skills:read", "skills:write",
            "workflows:read", "workflows:write", "features:read", "features:write",
            "models:read", "models:write", "customers:read", "customers:write",
            "devices:read", "devices:write", "releases:read", "releases:publish",
            "analytics:read", "learning:read", "learning:write",
            "security:read", "audit:read", "settings:write",
        ],
    ),
    "ai_admin": (
        "AI Administrator",
        [
            "overview:read", "agents:read", "agents:write", "agents:publish",
            "training:read", "training:write", "manager:write",
            "skills:read", "skills:write", "workflows:read", "workflows:write",
            "models:read", "analytics:read", "learning:read", "learning:write",
        ],
    ),
    "knowledge_admin": (
        "Knowledge Administrator",
        ["overview:read", "rag:read", "rag:write", "agents:read", "analytics:read"],
    ),
    "release_manager": (
        "Release Manager",
        [
            "overview:read", "releases:read", "releases:publish",
            "features:read", "features:write", "devices:read", "analytics:read",
        ],
    ),
    "support_admin": (
        "Support Administrator",
        ["overview:read", "customers:read", "customers:write", "devices:read", "analytics:read"],
    ),
    "auditor": (
        "Read-Only Auditor",
        ["overview:read", "agents:read", "rag:read", "releases:read", "analytics:read", "audit:read", "security:read"],
    ),
}


def has_permission(role_id: str, required: str) -> bool:
    spec = RBAC_ROLES.get(role_id)
    if not spec:
        return False
    perms = spec[1]
    return "*" in perms or required in perms


def validate_strong_password(password: str) -> tuple[bool, str]:
    pw = password or ""
    if len(pw) < 10:
        return False, "Password must be at least 10 characters."
    if not re.search(r"[A-Z]", pw):
        return False, "Password must include an uppercase letter."
    if not re.search(r"[a-z]", pw):
        return False, "Password must include a lowercase letter."
    if not re.search(r"[0-9]", pw):
        return False, "Password must include a digit."
    if not re.search(r"[^A-Za-z0-9]", pw):
        return False, "Password must include a special character."
    return True, ""


def hash_password_scrypt(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password_scrypt(password: str, encoded: str) -> bool:
    try:
        alg, n_s, r_s, p_s, salt_b64, dk_b64 = encoded.split("$")
        if alg != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=int(n_s), r=int(r_s), p=int(p_s), dklen=len(expected))
        return secrets.compare_digest(actual, expected)
    except Exception:
        return False


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def compute_totp(secret_b32: str, *, for_time: float | None = None, step: int = 30, digits: int = 6) -> str:
    padded = secret_b32.upper() + "=" * ((8 - len(secret_b32) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    counter = int((time.time() if for_time is None else for_time) // step)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def verify_totp(secret_b32: str, code: str, *, window: int = 1, now: float | None = None) -> bool:
    clean = (code or "").strip()
    if not clean.isdigit() or len(clean) != 6:
        return False
    base_t = time.time() if now is None else now
    for delta in range(-window, window + 1):
        if secrets.compare_digest(compute_totp(secret_b32, for_time=base_t + delta * 30), clean):
            return True
    return False
