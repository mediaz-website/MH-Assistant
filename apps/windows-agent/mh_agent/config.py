"""Windows agent configuration and export/import helpers."""

import socket
from pathlib import Path
from pydantic import BaseModel, Field

APP_VERSION = "2.19"


def _default_host_name() -> str:
    try:
        name = socket.gethostname().strip()
        if name:
            return name
    except Exception:
        pass
    return Path.home().name + "-PC"


DEFAULT_ALLOWED_APPS: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
}


class AgentConfig(BaseModel):
    """Portable configuration for the Windows desktop agent."""

    host_name: str = Field(default_factory=_default_host_name)
    relay_url: str = "ws://127.0.0.1:8765/ws"
    allowed_apps: dict[str, list[str]] = Field(
        default_factory=lambda: dict(DEFAULT_ALLOWED_APPS)
    )
    approved_directories: list[str] = Field(
        default_factory=lambda: [
            str(Path.home() / "Documents"),
            str(Path.home() / "Desktop"),
            str(Path.home() / "Downloads"),
        ]
    )
    log_file: str = str(Path.home() / ".mh_computer_assistant" / "agent_audit.jsonl")
    idle_poll_interval_sec: float = 2.0
    max_concurrent_actions: int = 4

    def export_json(self, target_path: Path) -> None:
        """Export non-secret configuration to a portable JSON file."""
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def import_json(cls, source_path: Path) -> "AgentConfig":
        """Load configuration from a JSON file."""
        return cls.model_validate_json(source_path.read_text(encoding="utf-8"))
