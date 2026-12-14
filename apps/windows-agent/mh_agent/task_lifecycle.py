"""Phase 3 Live Task Progress, Structured Result Artifacts, Authenticated View Actions & Correction System."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mh_protocol import AccessMode
from .command_router import CommandRouter
from .office_pdf import create_docx, read_docx


@dataclass
class ViewActionItem:
    action_type: str  # view_file | open_folder | open_app | view_project | open_export | view_result
    label: str
    target: str
    enabled: bool = True


@dataclass
class StructuredTaskResult:
    task_id: str
    command: str
    status: str = "pending"  # pending | running | completed | verified | failed | waiting_for_user | cancelled
    summary: str = ""
    planned_steps: list[str] = field(default_factory=list)
    completed_steps: list[str] = field(default_factory=list)
    current_step: str = ""
    pending_steps: list[str] = field(default_factory=list)
    files_created: list[str] = field(default_factory=list)
    files_modified: list[str] = field(default_factory=list)
    apps_opened: list[str] = field(default_factory=list)
    output_locations: list[str] = field(default_factory=list)
    verification_results: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    view_actions: list[ViewActionItem] = field(default_factory=list)
    correction_history: list[dict[str, Any]] = field(default_factory=list)
    updated_at: float = field(default_factory=time.time)

    def rebuild_view_actions(self) -> None:
        actions: list[ViewActionItem] = []
        seen_folders: set[str] = set()
        for fpath in [*self.files_created, *self.files_modified]:
            p = Path(fpath)
            exists = p.exists()
            actions.append(
                ViewActionItem(
                    action_type="view_file",
                    label=f"View File ({p.name})",
                    target=str(p),
                    enabled=exists,
                )
            )
            parent = str(p.parent)
            if parent not in seen_folders:
                seen_folders.add(parent)
                actions.append(
                    ViewActionItem(
                        action_type="open_folder",
                        label=f"Open Folder ({p.parent.name or parent})",
                        target=parent,
                        enabled=Path(parent).is_dir(),
                    )
                )
        for loc in self.output_locations:
            p = Path(loc)
            if p.is_dir() and str(p) not in seen_folders:
                seen_folders.add(str(p))
                actions.append(
                    ViewActionItem(
                        action_type="open_folder",
                        label=f"Open Folder ({p.name or loc})",
                        target=str(p),
                        enabled=True,
                    )
                )
        for app in self.apps_opened:
            actions.append(
                ViewActionItem(
                    action_type="open_app",
                    label=f"Open {app}",
                    target=app,
                    enabled=True,
                )
            )
        self.view_actions = actions

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "command": self.command,
            "status": self.status,
            "summary": self.summary,
            "planned_steps": list(self.planned_steps),
            "completed_steps": list(self.completed_steps),
            "current_step": self.current_step,
            "pending_steps": list(self.pending_steps),
            "files_created": list(self.files_created),
            "files_modified": list(self.files_modified),
            "apps_opened": list(self.apps_opened),
            "output_locations": list(self.output_locations),
            "verification_results": dict(self.verification_results),
            "warnings": list(self.warnings),
            "view_actions": [
                {
                    "action_type": v.action_type,
                    "label": v.label,
                    "target": v.target,
                    "enabled": v.enabled,
                }
                for v in self.view_actions
            ],
            "correction_history": list(self.correction_history),
            "updated_at": self.updated_at,
        }


class ViewActionHandler:
    """Authenticated handler that validates path/AccessMode and opens real outputs on PC."""

    @staticmethod
    def execute_view(
        action_type: str,
        target: str,
        router: CommandRouter,
        *,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if router.access_mode == AccessMode.OBSERVER:
            raise PermissionError("Observer mode does not allow opening files or folders.")

        if action_type == "open_app":
            if not dry_run and os.name == "nt":
                subprocess.Popen([target], shell=False)
            return {"opened": True, "action_type": action_type, "target": target}

        resolved = router._resolve_user_path(target)
        if not resolved.exists():
            raise FileNotFoundError(f"Output is unavailable or has moved: {resolved}")

        if not dry_run and os.name == "nt":
            if action_type == "open_folder":
                subprocess.Popen(["explorer", str(resolved)], shell=False)
            else:
                os.startfile(str(resolved))  # type: ignore[attr-defined]
        return {"opened": True, "action_type": action_type, "target": str(resolved)}


class CorrectionEngine:
    """Applies targeted modifications to completed task outputs while preserving context & backups."""

    def __init__(self, router: CommandRouter, memory_engine: Any = None) -> None:
        self.router = router
        self.memory_engine = memory_engine
        self.records: dict[str, StructuredTaskResult] = {}

    def register_task(self, result: StructuredTaskResult) -> None:
        result.rebuild_view_actions()
        self.records[result.task_id] = result

    def apply_correction(
        self,
        task_id: str,
        *,
        correction_request: str,
        new_name: str = "",
        new_content: str = "",
        heading_bold: bool = True,
    ) -> StructuredTaskResult:
        rec = self.records.get(task_id)
        if rec is None:
            raise KeyError(f"Original task '{task_id}' not found for correction.")

        prev_snapshot = rec.to_dict()
        target_files = list(rec.files_created) or list(rec.files_modified)
        if not target_files:
            raise ValueError("Original task has no editable file output to correct.")

        orig_path = self.router._resolve_user_path(target_files[0])
        if not orig_path.exists():
            raise FileNotFoundError(f"Original output file missing: {orig_path}")

        # Backup before modifying
        backup_dir = orig_path.parent / ".mh_backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(orig_path, backup_dir / f"{orig_path.name}.{int(time.time())}.bak")

        updated_path = orig_path
        if new_name:
            clean_name = new_name.strip()
            if not Path(clean_name).suffix and orig_path.suffix:
                clean_name = f"{clean_name}{orig_path.suffix}"
            candidate = self.router._is_approved_path(str(orig_path.parent / clean_name))
            if candidate.exists() and candidate != orig_path:
                shutil.copy2(candidate, backup_dir / f"{candidate.name}.{int(time.time())}.bak")
                orig_path.replace(candidate)
            else:
                orig_path.rename(candidate)
            updated_path = candidate

        if new_content or updated_path.suffix.lower() == ".docx":
            if updated_path.suffix.lower() == ".docx":
                existing = read_docx(updated_path)["text"]
                body = new_content or existing
                create_docx(updated_path, title=updated_path.stem, paragraphs=[body], heading_bold=heading_bold)
            elif new_content:
                updated_path.write_text(new_content, encoding="utf-8")

        verified_exists = updated_path.exists()
        rec.files_created = [str(updated_path) if p == str(orig_path) else p for p in rec.files_created]
        if str(updated_path) not in rec.files_modified:
            rec.files_modified.append(str(updated_path))
        rec.verification_results["correction_verified"] = verified_exists
        rec.status = "verified" if verified_exists else "failed"
        rec.summary = f"Updated '{updated_path.name}' per correction: {correction_request}"
        rec.updated_at = time.time()
        rec.rebuild_view_actions()
        rec.correction_history.append(
            {
                "correction_id": f"corr-{uuid.uuid4().hex[:8]}",
                "original_task_id": task_id,
                "correction_request": correction_request,
                "changed_files": [str(updated_path)],
                "previous_files": prev_snapshot["files_created"],
                "verified": verified_exists,
                "timestamp": time.time(),
            }
        )
        if self.memory_engine is not None and getattr(self.memory_engine, "enabled", False) and verified_exists:
            self.memory_engine.record_correction(
                rec.command,
                correction_request,
                changed_files=[str(updated_path)],
            )
        return rec


def verify_task_completion(
    expected_folders: list[str] | None = None,
    expected_files: list[str] | None = None,
    expected_contents: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Verify all expected folders, files, and optional content substrings actually exist on disk."""
    missing_folders: list[str] = []
    missing_files: list[str] = []
    content_mismatches: list[str] = []
    verified_files: list[str] = []

    for folder in expected_folders or []:
        p = Path(folder)
        if not p.exists() or not p.is_dir():
            missing_folders.append(str(p))

    for fpath in expected_files or []:
        p = Path(fpath)
        if not p.exists() or not p.is_file():
            missing_files.append(str(p))
        else:
            verified_files.append(str(p))

    for fpath, expected_sub in (expected_contents or {}).items():
        p = Path(fpath)
        if not p.exists() or not p.is_file():
            if str(p) not in missing_files:
                missing_files.append(str(p))
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
            if expected_sub and expected_sub not in text:
                content_mismatches.append(str(p))
        except OSError:
            content_mismatches.append(str(p))

    has_missing = bool(missing_folders or missing_files or content_mismatches)
    if not has_missing:
        status = "verified"
    elif verified_files or (expected_folders and len(missing_folders) < len(expected_folders)):
        status = "partial"
    else:
        status = "failed"
    return {
        "verified": not has_missing,
        "status": status,
        "missing_folders": missing_folders,
        "missing_files": missing_files,
        "content_mismatches": content_mismatches,
        "verified_files": verified_files,
    }
