"""Shared protocol schemas for MH Computer Assistant."""

from .actions import (
    ALLOWLISTED_ACTIONS,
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

__all__ = [
    "ALLOWLISTED_ACTIONS",
    "ActionDefinition",
    "ActionRequest",
    "ActionResult",
    "ActionStatus",
    "DeviceCredential",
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
]
