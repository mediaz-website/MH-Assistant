"""Phase 04 AI Intelligence & Multi-Agent System: Main Coordinator, Specialists, Resource Locks & Entitlements."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from mh_protocol import ActionResult, ActionStatus
from .hybrid_engine import LocalActionEngine


class EntitlementTier(str, Enum):
    FREE_TRIAL = "free_trial"
    PAID = "paid"
    PRO = "pro"


@dataclass(frozen=True)
class EntitlementPolicy:
    tier: EntitlementTier
    allow_multi_agent: bool
    max_parallel_agents: int
    token_budget: int
    max_loops: int


DEFAULT_ENTITLEMENTS: dict[EntitlementTier, EntitlementPolicy] = {
    EntitlementTier.FREE_TRIAL: EntitlementPolicy(
        tier=EntitlementTier.FREE_TRIAL,
        allow_multi_agent=False,
        max_parallel_agents=1,
        token_budget=2000,
        max_loops=3,
    ),
    EntitlementTier.PAID: EntitlementPolicy(
        tier=EntitlementTier.PAID,
        allow_multi_agent=True,
        max_parallel_agents=2,
        token_budget=8000,
        max_loops=6,
    ),
    EntitlementTier.PRO: EntitlementPolicy(
        tier=EntitlementTier.PRO,
        allow_multi_agent=True,
        max_parallel_agents=6,
        token_budget=25000,
        max_loops=12,
    ),
}


@dataclass(frozen=True)
class SpecialistProfile:
    name: str
    scope: str
    allowed_tools: tuple[str, ...]
    handoff_format: str = "HandoffResult(v1)"


SPECIALIST_PROFILES: dict[str, SpecialistProfile] = {
    "ComputerOperatorAgent": SpecialistProfile(
        name="ComputerOperatorAgent",
        scope="Windows apps, windows, processes, GUI input, app capability discovery and system status",
        allowed_tools=("system_status", "list_windows", "launch_app", "close_app", "focus_window", "gui_input", "read_screen", "run_skill"),
    ),
    "BrowserResearchAgent": SpecialistProfile(
        name="BrowserResearchAgent",
        scope="Browser navigation, web fetch, downloads and research synthesis",
        allowed_tools=("browser_open", "browser_automate", "web_fetch"),
    ),
    "CodingAgent": SpecialistProfile(
        name="CodingAgent",
        scope="Code reading/writing, project summary, tests and log inspection",
        allowed_tools=("file_read", "file_write", "file_list", "create_folder", "run_terminal", "run_skill"),
    ),
    "DataExcelAgent": SpecialistProfile(
        name="DataExcelAgent",
        scope="CSV/Excel analysis, clipboard and structured data formatting",
        allowed_tools=("file_read", "file_write", "clipboard_op", "run_skill"),
    ),
    "FilesDocumentsAgent": SpecialistProfile(
        name="FilesDocumentsAgent",
        scope="File/folder search, create, read, write, copy, move, rename, archive and safe delete",
        allowed_tools=("file_list", "file_read", "file_write", "search_files", "create_folder", "file_rename", "file_move", "file_delete", "run_skill"),
    ),
    "MediaAgent": SpecialistProfile(
        name="MediaAgent",
        scope="Image, audio and video inspection and organization",
        allowed_tools=("file_list", "run_skill", "launch_app"),
    ),
    "QAAgent": SpecialistProfile(
        name="QAAgent",
        scope="Output verification, file existence and content quality checks",
        allowed_tools=("file_read", "file_list", "system_status", "run_skill"),
    ),
    "RecoveryAgent": SpecialistProfile(
        name="RecoveryAgent",
        scope="Failed step diagnosis, safe retry and specialist reassignment",
        allowed_tools=("system_status", "list_windows", "file_list", "file_read", "run_skill"),
    ),
}

SPECIALIST_ALIASES: dict[str, str] = {
    "BrowserAgent": "BrowserResearchAgent",
    "ResearchAgent": "BrowserResearchAgent",
    "OfficePdfAgent": "DataExcelAgent",
    "WindowsAgent": "ComputerOperatorAgent",
}


@dataclass
class ObjectiveBrief:
    goal: str
    context: dict[str, Any] = field(default_factory=dict)
    constraints: list[str] = field(default_factory=list)
    deadline_sec: float = 30.0
    expected_output: str = ""


@dataclass
class SubtaskSpec:
    subtask_id: str
    specialist: str
    action: str
    params: dict[str, Any] = field(default_factory=dict)
    dependencies: list[str] = field(default_factory=list)
    resource_keys: list[str] = field(default_factory=list)
    success_criteria: str = "status == completed"
    estimated_tokens: int = 150


@dataclass
class HandoffResult:
    subtask_id: str
    specialist: str
    status: str  # completed | failed | rejected_tool | conflict
    data: dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    error: str = ""
    tokens_used: int = 0


@dataclass
class CoordinatorDeliverable:
    task_id: str
    status: str  # completed | waiting_clarification | failed | budget_exceeded | timed_out
    summary: str
    specialists_used: list[str] = field(default_factory=list)
    handoffs: list[HandoffResult] = field(default_factory=list)
    tokens_used: int = 0
    clarification_question: str = ""
    verified: bool = False


class SpecialistWorker:
    """Executes an assigned SubtaskSpec strictly within the specialist's allowed_tools."""

    def __init__(self, profile: SpecialistProfile, local_engine: LocalActionEngine) -> None:
        self.profile = profile
        self.local_engine = local_engine
        self.last_memory_hints: list[str] = []

    async def execute(self, subtask: SubtaskSpec, *, memory_hints: list[str] | None = None) -> HandoffResult:
        self.last_memory_hints = list(memory_hints or [])
        if subtask.action not in self.profile.allowed_tools:
            return HandoffResult(
                subtask_id=subtask.subtask_id,
                specialist=self.profile.name,
                status="rejected_tool",
                confidence=0.0,
                error=f"Tool '{subtask.action}' is outside {self.profile.name} scope.",
            )
        res: ActionResult = await self.local_engine.execute_action(
            subtask.action,
            subtask.params,
            source=self.profile.name,
            confirmed=True,
        )
        ok = res.status == ActionStatus.COMPLETED
        return HandoffResult(
            subtask_id=subtask.subtask_id,
            specialist=self.profile.name,
            status="completed" if ok else "failed",
            data=res.data,
            confidence=0.95 if ok else 0.2,
            error=res.error or "",
            tokens_used=subtask.estimated_tokens,
        )


class MainAgentCoordinator:
    """Single user-facing coordinator managing specialist planning, locks, budgets, live events & verification."""

    def __init__(
        self,
        local_engine: LocalActionEngine,
        *,
        entitlement_tier: EntitlementTier = EntitlementTier.PRO,
        confidence_threshold: float = 0.55,
        task_manager: Any = None,
        memory_engine: Any = None,
    ) -> None:
        self.local_engine = local_engine
        self.policy = DEFAULT_ENTITLEMENTS[entitlement_tier]
        self.confidence_threshold = confidence_threshold
        self.task_manager = task_manager
        self.memory_engine = memory_engine
        self._cancel_ids: set[str] = set()
        self.workers: dict[str, SpecialistWorker] = {
            name: SpecialistWorker(prof, local_engine)
            for name, prof in SPECIALIST_PROFILES.items()
        }

    def cancel(self, task_id: str) -> None:
        self._cancel_ids.add(task_id)
        self._emit(task_id, "cancelled", "cancel", 100, "Task cancelled by user.")

    def _emit(
        self,
        task_id: str,
        status: str,
        action: str,
        progress: int,
        message: str,
        *,
        subagents: list[str] | None = None,
        plan_steps: list[dict[str, Any]] | None = None,
        completed_count: int = 0,
        total_count: int = 0,
        error: str | None = None,
    ) -> None:
        if self.task_manager is not None:
            self.task_manager.emit_event(
                task_id=task_id,
                status=status,
                current_action=action,
                execution_method="multi_agent",
                progress=progress,
                message=message,
                error=error,
                subagents=subagents,
                plan_steps=plan_steps,
                completed_count=completed_count,
                total_count=total_count,
            )

    def resolve_specialist(self, name: str) -> str:
        return SPECIALIST_ALIASES.get(name, name)

    def select_specialist(self, action: str, hint: str = "") -> str:
        low = hint.lower()
        if any(k in low for k in ("verify", "qa", "quality", "check output")) and action in SPECIALIST_PROFILES["QAAgent"].allowed_tools:
            return "QAAgent"
        if any(k in low for k in ("recover", "retry", "diagnose")) and action in SPECIALIST_PROFILES["RecoveryAgent"].allowed_tools:
            return "RecoveryAgent"
        if any(k in low for k in ("media", "image", "audio", "video")) and action in SPECIALIST_PROFILES["MediaAgent"].allowed_tools:
            return "MediaAgent"
        if any(k in low for k in ("csv", "excel", "data", "word", "docx", "xlsx", "pptx", "pdf")) and action in SPECIALIST_PROFILES["DataExcelAgent"].allowed_tools:
            return "DataExcelAgent"
        if any(k in low for k in ("code", "test", "repo", "log")) and action in SPECIALIST_PROFILES["CodingAgent"].allowed_tools:
            return "CodingAgent"
        for name, prof in SPECIALIST_PROFILES.items():
            if action in prof.allowed_tools:
                return name
        return "ComputerOperatorAgent"

    def decompose_goal(self, goal: str) -> list[SubtaskSpec]:
        """Decompose compound English/Hinglish objectives into dependency-ordered SubtaskSpecs without AI calls."""
        import re

        raw = (goal or "").strip()
        if not raw:
            return []
        parts = [
            p.strip()
            for p in re.split(r"\b(?:and|aur|then|phir|uske baad|after that)\b|,", raw, flags=re.IGNORECASE)
            if p.strip()
        ]
        subtasks: list[SubtaskSpec] = []
        prev_id: str | None = None
        folder_ctx = "Desktop"
        created_files: list[tuple[str, str]] = []  # (subtask_id, path)
        word_nums = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5}

        for idx, part in enumerate(parts, 1):
            low = part.lower()
            sid = f"sub-{idx}"
            if any(k in low for k in ("status", "cpu", "ram", "battery")):
                subtasks.append(SubtaskSpec(subtask_id=sid, specialist="ComputerOperatorAgent", action="system_status", resource_keys=["sys"]))
            elif any(k in low for k in ("list windows", "open windows")):
                subtasks.append(SubtaskSpec(subtask_id=sid, specialist="ComputerOperatorAgent", action="list_windows", resource_keys=["win"]))
            elif "folder" in low and any(k in low for k in ("create", "make", "banao")):
                m = re.search(r"(?:folder\s+(?:named\s+)?|named\s+)([a-z0-9 _.-]+)$", part, flags=re.IGNORECASE)
                fname = m.group(1).strip() if m else f"MH_Folder_{idx}"
                folder_ctx = f"Desktop/{fname}"
                subtasks.append(
                    SubtaskSpec(
                        subtask_id=sid,
                        specialist="FilesDocumentsAgent",
                        action="create_folder",
                        params={"path": folder_ctx},
                        dependencies=[prev_id] if prev_id and "folder" in parts[idx - 2].lower() else [],
                        resource_keys=[f"folder:{fname}"],
                    )
                )
            elif re.search(r"\b(\d+|one|two|three|four|five|ek|do|teen|char|paanch)\s+files?\b", low):
                m_cnt = re.search(r"\b(\d+|one|two|three|four|five|ek|do|teen|char|paanch)\s+files?\b", low)
                tok = m_cnt.group(1) if m_cnt else "1"
                count = int(tok) if tok.isdigit() else word_nums.get(tok, 1)
                count = max(1, min(count, 10))
                folder_dep = [prev_id] if prev_id else []
                for f_i in range(1, count + 1):
                    fsid = f"{sid}-f{f_i}"
                    fpath = f"{folder_ctx}/file_{f_i}.txt"
                    subtasks.append(
                        SubtaskSpec(
                            subtask_id=fsid,
                            specialist="FilesDocumentsAgent",
                            action="file_write",
                            params={"path": fpath, "content": f"Generated content for file {f_i} ({raw[:60]})"},
                            dependencies=folder_dep,
                            resource_keys=[f"file:{fpath}"],
                        )
                    )
                    created_files.append((fsid, fpath))
                sid = created_files[-1][0]
            elif any(v in low for v in ("write", "content", "likho")) and created_files and not any(
                ext in low for ext in ("docx", "word", "xlsx", "excel", "pptx", "powerpoint", "pdf")
            ):
                # Update write content steps so every created file receives relevant content
                for fsid, fpath in created_files:
                    for st in subtasks:
                        if st.subtask_id == fsid:
                            st.params["content"] = f"Relevant content for {Path(fpath).name}: {part[:120]}"
                continue
            elif any(v in low for v in ("read", "padho")) and "file" in low and created_files:
                read_ids: list[str] = []
                for r_i, (fsid, fpath) in enumerate(created_files, 1):
                    rsid = f"{sid}-r{r_i}"
                    subtasks.append(
                        SubtaskSpec(
                            subtask_id=rsid,
                            specialist="QAAgent",
                            action="file_read",
                            params={"path": fpath},
                            dependencies=[fsid],
                            resource_keys=[f"read:{fpath}"],
                        )
                    )
                    read_ids.append(rsid)
                sid = read_ids[-1]
            elif any(ext in low for ext in ("docx", "word", "xlsx", "excel", "pptx", "powerpoint", "pdf")) and any(
                v in low for v in ("create", "make", "banao", "generate", "write")
            ):
                skill = "create_docx"
                fname = "MH_Report.docx"
                if "xlsx" in low or "excel" in low:
                    skill, fname = "create_xlsx", "MH_Sheet.xlsx"
                elif "pptx" in low or "powerpoint" in low:
                    skill, fname = "create_pptx", "MH_Deck.pptx"
                elif "pdf" in low:
                    skill, fname = "create_pdf", "MH_Summary.pdf"
                fpath = f"{folder_ctx}/{fname}"
                subtasks.append(
                    SubtaskSpec(
                        subtask_id=sid,
                        specialist="OfficePdfAgent",
                        action="run_skill",
                        params={"skill": skill, "path": fpath, "title": part[:60]},
                        dependencies=[prev_id] if prev_id else [],
                        resource_keys=[f"file:{fname}"],
                    )
                )
                created_files.append((sid, fpath))
            elif "verify" in low or "check output" in low:
                deps = [st.subtask_id for st in subtasks] if subtasks else ([prev_id] if prev_id else [])
                subtasks.append(
                    SubtaskSpec(
                        subtask_id=sid,
                        specialist="QAAgent",
                        action="file_list",
                        params={"path": folder_ctx},
                        dependencies=deps,
                        resource_keys=[f"qa:{folder_ctx}"],
                    )
                )
            elif any(app in low for app in ("chrome", "edge", "notepad", "calculator", "calc")) and any(
                v in low for v in ("open", "launch", "start", "kholo")
            ):
                app_name = next(a for a in ("chrome", "msedge" if "edge" in low else "edge", "notepad", "calc") if a in low or ("edge" in low and a == "msedge"))
                if app_name == "edge":
                    app_name = "msedge"
                subtasks.append(
                    SubtaskSpec(
                        subtask_id=sid,
                        specialist="ComputerOperatorAgent",
                        action="launch_app",
                        params={"app": app_name},
                        resource_keys=[f"app:{app_name}"],
                    )
                )
            else:
                continue
            prev_id = sid
        return subtasks

    async def execute_objective(
        self,
        goal: str,
        *,
        task_id: str | None = None,
        context: dict[str, Any] | None = None,
        subtasks: list[SubtaskSpec] | None = None,
    ) -> CoordinatorDeliverable:
        brief = ObjectiveBrief(goal=goal, context=dict(context or {}))
        planned = subtasks if subtasks is not None else self.decompose_goal(goal)
        return await self.coordinate(brief, planned, task_id=task_id)

    @staticmethod
    def _has_resource_conflict(batch: list[SubtaskSpec], candidate: SubtaskSpec) -> bool:
        used = {rk for item in batch for rk in item.resource_keys}
        return any(rk in used for rk in candidate.resource_keys)

    async def coordinate(
        self,
        brief: ObjectiveBrief,
        subtasks: list[SubtaskSpec],
        *,
        task_id: str | None = None,
    ) -> CoordinatorDeliverable:
        tid = task_id or f"coord-{uuid.uuid4().hex[:10]}"
        self._emit(tid, "pending", "receive_task", 5, f"Task received: {brief.goal}")
        if not subtasks:
            self._emit(tid, "waiting_for_user", "clarify", 15, "Clarification needed.")
            return CoordinatorDeliverable(
                task_id=tid,
                status="waiting_clarification",
                summary="Objective needs clearer steps.",
                clarification_question=f"'{brief.goal}' ke liye exact target ya steps specify karein.",
            )

        assigned_agents = sorted({self.resolve_specialist(s.specialist) for s in subtasks})
        step_states: dict[str, str] = {s.subtask_id: "pending" for s in subtasks}

        memory_by_specialist: dict[str, list[str]] = {}
        if self.memory_engine is not None and getattr(self.memory_engine, "enabled", False):
            self._emit(tid, "planning", "memory_lookup", 10, "Checking previous workflow...", subagents=assigned_agents)
            for sp in assigned_agents:
                hints = self.memory_engine.get_context_for_specialist(brief.goal, sp)
                if hints:
                    memory_by_specialist[sp] = hints
            if memory_by_specialist:
                self._emit(tid, "planning", "memory_apply", 12, "Found a matching saved preference. Applying your saved settings...", subagents=assigned_agents)

        def _snapshot_steps() -> list[dict[str, Any]]:
            return [
                {
                    "step_id": s.subtask_id,
                    "subagent": self.resolve_specialist(s.specialist),
                    "action": s.action,
                    "status": step_states.get(s.subtask_id, "pending"),
                }
                for s in subtasks
            ]

        self._emit(
            tid,
            "planning",
            "planning",
            15,
            f"Assigned {len(assigned_agents)} specialist(s): {', '.join(assigned_agents)}",
            subagents=assigned_agents,
            plan_steps=_snapshot_steps(),
            completed_count=0,
            total_count=len(subtasks),
        )
        distinct_specialists = {self.resolve_specialist(s.specialist) for s in subtasks}
        if len(distinct_specialists) > 1 and not self.policy.allow_multi_agent:
            self._emit(tid, "failed", "entitlement_check", 20, "Multi-agent plan required.")
            return CoordinatorDeliverable(
                task_id=tid,
                status="failed",
                summary=f"Multi-agent orchestration requires Paid or Pro plan (current: {self.policy.tier.value}).",
            )

        started = time.monotonic()
        pending = {s.subtask_id: s for s in subtasks}
        completed_ids: set[str] = set()
        shared_context: dict[str, Any] = dict(brief.context)
        handoffs: list[HandoffResult] = []
        used_specialists: list[str] = []
        tokens_used = 0
        loops = 0

        while pending:
            if tid in self._cancel_ids:
                self._emit(tid, "cancelled", "cancel", 100, "Task cancelled.")
                return CoordinatorDeliverable(
                    task_id=tid,
                    status="cancelled",
                    summary="Cancelled by user.",
                    specialists_used=used_specialists,
                    handoffs=handoffs,
                    tokens_used=tokens_used,
                )
            loops += 1
            if loops > self.policy.max_loops:
                self._emit(tid, "failed", "budget_exceeded", 100, "Max loops exceeded.")
                return CoordinatorDeliverable(
                    task_id=tid,
                    status="budget_exceeded",
                    summary=f"Stopped at max_loops={self.policy.max_loops}.",
                    specialists_used=used_specialists,
                    handoffs=handoffs,
                    tokens_used=tokens_used,
                )
            if (time.monotonic() - started) > brief.deadline_sec:
                self._emit(tid, "failed", "timeout", 100, "Coordinator deadline exceeded.")
                return CoordinatorDeliverable(
                    task_id=tid,
                    status="timed_out",
                    summary=f"Coordinator exceeded deadline ({brief.deadline_sec}s).",
                    specialists_used=used_specialists,
                    handoffs=handoffs,
                    tokens_used=tokens_used,
                )

            ready = [
                s
                for s in pending.values()
                if all(dep in completed_ids for dep in s.dependencies)
            ]
            if not ready:
                self._emit(tid, "failed", "dependency_error", 100, "Cyclic or unsatisfied dependencies.")
                return CoordinatorDeliverable(
                    task_id=tid,
                    status="failed",
                    summary="Unsatisfied or cyclic subtask dependencies.",
                    specialists_used=used_specialists,
                    handoffs=handoffs,
                    tokens_used=tokens_used,
                )

            batch: list[SubtaskSpec] = []
            for cand in ready:
                if len(batch) >= self.policy.max_parallel_agents:
                    break
                if not self._has_resource_conflict(batch, cand):
                    batch.append(cand)
            if not batch:
                batch = [ready[0]]

            projected_tokens = tokens_used + sum(s.estimated_tokens for s in batch)
            if projected_tokens > self.policy.token_budget:
                self._emit(tid, "failed", "token_budget", 100, "Token budget exceeded.")
                return CoordinatorDeliverable(
                    task_id=tid,
                    status="budget_exceeded",
                    summary=f"Token budget ({self.policy.token_budget}) would be exceeded.",
                    specialists_used=used_specialists,
                    handoffs=handoffs,
                    tokens_used=tokens_used,
                )

            pct = min(90, 20 + int((len(completed_ids) / max(1, len(subtasks))) * 65))
            for s in batch:
                step_states[s.subtask_id] = "running"
            active_subs = sorted({self.resolve_specialist(s.specialist) for s in batch})
            self._emit(
                tid,
                "executing",
                ",".join(s.action for s in batch),
                pct,
                f"Running {', '.join(active_subs)} ({len(completed_ids)}/{len(subtasks)} done)",
                subagents=assigned_agents,
                plan_steps=_snapshot_steps(),
                completed_count=len(completed_ids),
                total_count=len(subtasks),
            )

            results = await asyncio.gather(
                *(self._dispatch_one(s, shared_context) for s in batch)
            )
            for sub, res in zip(batch, results, strict=True):
                # Safe retry/reassignment once on transient failure
                if res.status == "failed" and "outside" not in res.error.lower():
                    first_err = res.error
                    self._emit(
                        tid,
                        "debugging",
                        f"retry:{sub.action}",
                        pct,
                        f"Retrying failed step '{sub.subtask_id}'...",
                        subagents=assigned_agents,
                        plan_steps=_snapshot_steps(),
                        completed_count=len(completed_ids),
                        total_count=len(subtasks),
                        error=res.error,
                    )
                    res = await self._dispatch_one(sub, shared_context)
                    if res.status == "completed" and self.memory_engine is not None and getattr(self.memory_engine, "enabled", False):
                        self.memory_engine.record_error_fix(
                            first_err,
                            f"Recovered via retry on {res.specialist}:{sub.action}",
                            specialist=res.specialist,
                            verified=True,
                        )

                handoffs.append(res)
                tokens_used += res.tokens_used
                if res.specialist not in used_specialists:
                    used_specialists.append(res.specialist)
                if res.status != "completed":
                    step_states[sub.subtask_id] = "failed"
                    if res.confidence < self.confidence_threshold and res.status == "rejected_tool":
                        self._emit(
                            tid,
                            "waiting_for_user",
                            sub.action,
                            pct,
                            res.error,
                            subagents=used_specialists or assigned_agents,
                            plan_steps=_snapshot_steps(),
                            completed_count=len(completed_ids),
                            total_count=len(subtasks),
                            error=res.error,
                        )
                        return CoordinatorDeliverable(
                            task_id=tid,
                            status="waiting_clarification",
                            summary=res.error,
                            specialists_used=used_specialists,
                            handoffs=handoffs,
                            tokens_used=tokens_used,
                            clarification_question=f"Subtask '{sub.subtask_id}' ke liye tool/specialist confirm karein: {res.error}",
                        )
                    self._emit(
                        tid,
                        "failed",
                        sub.action,
                        100,
                        res.error or "Subtask failed",
                        subagents=used_specialists or assigned_agents,
                        plan_steps=_snapshot_steps(),
                        completed_count=len(completed_ids),
                        total_count=len(subtasks),
                        error=res.error or "Subtask failed",
                    )
                    return CoordinatorDeliverable(
                        task_id=tid,
                        status="failed",
                        summary=res.error or f"Subtask '{sub.subtask_id}' failed.",
                        specialists_used=used_specialists,
                        handoffs=handoffs,
                        tokens_used=tokens_used,
                    )
                step_states[sub.subtask_id] = "completed"
                shared_context[sub.subtask_id] = res.data
                completed_ids.add(sub.subtask_id)
                pending.pop(sub.subtask_id, None)

        from .task_lifecycle import verify_task_completion

        exp_folders: list[str] = []
        exp_files: list[str] = []
        router = getattr(self.local_engine, "router", None)
        for st in subtasks:
            raw_p = str((st.params or {}).get("path") or "").strip()
            if not raw_p:
                continue
            resolved_p = str(router._resolve_user_path(raw_p)) if router is not None else raw_p
            if st.action == "create_folder":
                exp_folders.append(resolved_p)
            elif st.action == "file_write" or (
                st.action == "run_skill"
                and str((st.params or {}).get("skill") or "") in {"create_docx", "create_xlsx", "create_pptx", "create_pdf"}
            ):
                exp_files.append(resolved_p)

        ver = verify_task_completion(expected_folders=exp_folders, expected_files=exp_files)
        if not ver["verified"]:
            missing_note = f"Missing outputs: {', '.join([*ver['missing_folders'], *ver['missing_files']])}"
            self._emit(
                tid,
                "partial",
                "verify_deliverable",
                100,
                missing_note,
                subagents=used_specialists or assigned_agents,
                plan_steps=_snapshot_steps(),
                completed_count=len(completed_ids),
                total_count=len(subtasks),
                error=missing_note,
            )
            return CoordinatorDeliverable(
                task_id=tid,
                status="partial",
                summary=missing_note,
                specialists_used=used_specialists,
                handoffs=handoffs,
                tokens_used=tokens_used,
                verified=False,
            )

        if self.memory_engine is not None and getattr(self.memory_engine, "enabled", False):
            self._emit(tid, "executing", "memory_save", 96, "Saving verified workflow...", subagents=used_specialists or assigned_agents)
            self.memory_engine.enqueue_task_outcome(
                goal=brief.goal,
                steps=[{"action": s.action, "params": s.params, "specialist": self.resolve_specialist(s.specialist)} for s in subtasks],
                status="completed",
                verified=True,
                app_dependency=",".join(used_specialists),
            )
            self._emit(tid, "executing", "memory_updated", 98, "Memory updated.", subagents=used_specialists or assigned_agents)

        self._emit(
            tid,
            "verified",
            "verify_deliverable",
            100,
            f"Verified {len(handoffs)}/{len(subtasks)} subtasks.",
            subagents=used_specialists or assigned_agents,
            plan_steps=_snapshot_steps(),
            completed_count=len(completed_ids),
            total_count=len(subtasks),
        )
        return CoordinatorDeliverable(
            task_id=tid,
            status="completed",
            summary=f"Completed {len(handoffs)} subtasks across {', '.join(used_specialists)}.",
            specialists_used=used_specialists,
            handoffs=handoffs,
            tokens_used=tokens_used,
            verified=True,
        )

    async def _dispatch_one(self, subtask: SubtaskSpec, shared_context: dict[str, Any] | None = None) -> HandoffResult:
        resolved = self.resolve_specialist(subtask.specialist)
        worker = self.workers.get(resolved)
        if worker is None:
            return HandoffResult(
                subtask_id=subtask.subtask_id,
                specialist=subtask.specialist,
                status="failed",
                confidence=0.0,
                error=f"Unknown specialist '{subtask.specialist}'.",
            )
        hints: list[str] = []
        if self.memory_engine is not None and getattr(self.memory_engine, "enabled", False):
            hints = self.memory_engine.get_context_for_specialist(subtask.action, resolved)
        return await worker.execute(subtask, memory_hints=hints)
