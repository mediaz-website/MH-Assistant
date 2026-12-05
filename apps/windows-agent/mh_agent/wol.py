"""Wake-on-LAN Magic Packet sender, hardware capability inspector, and wake request tracker."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import time
from datetime import datetime, timezone
from typing import Callable

from mh_protocol.wake import DevicePowerProfile, WakeCapability, WakeRequest, WakeStatus

_MAC_HEX_RE = re.compile(r"^[0-9A-Fa-f]{12}$")


def normalize_mac(mac: str) -> str:
    """Validate and format a MAC address as AA:BB:CC:DD:EE:FF."""
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", mac or "")
    if not _MAC_HEX_RE.match(cleaned):
        raise ValueError(f"Invalid MAC address: {mac!r}")
    return ":".join(cleaned[i : i + 2].upper() for i in range(0, 12, 2))


def build_magic_packet(mac: str) -> bytes:
    """Construct a standard 102-byte Wake-on-LAN magic packet."""
    normalized = normalize_mac(mac)
    mac_bytes = bytes.fromhex(normalized.replace(":", ""))
    return b"\xff" * 6 + mac_bytes * 16


def send_magic_packet(
    mac: str,
    broadcast_ip: str = "255.255.255.255",
    port: int = 9,
) -> int:
    """Broadcast a WoL magic packet via UDP and return the number of bytes sent."""
    packet = build_magic_packet(mac)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        return sock.sendto(packet, (broadcast_ip, port))


def inspect_wol_capability(host_id: str, host_name: str) -> DevicePowerProfile:
    """Inspect host NICs, MAC address, AC power, and WMI wake capability."""
    if os.name != "nt":
        return DevicePowerProfile(
            host_id=host_id,
            host_name=host_name,
            wol_capability=WakeCapability.NOT_SUPPORTED,
            notes="WoL hardware inspection is only available on Windows hosts.",
        )

    ps_script = (
        "$adapters = @(Get-NetAdapter -ErrorAction SilentlyContinue | "
        "Where-Object { $_.MacAddress -and $_.InterfaceDescription -notmatch 'Bluetooth|TAP|Virtual|Hyper-V' } | "
        "Select-Object Name, InterfaceDescription, Status, MacAddress);"
        "$wake = @(Get-CimInstance -Namespace root\\wmi -ClassName MSPower_DeviceWakeEnable -ErrorAction SilentlyContinue | "
        "Select-Object InstanceName, Enable);"
        "$bat = Get-CimInstance -ClassName Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1 BatteryStatus;"
        "@{ adapters = $adapters; wake = $wake; battery_status = if ($bat) { $bat.BatteryStatus } else { $null } } | ConvertTo-Json -Depth 4"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        data = json.loads(proc.stdout or "{}")
    except Exception as exc:  # noqa: BLE001
        return DevicePowerProfile(
            host_id=host_id,
            host_name=host_name,
            wol_capability=WakeCapability.NOT_SUPPORTED,
            notes=f"Could not inspect network adapters: {exc}",
        )

    adapters = data.get("adapters") or []
    if isinstance(adapters, dict):
        adapters = [adapters]
    wake_entries = data.get("wake") or []
    if isinstance(wake_entries, dict):
        wake_entries = [wake_entries]

    # Prefer wired Ethernet if present, otherwise active Wi-Fi
    chosen = None
    for a in adapters:
        if "ethernet" in str(a.get("Name", "")).lower():
            chosen = a
            break
    if chosen is None and adapters:
        for a in adapters:
            if str(a.get("Status", "")).lower() == "up":
                chosen = a
                break
    if chosen is None and adapters:
        chosen = adapters[0]

    mac_raw = str(chosen.get("MacAddress", "")) if chosen else ""
    mac_norm = ""
    if mac_raw:
        try:
            mac_norm = normalize_mac(mac_raw)
        except ValueError:
            mac_norm = ""

    any_wake_enabled = any(bool(w.get("Enable")) for w in wake_entries)
    bat_status = data.get("battery_status")
    ac_connected = None if bat_status is None else (bat_status == 2)

    is_ethernet_up = bool(
        chosen
        and "ethernet" in str(chosen.get("Name", "")).lower()
        and str(chosen.get("Status", "")).lower() == "up"
    )
    if any_wake_enabled and is_ethernet_up and ac_connected is not False:
        cap = WakeCapability.SUPPORTED
        notes = "Ethernet WoL enabled and AC power available."
    elif any_wake_enabled:
        cap = WakeCapability.SLEEP_ONLY
        notes = "WoL enabled for sleep/standby; cold boot requires wired Ethernet + AC + BIOS WoL."
    else:
        cap = WakeCapability.NOT_SUPPORTED
        notes = "NIC wake-enable is disabled or laptop is on Wi-Fi/battery."

    return DevicePowerProfile(
        host_id=host_id,
        host_name=host_name,
        mac_address=mac_norm,
        wol_capability=cap,
        ac_power_connected=ac_connected,
        active_nic=str(chosen.get("Name", "")) if chosen else "",
        notes=notes,
    )


class WakeManager:
    """Authorized Wake-on-LAN request dispatcher and status tracker."""

    def __init__(
        self,
        is_authorized_device: Callable[[str], bool],
        sender: Callable[[str, str, int], int] = send_magic_packet,
        audit_fn: Callable[[str], None] | None = None,
        cooldown_seconds: float = 5.0,
    ) -> None:
        self._is_authorized = is_authorized_device
        self._sender = sender
        self._audit = audit_fn or (lambda _msg: None)
        self._cooldown_seconds = cooldown_seconds
        self._requests: dict[str, WakeRequest] = {}
        self._last_wake_by_device: dict[str, float] = {}

    def dispatch_wake(
        self,
        *,
        device_id: str,
        host_id: str,
        mac_address: str,
        requested_by_device_id: str,
        broadcast_ip: str = "255.255.255.255",
        wol_port: int = 9,
        wol_capability: WakeCapability = WakeCapability.SLEEP_ONLY,
    ) -> WakeRequest:
        if not self._is_authorized(requested_by_device_id):
            self._audit(f"wake_denied unauthorized={requested_by_device_id}")
            raise PermissionError("Unauthorized device cannot send wake request.")

        now = time.monotonic()
        prev = self._last_wake_by_device.get(device_id, 0.0)
        if now - prev < self._cooldown_seconds:
            raise RuntimeError("Wake cooldown active; please wait a few seconds before retrying.")

        if wol_capability == WakeCapability.NOT_SUPPORTED and not mac_address:
            req = WakeRequest(
                device_id=device_id,
                host_id=host_id,
                mac_address="",
                requested_by_device_id=requested_by_device_id,
                status=WakeStatus.NOT_SUPPORTED,
                detail="WoL not supported on this host configuration.",
            )
            self._requests[req.request_id] = req
            return req

        normalized_mac = normalize_mac(mac_address)
        req = WakeRequest(
            device_id=device_id,
            host_id=host_id,
            mac_address=normalized_mac,
            broadcast_ip=broadcast_ip,
            wol_port=wol_port,
            requested_by_device_id=requested_by_device_id,
            status=WakeStatus.SENDING_MAGIC_PACKET,
            detail="Sending wake request...",
        )
        self._requests[req.request_id] = req
        self._last_wake_by_device[device_id] = now

        try:
            self._sender(normalized_mac, broadcast_ip, wol_port)
            req.status = WakeStatus.WAITING_FOR_HOST
            req.detail = "Waiting for laptop..."
            req.updated_at = datetime.now(timezone.utc)
            self._audit(
                f"wake_dispatched req={req.request_id} mac={normalized_mac} by={requested_by_device_id}"
            )
        except Exception as exc:  # noqa: BLE001
            req.status = WakeStatus.FAILED
            req.detail = f"Failed to send magic packet: {exc}"
            req.updated_at = datetime.now(timezone.utc)
            self._audit(f"wake_failed req={req.request_id} err={exc}")
        return req

    def get_request(self, request_id: str) -> WakeRequest | None:
        return self._requests.get(request_id)

    def update_status(self, request_id: str, status: WakeStatus, detail: str) -> WakeRequest | None:
        req = self._requests.get(request_id)
        if req is None:
            return None
        req.status = status
        req.detail = detail
        req.updated_at = datetime.now(timezone.utc)
        return req
