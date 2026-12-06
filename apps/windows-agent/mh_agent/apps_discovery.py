"""Installed Windows applications discovery via Registry + safe allowlisted launcher."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class InstalledApp:
    app_id: str
    name: str
    publisher: str = ""
    version: str = ""
    launch_target: str = ""


_BUILTIN_APPS: tuple[InstalledApp, ...] = (
    InstalledApp("builtin-notepad", "Notepad", "Microsoft", "Windows", "notepad.exe"),
    InstalledApp("builtin-calc", "Calculator", "Microsoft", "Windows", "calc.exe"),
    InstalledApp("builtin-paint", "Paint", "Microsoft", "Windows", "mspaint.exe"),
    InstalledApp("builtin-explorer", "File Explorer", "Microsoft", "Windows", "explorer.exe"),
    InstalledApp("builtin-edge", "Microsoft Edge", "Microsoft", "Windows", "msedge.exe"),
)


def _clean_icon_or_exe_path(raw: str) -> str:
    if not raw:
        return ""
    cleaned = raw.strip().strip('"')
    # Strip ",0" icon index suffix
    cleaned = re.sub(r",\s*-?\d+$", "", cleaned).strip().strip('"')
    if cleaned.lower().endswith(".exe") and Path(cleaned).exists():
        return cleaned
    return ""


def discover_installed_apps(limit: int = 200) -> list[InstalledApp]:
    """Enumerate installed Windows apps from Uninstall registry hives + built-in apps."""
    by_name: dict[str, InstalledApp] = {app.name.lower(): app for app in _BUILTIN_APPS}

    if os.name == "nt":
        import winreg

        hives = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        for root, subkey_path in hives:
            try:
                with winreg.OpenKey(root, subkey_path, 0, winreg.KEY_READ) as parent:
                    count = winreg.QueryInfoKey(parent)[0]
                    for idx in range(count):
                        try:
                            sub_name = winreg.EnumKey(parent, idx)
                            with winreg.OpenKey(parent, sub_name, 0, winreg.KEY_READ) as item:
                                name = _reg_str(item, "DisplayName")
                                if not name or len(name) < 2:
                                    continue
                                if _reg_int(item, "SystemComponent") == 1:
                                    continue
                                publisher = _reg_str(item, "Publisher")
                                version = _reg_str(item, "DisplayVersion")
                                icon_exe = _clean_icon_or_exe_path(_reg_str(item, "DisplayIcon"))
                                install_loc = _reg_str(item, "InstallLocation")
                                target = icon_exe
                                if not target and install_loc and Path(install_loc).is_dir():
                                    exes = list(Path(install_loc).glob("*.exe"))
                                    if exes:
                                        target = str(exes[0])
                                if not target:
                                    continue
                                key = name.lower()
                                if key not in by_name:
                                    slug = re.sub(r"[^a-z0-9]+", "-", key).strip("-")[:48]
                                    by_name[key] = InstalledApp(
                                        app_id=f"app-{slug}",
                                        name=name,
                                        publisher=publisher,
                                        version=version,
                                        launch_target=target,
                                    )
                        except OSError:
                            continue
            except OSError:
                continue

    apps = sorted(by_name.values(), key=lambda a: a.name.lower())
    return apps[:limit]


def _reg_str(key, value_name: str) -> str:
    import winreg

    try:
        val, _ = winreg.QueryValueEx(key, value_name)
        return str(val).strip()
    except OSError:
        return ""


def _reg_int(key, value_name: str) -> int:
    import winreg

    try:
        val, _ = winreg.QueryValueEx(key, value_name)
        return int(val)
    except (OSError, ValueError, TypeError):
        return 0


def launch_discovered_app(app_id_or_name: str, apps: list[InstalledApp] | None = None) -> InstalledApp:
    """Safely launch an app only if it exists in the discovered registry/built-in list."""
    catalog = apps if apps is not None else discover_installed_apps()
    needle = app_id_or_name.strip().lower()
    match = next(
        (a for a in catalog if a.app_id.lower() == needle or a.name.lower() == needle),
        None,
    )
    if match is None or not match.launch_target:
        raise ValueError(f"Application not found or not launchable: {app_id_or_name!r}")
    subprocess.Popen([match.launch_target], shell=False)
    return match


def serialize_apps(apps: list[InstalledApp]) -> list[dict[str, str]]:
    return [asdict(a) for a in apps]
