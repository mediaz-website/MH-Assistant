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


class AccessMode(str, Enum):
    """Six owner-controlled access modes for MH Assistant."""

    OBSERVER = "observer"
    BASIC = "basic"
    STANDARD = "standard"
    ADVANCED = "advanced"
    FULL_OWNER = "full_owner"
    REMOTE_CONTROL = "remote_control"


ACCESS_MODE_LABELS: dict[AccessMode, str] = {
    AccessMode.OBSERVER: "1. Observer (Screen View & Analysis Only)",
    AccessMode.BASIC: "2. Basic (Read Files, Browse Folders & Open Apps)",
    AccessMode.STANDARD: "3. Standard (Create, Edit, Move Files & Operate Apps)",
    AccessMode.ADVANCED: "4. Advanced (Terminal, Scripts, Installs & System Ops)",
    AccessMode.FULL_OWNER: "5. Full Owner Access (Max Authorized + Admin UAC)",
    AccessMode.REMOTE_CONTROL: "6. Remote Control (Mobile Live Screen & Input)",
}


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
    "file_read": ActionDefinition(
        name="file_read",
        risk_level=RiskLevel.L0_READ_ONLY,
        description="Read text content from a file inside an approved directory.",
        requires_approval=False,
        default_timeout_sec=5.0,
    ),
    "search_files": ActionDefinition(
        name="search_files",
        risk_level=RiskLevel.L0_READ_ONLY,
        description="Search files and folders inside approved user directories.",
        requires_approval=False,
        default_timeout_sec=10.0,
    ),
    "create_folder": ActionDefinition(
        name="create_folder",
        risk_level=RiskLevel.L1_REVERSIBLE,
        description="Create a new folder inside an approved directory (e.g. Desktop/Documents).",
        requires_approval=False,
        default_timeout_sec=5.0,
    ),
    "file_write": ActionDefinition(
        name="file_write",
        risk_level=RiskLevel.L2_FILE_CHANGE,
        description="Create or edit a text/code file inside an approved directory.",
        requires_approval=True,
        default_timeout_sec=10.0,
    ),
    "close_app": ActionDefinition(
        name="close_app",
        risk_level=RiskLevel.L1_REVERSIBLE,
        description="Close a running application gracefully.",
        requires_approval=False,
        default_timeout_sec=8.0,
    ),
    "read_screen": ActionDefinition(
        name="read_screen",
        risk_level=RiskLevel.L0_READ_ONLY,
        description="Read active window title and visible windows on the desktop.",
        requires_approval=False,
        default_timeout_sec=5.0,
    ),
    "gui_input": ActionDefinition(
        name="gui_input",
        risk_level=RiskLevel.L1_REVERSIBLE,
        description="Perform mouse click/move or keyboard typing/hotkey on desktop.",
        requires_approval=False,
        default_timeout_sec=5.0,
    ),
    "run_terminal": ActionDefinition(
        name="run_terminal",
        risk_level=RiskLevel.L2_FILE_CHANGE,
        description="Execute a PowerShell, CMD, or Python command (requires Advanced or Full Owner mode).",
        requires_approval=True,
        default_timeout_sec=30.0,
    ),
    "browser_open": ActionDefinition(
        name="browser_open",
        risk_level=RiskLevel.L1_REVERSIBLE,
        description="Open a URL, search query, or web app (Chrome, Edge, WhatsApp Web, etc.) in the browser.",
        requires_approval=False,
        default_timeout_sec=10.0,
    ),
    "browser_automate": ActionDefinition(
        name="browser_automate",
        risk_level=RiskLevel.L1_REVERSIBLE,
        description="Automate browser tab controls (new_tab, close_tab, refresh, back, forward, find, address_bar).",
        requires_approval=False,
        default_timeout_sec=10.0,
    ),
    "clipboard_op": ActionDefinition(
        name="clipboard_op",
        risk_level=RiskLevel.L1_REVERSIBLE,
        description="Read or write Windows clipboard text for cross-app workflows.",
        requires_approval=False,
        default_timeout_sec=5.0,
    ),
    "web_fetch": ActionDefinition(
        name="web_fetch",
        risk_level=RiskLevel.L0_READ_ONLY,
        description="Fetch public webpage title and text content cleanly without opening a terminal.",
        requires_approval=False,
        default_timeout_sec=15.0,
    ),
    "ai_tool_consult": ActionDefinition(
        name="ai_tool_consult",
        risk_level=RiskLevel.L1_REVERSIBLE,
        description="Consult ChatGPT, Gemini, or Claude via configured API or official browser interface.",
        requires_approval=False,
        default_timeout_sec=25.0,
    ),
    "run_skill": ActionDefinition(
        name="run_skill",
        risk_level=RiskLevel.L1_REVERSIBLE,
        description="Execute a verified specialist workflow (image_resize_and_organize, spreadsheet_cleanup_report, creative_project_workflow, browser_research_save).",
        requires_approval=False,
        default_timeout_sec=30.0,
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
