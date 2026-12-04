"""Allowlisted local command router with timeout, cancellation, and path safety."""

import asyncio
import ctypes
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import psutil

from mh_protocol import (
    ALLOWLISTED_ACTIONS,
    ActionRequest,
    ActionResult,
    ActionStatus,
    RiskLevel,
)
from .audit_log import AuditLogger
from .config import AgentConfig


class CommandRouter:
    """Executes only explicitly allowlisted local actions with permission checks."""

    def __init__(self, config: AgentConfig, audit: AuditLogger) -> None:
        self.config = config
        self.audit = audit
        self._running_tasks: dict[str, asyncio.Task[ActionResult]] = {}

    def _is_approved_path(self, raw_path: str) -> Path:
        """Resolve a path and ensure it stays inside an approved directory."""
        candidate = Path(raw_path).expanduser().resolve()
        for root_str in self.config.approved_directories:
            root = Path(root_str).expanduser().resolve()
            if candidate == root or root in candidate.parents:
                return candidate
        raise PermissionError(f"Path '{raw_path}' is outside approved directories.")

    async def execute(self, req: ActionRequest) -> ActionResult:
        """Validate, authorize, and execute an allowlisted action with timeout."""
        started = time.perf_counter()
        defn = ALLOWLISTED_ACTIONS.get(req.action)
        if defn is None:
            self.audit.log("action_denied", request_id=req.request_id, action=req.action)
            return ActionResult(
                request_id=req.request_id,
                action=req.action,
                status=ActionStatus.DENIED,
                error=f"Action '{req.action}' is not in the local allowlist.",
            )

        if defn.requires_approval and not req.approved:
            self.audit.log(
                "action_waiting_approval",
                request_id=req.request_id,
                action=req.action,
                risk_level=defn.risk_level.value,
            )
            return ActionResult(
                request_id=req.request_id,
                action=req.action,
                status=ActionStatus.WAITING_APPROVAL,
                risk_level=defn.risk_level,
                error="Explicit user approval required for this action.",
            )

        timeout = req.timeout_sec or defn.default_timeout_sec
        coro = self._dispatch(req, defn.risk_level, started)
        task = asyncio.create_task(coro)
        self._running_tasks[req.request_id] = task
        try:
            result = await asyncio.wait_for(task, timeout=timeout)
            self.audit.log(
                "action_completed",
                request_id=req.request_id,
                action=req.action,
                status=result.status.value,
                duration_ms=result.duration_ms,
            )
            return result
        except asyncio.TimeoutError:
            task.cancel()
            elapsed = (time.perf_counter() - started) * 1000
            self.audit.log("action_timeout", request_id=req.request_id, action=req.action)
            return ActionResult(
                request_id=req.request_id,
                action=req.action,
                status=ActionStatus.FAILED,
                risk_level=defn.risk_level,
                error=f"Action timed out after {timeout:.1f}s.",
                duration_ms=elapsed,
            )
        except asyncio.CancelledError:
            elapsed = (time.perf_counter() - started) * 1000
            self.audit.log("action_cancelled", request_id=req.request_id, action=req.action)
            return ActionResult(
                request_id=req.request_id,
                action=req.action,
                status=ActionStatus.CANCELLED,
                risk_level=defn.risk_level,
                error="Action was cancelled.",
                duration_ms=elapsed,
            )
        finally:
            self._running_tasks.pop(req.request_id, None)

    def cancel(self, request_id: str) -> bool:
        """Cancel an in-flight action by request_id."""
        task = self._running_tasks.get(request_id)
        if task and not task.done():
            task.cancel()
            return True
        return False

    async def _dispatch(
        self, req: ActionRequest, risk: RiskLevel, started: float
    ) -> ActionResult:
        handler = getattr(self, f"_handle_{req.action}", None)
        if handler is None:
            raise NotImplementedError(f"Handler missing for {req.action}")
        try:
            data = await asyncio.to_thread(handler, req.params)
            elapsed = (time.perf_counter() - started) * 1000
            return ActionResult(
                request_id=req.request_id,
                action=req.action,
                status=ActionStatus.COMPLETED,
                risk_level=risk,
                data=data,
                duration_ms=round(elapsed, 2),
            )
        except PermissionError as exc:
            elapsed = (time.perf_counter() - started) * 1000
            return ActionResult(
                request_id=req.request_id,
                action=req.action,
                status=ActionStatus.DENIED,
                risk_level=risk,
                error=str(exc),
                duration_ms=round(elapsed, 2),
            )
        except Exception as exc:  # noqa: BLE001
            elapsed = (time.perf_counter() - started) * 1000
            return ActionResult(
                request_id=req.request_id,
                action=req.action,
                status=ActionStatus.FAILED,
                risk_level=risk,
                error=str(exc),
                duration_ms=round(elapsed, 2),
            )

    def _handle_system_status(self, _params: dict[str, Any]) -> dict[str, Any]:
        vm = psutil.virtual_memory()
        battery = psutil.sensors_battery()
        return {
            "cpu_percent": psutil.cpu_percent(interval=0.1),
            "memory_percent": vm.percent,
            "memory_available_mb": round(vm.available / (1024 * 1024), 1),
            "battery_percent": battery.percent if battery else None,
            "power_plugged": battery.power_plugged if battery else None,
        }

    def _handle_list_windows(self, _params: dict[str, Any]) -> dict[str, Any]:
        windows: list[dict[str, Any]] = []
        user32 = ctypes.windll.user32

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def enum_cb(hwnd: int, _lparam: int) -> bool:
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    windows.append({"hwnd": hwnd, "title": buf.value})
            return True

        user32.EnumWindows(enum_cb, 0)
        return {"windows": windows[:50]}

    def _handle_focus_window(self, params: dict[str, Any]) -> dict[str, Any]:
        query = str(params.get("title", "")).strip().lower()
        if not query:
            raise ValueError("Missing 'title' parameter.")
        user32 = ctypes.windll.user32
        matched = self._handle_list_windows({})["windows"]
        for win in matched:
            if query in win["title"].lower():
                hwnd = win["hwnd"]
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
                return {"focused": win["title"], "hwnd": hwnd}
        raise LookupError(f"No visible window matching '{query}'.")

    def _handle_launch_app(self, params: dict[str, Any]) -> dict[str, Any]:
        app_key = str(params.get("app", "")).strip().lower()
        cmd = self.config.allowed_apps.get(app_key)
        if not cmd:
            raise PermissionError(f"App '{app_key}' is not in allowed_apps.")
        proc = subprocess.Popen(cmd, shell=False)  # noqa: S603
        return {"app": app_key, "pid": proc.pid}

    def _handle_file_list(self, params: dict[str, Any]) -> dict[str, Any]:
        target = self._is_approved_path(str(params.get("path", "")))
        if not target.is_dir():
            raise NotADirectoryError(f"'{target}' is not a directory.")
        items = [
            {"name": p.name, "is_dir": p.is_dir(), "size": p.stat().st_size if p.is_file() else 0}
            for p in sorted(target.iterdir())[:200]
        ]
        return {"path": str(target), "items": items}

    def _handle_file_rename(self, params: dict[str, Any]) -> dict[str, Any]:
        src = self._is_approved_path(str(params.get("path", "")))
        new_name = Path(str(params.get("new_name", ""))).name
        if not new_name:
            raise ValueError("Invalid 'new_name'.")
        dst = self._is_approved_path(str(src.parent / new_name))
        src.rename(dst)
        return {"old_path": str(src), "new_path": str(dst)}

    def _handle_file_move(self, params: dict[str, Any]) -> dict[str, Any]:
        src = self._is_approved_path(str(params.get("src", "")))
        dst = self._is_approved_path(str(params.get("dst", "")))
        moved = shutil.move(str(src), str(dst))
        return {"src": str(src), "dst": str(moved)}

    def _handle_file_delete(self, params: dict[str, Any]) -> dict[str, Any]:
        target = self._is_approved_path(str(params.get("path", "")))
        if target.is_dir():
            raise PermissionError("Directory deletion is not permitted via file_delete.")
        target.unlink()
        return {"deleted": str(target)}
