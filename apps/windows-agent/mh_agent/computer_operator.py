"""Phase 03 Full Computer Operation: File/Office/Media/Dev workflows, App Capability Map, Dialog Guard & Long-Op Runner."""

from __future__ import annotations

import asyncio
import csv
import os
import shutil
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from mh_protocol import ActionResult, ActionStatus, RiskLevel
from .apps_discovery import InstalledApp, discover_installed_apps
from .command_router import CommandRouter


_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff"}
_AUDIO_EXTS = {".mp3", ".wav", ".aac", ".flac", ".ogg", ".m4a"}
_VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm"}
_OFFICE_EXTS = {".csv", ".xlsx", ".xls", ".docx", ".doc", ".pptx", ".pdf", ".txt", ".md"}

_CAPABILITY_RULES: list[tuple[tuple[str, ...], str, list[str]]] = [
    (("chrome", "edge", "firefox", "brave", "opera"), "browser", ["open_url", "navigate", "forms", "downloads"]),
    (("excel", "word", "powerpoint", "libreoffice", "acrobat", "wps"), "office", ["read_doc", "csv_analyze", "export"]),
    (("vlc", "photoshop", "premiere", "after effects", "audacity", "gimp", "capcut"), "media", ["inspect", "organize", "gui_control"]),
    (("code", "pycharm", "git", "python", "node", "powershell", "terminal", "cmd"), "developer", ["read_write_code", "run_tests", "inspect_logs"]),
    (("notepad", "calculator", "explorer", "paint"), "windows_builtin", ["launch", "focus", "gui_input"]),
]


@dataclass(frozen=True)
class AppCapability:
    name: str
    category: str
    supported: bool
    capabilities: list[str]
    limitation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "category": self.category,
            "supported": self.supported,
            "capabilities": list(self.capabilities),
            "limitation": self.limitation,
        }


class AppCapabilityMapper:
    """Maps installed apps to supported automation capabilities and reports clear limitations."""

    def __init__(self, apps: list[InstalledApp] | None = None) -> None:
        self._apps = apps

    def _get_apps(self) -> list[InstalledApp]:
        if self._apps is None:
            self._apps = discover_installed_apps(limit=250)
        return self._apps

    def map_all(self) -> list[AppCapability]:
        return [self.classify_name(a.name) for a in self._get_apps()]

    def classify_name(self, app_name: str) -> AppCapability:
        low = (app_name or "").strip().lower()
        for keywords, category, caps in _CAPABILITY_RULES:
            if any(kw in low for kw in keywords):
                return AppCapability(
                    name=app_name,
                    category=category,
                    supported=True,
                    capabilities=caps,
                )
        return AppCapability(
            name=app_name,
            category="unsupported_custom",
            supported=False,
            capabilities=[],
            limitation=f"'{app_name}' has no dedicated connector; only generic launch/focus/GUI input is possible.",
        )

    def check_app(self, app_query: str) -> AppCapability:
        q = (app_query or "").strip().lower()
        for app in self._get_apps():
            if q in app.name.lower():
                return self.classify_name(app.name)
        return AppCapability(
            name=app_query,
            category="not_installed",
            supported=False,
            capabilities=[],
            limitation=f"Application '{app_query}' is not installed or not found in Windows app registry.",
        )


@dataclass(frozen=True)
class DialogDecision:
    detected: bool
    kind: str  # none | save_prompt | permission_prompt | unexpected_popup
    action: str  # continue | ask_user | safe_dismiss | halt
    message: str


class DialogGuard:
    """Detects save, open, overwrite, permission, crash, update, dependency & unknown dialogs."""

    _SAVE_KEYWORDS = ("save changes", "save as", "unsaved", "want to save", "do you want to save")
    _OPEN_KEYWORDS = ("open file", "select file", "choose file")
    _OVERWRITE_KEYWORDS = ("already exists", "overwrite", "replace existing")
    _PERM_KEYWORDS = ("permission", "administrator", "allow access", "user account control", "uac", "allow site")
    _CRASH_KEYWORDS = ("stopped working", "not responding", "crash", "fatal error", "unexpectedly quit")
    _DEP_KEYWORDS = ("missing dependency", "not installed", "dll was not found", "requires .net")
    _POPUP_KEYWORDS = ("update available", "subscribe", "cookie", "notification", "startup", "warning")

    def inspect_text(self, title: str, body_text: str = "") -> DialogDecision:
        combined = f"{title} {body_text}".lower()
        if any(k in combined for k in self._PERM_KEYWORDS):
            return DialogDecision(
                detected=True,
                kind="permission_prompt",
                action="ask_user",
                message=f"Permission/security prompt detected ('{title}'). Pausing for user approval.",
            )
        if any(k in combined for k in self._OVERWRITE_KEYWORDS):
            return DialogDecision(
                detected=True,
                kind="overwrite_confirmation",
                action="ask_user",
                message=f"Overwrite confirmation detected ('{title}'). User confirmation required.",
            )
        if any(k in combined for k in self._SAVE_KEYWORDS):
            return DialogDecision(
                detected=True,
                kind="save_prompt",
                action="ask_user",
                message=f"Save / unsaved work prompt detected ('{title}'). Confirm Save/Discard.",
            )
        if any(k in combined for k in self._OPEN_KEYWORDS):
            return DialogDecision(
                detected=True,
                kind="open_file_dialog",
                action="ask_user",
                message=f"File selection dialog detected ('{title}').",
            )
        if any(k in combined for k in self._CRASH_KEYWORDS):
            return DialogDecision(
                detected=True,
                kind="crash_dialog",
                action="halt",
                message=f"Application crash/hang dialog detected ('{title}').",
            )
        if any(k in combined for k in self._DEP_KEYWORDS):
            return DialogDecision(
                detected=True,
                kind="missing_dependency",
                action="halt",
                message=f"Missing dependency warning detected ('{title}').",
            )
        if any(k in combined for k in self._POPUP_KEYWORDS):
            return DialogDecision(
                detected=True,
                kind="unexpected_popup",
                action="safe_dismiss",
                message=f"Unexpected popup detected ('{title}'). Safe dismiss or report.",
            )
        if any(k in combined for k in ("popup", "dialog", "confirm", "prompt", "alert", "unknown", "retry", "abort", "allow", "deny")):
            return DialogDecision(
                detected=True,
                kind="unknown_dialog",
                action="ask_user",
                message=f"Unknown dialog/popup detected ('{title}'). Pausing to ask user.",
            )
        return DialogDecision(detected=False, kind="none", action="continue", message="")


@dataclass
class LongOperationState:
    op_id: str
    name: str
    status: str = "running"  # running | completed | cancelled | failed | timed_out
    progress: int = 0
    processed_items: list[str] = field(default_factory=list)
    total_items: int = 0
    error: str = ""


class LongOperationRunner:
    """Provides progress, timeout, cancellation, and checkpointed resume for batch operations."""

    def __init__(self) -> None:
        self.operations: dict[str, LongOperationState] = {}
        self._cancel_ids: set[str] = set()

    def cancel(self, op_id: str) -> bool:
        if op_id not in self.operations:
            return False
        self._cancel_ids.add(op_id)
        self.operations[op_id].status = "cancelled"
        return True

    async def run_batch(
        self,
        op_id: str,
        name: str,
        items: list[str],
        worker: Callable[[str], Awaitable[None]],
        *,
        timeout_sec: float = 30.0,
        on_progress: Callable[[int, str], None] | None = None,
    ) -> LongOperationState:
        state = self.operations.get(op_id) or LongOperationState(
            op_id=op_id, name=name, total_items=len(items)
        )
        state.status = "running"
        state.error = ""
        self.operations[op_id] = state
        done_set = set(state.processed_items)

        async def _loop() -> None:
            for idx, item in enumerate(items, 1):
                if op_id in self._cancel_ids:
                    state.status = "cancelled"
                    return
                if item in done_set:
                    continue
                await worker(item)
                state.processed_items.append(item)
                done_set.add(item)
                state.progress = int((len(state.processed_items) / max(1, len(items))) * 100)
                if on_progress:
                    on_progress(state.progress, item)

        try:
            await asyncio.wait_for(_loop(), timeout=timeout_sec)
            if state.status != "cancelled":
                state.status = "completed"
                state.progress = 100
        except asyncio.TimeoutError:
            state.status = "timed_out"
            state.error = f"Operation '{name}' timed out after {timeout_sec}s"
        except Exception as exc:  # noqa: BLE001
            state.status = "failed"
            state.error = str(exc)
        return state


class ComputerOperator:
    """Unified Phase 03 operator for Files, Office, Media, Developer, Dialogs, and App Capabilities."""

    def __init__(self, router: CommandRouter) -> None:
        self.router = router
        self.app_mapper = AppCapabilityMapper()
        self.dialog_guard = DialogGuard()
        self.long_runner = LongOperationRunner()

    # 1. File / Folder Operations (copy, archive, inspect, organize)
    def copy_file(self, src_raw: str, dst_raw: str) -> dict[str, Any]:
        src = self.router._resolve_user_path(src_raw)
        dst = self.router._resolve_user_path(dst_raw)
        if not src.exists():
            raise FileNotFoundError(f"Source not found: {src}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return {"source": str(src), "destination": str(dst), "bytes": dst.stat().st_size}

    def archive_folder_zip(self, folder_raw: str, zip_raw: str) -> dict[str, Any]:
        folder = self.router._resolve_user_path(folder_raw)
        zip_path = self.router._resolve_user_path(zip_raw)
        if not folder.is_dir():
            raise NotADirectoryError(f"Not a directory: {folder}")
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in folder.rglob("*"):
                if item.is_file():
                    zf.write(item, arcname=str(item.relative_to(folder)))
                    count += 1
        return {"zip_path": str(zip_path), "files_archived": count, "bytes": zip_path.stat().st_size}

    def inspect_path(self, path_raw: str) -> dict[str, Any]:
        p = self.router._resolve_user_path(path_raw)
        if not p.exists():
            raise FileNotFoundError(f"Path not found: {p}")
        if p.is_file():
            return {"type": "file", "path": str(p), "ext": p.suffix.lower(), "bytes": p.stat().st_size}
        files = [f for f in p.rglob("*") if f.is_file()]
        return {
            "type": "directory",
            "path": str(p),
            "file_count": len(files),
            "total_bytes": sum(f.stat().st_size for f in files),
        }

    # 2. Office Workflows (CSV/Excel analysis, DOCX inspection, Markdown->HTML/CSV conversion)
    def analyze_csv(self, csv_raw: str) -> dict[str, Any]:
        p = self.router._resolve_user_path(csv_raw)
        if not p.is_file():
            raise FileNotFoundError(f"CSV file not found: {p}")
        with p.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = list(csv.DictReader(fh))
        columns = list(reader[0].keys()) if reader else []
        numeric_totals: dict[str, float] = {}
        for col in columns:
            vals: list[float] = []
            for row in reader:
                try:
                    vals.append(float((row.get(col) or "").strip()))
                except ValueError:
                    continue
            if vals:
                numeric_totals[col] = round(sum(vals), 4)
        return {
            "path": str(p),
            "row_count": len(reader),
            "columns": columns,
            "numeric_totals": numeric_totals,
        }

    def inspect_docx_text(self, docx_raw: str) -> dict[str, Any]:
        p = self.router._resolve_user_path(docx_raw)
        if not p.is_file():
            raise FileNotFoundError(f"DOCX file not found: {p}")
        with zipfile.ZipFile(p, "r") as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        texts = [el.text for el in root.iter() if el.tag.endswith("}t") and el.text]
        joined = " ".join(texts)
        return {"path": str(p), "word_count": len(joined.split()), "preview": joined[:500]}

    # 3. Media Workflows (Inspect & organize image/audio/video files)
    def inspect_and_organize_media(
        self, folder_raw: str, *, organize: bool = False
    ) -> dict[str, Any]:
        folder = self.router._resolve_user_path(folder_raw)
        if not folder.is_dir():
            raise NotADirectoryError(f"Media folder not found: {folder}")
        counts = Counter({"images": 0, "audio": 0, "video": 0, "other": 0})
        moved: list[str] = []
        for item in list(folder.iterdir()):
            if not item.is_file():
                continue
            ext = item.suffix.lower()
            bucket = "other"
            if ext in _IMAGE_EXTS:
                bucket = "images"
            elif ext in _AUDIO_EXTS:
                bucket = "audio"
            elif ext in _VIDEO_EXTS:
                bucket = "video"
            counts[bucket] += 1
            if organize and bucket != "other":
                target_dir = folder / bucket
                target_dir.mkdir(exist_ok=True)
                dest = target_dir / item.name
                shutil.move(str(item), str(dest))
                moved.append(str(dest))
        return {"folder": str(folder), "counts": dict(counts), "moved": moved}

    # 4. Developer Workflows (project summary, test runner, log tail)
    def summarize_project(self, root_raw: str) -> dict[str, Any]:
        root = self.router._resolve_user_path(root_raw)
        if not root.is_dir():
            raise NotADirectoryError(f"Project folder not found: {root}")
        ext_counts: Counter[str] = Counter()
        for f in root.rglob("*"):
            if f.is_file() and ".git" not in f.parts and "__pycache__" not in f.parts:
                ext_counts[f.suffix.lower() or "<no_ext>"] += 1
        return {
            "root": str(root),
            "total_files": sum(ext_counts.values()),
            "top_extensions": ext_counts.most_common(10),
        }

    def tail_log(self, log_raw: str, lines: int = 30) -> dict[str, Any]:
        p = self.router._resolve_user_path(log_raw)
        if not p.is_file():
            raise FileNotFoundError(f"Log file not found: {p}")
        all_lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        tail = all_lines[-max(1, lines):]
        errors = [ln for ln in tail if any(w in ln.lower() for w in ("error", "exception", "traceback", "failed"))]
        return {"path": str(p), "lines": tail, "error_lines": errors}

    def run_python_tests(self, project_raw: str, test_target: str = "") -> dict[str, Any]:
        root = self.router._resolve_user_path(project_raw)
        if not root.is_dir():
            raise NotADirectoryError(f"Project folder not found: {root}")
        cmd = [os.environ.get("PYTHON_EXECUTABLE", "") or shutil.which("python") or "python", "-m", "pytest", "-q"]
        if test_target:
            target_path = self.router._resolve_user_path(test_target)
            cmd.append(str(target_path))
        proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, timeout=60)
        return {
            "returncode": proc.returncode,
            "passed": proc.returncode == 0,
            "stdout": proc.stdout[-1500:],
            "stderr": proc.stderr[-1000:],
        }

    async def execute_with_observation(
        self,
        action: str,
        params: dict[str, Any],
        *,
        expected_window: str = "",
        verify_path: str = "",
        source: str = "computer_operator",
    ) -> dict[str, Any]:
        """Run Understand -> Prepare -> Execute -> Observe -> Verify -> Recover -> Complete."""
        from mh_protocol import ActionRequest, ActionStatus

        method_info = ExecutionMethodSelector.select_method(action)
        req = ActionRequest(request_id=f"co-{uuid.uuid4().hex[:8]}", action=action, params=params, approved=True)
        res = await self.router.execute(req)
        obs = observe_after_action(action, target=expected_window or str(params.get("app") or params.get("path") or ""))

        verified = res.status == ActionStatus.COMPLETED
        recovery_note = ""
        if verified and verify_path:
            p = self.router._resolve_user_path(verify_path)
            if not p.exists():
                verified = False
                recovery_note = f"Expected output missing after action: {p}"
        if verified and expected_window and obs.get("active_window"):
            if expected_window.lower() not in str(obs["active_window"]).lower():
                try:
                    await self.router.execute(
                        ActionRequest(
                            request_id=f"co-rec-{uuid.uuid4().hex[:6]}",
                            action="focus_window",
                            params={"title": expected_window},
                            approved=True,
                        )
                    )
                    obs = observe_after_action(action, target=expected_window)
                    recovery_note = f"Re-focused expected window '{expected_window}'"
                except Exception as exc:  # noqa: BLE001
                    verified = False
                    recovery_note = f"Window focus mismatch: {exc}"

        return {
            "action": action,
            "method": method_info["method"],
            "status": "verified" if verified else "failed",
            "verified": verified,
            "data": res.data,
            "error": res.error or recovery_note,
            "observation": obs,
            "recovery_note": recovery_note,
        }


class ExecutionMethodSelector:
    """Selects the most reliable execution method for a given computer operation."""

    _METHOD_TABLE: dict[str, tuple[str, str, str]] = {
        "create_folder": ("direct_filesystem", "powershell_mkdir", "OS filesystem API is atomic and fastest"),
        "file_write": ("direct_filesystem", "ui_save_dialog", "Direct file write avoids dialog focus races"),
        "file_read": ("direct_filesystem", "ocr_read", "Direct read preserves exact bytes/UTF-8"),
        "create_xlsx": ("openpyxl", "excel_com_or_ui", "openpyxl writes real OOXML workbooks & formulas"),
        "create_docx": ("python_docx", "word_com_or_ui", "python-docx creates real Word tables & paragraphs"),
        "create_pdf": ("reportlab_pypdf", "print_to_pdf", "ReportLab + pypdf ensures verifiable text & tables"),
        "launch_app": ("win32_process_control", "start_menu_shell", "Direct process launch + foreground verification"),
        "focus_window": ("win32_window_api", "alt_tab_ui", "SetForegroundWindow/ShowWindow API"),
        "gui_input": ("ui_automation", "win32_mouse_keyboard", "UIA preferred over raw coordinates"),
        "browser_open": ("browser_process_or_playwright", "default_shell_open", "Visible browser launch + URL verification"),
        "browser_automate": ("playwright_dom", "ui_automation", "DOM selectors adapt better than fixed coordinates"),
        "windows_settings": ("win_settings_uri_or_uia", "control_panel", "ms-settings URI + UIA verification"),
    }

    @classmethod
    def select_method(cls, task_kind: str, *, require_visible: bool = False) -> dict[str, Any]:
        key = (task_kind or "").strip().lower()
        method, fallback, reason = cls._METHOD_TABLE.get(
            key, ("local_action_router", "ui_automation", "Standard allowlisted router dispatch")
        )
        if require_visible and method in {"openpyxl", "python_docx"}:
            return {"task_kind": key, "method": method, "fallback": fallback, "visible_post_open": True, "reason": reason}
        return {"task_kind": key, "method": method, "fallback": fallback, "visible_post_open": False, "reason": reason}


def register_phase3_skills(skills_registry: Any, operator: ComputerOperator) -> None:
    """Register reusable Phase 03 connector skills into Phase 02 SkillRegistry."""

    async def _skill_file_archive(params: dict[str, Any], _eng: Any) -> ActionResult:
        out = operator.archive_folder_zip(str(params["folder"]), str(params["zip_path"]))
        return ActionResult(request_id=f"p3-{uuid.uuid4().hex[:8]}", action="run_skill", status=ActionStatus.COMPLETED, data=out)

    async def _skill_csv_analyze(params: dict[str, Any], _eng: Any) -> ActionResult:
        out = operator.analyze_csv(str(params["path"]))
        return ActionResult(request_id=f"p3-{uuid.uuid4().hex[:8]}", action="run_skill", status=ActionStatus.COMPLETED, data=out)

    async def _skill_media_organize(params: dict[str, Any], _eng: Any) -> ActionResult:
        out = operator.inspect_and_organize_media(str(params["folder"]), organize=bool(params.get("organize", False)))
        return ActionResult(request_id=f"p3-{uuid.uuid4().hex[:8]}", action="run_skill", status=ActionStatus.COMPLETED, data=out)

    async def _skill_dev_summary(params: dict[str, Any], _eng: Any) -> ActionResult:
        out = operator.summarize_project(str(params["folder"]))
        return ActionResult(request_id=f"p3-{uuid.uuid4().hex[:8]}", action="run_skill", status=ActionStatus.COMPLETED, data=out)

    async def _skill_app_capability(params: dict[str, Any], _eng: Any) -> ActionResult:
        cap = operator.app_mapper.check_app(str(params["app"]))
        return ActionResult(request_id=f"p3-{uuid.uuid4().hex[:8]}", action="run_skill", status=ActionStatus.COMPLETED, data=cap.to_dict())

    skills_registry.register("archive_folder_zip", _skill_file_archive)
    skills_registry.register("analyze_csv", _skill_csv_analyze)
    skills_registry.register("organize_media", _skill_media_organize)
    skills_registry.register("summarize_project", _skill_dev_summary)
    skills_registry.register("check_app_capability", _skill_app_capability)

    from .office_pdf import create_docx, create_pdf_from_text, create_pptx, create_xlsx, inspect_pdf

    async def _skill_create_docx(params: dict[str, Any], _eng: Any) -> ActionResult:
        p = operator.router._resolve_user_path(str(params["path"]))
        out = create_docx(
            p,
            title=str(params.get("title") or p.stem),
            paragraphs=list(params.get("paragraphs") or []),
            heading_bold=bool(params.get("heading_bold", True)),
            table_rows=params.get("table_rows"),
            require_table=bool(params.get("require_table", False)),
        )
        ok = bool(out.get("verified", True))
        return ActionResult(
            request_id=f"p3-{uuid.uuid4().hex[:8]}",
            action="run_skill",
            status=ActionStatus.COMPLETED if ok else ActionStatus.FAILED,
            data=out,
            error="" if ok else str(out.get("error") or "DOCX verification failed"),
        )

    async def _skill_create_xlsx(params: dict[str, Any], _eng: Any) -> ActionResult:
        p = operator.router._resolve_user_path(str(params["path"]))
        out = create_xlsx(p, sheet_name=str(params.get("sheet_name") or "Sheet1"), rows=params.get("rows"))
        ok = bool(out.get("verified", True))
        return ActionResult(
            request_id=f"p3-{uuid.uuid4().hex[:8]}",
            action="run_skill",
            status=ActionStatus.COMPLETED if ok else ActionStatus.FAILED,
            data=out,
            error="" if ok else str(out.get("error") or "XLSX verification failed"),
        )

    async def _skill_create_pptx(params: dict[str, Any], _eng: Any) -> ActionResult:
        p = operator.router._resolve_user_path(str(params["path"]))
        out = create_pptx(p, slides=params.get("slides"))
        ok = bool(out.get("verified", True))
        return ActionResult(
            request_id=f"p3-{uuid.uuid4().hex[:8]}",
            action="run_skill",
            status=ActionStatus.COMPLETED if ok else ActionStatus.FAILED,
            data=out,
            error="" if ok else str(out.get("error") or "PPTX verification failed"),
        )

    async def _skill_create_pdf(params: dict[str, Any], _eng: Any) -> ActionResult:
        p = operator.router._resolve_user_path(str(params["path"]))
        out = create_pdf_from_text(
            p,
            title=str(params.get("title") or p.stem),
            lines=list(params.get("lines") or []),
            table_rows=params.get("table_rows"),
            require_table=bool(params.get("require_table", False)),
        )
        ok = bool(out.get("verified", True))
        return ActionResult(
            request_id=f"p3-{uuid.uuid4().hex[:8]}",
            action="run_skill",
            status=ActionStatus.COMPLETED if ok else ActionStatus.FAILED,
            data=out,
            error="" if ok else str(out.get("error") or "PDF verification failed"),
        )

    async def _skill_inspect_pdf(params: dict[str, Any], _eng: Any) -> ActionResult:
        p = operator.router._resolve_user_path(str(params["path"]))
        out = inspect_pdf(p)
        return ActionResult(request_id=f"p3-{uuid.uuid4().hex[:8]}", action="run_skill", status=ActionStatus.COMPLETED, data=out)

    async def _skill_run_project_tests(params: dict[str, Any], _eng: Any) -> ActionResult:
        out = operator.run_python_tests(str(params["path"]), test_target=str(params.get("test_target") or ""))
        return ActionResult(request_id=f"p3-{uuid.uuid4().hex[:8]}", action="run_skill", status=ActionStatus.COMPLETED, data=out)

    skills_registry.register("create_docx", _skill_create_docx)
    skills_registry.register("create_xlsx", _skill_create_xlsx)
    skills_registry.register("create_pptx", _skill_create_pptx)
    skills_registry.register("create_pdf", _skill_create_pdf)
    skills_registry.register("inspect_pdf", _skill_inspect_pdf)
    skills_registry.register("read_pdf", _skill_inspect_pdf)
    skills_registry.register("run_project_tests", _skill_run_project_tests)


def observe_after_action(action: str, *, target: str = "") -> dict[str, Any]:
    """Observe active foreground UI/window state, responsiveness, and popup dialogs after an action."""
    obs: dict[str, Any] = {
        "action": action,
        "target": target,
        "observed": False,
        "active_window": "",
        "elements_count": 0,
        "responding": True,
        "dialog_detected": False,
        "dialog_safe_auto": True,
        "dialog_reason": "",
    }
    try:
        import ctypes

        if os.name == "nt":
            u32 = ctypes.windll.user32
            hwnd = u32.GetForegroundWindow()
            if hwnd:
                length = u32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    u32.GetWindowTextW(hwnd, buf, length + 1)
                    obs["active_window"] = buf.value.strip()
                obs["responding"] = not bool(u32.IsHungAppWindow(hwnd))
    except Exception:
        pass
    try:
        from .ui_automation import inspect_foreground_ui

        ui = inspect_foreground_ui(max_elements=25)
        if isinstance(ui, dict):
            if not obs["active_window"]:
                obs["active_window"] = str(ui.get("window_title") or ui.get("title") or "")
            obs["elements_count"] = len(ui.get("elements") or [])
            obs["observed"] = bool(obs["active_window"] or obs["elements_count"] > 0)
    except Exception:
        pass
    if obs["active_window"]:
        obs["observed"] = True
        dec = DialogGuard().inspect_text(obs["active_window"])
        if dec.detected:
            obs["dialog_detected"] = True
            obs["dialog_safe_auto"] = dec.action != "ask_user"
            obs["dialog_reason"] = dec.message
    return obs
