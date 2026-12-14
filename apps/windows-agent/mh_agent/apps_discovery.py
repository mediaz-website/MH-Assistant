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


_NOISE_EXE_HINTS = ("unins", "vcredist", "package cache", "setup.exe")


def _is_valid_app_exe(target: str) -> bool:
    low = (target or "").strip().lower()
    if not low:
        return False
    return not any(h in low for h in _NOISE_EXE_HINTS)


def discover_installed_apps(limit: int = 200) -> list[InstalledApp]:
    """Enumerate installed Windows apps from Uninstall hives, App Paths, and built-in apps."""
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
                                target = icon_exe if _is_valid_app_exe(icon_exe) else ""
                                if not target and install_loc and Path(install_loc).is_dir():
                                    exes = [p for p in Path(install_loc).glob("*.exe") if _is_valid_app_exe(str(p))]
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

        # Also scan Windows App Paths (catches browsers/IDEs/Office on any drive)
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths", 0, winreg.KEY_READ) as ap:
                    count = winreg.QueryInfoKey(ap)[0]
                    for idx in range(count):
                        try:
                            exe_name = winreg.EnumKey(ap, idx)
                            with winreg.OpenKey(ap, exe_name, 0, winreg.KEY_READ) as sub:
                                val = _clean_icon_or_exe_path(_reg_str(sub, ""))
                                if not val or not _is_valid_app_exe(val):
                                    continue
                                friendly = Path(exe_name).stem.replace("_", " ").title()
                                key = friendly.lower()
                                if key not in by_name:
                                    slug = re.sub(r"[^a-z0-9]+", "-", key).strip("-")[:48]
                                    by_name[key] = InstalledApp(
                                        app_id=f"app-{slug}",
                                        name=friendly,
                                        launch_target=val,
                                    )
                        except OSError:
                            continue
            except OSError:
                continue

    apps = sorted(by_name.values(), key=lambda a: a.name.lower())
    return apps[:limit]


def detect_running_apps() -> list[dict[str, str]]:
    """Return currently running desktop processes."""
    import psutil

    seen: dict[str, dict[str, str]] = {}
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            name = str(proc.info.get("name") or "")
            if name and name.lower() not in seen:
                seen[name.lower()] = {"name": name, "pid": str(proc.info.get("pid") or "")}
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return sorted(seen.values(), key=lambda x: x["name"].lower())


_ALTERNATIVE_GROUPS: tuple[tuple[str, ...], ...] = (
    ("google chrome", "microsoft edge", "firefox", "brave"),
    ("adobe premiere pro", "mediazz_ai_studio", "vlc media player", "audacity"),
    ("microsoft word", "notepad", "visual studio code"),
    ("microsoft excel", "visual studio code"),
)


def suggest_alternative_app(missing_name: str, apps: list[InstalledApp] | None = None) -> str:
    """Suggest an installed alternative when a requested application is missing."""
    catalog = apps if apps is not None else discover_installed_apps()
    installed_low = {a.name.lower(): a.name for a in catalog}
    q = (missing_name or "").strip().lower()
    for group in _ALTERNATIVE_GROUPS:
        if any(q in g or g in q for g in group):
            for cand in group:
                for inst_low, inst_name in installed_low.items():
                    if cand in inst_low and inst_low != q:
                        return inst_name
    return ""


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
