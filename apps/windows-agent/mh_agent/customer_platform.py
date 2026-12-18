"""Phase 08 Security, API Vault & Customer Platform: Auth (Email/Pass, Mobile OTP, Direct Email), Vault, Autonomy & Isolation."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
import uuid
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any


class AutonomyMode(str, Enum):
    MAXIMUM = "maximum_autonomy"  # default per roadmap
    BALANCED = "balanced"
    APPROVAL_BASED = "approval_based"


SENSITIVE_ACTION_TYPES = frozenset(
    {
        "payment",
        "permanent_delete",
        "external_share",
        "credential_disclosure",
        "irreversible_system_change",
    }
)


@dataclass
class CustomerSession:
    customer_id: str
    email: str
    phone: str
    display_name: str
    auth_method: str  # email_password | mobile_otp | direct_email
    session_token: str
    autonomy_mode: AutonomyMode = AutonomyMode.MAXIMUM
    plan_tier: str = "free_trial"


def _load_or_create_vault_key(vault_path: Path) -> bytes:
    """Load per-user vault master key from Windows Keyring or local protected key file."""
    try:
        import keyring

        existing = keyring.get_password("MHComputerAssistant", "vault_master_key")
        if existing:
            return hashlib.sha256(existing.encode("utf-8")).digest()
        generated = secrets.token_urlsafe(32)
        keyring.set_password("MHComputerAssistant", "vault_master_key", generated)
        return hashlib.sha256(generated.encode("utf-8")).digest()
    except Exception:
        key_file = vault_path.parent / ".vault_master.key"
        if key_file.exists():
            return hashlib.sha256(key_file.read_bytes()).digest()
        raw = secrets.token_bytes(32)
        key_file.write_bytes(raw)
        return hashlib.sha256(raw).digest()


class EncryptedKeyVault:
    """Stores customer/service API keys encrypted at rest with AES-256-GCM (AEAD).

    Supports safe migration from legacy v1 SHA-256/XOR records without silently
    discarding credentials if migration fails.
    """

    def __init__(self, vault_path: Path, master_secret: str | None = None) -> None:
        self.vault_path = vault_path
        self.vault_path.parent.mkdir(parents=True, exist_ok=True)
        if master_secret is not None:
            self._key = hashlib.sha256(master_secret.encode("utf-8")).digest()
        else:
            self._key = _load_or_create_vault_key(self.vault_path)

    def _legacy_xor(self, data: bytes, nonce: bytes) -> bytes:
        """Read-only helper solely for migrating legacy v1 vault entries to AES-256-GCM."""
        out = bytearray(len(data))
        pos = 0
        ctr = 0
        while pos < len(data):
            blk = hashlib.sha256(self._key + nonce + ctr.to_bytes(4, "big")).digest()
            take = min(len(blk), len(data) - pos)
            for i in range(take):
                out[pos + i] = data[pos + i] ^ blk[i]
            pos += take
            ctr += 1
        return bytes(out)

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self.vault_path.exists():
            return {}
        try:
            raw = json.loads(self.vault_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except Exception:
            return {}

    def _save(self, store: dict[str, dict[str, Any]]) -> None:
        self.vault_path.write_text(json.dumps(store, indent=2), encoding="utf-8")

    def set_secret(self, customer_id: str, name: str, secret_value: str) -> None:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        store = self._load()
        entry_key = f"{customer_id}::{name}"
        nonce = secrets.token_bytes(12)
        aad = entry_key.encode("utf-8")
        ct = AESGCM(self._key).encrypt(nonce, secret_value.encode("utf-8"), aad)
        store[entry_key] = {
            "v": 2,
            "alg": "AES-256-GCM",
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ct": base64.b64encode(ct).decode("ascii"),
        }
        self._save(store)

    def get_secret(self, customer_id: str, name: str) -> str | None:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        store = self._load()
        entry_key = f"{customer_id}::{name}"
        entry = store.get(entry_key)
        if not entry:
            return None
        nonce = base64.b64decode(entry["nonce"])
        ct = base64.b64decode(entry["ct"])
        if entry.get("v") == 2 and entry.get("alg") == "AES-256-GCM":
            try:
                pt = AESGCM(self._key).decrypt(nonce, ct, entry_key.encode("utf-8"))
                return pt.decode("utf-8")
            except (InvalidTag, UnicodeDecodeError) as exc:
                raise ValueError("Vault integrity check failed (tampered ciphertext or wrong key).") from exc
        # Legacy v1 XOR entry — decrypt read-only (caller can invoke migrate_legacy_entries)
        return self._legacy_xor(ct, nonce).decode("utf-8")

    def migrate_legacy_entries(self) -> dict[str, Any]:
        """Migrate legacy v1 XOR entries to AES-256-GCM without discarding failed entries."""
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        store = self._load()
        migrated = 0
        failed: list[str] = []
        aes = AESGCM(self._key)
        for entry_key, entry in list(store.items()):
            if entry.get("v") == 2 and entry.get("alg") == "AES-256-GCM":
                continue
            try:
                nonce_old = base64.b64decode(entry["nonce"])
                ct_old = base64.b64decode(entry["ct"])
                pt = self._legacy_xor(ct_old, nonce_old)
                # Ensure valid UTF-8 before replacing legacy record
                _ = pt.decode("utf-8")
                nonce_new = secrets.token_bytes(12)
                ct_new = aes.encrypt(nonce_new, pt, entry_key.encode("utf-8"))
                store[entry_key] = {
                    "v": 2,
                    "alg": "AES-256-GCM",
                    "nonce": base64.b64encode(nonce_new).decode("ascii"),
                    "ct": base64.b64encode(ct_new).decode("ascii"),
                }
                migrated += 1
            except Exception:
                # Preserve original record untouched on failure
                failed.append(entry_key)
        if migrated > 0:
            self._save(store)
        return {"migrated": migrated, "failed": failed}

    def revoke_secret(self, customer_id: str, name: str) -> bool:
        store = self._load()
        if f"{customer_id}::{name}" in store:
            store.pop(f"{customer_id}::{name}")
            self._save(store)
            return True
        return False


class CustomerPlatformStore:
    """Customer accounts, Mobile OTP, Email+Password, Direct Email auth, isolation & security events."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._pending_otps: dict[str, tuple[str, float]] = {}
        self.security_events: list[dict[str, Any]] = []
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS customers (
                    customer_id TEXT PRIMARY KEY,
                    email TEXT UNIQUE,
                    phone TEXT UNIQUE,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL DEFAULT '',
                    autonomy_mode TEXT NOT NULL DEFAULT 'maximum_autonomy',
                    plan_tier TEXT NOT NULL DEFAULT 'free_trial',
                    consent_accepted INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS customer_records (
                    record_id TEXT PRIMARY KEY,
                    customer_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                """
            )

    @staticmethod
    def _hash_pw(password: str) -> str:
        salt = secrets.token_hex(8)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 60_000).hex()
        return f"{salt}${digest}"

    @staticmethod
    def _verify_pw(password: str, stored: str) -> bool:
        if "$" not in stored:
            return False
        salt, digest = stored.split("$", 1)
        cand = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 60_000).hex()
        return hmac.compare_digest(cand, digest)

    def register_email_password(self, email: str, password: str, display_name: str) -> CustomerSession:
        cid = f"cust-{uuid.uuid4().hex[:10]}"
        pw_hash = self._hash_pw(password)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO customers(customer_id, email, phone, display_name, password_hash, created_at) VALUES (?, ?, NULL, ?, ?, ?)",
                (cid, email.strip().lower(), display_name.strip() or email.split("@")[0], pw_hash, time.time()),
            )
        return self._make_session(cid, email.strip().lower(), "", display_name, "email_password")

    def login_email_password(self, email: str, password: str) -> CustomerSession:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM customers WHERE email=?", (email.strip().lower(),)).fetchone()
        if not row or not self._verify_pw(password, row["password_hash"]):
            self.security_events.append({"event": "failed_login", "email": email, "ts": time.time()})
            raise PermissionError("Invalid email or password.")
        return self._make_session(
            row["customer_id"],
            row["email"] or "",
            row["phone"] or "",
            row["display_name"],
            "email_password",
            AutonomyMode(row["autonomy_mode"]),
            row["plan_tier"],
        )

    def continue_with_direct_email(self, email: str, display_name: str = "") -> CustomerSession:
        norm = email.strip().lower()
        if "@" not in norm:
            raise ValueError("Valid email address required.")
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM customers WHERE email=?", (norm,)).fetchone()
            if row:
                return self._make_session(
                    row["customer_id"], norm, row["phone"] or "", row["display_name"], "direct_email",
                    AutonomyMode(row["autonomy_mode"]), row["plan_tier"],
                )
            cid = f"cust-{uuid.uuid4().hex[:10]}"
            name = display_name.strip() or norm.split("@")[0]
            conn.execute(
                "INSERT INTO customers(customer_id, email, phone, display_name, password_hash, created_at) VALUES (?, ?, NULL, ?, '', ?)",
                (cid, norm, name, time.time()),
            )
        return self._make_session(cid, norm, "", name, "direct_email")

    def send_mobile_otp(self, phone: str) -> str:
        norm = "".join(ch for ch in phone if ch.isdigit() or ch == "+")
        if len(norm) < 10:
            raise ValueError("Valid mobile number required.")
        otp = f"{secrets.randbelow(900000) + 100000}"
        self._pending_otps[norm] = (otp, time.time() + 300.0)
        return otp

    def verify_mobile_otp(self, phone: str, otp: str, display_name: str = "") -> CustomerSession:
        norm = "".join(ch for ch in phone if ch.isdigit() or ch == "+")
        entry = self._pending_otps.get(norm)
        if not entry or time.time() > entry[1] or not hmac.compare_digest(entry[0], otp.strip()):
            self.security_events.append({"event": "invalid_otp", "phone": norm[-4:], "ts": time.time()})
            raise PermissionError("Invalid or expired mobile OTP.")
        self._pending_otps.pop(norm, None)
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM customers WHERE phone=?", (norm,)).fetchone()
            if row:
                return self._make_session(
                    row["customer_id"], row["email"] or "", norm, row["display_name"], "mobile_otp",
                    AutonomyMode(row["autonomy_mode"]), row["plan_tier"],
                )
            cid = f"cust-{uuid.uuid4().hex[:10]}"
            name = display_name.strip() or f"User-{norm[-4:]}"
            conn.execute(
                "INSERT INTO customers(customer_id, email, phone, display_name, password_hash, created_at) VALUES (?, NULL, ?, ?, '', ?)",
                (cid, norm, name, time.time()),
            )
        return self._make_session(cid, "", norm, name, "mobile_otp")

    def set_autonomy_mode(self, customer_id: str, mode: AutonomyMode) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE customers SET autonomy_mode=? WHERE customer_id=?", (mode.value, customer_id))

    def set_plan_tier(self, customer_id: str, plan_tier: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE customers SET plan_tier=? WHERE customer_id=?", (plan_tier, customer_id))

    def requires_approval(self, mode: AutonomyMode, action_category: str, is_destructive: bool = False) -> bool:
        if action_category in SENSITIVE_ACTION_TYPES:
            return True
        if mode == AutonomyMode.APPROVAL_BASED:
            return True
        if mode == AutonomyMode.BALANCED and is_destructive:
            return True
        return False

    # Customer isolation
    def save_customer_record(self, customer_id: str, payload: dict[str, Any]) -> str:
        rid = f"rec-{uuid.uuid4().hex[:8]}"
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO customer_records(record_id, customer_id, payload_json, created_at) VALUES (?, ?, ?, ?)",
                (rid, customer_id, json.dumps(payload), time.time()),
            )
        return rid

    def list_customer_records(self, requester_customer_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT record_id, payload_json FROM customer_records WHERE customer_id=?",
                (requester_customer_id,),
            ).fetchall()
        return [{"record_id": r["record_id"], "payload": json.loads(r["payload_json"])} for r in rows]

    @staticmethod
    def _make_session(
        cid: str,
        email: str,
        phone: str,
        name: str,
        method: str,
        mode: AutonomyMode = AutonomyMode.MAXIMUM,
        plan: str = "free_trial",
    ) -> CustomerSession:
        return CustomerSession(
            customer_id=cid,
            email=email,
            phone=phone,
            display_name=name,
            auth_method=method,
            session_token=f"mh-sess-{secrets.token_urlsafe(18)}",
            autonomy_mode=mode,
            plan_tier=plan,
        )
