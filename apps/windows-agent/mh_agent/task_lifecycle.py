"""Phase 3 Live Task Progress, Structured Result Artifacts, Authenticated View Actions & Correction System."""

from __future__ import annotations

import os
import re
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


def extract_goal_requirements(goal: str) -> dict[str, Any]:
    """Extract requested folders (including nested subfolders), exact file parent paths, and quoted contents from a goal."""
    raw = (goal or "").strip()
    if not raw:
        return {"folders": [], "files": [], "contents": {}}

    clean_lines: list[str] = []
    for ln in raw.splitlines():
        s_ln = ln.strip()
        low_ln = s_ln.lower()
        if not s_ln:
            continue
        if any(
            meta in low_ln
            for meta in (
                "task details mein",
                "view actions",
                "open action dikhao",
                "completed mat dikhana",
                "save hona chahiye",
            )
        ):
            continue
        clean_lines.append(s_ln)
    cleaned = ("\n".join(clean_lines) or raw).replace("`", "").replace("**", "")
    from .language_translator import fix_typos_preserving_entities, _DEVANAGARI_PHRASES, _mask_protected_spans, _unmask_spans

    cleaned, _ = fix_typos_preserving_entities(cleaned)
    if re.search(r"[\u0900-\u097F]", cleaned):
        _m, _tok = _mask_protected_spans(cleaned)
        for _hi, _en in _DEVANAGARI_PHRASES:
            _m = _m.replace(_hi, f" {_en} ")
        cleaned = _unmask_spans(re.sub(r"[ \t]{2,}", " ", _m).strip(), _tok)
    # Split on sentence boundaries (period followed by whitespace/end) or newlines, preserving filenames like Test.txt
    clauses = [c.strip() for c in re.split(r"(?:\.(?=\s|$)|।|\r?\n)+", cleaned) if c.strip()]

    base_dir = "Desktop"
    if re.search(r"\bdownloads\s+(?:par|mein|folder)\b", cleaned, flags=re.IGNORECASE):
        base_dir = "Downloads"
    elif re.search(r"\bdocuments\s+(?:par|mein)\b", cleaned, flags=re.IGNORECASE):
        base_dir = "Documents"

    stop_names = {
        "a", "an", "ek", "new", "the", "create", "make", "banao", "banaye", "naam", "ka",
        "ke", "ki", "isko", "iske", "uske", "us", "uss", "is", "iss", "this", "that", "it",
        "their", "its", "these", "those", "specified",
        "andar", "mein", "me", "par", "on", "in",
        "desktop", "folder", "subfolder", "folders", "subfolders", "named", "main",
        "requested", "existing", "correct", "extra", "extras", "unnecessary",
        "actual", "target", "same", "given", "mentioned", "previous", "parent",
        "root", "nested", "structure", "empty", "sirf", "only", "koi", "ye",
        "aur", "and", "or", "ya", "to", "file", "files", "karna", "karo", "banane",
    }
    folders: list[str] = []
    folder_map: dict[str, str] = {}
    root_folder: str | None = None
    last_folder: str | None = None
    section_folder: str | None = None
    in_tree_block = False
    files: list[str] = []
    contents: dict[str, str] = {}
    open_apps: list[dict[str, str]] = []

    # Pre-scan multiline exact content blocks on raw text (preserving blank lines) before stripping blank lines
    raw_for_ml = raw.replace("`", "").replace("**", "")
    expects_exact_content = bool(
        re.search(
            r"(?:exactly\s+ye\s+(?:\d+\s+)?(?:lines?|text|content)|write\s+exactly\s+this|neeche\s+diya\s+gaya\s+(?:text|content)\s+exactly|is\s+(?:text|content)\s+ko\s+file\s+mein)",
            raw_for_ml,
            flags=re.IGNORECASE,
        )
    )
    multiline_contents: list[str] = []
    for m_ml in re.finditer(
        r"(?:(?:file\s+mein|in\s+file|file\s+in)\s+)?(?:"
        r"exactly\s+ye\s+(?:\d+\s+)?(?:lines?|text|content)\s+(?:likho|likhna|write|save\s+karo)"
        r"|ye\s+(?:\d+\s+)?(?:lines?|text|content)\s+(?:likho|likhna|write|save\s+karo)"
        r"|exact\s+(?:text|content)\s+(?:likho|likhna|write)"
        r"|write\s+(?:this\s+)?exact(?:ly)?\s+(?:this\s+)?(?:text|content)"
        r"|is\s+(?:text|content)\s+ko\s+file\s+mein\s+(?:save\s+karo|likho|likhna)"
        r"|neeche\s+diya\s+gaya\s+(?:text|content)\s+exactly\s+(?:likhna|likho)"
        r"|(?:exactly\s+)?(?:this\s+)?(?:text|content)\s+write"
        r"|(?:text|content)\s+likho"
        r")\s*:\s*\r?\n+(.+?)(?=\r?\n\s*(?:\r?\n\s*)?(?:Important\s*:|Ab\s*:|Now\s*:|\d+\.\s|\bNotepad\b|\bVerify\b|\bConfirm\b|\bKoi\s+extra\b|\bTask\s+complete\b)|$)",
        raw_for_ml,
        flags=re.IGNORECASE | re.DOTALL,
    ):
        blk = m_ml.group(1).strip("\r\n")
        if blk and not (blk.startswith('"') and blk.endswith('"')):
            multiline_contents.append(blk)

    for clause in clauses:
        quoted = [q1 or q2 for q1, q2 in re.findall(r'"([^"]+)"|\'([^\']+)\'', clause) if (q1 or q2)]
        clause_unquoted = re.sub(r'"[^"]*"|\'[^\']*\'', " ", clause)
        low_c = clause_unquoted.lower()

        # Support "New Desktop Folder: MH_Multiformat_Test_3" and "project on my Desktop inside MH_Phase_0_7_Extreme_Exam"
        m_df = re.search(
            r"\b(?:New\s+)?Desktop\s+Folder\s*:\s*([A-Za-z0-9_.-]+)\b",
            clause_unquoted,
            flags=re.IGNORECASE,
        ) or re.search(
            r"\b(?:on\s+(?:my\s+)?Desktop|Desktop\s+par)\s+(?:inside|in|named)\s+([A-Za-z0-9_.-]+)\b",
            clause_unquoted,
            flags=re.IGNORECASE,
        )
        if m_df:
            fn = m_df.group(1).strip()
            if fn.lower() not in stop_names:
                rel = f"{base_dir}/{fn}"
                if rel not in folders:
                    folders.append(rel)
                folder_map[fn.lower()] = rel
                if root_folder is None:
                    root_folder = rel
                last_folder = rel

        # Support tree-style folder blocks: "Create this exact folder structure on Desktop:" followed by "Root/" and "- Sub/"
        if "folder structure" in low_c and any(v in low_c for v in ("create", "make", "banao")):
            in_tree_block = True
            continue
        m_tree = re.match(r"^\s*(?:[-*]\s*)?([A-Za-z0-9_.-]+)/\s*$", clause_unquoted)
        if m_tree and (in_tree_block or root_folder is not None):
            fn = m_tree.group(1).strip()
            if fn.lower() not in stop_names:
                if root_folder is None or fn.lower() == Path(root_folder).name.lower():
                    rel = f"{base_dir}/{fn}"
                    if rel not in folders:
                        folders.append(rel)
                    folder_map[fn.lower()] = rel
                    root_folder = rel
                    last_folder = rel
                else:
                    rel = f"{root_folder}/{fn}"
                    if rel not in folders:
                        folders.append(rel)
                    folder_map[fn.lower()] = rel
                    last_folder = rel
            continue
        if in_tree_block and not m_tree:
            in_tree_block = False
        # Track section headers referencing a known folder, e.g. "1. Excel — Data folder"
        m_sec = re.search(r"\b([A-Za-z0-9_.-]+)\s+folder\b", clause_unquoted, flags=re.IGNORECASE)
        if m_sec and m_sec.group(1).strip().lower() in folder_map and not any(v in low_c for v in ("create", "make", "banao", "banaye")):
            section_folder = folder_map[m_sec.group(1).strip().lower()]

        is_negative_clause = any(
            neg in low_c
            for neg in ("nahi banana", "nahi banao", "mat banana", "mat banao", "do not create", "don't create", "no extra")
        )
        has_folder_verb = any(v in low_c for v in ("create", "make", "banao", "banaye", "naam ka"))
        clause_files = re.findall(
            r"\b((?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_-]+\.(?:txt|md|json|csv|py|log|docx|xlsx|pptx|pdf))\b",
            clause_unquoted,
        )
        is_file_location_clause = (
            bool(clause_files)
            and bool(re.search(r"\b(?:sub)?folder\s+(?:mein|me|in|ke\s+andar)\b", low_c))
            and not re.search(
                r"\b(?:sub)?folders?\s+(?:banao|create|make|named)\b|\bnaam\s+k[ae]\s+(?:\d+\s+)?(?:sub)?folders?\b",
                low_c,
            )
        )
        is_folder_clause = (
            ("folder" in low_c or "subfolder" in low_c)
            and has_folder_verb
            and not is_negative_clause
            and not is_file_location_clause
            and "folder structure" not in low_c
        )
        if is_folder_clause:
            is_nested = any(k in low_c for k in ("iske andar", "uske andar", "inside ", "ke andar", "subfolder"))
            parent = None
            m_par = (
                re.search(r"\b([A-Za-z0-9_.-]+)\s+(?:sub)?folder\s+(?:ke\s+andar|inside|in)\b", clause_unquoted, flags=re.IGNORECASE)
                or re.search(r"\b(?:inside|in)\s+([A-Za-z0-9_.-]+)\b", clause_unquoted, flags=re.IGNORECASE)
                or re.search(r"\b([A-Za-z0-9_.-]+)\s+ke\s+andar\b", clause_unquoted, flags=re.IGNORECASE)
            )
            if m_par:
                par_tok = m_par.group(1).strip()
                par_low = par_tok.lower()
                if par_low in folder_map:
                    parent = folder_map[par_low]
                elif par_low in {"iske", "uske", "us", "is", "main", "it", "this", "that"}:
                    parent = last_folder or root_folder
                elif par_low not in stop_names:
                    parent = f"{base_dir}/{par_tok}"
                    if parent not in folders:
                        folders.append(parent)
                    folder_map[par_low] = parent
                    if root_folder is None:
                        root_folder = parent
                    last_folder = parent
            elif is_nested:
                parent = last_folder or root_folder

            # Extract single or comma/aur-separated folder names (ONLY from unquoted text)
            extracted_names: list[str] = []
            m_multi = (
                re.search(
                    r"(?:sub)?folders?\s*(?:banao|create|make)?\s*[:\-]\s*([A-Za-z0-9_.-]+(?:\s*(?:,|aur|and)\s*[A-Za-z0-9_.-]+)*)",
                    clause_unquoted,
                    flags=re.IGNORECASE,
                )
                or re.search(
                    r"(?:ke\s+andar|inside|create|make)\s+([A-Za-z0-9_.-]+(?:\s*(?:,|aur|and)\s*[A-Za-z0-9_.-]+)+)\s+(?:naam\s+ke\s+)?(?:\d+\s+)?(?:sub)?folders?\b",
                    clause_unquoted,
                    flags=re.IGNORECASE,
                )
            )
            if m_multi:
                raw_list = re.split(r"\s*(?:,|aur|and)\s*", m_multi.group(1), flags=re.IGNORECASE)
                extracted_names = [n.strip() for n in raw_list if n.strip() and n.strip().lower() not in stop_names]
            if not extracted_names:
                for pat in (
                    r"\b([A-Za-z0-9_.-]+)\s+naam\s+ka\s+(?:sub)?folder\b",
                    r"\b(?:sub)?folder\s+named\s+([A-Za-z0-9_.-]+)\b",
                    r"\b([A-Za-z0-9_.-]+)\s+(?:sub)?folder\b",
                    r"\b(?:sub)?folder\s+([A-Za-z0-9_.-]+)\b",
                ):
                    for m_single in re.finditer(pat, clause_unquoted, flags=re.IGNORECASE):
                        cand = m_single.group(1).strip()
                        if cand.lower() not in stop_names:
                            extracted_names = [cand]
                            break
                    if extracted_names:
                        break

            for fn in extracted_names:
                rel = f"{parent}/{fn}" if parent else f"{base_dir}/{fn}"
                if rel not in folders:
                    folders.append(rel)
                folder_map[fn.lower()] = rel
                if root_folder is None:
                    root_folder = rel
                last_folder = rel

        clause_files = re.findall(
            r"\b((?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_-]+\.(?:txt|md|json|csv|py|log|docx|xlsx|pptx|pdf))\b",
            clause_unquoted,
        )
        has_write_intent = any(
            v in low_c for v in ("create", "make", "banao", "write", "likho", "generate", "save", "export", "add")
        ) or any(
            v in re.sub(r'"[^"]*"|\'[^\']*\'', " ", cleaned).lower()
            for v in ("create", "make", "banao", "write", "likho", "generate", "save", "export")
        )
        if clause_files and has_write_intent:
            file_parent = section_folder or last_folder or root_folder or base_dir
            m_fpar = (
                re.search(r"\b([A-Za-z0-9_.-]+)\s+(?:sub)?folder\s+(?:mein|me|in|ke\s+andar)\b", clause_unquoted, flags=re.IGNORECASE)
                or re.search(r"\b([A-Za-z0-9_.-]+)\s+ke\s+andar\b", clause_unquoted, flags=re.IGNORECASE)
                or re.search(r"\b(?:inside|in)\s+([A-Za-z0-9_.-]+)\b", clause_unquoted, flags=re.IGNORECASE)
            )
            if m_fpar:
                ptok = m_fpar.group(1).strip().lower()
                if ptok in folder_map:
                    file_parent = folder_map[ptok]
            for cf in clause_files:
                if "/" in cf:
                    prefix, fname = cf.rsplit("/", 1)
                    pref_key = prefix.strip().lower()
                    if pref_key in folder_map:
                        fpath = f"{folder_map[pref_key]}/{fname}"
                    elif root_folder:
                        sub_rel = f"{root_folder}/{prefix}"
                        if sub_rel not in folders:
                            folders.append(sub_rel)
                        folder_map[pref_key] = sub_rel
                        fpath = f"{sub_rel}/{fname}"
                    else:
                        fpath = f"{base_dir}/{cf}"
                else:
                    fpath = f"{file_parent}/{cf}"
                if fpath not in files:
                    files.append(fpath)

        if quoted and any(k in low_c for k in ("likho", "write", "content")):
            target_for_quote = f"{(last_folder or root_folder or base_dir)}/{clause_files[-1]}" if clause_files else (files[-1] if files else "")
            if target_for_quote:
                # Re-use exact matched path in files list if present
                matched = next((f for f in files if f.endswith(f"/{Path(target_for_quote).name}")), target_for_quote)
                contents[matched] = quoted[0]
        elif not quoted and any(k in low_c for k in ("likho", "write", "content")):
            m_colon = re.search(r"(?:exact\s+text\s+likho|likho|write|content)\s*:\s*(.+)$", clause_unquoted, flags=re.IGNORECASE)
            if m_colon:
                txt_val = m_colon.group(1).strip()
                target_for_txt = f"{(last_folder or root_folder or base_dir)}/{clause_files[-1]}" if clause_files else (files[-1] if files else "")
                if target_for_txt and txt_val:
                    matched = next((f for f in files if f.endswith(f"/{Path(target_for_txt).name}")), target_for_txt)
                    contents[matched] = txt_val

    unquoted_all = re.sub(r'"[^"]*"|\'[^\']*\'', " ", cleaned).lower()
    if multiline_contents and files:
        # Attach multiline exact content to the primary target file (prefer .txt/.md if multiple)
        txt_target = next((f for f in files if Path(f).suffix.lower() in {".txt", ".md"}), files[-1])
        contents.setdefault(txt_target, multiline_contents[0])

    # Extract explicit & contextual app-open requests:
    # e.g., "Notepad mein Test.txt open karo", "File ko Windows Notepad mein open karo", "open this file in Notepad"
    for app_name in ("notepad",):
        for pat_app in (
            rf"\b{app_name}\s+(?:mein|me|in)\s+([A-Za-z0-9_.-]+\.[A-Za-z0-9]+)\s+(?:open|kholo)\b",
            rf"\b(?:open|kholo)\s+([A-Za-z0-9_.-]+\.[A-Za-z0-9]+)\s+(?:in|mein|me)\s+{app_name}\b",
            rf"\b(?:isi\s+file|this\s+file|that\s+file|file)\s+ko\s+(?:windows\s+)?{app_name}\s+(?:mein|me|in)\s+(?:open|kholo)\b",
            rf"\b(?:open|kholo)\s+(?:this\s+file|that\s+file|the\s+file|file)\s+(?:in|mein|me)\s+(?:windows\s+)?{app_name}\b",
            rf"\b(?:windows\s+)?{app_name}\s+(?:mein|me|in)\s+(?:isi\s+file|this\s+file|file)\s+(?:ko\s+)?(?:open|kholo)\b",
        ):
            for m_app in re.finditer(pat_app, cleaned, flags=re.IGNORECASE):
                if m_app.lastindex:
                    fn = m_app.group(1).strip()
                    matched_f = next((f for f in files if Path(f).name.lower() == fn.lower()), fn)
                else:
                    matched_f = next((f for f in files if Path(f).suffix.lower() in {".txt", ".md"}), files[-1] if files else "")
                if matched_f:
                    entry = {"app": app_name, "file": matched_f}
                    if entry not in open_apps:
                        open_apps.append(entry)

    strict_no_extras = any(
        k in unquoted_all
        for k in (
            "no extra",
            "no extras",
            "no unexpected",
            "unnecessary",
            "koi extra",
            "extra folder",
            "extra file",
            "extra items",
            "sirf requested",
        )
    )
    return {
        "folders": folders,
        "files": files,
        "contents": contents,
        "open_apps": open_apps,
        "expects_exact_content": expects_exact_content,
        "strict_no_extras": strict_no_extras,
    }


def verify_task_completion(
    expected_folders: list[str] | None = None,
    expected_files: list[str] | None = None,
    expected_contents: dict[str, str] | None = None,
    original_goal: str | None = None,
    path_resolver: Any = None,
    task_created_paths: list[str] | None = None,
    app_launch_evidence: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Verify all expected folders, files, and optional content substrings actually exist on disk."""
    merged_folders = list(expected_folders or [])
    merged_files = list(expected_files or [])
    merged_contents = dict(expected_contents or {})

    strict_no_extras = False
    goal_allowed_paths: set[Path] = set()
    if original_goal:
        req = extract_goal_requirements(original_goal)
        strict_no_extras = bool(req.get("strict_no_extras"))
        req_folders = req.get("folders") or []
        req_files = req.get("files") or []
        # Detect if caller redirected the root folder (e.g., into tmp_path/Desktop/<root>)
        root_override: dict[str, Path] = {}
        if req_folders and merged_folders:
            first_rel = Path(req_folders[0])
            for mf in merged_folders:
                mfp = Path(mf)
                if mfp.name.lower() == first_rel.name.lower():
                    root_override[req_folders[0]] = mfp
                    break

        def _resolve_req(rel_p: str) -> str | None:
            for root_rel, actual_root in root_override.items():
                if rel_p == root_rel:
                    return str(actual_root)
                if rel_p.startswith(root_rel + "/"):
                    suffix = rel_p[len(root_rel) + 1 :]
                    return str(actual_root / Path(suffix))
            if path_resolver:
                try:
                    return str(path_resolver(rel_p))
                except PermissionError:
                    return None
            return rel_p

        for rf in req_folders:
            resolved_rf = _resolve_req(rf)
            if resolved_rf:
                goal_allowed_paths.add(Path(resolved_rf).resolve())
                if resolved_rf not in merged_folders:
                    merged_folders.append(resolved_rf)
        for rfile in req_files:
            resolved_rfile = _resolve_req(rfile)
            if resolved_rfile:
                goal_allowed_paths.add(Path(resolved_rfile).resolve())
                if resolved_rfile not in merged_files:
                    merged_files.append(resolved_rfile)
        for rpath, rtext in (req.get("contents") or {}).items():
            resolved_rpath = _resolve_req(rpath)
            if resolved_rpath:
                merged_contents.setdefault(resolved_rpath, rtext)

    missing_folders: list[str] = []
    missing_files: list[str] = []
    content_mismatches: list[str] = []
    verified_files: list[str] = []

    for folder in merged_folders:
        p = Path(folder)
        if not p.exists() or not p.is_dir():
            missing_folders.append(str(p))

    for fpath in merged_files:
        p = Path(fpath)
        if not p.exists() or not p.is_file() or p.stat().st_size == 0:
            missing_files.append(str(p))
        else:
            verified_files.append(str(p))

    for fpath, expected_sub in merged_contents.items():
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

    unexpected_items: list[str] = []
    if strict_no_extras and (merged_folders or goal_allowed_paths):
        allowed_resolved = goal_allowed_paths or {Path(p).resolve() for p in [*merged_folders, *merged_files]}
        if merged_folders:
            root_dir = Path(merged_folders[0])
            if root_dir.is_dir():
                for child in sorted(root_dir.rglob("*")):
                    if child.resolve() not in allowed_resolved:
                        unexpected_items.append(str(child))
        for created_p in (task_created_paths or []):
            cp = Path(created_p)
            if cp.exists() and cp.resolve() not in allowed_resolved and str(cp) not in unexpected_items:
                unexpected_items.append(str(cp))

    missing_app_launches: list[str] = []
    requirement_evidence: list[dict[str, str]] = []

    for folder in merged_folders:
        ok_f = str(folder) not in missing_folders
        requirement_evidence.append({
            "requirement": f"Create folder {Path(folder).name}",
            "evidence": str(folder),
            "result": "PASS" if ok_f else "FAIL",
        })
    for fpath in merged_files:
        ok_fi = str(fpath) not in missing_files
        requirement_evidence.append({
            "requirement": f"Create file {Path(fpath).name}",
            "evidence": str(fpath),
            "result": "PASS" if ok_fi else "FAIL",
        })
    for fpath, expected_sub in merged_contents.items():
        ok_c = str(fpath) not in content_mismatches and str(fpath) not in missing_files
        requirement_evidence.append({
            "requirement": f"Exact content in {Path(fpath).name}",
            "evidence": f"{len(expected_sub)} chars matched" if ok_c else f"Mismatch or missing in {fpath}",
            "result": "PASS" if ok_c else "FAIL",
        })

    if original_goal:
        req_apps = extract_goal_requirements(original_goal).get("open_apps") or []
        ev_list = list(app_launch_evidence or [])
        for ra in req_apps:
            app_n = str(ra.get("app") or "").lower()
            req_file = str(ra.get("file") or "")
            req_name = Path(req_file).name.lower() if req_file else ""
            matched_ev = next(
                (
                    e
                    for e in ev_list
                    if str(e.get("app") or "").lower() == app_n
                    and str(e.get("status") or "").lower() in {"completed", "verified", "true"}
                    and (not req_name or Path(str(e.get("file_path") or "")).name.lower() == req_name)
                ),
                None,
            )
            if matched_ev is None:
                lbl = f"{app_n}:{req_file or 'app'}"
                missing_app_launches.append(lbl)
                requirement_evidence.append({
                    "requirement": f"Open {req_file or app_n} in {app_n}",
                    "evidence": "No verified launch_app evidence",
                    "result": "FAIL",
                })
            else:
                requirement_evidence.append({
                    "requirement": f"Open {req_file or app_n} in {app_n}",
                    "evidence": f"pid={matched_ev.get('pid')} file={matched_ev.get('file_path', '')}",
                    "result": "PASS",
                })

    if strict_no_extras:
        requirement_evidence.append({
            "requirement": "No extra files or folders",
            "evidence": "Clean tree" if not unexpected_items else f"Unexpected: {', '.join(unexpected_items)}",
            "result": "PASS" if not unexpected_items else "FAIL",
        })

    has_missing = bool(missing_folders or missing_files or content_mismatches or unexpected_items or missing_app_launches)
    if not has_missing:
        status = "verified"
    elif verified_files or (merged_folders and len(missing_folders) < len(merged_folders)):
        status = "partial"
    else:
        status = "failed"
    return {
        "verified": not has_missing,
        "status": status,
        "missing_folders": missing_folders,
        "missing_files": missing_files,
        "content_mismatches": content_mismatches,
        "unexpected_items": unexpected_items,
        "missing_app_launches": missing_app_launches,
        "verified_files": verified_files,
        "requirement_evidence": requirement_evidence,
    }
