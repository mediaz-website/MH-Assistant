"""Phase 07 Live Execution, Voice & Remote Control: MH-to-MH View/Edit/Full Control & Audit Trail."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class RemotePermissionLevel(str, Enum):
    VIEW = "view"
    EDIT = "edit"
    FULL_CONTROL = "full_control"


_ALLOWED_ACTIONS_BY_LEVEL: dict[RemotePermissionLevel, set[str]] = {
    RemotePermissionLevel.VIEW: {"read_screen", "task_status", "system_status", "list_windows"},
    RemotePermissionLevel.EDIT: {
        "read_screen",
        "task_status",
        "system_status",
        "list_windows",
        "edit_settings",
        "edit_workflow",
        "submit_task",
    },
    RemotePermissionLevel.FULL_CONTROL: {
        "read_screen",
        "task_status",
        "system_status",
        "list_windows",
        "edit_settings",
        "edit_workflow",
        "submit_task",
        "gui_input",
        "launch_app",
        "close_app",
        "file_op",
        "power_op",
    },
}


@dataclass
class RemotePeerAccess:
    device_id: str
    device_name: str
    permission: RemotePermissionLevel = RemotePermissionLevel.VIEW
    online: bool = True
    granted_at: float = field(default_factory=time.time)
    revoked: bool = False


@dataclass
class AdaptiveStreamConfig:
    fps: int = 12
    jpeg_quality: int = 70
    max_width: int = 1280
    low_bandwidth_mode: bool = False

    def apply_network_profile(self, rtt_ms: float, battery_saver: bool = False) -> None:
        if battery_saver or rtt_ms > 250:
            self.fps = 5
            self.jpeg_quality = 45
            self.max_width = 960
            self.low_bandwidth_mode = True
        elif rtt_ms > 120:
            self.fps = 8
            self.jpeg_quality = 60
            self.max_width = 1152
            self.low_bandwidth_mode = False
        else:
            self.fps = 15
            self.jpeg_quality = 75
            self.max_width = 1366
            self.low_bandwidth_mode = False


class MhToMhRemoteManager:
    """Enforces View/Edit/Full Control permissions on target device with full audit trail."""

    def __init__(self, owner_device_id: str) -> None:
        self.owner_device_id = owner_device_id
        self.peers: dict[str, RemotePeerAccess] = {}
        self.audit_trail: list[dict[str, Any]] = []
        self.stream_config = AdaptiveStreamConfig()

    def grant_access(
        self,
        device_id: str,
        device_name: str,
        permission: RemotePermissionLevel = RemotePermissionLevel.VIEW,
    ) -> RemotePeerAccess:
        peer = RemotePeerAccess(
            device_id=device_id,
            device_name=device_name,
            permission=permission,
            revoked=False,
        )
        self.peers[device_id] = peer
        self._record_audit(device_id, "grant_access", True, f"permission={permission.value}")
        return peer

    def change_permission(self, device_id: str, permission: RemotePermissionLevel) -> bool:
        peer = self.peers.get(device_id)
        if peer is None or peer.revoked:
            return False
        peer.permission = permission
        self._record_audit(device_id, "change_permission", True, f"permission={permission.value}")
        return True

    def revoke_access(self, device_id: str) -> bool:
        peer = self.peers.get(device_id)
        if peer is None:
            return False
        peer.revoked = True
        peer.online = False
        self._record_audit(device_id, "revoke_access", True, "Access revoked by owner")
        return True

    def authorize_action(self, device_id: str, action: str) -> tuple[bool, str]:
        peer = self.peers.get(device_id)
        if peer is None or peer.revoked:
            self._record_audit(device_id, action, False, "Device not authorized or revoked")
            return False, "Device not authorized or access revoked."
        allowed = _ALLOWED_ACTIONS_BY_LEVEL.get(peer.permission, set())
        if action not in allowed:
            self._record_audit(
                device_id,
                action,
                False,
                f"Action '{action}' denied under '{peer.permission.value}' level",
            )
            return False, f"Action '{action}' requires higher permission than '{peer.permission.value}'."
        self._record_audit(device_id, action, True, f"Allowed under {peer.permission.value}")
        return True, "ok"

    def _record_audit(self, actor_device_id: str, action: str, allowed: bool, detail: str) -> None:
        self.audit_trail.append(
            {
                "event_id": f"rem-{uuid.uuid4().hex[:8]}",
                "target_device_id": self.owner_device_id,
                "actor_device_id": actor_device_id,
                "action": action,
                "allowed": allowed,
                "detail": detail,
                "timestamp": time.time(),
            }
        )
