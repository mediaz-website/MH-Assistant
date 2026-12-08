"""Role-based local Desktop authentication (Admin vs User) with salted SHA-256 hashes."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from pathlib import Path


def _hash_pw(password: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{password}".encode("utf-8")).hexdigest()


class DesktopAccountStore:
    """Stores salted SHA-256 credentials for 'admin' and 'user' roles."""

    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant"
            base.mkdir(parents=True, exist_ok=True)
            path = base / "accounts.json"
        self.path = path
        self._data: dict[str, dict[str, str]] = self._load_or_init()

    def _load_or_init(self) -> dict[str, dict[str, str]]:
        if self.path.exists():
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                pass
        data: dict[str, dict[str, str]] = {}
        for username, role, default_pw in (
            ("8839466719", "admin", "Sanjay@123"),
            ("user", "user", "user123"),
        ):
            salt = secrets.token_hex(8)
            data[username] = {
                "role": role,
                "salt": salt,
                "hash": _hash_pw(default_pw, salt),
            }
        self._save(data)
        return data

    def _save(self, data: dict[str, dict[str, str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def authenticate(self, username: str, password: str) -> str | None:
        rec = self._data.get(username.strip().lower())
        if not rec:
            return None
        candidate = _hash_pw(password, rec["salt"])
        if secrets.compare_digest(candidate, rec["hash"]):
            return rec["role"]
        return None

    def update_password(self, username: str, new_password: str) -> bool:
        key = username.strip().lower()
        if key not in self._data and key == "admin":
            key = next((k for k, v in self._data.items() if v.get("role") == "admin"), key)
        if key not in self._data or len(new_password) < 4:
            return False
        salt = secrets.token_hex(8)
        self._data[key]["salt"] = salt
        self._data[key]["hash"] = _hash_pw(new_password, salt)
        self._save(self._data)
        return True
