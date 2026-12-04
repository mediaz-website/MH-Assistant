"""Typed allowlisted action schemas and risk classification (L0-L3)."""

from enum import Enum
from typing import Any
from pydantic import BaseModel, Field


class RiskLevel(str, Enum):
    """Command risk classification defined in Phase 0/6."""

    L0_READ_ONLY = "L0"
    L1_REVERSIBLE = "L1"
    L2_FILE_CHANGE = "L2"
    L3_EXTERNAL_IRREVERSIBLE = "L3"


class ActionStatus(str, Enum):
    """Execution lifecycle status for an action."""

    PENDING = "pending"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    DENIED = "denied"


class ActionDefinition(BaseModel):
    """Metadata for a single allowlisted local action."""

    name: str
    risk_level: RiskLevel
    description: str
    requires_approval: bool = False
    default_timeout_sec: float = 10.0


ALLOWLISTED_ACTIONS: dict[str, ActionDefinition] = {
    "system_status": ActionDefinition(
        name="system_status",
        risk_level=RiskLevel.L0_READ_ONLY,
        description="Read CPU, RAM, battery, and active session status.",
        requires_approval=False,
        default_timeout_sec=5.0,
    ),
    "list_windows": ActionDefinition(
        name="list_windows",
        risk_level=RiskLevel.L0_READ_ONLY,
        description="List visible top-level application windows.",
        requires_approval=False,
        default_timeout_sec=5.0,
    ),
    "launch_app": ActionDefinition(
        name="launch_app",
        risk_level=RiskLevel.L1_REVERSIBLE,
        description="Launch an allowlisted desktop application (e.g. notepad, calc).",
        requires_approval=False,
        default_timeout_sec=10.0,
    ),
    "focus_window": ActionDefinition(
        name="focus_window",
        risk_level=RiskLevel.L1_REVERSIBLE,
        description="Bring a matching visible window to the foreground.",
        requires_approval=False,
        default_timeout_sec=5.0,
    ),
    "file_list": ActionDefinition(
        name="file_list",
        risk_level=RiskLevel.L0_READ_ONLY,
        description="List files inside an approved user directory.",
        requires_approval=False,
        default_timeout_sec=5.0,
    ),
    "file_rename": ActionDefinition(
        name="file_rename",
        risk_level=RiskLevel.L2_FILE_CHANGE,
        description="Rename a file inside an approved user directory.",
        requires_approval=True,
        default_timeout_sec=10.0,
    ),
    "file_move": ActionDefinition(
        name="file_move",
        risk_level=RiskLevel.L2_FILE_CHANGE,
        description="Move a file between approved user directories.",
        requires_approval=True,
        default_timeout_sec=10.0,
    ),
    "file_delete": ActionDefinition(
        name="file_delete",
        risk_level=RiskLevel.L2_FILE_CHANGE,
        description="Delete a file inside an approved user directory.",
        requires_approval=True,
        default_timeout_sec=10.0,
    ),
}


class ActionRequest(BaseModel):
    """Structured request sent to the Windows local command router."""

    request_id: str = Field(..., min_length=1)
    action: str = Field(..., min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    timeout_sec: float | None = Field(default=None, gt=0, le=120)
    approved: bool = False


class ActionResult(BaseModel):
    """Structured response returned by the local command router."""

    request_id: str
    action: str
    status: ActionStatus
    risk_level: RiskLevel | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    duration_ms: float = 0.0
