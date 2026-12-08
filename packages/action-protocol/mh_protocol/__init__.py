"""Shared protocol schemas for MH Computer Assistant."""

from .actions import (
    ACCESS_MODE_LABELS,
    ALLOWLISTED_ACTIONS,
    AccessMode,
    ActionDefinition,
    ActionRequest,
    ActionResult,
    ActionStatus,
    RiskLevel,
)
from .pairing import (
    DeviceCredential,
    PairingCodePayload,
    PairingRequest,
    SignalingEnvelope,
)
from .remote import (
    InputEvent,
    InputEventType,
    ScreenFrameMeta,
    StreamQualityProfile,
)
from .voice import (
    IntentRouteType,
    VoiceCommandRequest,
    VoiceIntentResult,
)
from .planner import ExecutionPlan, PlannedStep
from .tasks import TaskLifecycleState, TaskProgressEvent
from .wake import DevicePowerProfile, WakeCapability, WakeRequest, WakeStatus

__all__ = [
    "ACCESS_MODE_LABELS",
    "ALLOWLISTED_ACTIONS",
    "AccessMode",
    "ActionDefinition",
    "ActionRequest",
    "ActionResult",
    "ActionStatus",
    "DeviceCredential",
    "DevicePowerProfile",
    "InputEvent",
    "InputEventType",
    "PairingCodePayload",
    "PairingRequest",
    "RiskLevel",
    "ScreenFrameMeta",
    "SignalingEnvelope",
    "StreamQualityProfile",
    "IntentRouteType",
    "VoiceCommandRequest",
    "VoiceIntentResult",
    "ExecutionPlan",
    "PlannedStep",
    "TaskLifecycleState",
    "TaskProgressEvent",
    "WakeCapability",
    "WakeRequest",
    "WakeStatus",
]
