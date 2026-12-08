"""Windows Bluetooth & Audio Device helper for earbuds, headphones, earphones, and smartwatches."""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any


def _classify_bt_device(name: str) -> str:
    low = name.lower()
    if any(k in low for k in ("watch", "band", "fit", "garmin", "amazfit", "wear")):
        return "Smartwatch"
    if any(k in low for k in ("bud", "pod", "ear", "headphone", "headset", "neckband", "tws", "audio", "speaker", "jbl", "sony", "boat", "bose")):
        return "Earbuds / Audio"
    if any(k in low for k in ("phone", "pixel", "galaxy", "iphone", "oneplus", "redmi", "xiaomi", "vivo", "oppo", "realme")):
        return "Phone"
    return "Bluetooth"


def list_windows_bluetooth_devices() -> list[dict[str, Any]]:
    """Return paired/known Windows Bluetooth devices using PnP/PowerShell."""
    if os.name != "nt":
        return []
    ps = (
        "Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | "
        "Where-Object { $_.FriendlyName -and $_.FriendlyName -notmatch 'Enumerator|Adapter|Radio|Transport|Protocol|Service' } | "
        "Select-Object FriendlyName, Status, InstanceId | ConvertTo-Json -Compress"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).strip()
        if not out:
            return []
        raw = json.loads(out)
        items = raw if isinstance(raw, list) else [raw]
        seen: set[str] = set()
        devices: list[dict[str, Any]] = []
        for it in items:
            name = str(it.get("FriendlyName") or "").strip()
            if not name or name.lower() in seen:
                continue
            seen.add(name.lower())
            status = str(it.get("Status") or "Unknown")
            devices.append(
                {
                    "name": name,
                    "connected": status.upper() == "OK",
                    "status": "Connected" if status.upper() == "OK" else "Paired",
                    "category": _classify_bt_device(name),
                    "instance_id": str(it.get("InstanceId") or ""),
                }
            )
        devices.sort(key=lambda d: (not d["connected"], d["name"].lower()))
        return devices
    except Exception:
        return []


def open_windows_bluetooth_settings() -> None:
    """Open Windows Bluetooth & Devices settings so user can pair/connect earbuds or smartwatch."""
    if os.name != "nt":
        return
    subprocess.Popen(
        ["cmd", "/c", "start", "ms-settings:bluetooth"],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        close_fds=True,
    )


def toggle_windows_bluetooth_device(instance_id: str, enable: bool = True) -> tuple[bool, str]:
    """Enable/reconnect or disable a paired Bluetooth device endpoint via PowerShell."""
    if os.name != "nt" or not instance_id:
        return False, "Unsupported"
    safe_id = instance_id.replace("'", "''")
    verb = "Enable-PnpDevice" if enable else "Disable-PnpDevice"
    ps = f"{verb} -InstanceId '{safe_id}' -Confirm:$false -ErrorAction Stop"
    try:
        subprocess.check_output(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
            text=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return True, "Connected" if enable else "Disconnected"
    except Exception:
        open_windows_bluetooth_settings()
        return False, "Opened Windows Bluetooth Settings to complete action."
