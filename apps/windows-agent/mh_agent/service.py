"""Windows agent lifecycle, session state, and command execution service."""

import os
from datetime import datetime, timezone
from typing import Any

from mh_protocol import ActionRequest, ActionResult
from .audit_log import AuditLogger
from .command_router import CommandRouter
from .config import AgentConfig


class AgentService:
    """Core service coordinating the Windows agent lifecycle and local commands."""

    def __init__(self, config: AgentConfig | None = None) -> None:
        self.config = config or AgentConfig()
        self.audit = AuditLogger(self.config.log_file)
        self.router = CommandRouter(self.config, self.audit)
        self.running = False
        self.started_at: datetime | None = None
        self.active_remote_device: str | None = None
        self.privacy_black_screen: bool = False

    def start(self) -> None:
        """Start the agent service and record signed-in local session info."""
        if self.running:
            return
        self.running = True
        self.started_at = datetime.now(timezone.utc)
        self.audit.log(
            "agent_started",
            host_name=self.config.host_name,
            user=os.environ.get("USERNAME", "unknown"),
        )

    def stop(self) -> None:
        """Stop the agent service and clear active remote sessions."""
        if not self.running:
            return
        self.active_remote_device = None
        self.privacy_black_screen = False
        self.running = False
        self.audit.log("agent_stopped", host_name=self.config.host_name)

    def status(self) -> dict[str, Any]:
        """Return current agent status for the tray UI and diagnostics."""
        return {
            "running": self.running,
            "host_name": self.config.host_name,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "active_remote_device": self.active_remote_device,
            "privacy_black_screen": self.privacy_black_screen,
        }

    async def execute_action(self, req: ActionRequest) -> ActionResult:
        """Execute an allowlisted local action if the agent is running."""
        if not self.running:
            raise RuntimeError("Agent service is stopped.")
        return await self.router.execute(req)

    def cancel_action(self, request_id: str) -> bool:
        """Cancel an in-flight action."""
        return self.router.cancel(request_id)

    def set_remote_session(self, device_name: str | None) -> None:
        """Update active remote session indicator for local privacy visibility."""
        self.active_remote_device = device_name
        self.audit.log(
            "remote_session_changed",
            active_remote_device=device_name,
        )
