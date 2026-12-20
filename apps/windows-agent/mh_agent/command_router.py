"""Allowlisted local command router with timeout, cancellation, and path safety."""

import asyncio
import ctypes
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import psutil

from mh_protocol import (
    ALLOWLISTED_ACTIONS,
    AccessMode,
    ActionRequest,
    ActionResult,
    ActionStatus,
    InputEvent,
    InputEventType,
    RiskLevel,
)
from .audit_log import AuditLogger
from .config import AgentConfig


_MODE_ACTIONS: dict[AccessMode, set[str]] = {
    AccessMode.OBSERVER: {"system_status", "list_windows", "read_screen", "web_fetch"},
    AccessMode.BASIC: {
        "system_status", "list_windows", "read_screen", "web_fetch",
        "file_list", "file_read", "search_files", "launch_app", "browser_open", "ai_tool_consult",
    },
    AccessMode.STANDARD: {
        "system_status", "list_windows", "read_screen", "web_fetch",
        "file_list", "file_read", "search_files", "launch_app",
        "create_folder", "file_write", "file_rename", "file_move", "file_delete",
        "close_app", "focus_window", "gui_input",
        "browser_open", "browser_automate", "clipboard_op", "ai_tool_consult", "run_skill",
    },
    AccessMode.ADVANCED: set(ALLOWLISTED_ACTIONS.keys()),
    AccessMode.FULL_OWNER: set(ALLOWLISTED_ACTIONS.keys()),
    AccessMode.REMOTE_CONTROL: {"system_status", "list_windows", "read_screen", "gui_input"},
}


def _access_mode_paths() -> list[Path]:
    return [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "MH-Assistant" / "access_mode.json",
        Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant" / "access_mode.json",
    ]


def load_access_mode() -> AccessMode:
    for p in _access_mode_paths():
        try:
            if p.exists():
                val = str(json.loads(p.read_text(encoding="utf-8")).get("access_mode") or "")
                return AccessMode(val)
        except Exception:
            continue
    return AccessMode.FULL_OWNER


def save_access_mode(mode: AccessMode) -> None:
    payload = json.dumps({"access_mode": mode.value}, indent=2)
    for p in _access_mode_paths():
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(payload, encoding="utf-8")
        except Exception:
            continue


class CommandRouter:
    """Executes allowlisted local actions with 6 owner-controlled access modes & verification."""

    def __init__(self, config: AgentConfig, audit: AuditLogger) -> None:
        self.config = config
        self.audit = audit
        self._running_tasks: dict[str, asyncio.Task[ActionResult]] = {}
        self._apps_cache: list[Any] = []
        self._apps_cache_ts: float = 0.0
        self.access_mode: AccessMode = load_access_mode()

    def set_access_mode(self, mode: AccessMode) -> None:
        self.access_mode = mode
        save_access_mode(mode)
        self.audit.log("access_mode_changed", mode=mode.value)

    def _resolve_user_path(self, raw_path: str) -> Path:
        """Resolve friendly aliases like 'Desktop/foo' or full paths inside approved directories."""
        cleaned = raw_path.strip().strip('"').strip("'")
        low = cleaned.lower()
        for alias, folder in (
            ("desktop", Path.home() / "Desktop"),
            ("documents", Path.home() / "Documents"),
            ("downloads", Path.home() / "Downloads"),
        ):
            if low == alias:
                cleaned = str(folder)
                break
            if low.startswith(f"{alias}/") or low.startswith(f"{alias}\\"):
                cleaned = str(folder / cleaned[len(alias) + 1:])
                break
        if not os.path.isabs(cleaned):
            desktop_cand = Path.home() / "Desktop" / cleaned
            if not desktop_cand.exists():
                for root_str in self.config.approved_directories:
                    root_cand = Path(root_str).expanduser().resolve() / cleaned
                    if root_cand.exists():
                        return self._is_approved_path(str(root_cand))
            cleaned = str(desktop_cand)
        return self._is_approved_path(cleaned)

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

        if self.access_mode in {AccessMode.ADVANCED, AccessMode.FULL_OWNER}:
            permitted = set(ALLOWLISTED_ACTIONS.keys())
        else:
            permitted = _MODE_ACTIONS.get(self.access_mode, set())
        if req.action not in permitted:
            self.audit.log(
                "action_blocked_by_access_mode",
                request_id=req.request_id,
                action=req.action,
                mode=self.access_mode.value,
            )
            return ActionResult(
                request_id=req.request_id,
                action=req.action,
                status=ActionStatus.DENIED,
                risk_level=defn.risk_level,
                error=f"Blocked by current Access Mode ({self.access_mode.value}). Owner can enable higher access on Desktop.",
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

    def _bring_to_foreground(self, pid: int | None = None, title_hint: str = "") -> None:
        """Bring a newly launched app/window to the foreground on Windows."""
        if os.name != "nt":
            return
        try:
            user32 = ctypes.windll.user32
            user32.AllowSetForegroundWindow(-1)
            time.sleep(0.35)
            hint = title_hint.strip().lower()
            target_hwnd: int | None = None

            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _enum(hwnd: int, _lp: int) -> bool:
                nonlocal target_hwnd
                if not user32.IsWindowVisible(hwnd):
                    return True
                if pid is not None:
                    win_pid = ctypes.c_ulong(0)
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
                    if int(win_pid.value) == pid and user32.GetWindowTextLengthW(hwnd) > 0:
                        target_hwnd = hwnd
                        return False
                if hint and target_hwnd is None:
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buf, length + 1)
                        if hint in buf.value.lower():
                            target_hwnd = hwnd
                            return False
                return True

            user32.EnumWindows(_enum, 0)
            if target_hwnd:
                user32.ShowWindow(target_hwnd, 9)  # SW_RESTORE
                user32.BringWindowToTop(target_hwnd)
                user32.SetForegroundWindow(target_hwnd)
        except Exception:
            pass

    def _handle_launch_app(self, params: dict[str, Any]) -> dict[str, Any]:
        app_key = str(params.get("app", "")).strip()
        if not app_key:
            raise ValueError("Missing 'app' parameter.")
        low = app_key.lower()
        if low in {"powershell", "pwsh", "cmd", "cmd.exe", "powershell.exe", "wscript", "cscript", "mshta"}:
            raise PermissionError(f"Launching shell '{app_key}' via launch_app is blocked; use run_terminal with approval.")
        cmd = self.config.allowed_apps.get(low)
        if cmd:
            raw_fp = str(params.get("file_path") or params.get("path") or "").strip()
            launch_cmd = list(cmd)
            resolved_fp: Path | None = None
            if raw_fp:
                resolved_fp = self._resolve_user_path(raw_fp)
                if not resolved_fp.exists() or not resolved_fp.is_file():
                    raise FileNotFoundError(f"Target file for '{low}' does not exist: {resolved_fp}")
                launch_cmd.append(str(resolved_fp))
            proc = subprocess.Popen(launch_cmd, shell=False)  # noqa: S603
            self._bring_to_foreground(pid=proc.pid, title_hint=low)
            if proc.poll() is not None and proc.returncode != 0:
                raise RuntimeError(f"Application '{low}' exited immediately with code {proc.returncode}.")
            from .computer_operator import observe_after_action
            obs = observe_after_action("launch_app", target=low)
            res_payload: dict[str, Any] = {"app": low, "pid": proc.pid, "verified": True, "observation": obs}
            if resolved_fp is not None:
                res_payload["file_path"] = str(resolved_fp)
            return res_payload

        # Dynamic discovery of installed Windows applications (cached for fast launch)
        from .apps_discovery import discover_installed_apps, launch_discovered_app

        now_ts = time.monotonic()
        if not self._apps_cache or (now_ts - self._apps_cache_ts) > 60.0:
            self._apps_cache = discover_installed_apps()
            self._apps_cache_ts = now_ts
        apps = self._apps_cache
        match = next(
            (a for a in apps if low == a.name.lower() or low in a.name.lower() or low == a.app_id.lower()),
            None,
        )
        if match is None:
            apps = discover_installed_apps()
            self._apps_cache = apps
            self._apps_cache_ts = time.monotonic()
            match = next(
                (a for a in apps if low == a.name.lower() or low in a.name.lower() or low == a.app_id.lower()),
                None,
            )
        if match is not None:
            pid = launch_discovered_app(match)
            self._bring_to_foreground(pid=pid, title_hint=match.name)
            return {"app": match.name, "pid": pid, "verified": True}

        which_exe = shutil.which(low) or shutil.which(f"{low}.exe")
        if which_exe:
            proc = subprocess.Popen([which_exe], shell=False)  # noqa: S603
            self._bring_to_foreground(pid=proc.pid, title_hint=low)
            return {"app": low, "pid": proc.pid, "verified": True}

        # Common Windows browser/app paths fallback
        common_paths = {
            "chrome": [
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            ],
            "msedge": [
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            ],
            "photoshop": [
                r"C:\Program Files\Adobe\Adobe Photoshop 2026\Photoshop.exe",
                r"C:\Program Files\Adobe\Adobe Photoshop 2025\Photoshop.exe",
            ],
        }
        for candidate in common_paths.get(low, []):
            if Path(candidate).exists():
                proc = subprocess.Popen([candidate], shell=False)  # noqa: S603
                self._bring_to_foreground(pid=proc.pid, title_hint=low)
                return {"app": app_key, "pid": proc.pid, "verified": True}

        raise PermissionError(f"Application '{app_key}' was not found on this PC.")

    def _handle_close_app(self, params: dict[str, Any]) -> dict[str, Any]:
        target = str(params.get("app") or params.get("name") or "").strip().lower()
        if not target:
            raise ValueError("Missing 'app' parameter.")
        closed: list[int] = []
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                pname = str(proc.info.get("name") or "").lower()
                if target in pname:
                    proc.terminate()
                    closed.append(int(proc.info["pid"]))
            except Exception:
                continue
        if not closed:
            raise LookupError(f"No running process matching '{target}' found.")
        return {"closed_app": target, "pids": closed, "verified": True}

    def _handle_file_list(self, params: dict[str, Any]) -> dict[str, Any]:
        target = self._resolve_user_path(str(params.get("path", "") or "Desktop"))
        if not target.is_dir():
            raise NotADirectoryError(f"'{target}' is not a directory.")
        items = [
            {"name": p.name, "is_dir": p.is_dir(), "size": p.stat().st_size if p.is_file() else 0}
            for p in sorted(target.iterdir())[:200]
        ]
        return {"path": str(target), "items": items}

    def _handle_create_folder(self, params: dict[str, Any]) -> dict[str, Any]:
        raw = str(params.get("path") or params.get("name") or "").strip()
        if not raw:
            raise ValueError("Missing folder 'path' or 'name'.")
        target = self._resolve_user_path(raw)
        target.mkdir(parents=True, exist_ok=True)
        if not target.is_dir():
            raise RuntimeError(f"Folder creation failed for {target}")
        return {"created": str(target), "name": target.name, "verified": True}

    def _handle_file_read(self, params: dict[str, Any]) -> dict[str, Any]:
        target = self._resolve_user_path(str(params.get("path", "")))
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {target}")
        content = target.read_text(encoding="utf-8", errors="replace")[:16384]
        return {"path": str(target), "content": content, "size": target.stat().st_size}

    def _handle_file_write(self, params: dict[str, Any]) -> dict[str, Any]:
        target = self._resolve_user_path(str(params.get("path", "")))
        if target.suffix.lower() in {".xlsx", ".docx", ".pptx", ".pdf"}:
            raise ValueError(
                f"Plain-text file_write cannot create binary {target.suffix} files; use run_skill (create_xlsx/create_docx/create_pptx/create_pdf)."
            )
        content = str(params.get("content", ""))
        append = bool(params.get("append", False))
        target.parent.mkdir(parents=True, exist_ok=True)
        backup_path: str | None = None
        if target.is_file():
            try:
                bak_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant" / "file_backups"
                bak_dir.mkdir(parents=True, exist_ok=True)
                bak_file = bak_dir / f"{target.name}.{int(time.time())}.bak"
                shutil.copy2(target, bak_file)
                backup_path = str(bak_file)
            except Exception:
                backup_path = None
        if append and target.exists():
            with target.open("a", encoding="utf-8") as f:
                f.write(content)
        else:
            target.write_text(content, encoding="utf-8")
        if not target.is_file():
            raise RuntimeError(f"Failed to verify written file: {target}")
        out: dict[str, Any] = {"path": str(target), "bytes": target.stat().st_size, "verified": True}
        if backup_path:
            out["backup_path"] = backup_path
        return out

    def _handle_search_files(self, params: dict[str, Any]) -> dict[str, Any]:
        query = str(params.get("query") or params.get("name") or "").strip().lower()
        if not query:
            raise ValueError("Missing 'query' parameter.")
        matches: list[str] = []
        for root_str in self.config.approved_directories:
            root = Path(root_str).expanduser().resolve()
            if not root.is_dir():
                continue
            for dirpath, _dirnames, filenames in os.walk(root):
                for fn in filenames:
                    if query in fn.lower():
                        matches.append(str(Path(dirpath) / fn))
                        if len(matches) >= 20:
                            return {"query": query, "matches": matches}
        return {"query": query, "matches": matches}

    def _handle_read_screen(self, _params: dict[str, Any]) -> dict[str, Any]:
        from .ai_planner import read_screen_context
        from .ui_automation import inspect_foreground_ui

        wins = self._handle_list_windows({})["windows"][:15]
        uia = inspect_foreground_ui(max_elements=15)
        ocr_text = ""
        try:
            from .ocr_engine import extract_text_from_image
            from .screen_capture import capture_primary_jpeg

            cap = capture_primary_jpeg(max_width=1280, quality=75)
            if cap is not None:
                ocr_res = extract_text_from_image(cap[1])
                if ocr_res.get("ok"):
                    ocr_text = str(ocr_res.get("text") or "")[:2000]
        except Exception:
            ocr_text = ""
        return {
            "screen_context": read_screen_context(),
            "windows": [w["title"] for w in wins],
            "ui_elements": uia.get("elements") or [],
            "ocr_text": ocr_text,
        }

    def _handle_run_skill(self, params: dict[str, Any]) -> dict[str, Any]:
        from .specialist_skills import run_specialist_skill

        skill = str(params.get("skill") or "")
        skill_params = dict(params.get("params") or params)
        if skill_params.get("path") and not skill_params.get("resolved_path"):
            skill_params["resolved_path"] = str(self._resolve_user_path(str(skill_params["path"])))
        if skill_params.get("docx_path") and not skill_params.get("resolved_docx_path"):
            skill_params["resolved_docx_path"] = str(self._resolve_user_path(str(skill_params["docx_path"])))
        if skill_params.get("pdf_path") and not skill_params.get("resolved_pdf_path"):
            skill_params["resolved_pdf_path"] = str(self._resolve_user_path(str(skill_params["pdf_path"])))
        res = run_specialist_skill(skill, skill_params)
        if not res.get("verified"):
            raise RuntimeError(str(res.get("error") or f"Skill '{skill}' verification failed"))
        return res

    def _handle_gui_input(self, params: dict[str, Any]) -> dict[str, Any]:
        from .computer_operator import observe_after_action

        target_win = str(params.get("target_window") or "").strip()
        if target_win:
            self._handle_focus_window({"title": target_win})
        if params.get("ui_element"):
            from .ui_automation import invoke_ui_element

            res = invoke_ui_element(str(params["ui_element"]))
            res["observation"] = observe_after_action("gui_input", target=str(params["ui_element"]))
            return res
        from .input_controller import WindowsInputBackend

        backend = WindowsInputBackend()
        etype = InputEventType(str(params.get("event_type", "key_text")))
        ev = InputEvent(
            event_type=etype,
            x=float(params.get("x", 0.5)),
            y=float(params.get("y", 0.5)),
            button=str(params.get("button", "left")),
            key=params.get("key"),
            text=params.get("text"),
            delta_y=int(params.get("delta_y", 0)),
        )
        from .input_controller import InputController

        ctrl = InputController(backend)
        ctrl.apply_event(ev)
        obs = observe_after_action("gui_input", target=target_win)
        return {"applied": etype.value, "verified": True, "observation": obs}

    def _handle_run_terminal(self, params: dict[str, Any]) -> dict[str, Any]:
        shell_kind = str(params.get("shell", "powershell")).strip().lower()
        command = str(params.get("command") or params.get("script") or "").strip()
        if not command:
            raise ValueError("Missing 'command' parameter.")
        if shell_kind == "cmd":
            cmd_args = ["cmd", "/c", command]
        elif shell_kind == "python":
            import sys

            cmd_args = [sys.executable, "-c", command]
        else:
            cmd_args = ["powershell", "-NoProfile", "-Command", command]
        proc = subprocess.run(
            cmd_args,
            capture_output=True,
            text=True,
            timeout=25,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {
            "shell": shell_kind,
            "returncode": proc.returncode,
            "stdout": (proc.stdout or "").strip()[:4000],
            "stderr": (proc.stderr or "").strip()[:1000],
            "verified": proc.returncode == 0,
        }

    def _handle_file_rename(self, params: dict[str, Any]) -> dict[str, Any]:
        src = self._resolve_user_path(str(params.get("path", "")))
        new_name = Path(str(params.get("new_name", ""))).name
        if not new_name:
            raise ValueError("Invalid 'new_name'.")
        dst = self._is_approved_path(str(src.parent / new_name))
        src.rename(dst)
        return {"old_path": str(src), "new_path": str(dst), "verified": dst.exists()}

    def _handle_file_move(self, params: dict[str, Any]) -> dict[str, Any]:
        src = self._resolve_user_path(str(params.get("src", "")))
        dst = self._resolve_user_path(str(params.get("dst", "")))
        moved = shutil.move(str(src), str(dst))
        return {"src": str(src), "dst": str(moved), "verified": Path(moved).exists()}

    def _handle_file_delete(self, params: dict[str, Any]) -> dict[str, Any]:
        target = self._resolve_user_path(str(params.get("path", "")))
        if target.is_dir():
            raise PermissionError("Directory deletion is not permitted via file_delete.")
        target.unlink()
        return {"deleted": str(target), "verified": not target.exists()}

    def _handle_browser_open(self, params: dict[str, Any]) -> dict[str, Any]:
        import urllib.parse
        import webbrowser

        raw_url = str(params.get("url") or "").strip()
        query = str(params.get("query") or params.get("search") or "").strip()
        site_alias = str(params.get("site") or "").strip().lower()
        presets = {
            "whatsapp": "https://web.whatsapp.com/",
            "whatsapp web": "https://web.whatsapp.com/",
            "gmail": "https://mail.google.com/",
            "youtube": "https://www.youtube.com/",
            "google": "https://www.google.com/",
            "chatgpt": "https://chatgpt.com/",
            "gemini": "https://gemini.google.com/",
            "claude": "https://claude.ai/",
        }
        if site_alias in presets and not raw_url:
            raw_url = presets[site_alias]
        if not raw_url and query:
            raw_url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"
        if not raw_url:
            raise ValueError("Missing 'url', 'site', or 'query' parameter.")
        if not raw_url.startswith(("http://", "https://")):
            raw_url = f"https://{raw_url}"
        browser_pref = str(params.get("browser") or "").strip().lower()
        opened = False
        if browser_pref in {"chrome", "google chrome"} and os.name == "nt":
            for chrome_path in (
                Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
                Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application" / "chrome.exe",
                Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            ):
                if chrome_path.is_file():
                    proc = subprocess.Popen([str(chrome_path), raw_url])
                    self._bring_to_foreground(proc.pid, "Chrome")
                    opened = True
                    break
        if not opened:
            opened = webbrowser.open(raw_url)
        return {"url": raw_url, "opened": bool(opened), "verified": bool(opened)}

    def _handle_browser_automate(self, params: dict[str, Any]) -> dict[str, Any]:
        op = str(params.get("operation") or params.get("op") or "").strip().lower()
        if op in {"search", "click", "fill", "upload", "extract", "screenshot", "workflow"} or (
            op in {"navigate", "new_tab"} and params.get("playwright")
        ):
            from .browser_agent import PlaywrightBrowserAgent

            async def _pw_run() -> dict[str, Any]:
                agent = PlaywrightBrowserAgent(
                    browser_channel=str(params.get("browser") or "chrome"),
                    headless=bool(params.get("headless", False)),
                )
                try:
                    if op == "workflow":
                        return await agent.run_workflow(list(params.get("steps") or []))
                    if op == "search":
                        return await agent.search(str(params.get("query") or ""))
                    if op == "navigate":
                        return await agent.navigate(str(params.get("url") or ""))
                    if op == "click":
                        return await agent.click(str(params.get("target") or params.get("selector") or ""))
                    if op == "fill":
                        return await agent.fill(str(params.get("selector") or ""), str(params.get("value") or ""))
                    if op == "upload":
                        return await agent.upload(str(params.get("selector") or ""), str(params.get("path") or ""))
                    if op == "new_tab":
                        return await agent.new_tab(str(params.get("url") or ""))
                    if op == "extract":
                        return await agent.extract_text()
                    if op == "screenshot":
                        return await agent.screenshot(params.get("path"))
                    raise ValueError(f"Unsupported Playwright op: {op}")
                finally:
                    await agent.close()

            return asyncio.run(_pw_run())

        from .input_controller import InputController, WindowsInputBackend

        op = str(params.get("operation") or params.get("op") or "").strip().lower()
        ctrl = InputController(WindowsInputBackend())
        hotkey_map = {
            "new_tab": "ctrl+t",
            "close_tab": "ctrl+w",
            "refresh": "ctrl+r",
            "back": "alt+left",
            "forward": "alt+right",
            "find": "ctrl+f",
            "address_bar": "ctrl+l",
            "history": "ctrl+h",
            "downloads": "ctrl+j",
        }
        if op == "navigate":
            url = str(params.get("url") or "").strip()
            if not url:
                raise ValueError("Missing 'url' for navigate operation.")
            ctrl.apply_event(InputEvent(event_type=InputEventType.HOTKEY, key="ctrl+l"))
            ctrl.apply_event(InputEvent(event_type=InputEventType.KEY_TEXT, text=url))
            ctrl.apply_event(InputEvent(event_type=InputEventType.KEY_PRESS, key="enter"))
            return {"operation": op, "url": url, "verified": True}
        if op in hotkey_map:
            ctrl.apply_event(InputEvent(event_type=InputEventType.HOTKEY, key=hotkey_map[op]))
            return {"operation": op, "hotkey": hotkey_map[op], "verified": True}
        raise ValueError(f"Unsupported browser operation: {op}")

    def _handle_clipboard_op(self, params: dict[str, Any]) -> dict[str, Any]:
        mode = str(params.get("mode") or params.get("op") or "get").strip().lower()
        if mode == "set":
            text = str(params.get("text") or "")
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $input"],
                input=text,
                text=True,
                capture_output=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {"mode": "set", "length": len(text), "verified": proc.returncode == 0}
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            text=True,
            capture_output=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {"mode": "get", "text": (proc.stdout or "")[:8192], "verified": proc.returncode == 0}

    def _handle_web_fetch(self, params: dict[str, Any]) -> dict[str, Any]:
        import html
        import re
        import ssl
        import urllib.request

        url = str(params.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            raise ValueError("URL must start with http:// or https://")
        ctx = ssl.create_default_context()
        try:
            import certifi

            ctx = ssl.create_default_context(cafile=certifi.where())
        except Exception:
            pass
        req = urllib.request.Request(url, headers={"User-Agent": "MH-Assistant/2.33"})
        with urllib.request.urlopen(req, timeout=12, context=ctx) as resp:
            raw = resp.read(262144).decode("utf-8", errors="replace")
        title_m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.IGNORECASE | re.DOTALL)
        title = html.unescape(title_m.group(1)).strip() if title_m else ""
        text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", html.unescape(text)).strip()[:4000]
        return {"url": url, "title": title, "text": text, "verified": True}

    def _handle_ai_tool_consult(self, params: dict[str, Any]) -> dict[str, Any]:
        from .ai_tools import AIToolsManager

        tool = str(params.get("tool") or "gemini").strip().lower()
        prompt = str(params.get("prompt") or "").strip()
        mgr = AIToolsManager()
        if not prompt:
            return mgr.open_in_browser(tool)
        return mgr.consult(tool, prompt, open_browser_fallback=bool(params.get("open_browser", True)))
