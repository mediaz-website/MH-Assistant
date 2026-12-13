"""Phase 05 Memory, Learning & Personalization: Local SQLite Store, Daily Learning & Encrypted Sync."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .ai_memory import redact_secrets


MEMORY_CATEGORIES = (
    "user_preferences",
    "working_style",
    "approved_workflows",
    "task_history",
    "project_context",
    "errors_and_fixes",
)

_SENSITIVE_KEY_WORDS = ("password", "passwd", "api_key", "apikey", "secret", "token", "private_key", "otp")


def default_memory_db_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant" / "memory"
    base.mkdir(parents=True, exist_ok=True)
    return base / "mh_memory.db"


def _contains_sensitive_secret(key: str, value: Any) -> bool:
    low_k = (key or "").lower()
    if any(w in low_k for w in _SENSITIVE_KEY_WORDS):
        return True
    raw = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    return redact_secrets(raw) != raw


def _derive_key(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000, dklen=32)


def _xor_stream(data: bytes, key: bytes, nonce: bytes) -> bytes:
    out = bytearray(len(data))
    counter = 0
    pos = 0
    while pos < len(data):
        block = hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
        take = min(len(block), len(data) - pos)
        for i in range(take):
            out[pos + i] = data[pos + i] ^ block[i]
        pos += take
        counter += 1
    return bytes(out)


@dataclass
class MemorySyncPackage:
    package_id: str
    source_device_id: str
    target_device_id: str
    categories: list[str]
    salt_b64: str
    nonce_b64: str
    ciphertext_b64: str
    mac_hex: str
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "package_id": self.package_id,
            "source_device_id": self.source_device_id,
            "target_device_id": self.target_device_id,
            "categories": self.categories,
            "salt_b64": self.salt_b64,
            "nonce_b64": self.nonce_b64,
            "ciphertext_b64": self.ciphertext_b64,
            "mac_hex": self.mac_hex,
            "created_at": self.created_at,
        }


class LocalMemoryEngine:
    """Lightweight SQLite-backed learning memory with privacy filtering and encrypted sync."""

    def __init__(self, db_path: Path | None = None, *, local_only_mode: bool = False) -> None:
        self.db_path = db_path or default_memory_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.enabled: bool = True
        self.local_only_mode: bool = local_only_mode
        self.sync_enabled: bool = not local_only_mode
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memory_entries (
                    category TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value_json TEXT NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (category, key)
                );
                CREATE TABLE IF NOT EXISTS workflows (
                    workflow_id TEXT PRIMARY KEY,
                    goal_pattern TEXT NOT NULL,
                    steps_json TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    last_used_at REAL NOT NULL,
                    success_count INTEGER NOT NULL DEFAULT 0,
                    failure_count INTEGER NOT NULL DEFAULT 0,
                    app_dependency TEXT NOT NULL DEFAULT '',
                    verification_rule TEXT NOT NULL DEFAULT 'action_result_status'
                );
                CREATE TABLE IF NOT EXISTS task_runs (
                    run_id TEXT PRIMARY KEY,
                    goal TEXT NOT NULL,
                    steps_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    verified INTEGER NOT NULL DEFAULT 0,
                    app_dependency TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sync_devices (
                    device_id TEXT PRIMARY KEY,
                    device_name TEXT NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    registered_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS transfer_history (
                    transfer_id TEXT PRIMARY KEY,
                    direction TEXT NOT NULL,
                    peer_device_id TEXT NOT NULL,
                    categories_json TEXT NOT NULL,
                    conflicts_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                """
            )

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled

    def set_local_only_mode(self, local_only: bool) -> None:
        self.local_only_mode = local_only
        if local_only:
            self.sync_enabled = False

    def set_preference(self, key: str, value: Any, *, category: str = "user_preferences") -> bool:
        if not self.enabled or category not in MEMORY_CATEGORIES:
            return False
        if _contains_sensitive_secret(key, value):
            raise ValueError(f"Sensitive credentials cannot be stored in general learning memory ('{key}').")
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memory_entries(category, key, value_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(category, key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at
                """,
                (category, key, json.dumps(value), now),
            )
        return True

    def get_entry(self, category: str, key: str) -> Any | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value_json FROM memory_entries WHERE category=? AND key=?",
                (category, key),
            ).fetchone()
        return json.loads(row["value_json"]) if row else None

    def inspect_memory(self, category: str | None = None) -> dict[str, Any]:
        with self._connect() as conn:
            if category:
                rows = conn.execute(
                    "SELECT category, key, value_json, updated_at FROM memory_entries WHERE category=?",
                    (category,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT category, key, value_json, updated_at FROM memory_entries"
                ).fetchall()
            wf_rows = conn.execute("SELECT * FROM workflows ORDER BY last_used_at DESC").fetchall()
        entries: dict[str, dict[str, Any]] = {}
        for r in rows:
            entries.setdefault(r["category"], {})[r["key"]] = {
                "value": json.loads(r["value_json"]),
                "updated_at": r["updated_at"],
            }
        workflows = [
            {
                "workflow_id": w["workflow_id"],
                "goal_pattern": w["goal_pattern"],
                "steps": json.loads(w["steps_json"]),
                "version": w["version"],
                "last_used_at": w["last_used_at"],
                "success_count": w["success_count"],
                "failure_count": w["failure_count"],
                "success_rate": round(
                    w["success_count"] / max(1, w["success_count"] + w["failure_count"]), 3
                ),
                "app_dependency": w["app_dependency"],
                "verification_rule": w["verification_rule"],
            }
            for w in wf_rows
        ]
        return {"entries": entries, "workflows": workflows}

    def edit_entry(self, category: str, key: str, new_value: Any) -> bool:
        return self.set_preference(key, new_value, category=category)

    def delete_entry(self, category: str, key: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM memory_entries WHERE category=? AND key=?",
                (category, key),
            )
            return cur.rowcount > 0

    def export_memory(self) -> str:
        return json.dumps(self.inspect_memory(), indent=2)

    def record_task_run(
        self,
        goal: str,
        steps: list[dict[str, Any]],
        *,
        status: str,
        verified: bool,
        app_dependency: str = "",
    ) -> str:
        if not self.enabled:
            return ""
        safe_goal = redact_secrets(goal)
        safe_steps = json.loads(redact_secrets(json.dumps(steps)))
        run_id = f"run-{uuid.uuid4().hex[:10]}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO task_runs(run_id, goal, steps_json, status, verified, app_dependency, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, safe_goal, json.dumps(safe_steps), status, 1 if verified else 0, app_dependency, time.time()),
            )
        return run_id

    def run_daily_learning_cycle(self, *, min_success_repeats: int = 2) -> list[str]:
        """Analyze completed & verified tasks; promote repeated patterns into reusable workflows."""
        if not self.enabled:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT goal, steps_json, status, verified, app_dependency FROM task_runs"
            ).fetchall()

        grouped: dict[str, list[sqlite3.Row]] = {}
        for r in rows:
            # Never mark failed or unverified tasks as successful skills
            if r["status"] != "completed" or not r["verified"]:
                continue
            norm = re.sub(r"\s+", " ", r["goal"].strip().lower())
            grouped.setdefault(norm, []).append(r)

        promoted: list[str] = []
        now = time.time()
        with self._connect() as conn:
            for norm_goal, items in grouped.items():
                if len(items) < min_success_repeats:
                    continue
                wf_id = f"wf-{hashlib.sha256(norm_goal.encode('utf-8')).hexdigest()[:12]}"
                latest = items[-1]
                existing = conn.execute(
                    "SELECT version FROM workflows WHERE workflow_id=?", (wf_id,)
                ).fetchone()
                new_ver = (existing["version"] + 1) if existing else 1
                conn.execute(
                    """
                    INSERT INTO workflows(
                        workflow_id, goal_pattern, steps_json, version, last_used_at,
                        success_count, failure_count, app_dependency, verification_rule
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 0, ?, 'action_result_status')
                    ON CONFLICT(workflow_id) DO UPDATE SET
                        steps_json=excluded.steps_json,
                        version=excluded.version,
                        last_used_at=excluded.last_used_at,
                        success_count=excluded.success_count,
                        app_dependency=excluded.app_dependency
                    """,
                    (
                        wf_id,
                        norm_goal,
                        latest["steps_json"],
                        new_ver,
                        now,
                        len(items),
                        latest["app_dependency"],
                    ),
                )
                promoted.append(wf_id)
        return promoted

    # --- Optional Encrypted Multi-Device Sync (Password + OTP + Confirmation) ---

    def register_device(self, device_id: str, device_name: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_devices(device_id, device_name, revoked, registered_at)
                VALUES (?, ?, 0, ?)
                ON CONFLICT(device_id) DO UPDATE SET device_name=excluded.device_name, revoked=0
                """,
                (device_id, device_name, time.time()),
            )

    def revoke_device(self, device_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("UPDATE sync_devices SET revoked=1 WHERE device_id=?", (device_id,))
            return cur.rowcount > 0

    def is_device_authorized(self, device_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT revoked FROM sync_devices WHERE device_id=?", (device_id,)
            ).fetchone()
        return bool(row and row["revoked"] == 0)

    def create_encrypted_sync_bundle(
        self,
        *,
        source_device_id: str,
        target_device_id: str,
        categories: list[str],
        account_password: str,
        otp_code: str,
        expected_otp: str,
        source_confirmed: bool,
        destination_confirmed: bool,
    ) -> MemorySyncPackage:
        if self.local_only_mode or not self.sync_enabled:
            raise PermissionError("Sync is disabled (local-only mode active).")
        if not (source_confirmed and destination_confirmed):
            raise PermissionError("Both source and destination confirmation are required for sync.")
        if not account_password or not otp_code or otp_code != expected_otp:
            raise PermissionError("Invalid account password or OTP verification.")
        if not self.is_device_authorized(target_device_id):
            raise PermissionError(f"Target device '{target_device_id}' is not registered or was revoked.")

        snapshot = self.inspect_memory()
        filtered_entries = {
            cat: vals for cat, vals in snapshot["entries"].items() if cat in categories
        }
        payload_obj: dict[str, Any] = {"entries": filtered_entries}
        if "approved_workflows" in categories:
            payload_obj["workflows"] = snapshot["workflows"]

        plaintext = json.dumps(payload_obj).encode("utf-8")
        salt = secrets.token_bytes(16)
        nonce = secrets.token_bytes(16)
        key = _derive_key(f"{account_password}:{otp_code}", salt)
        ciphertext = _xor_stream(plaintext, key, nonce)
        mac_hex = hmac.new(key, nonce + ciphertext, hashlib.sha256).hexdigest()

        pkg = MemorySyncPackage(
            package_id=f"sync-{uuid.uuid4().hex[:10]}",
            source_device_id=source_device_id,
            target_device_id=target_device_id,
            categories=list(categories),
            salt_b64=base64.b64encode(salt).decode("ascii"),
            nonce_b64=base64.b64encode(nonce).decode("ascii"),
            ciphertext_b64=base64.b64encode(ciphertext).decode("ascii"),
            mac_hex=mac_hex,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO transfer_history(transfer_id, direction, peer_device_id, categories_json, conflicts_json, created_at)
                VALUES (?, 'export', ?, ?, '[]', ?)
                """,
                (pkg.package_id, target_device_id, json.dumps(categories), time.time()),
            )
        return pkg

    def apply_encrypted_sync_bundle(
        self,
        pkg: MemorySyncPackage,
        *,
        account_password: str,
        otp_code: str,
    ) -> dict[str, Any]:
        if self.local_only_mode or not self.sync_enabled:
            raise PermissionError("Sync is disabled (local-only mode active).")
        salt = base64.b64decode(pkg.salt_b64)
        nonce = base64.b64decode(pkg.nonce_b64)
        ciphertext = base64.b64decode(pkg.ciphertext_b64)
        key = _derive_key(f"{account_password}:{otp_code}", salt)
        expected_mac = hmac.new(key, nonce + ciphertext, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_mac, pkg.mac_hex):
            raise PermissionError("Sync bundle decryption/integrity check failed.")

        data = json.loads(_xor_stream(ciphertext, key, nonce).decode("utf-8"))
        conflicts: list[str] = []
        merged_count = 0

        with self._connect() as conn:
            for cat, items in (data.get("entries") or {}).items():
                for k, meta in items.items():
                    incoming_val = meta["value"]
                    incoming_ts = float(meta["updated_at"])
                    existing = conn.execute(
                        "SELECT value_json, updated_at FROM memory_entries WHERE category=? AND key=?",
                        (cat, k),
                    ).fetchone()
                    if existing:
                        existing_val = json.loads(existing["value_json"])
                        if existing_val != incoming_val and float(existing["updated_at"]) >= incoming_ts:
                            # Conflict: keep newer local value & record conflict instead of silent overwrite
                            conflicts.append(f"{cat}.{k}")
                            continue
                    conn.execute(
                        """
                        INSERT INTO memory_entries(category, key, value_json, updated_at)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(category, key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at
                        """,
                        (cat, k, json.dumps(incoming_val), incoming_ts),
                    )
                    merged_count += 1

            conn.execute(
                """
                INSERT INTO transfer_history(transfer_id, direction, peer_device_id, categories_json, conflicts_json, created_at)
                VALUES (?, 'import', ?, ?, ?, ?)
                """,
                (pkg.package_id, pkg.source_device_id, json.dumps(pkg.categories), json.dumps(conflicts), time.time()),
            )
        return {"merged_count": merged_count, "conflicts": conflicts}

    def list_transfer_history(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM transfer_history ORDER BY created_at DESC").fetchall()
        return [
            {
                "transfer_id": r["transfer_id"],
                "direction": r["direction"],
                "peer_device_id": r["peer_device_id"],
                "categories": json.loads(r["categories_json"]),
                "conflicts": json.loads(r["conflicts_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]
