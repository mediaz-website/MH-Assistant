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
]
