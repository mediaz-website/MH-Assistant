"""Wake-on-LAN & Remote Power ON protocol schemas."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional
from uuid import uuid4

from pydantic import BaseModel, Field


class WakeCapability(str, Enum):
    SUPPORTED = "supported"
    SLEEP_ONLY = "sleep_only"
    NOT_SUPPORTED = "not_supported"


class WakeStatus(str, Enum):
    QUEUED = "queued"
    SENDING_MAGIC_PACKET = "sending_magic_packet"
    WAITING_FOR_HOST = "waiting_for_host"
    HOST_BOOTING = "host_booting"
    CONNECTED = "connected"
    FAILED = "failed"
    NOT_SUPPORTED = "not_supported"


class DevicePowerProfile(BaseModel):
    host_id: str
    host_name: str
    mac_address: str = ""
    broadcast_ip: str = "255.255.255.255"
    wol_capability: WakeCapability = WakeCapability.NOT_SUPPORTED
    ac_power_connected: Optional[bool] = None
    active_nic: str = ""
    notes: str = ""


class WakeRequest(BaseModel):
    request_id: str = Field(default_factory=lambda: uuid4().hex[:12])
    device_id: str
    host_id: str
    mac_address: str
    broadcast_ip: str = "255.255.255.255"
    wol_port: int = Field(default=9, ge=1, le=65535)
    requested_by_device_id: str
    status: WakeStatus = WakeStatus.QUEUED
    detail: str = "Sending wake request..."
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
