"""Structured audit logger with automatic secret redaction."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SENSITIVE_KEYS = frozenset(
    {"token", "password", "secret", "otp", "api_key", "authorization", "private_key"}
)


def redact_dict(data: Any) -> Any:
    """Recursively redact sensitive keys before writing logs or diagnostics."""
    if isinstance(data, dict):
        return {
            k: ("[REDACTED]" if k.lower() in SENSITIVE_KEYS else redact_dict(v))
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [redact_dict(item) for item in data]
    return data


class AuditLogger:
    """Append-only JSONL audit logger for agent lifecycle and action events."""

    def __init__(self, log_path: str | Path) -> None:
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, event_type: str, **fields: Any) -> dict[str, Any]:
        """Write a redacted structured event to the audit log."""
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "event": event_type,
            **redact_dict(fields),
        }
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def tail(self, limit: int = 50) -> list[dict[str, Any]]:
        """Read the most recent audit log entries."""
        if not self.log_path.exists():
            return []
        lines = self.log_path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines[-limit:] if line.strip()]
