"""Phase 04 AI Intelligence & Multi-Agent System: Main Coordinator, Specialists, Resource Locks & Entitlements."""

from __future__ import annotations

import asyncio
import re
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
        scope="Internet research, B2B lead generation, verification, buying-intent detection, lead scoring, categorization, spreadsheet & report synthesis",
        allowed_tools=("browser_open", "browser_automate", "web_fetch", "file_write", "file_read", "run_skill"),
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
    "APIIntegrationAgent": SpecialistProfile(
        name="APIIntegrationAgent",
        scope="External API discovery, schema validation and authenticated API execution",
        allowed_tools=("web_fetch", "run_skill", "system_status"),
    ),
    "KnowledgeManagementAgent": SpecialistProfile(
        name="KnowledgeManagementAgent",
        scope="Personal Knowledge Base search, indexing and reusable workflow capture",
        allowed_tools=("file_read", "file_list", "run_skill"),
    ),
    "SystemAgent": SpecialistProfile(
        name="SystemAgent",
        scope="Windows system health, process inspection, installed apps and environment diagnostics",
        allowed_tools=("system_status", "list_windows", "run_skill"),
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
        from .recovery_engine import RecoveryAndVerificationEngine
        from .capability_registry import CapabilityRegistry
        from .knowledge_base import PersonalKnowledgeBase
        from .model_router import MultiModelRouter
        from .research_engine import AutonomousResearchEngine
        from .persistence import get_operator_db
        from .agents import AgentMessageBus, AgentRegistry, ModularSkillRegistry

        self.recovery_engine = RecoveryAndVerificationEngine()
        self.capability_registry = CapabilityRegistry()
        self.knowledge_base = PersonalKnowledgeBase()
        self.model_router = MultiModelRouter()
        self.research_engine = AutonomousResearchEngine(
            kb=self.knowledge_base,
            capability_registry=self.capability_registry,
        )
        _coord_db = getattr(task_manager, "_db", None) or get_operator_db()
        self.agent_registry = AgentRegistry.build_default(
            local_engine,
            kb=self.knowledge_base,
            memory_engine=self.memory_engine,
            model_router=self.model_router,
            capability_registry=self.capability_registry,
        )
        self.skill_registry = ModularSkillRegistry(db=_coord_db)
        self.message_bus = AgentMessageBus(db=_coord_db)
        self.observer_agent = self.agent_registry.get("ScreenObserverAgent")
        self._cancel_ids: set[str] = set()
        self.workers: dict[str, SpecialistWorker] = {
            name: SpecialistWorker(prof, local_engine)
            for name, prof in SPECIALIST_PROFILES.items()
        }

    def cancel(self, task_id: str) -> None:
        self._cancel_ids.add(task_id)

    def observe_and_feedback(
        self,
        task_id: str,
        *,
        before_snapshot: Any = None,
        expected_app: str = "",
        expected_text: str = "",
        run_ocr: bool = False,
    ) -> dict[str, Any]:
        """Run ScreenObserverAgent → ComputerOperatorAgent → QAAgent feedback over MessageBus."""
        obs = getattr(self, "observer_agent", None)
        if obs is None or not obs.is_permitted():
            return {
                "current_screen_state": "permission_denied",
                "expected_vs_actual": {"verified": False},
                "recommended_next_action": "Enable Screen Observer permission first.",
                "error": "Screen observation permission is OFF.",
            }
        return obs.verify_after_action(
            self.message_bus,
            task_id,
            before_snapshot,
            expected_app=expected_app,
            expected_text=expected_text,
            run_ocr=run_ocr,
        )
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

    @staticmethod
    def validate_plan(goal: str, subtasks: list[SubtaskSpec]) -> list[str]:
        """Plan Validation Gate: verify completeness, valid dependencies, and absence of dummy data."""
        errors: list[str] = []
        if not subtasks:
            return ["Empty execution plan."]
        sids = {s.subtask_id for s in subtasks}
        for s in subtasks:
            for dep in s.dependencies:
                if dep not in sids:
                    errors.append(f"Invalid dependency '{dep}' in subtask '{s.subtask_id}'.")

        low_goal = (goal or "").lower()
        has_named_kv = bool(
            re.search(r"^\s*(?:[-*]\s*)?[A-Za-z][A-Za-z0-9 ._-]{1,30}\s*(?:-|—|:)\s*(?:rs\.?|₹|inr)?\s*\d+", goal or "", flags=re.IGNORECASE | re.MULTILINE)
        )
        for s in subtasks:
            if s.action == "run_skill" and str((s.params or {}).get("skill") or "") == "create_xlsx":
                rows = (s.params or {}).get("rows") or []
                if has_named_kv and any(
                    isinstance(r, list) and any(str(c).strip().lower() == "sample" for c in r)
                    for r in rows
                ):
                    errors.append("Plan substituted dummy 'Sample' rows instead of user-provided records.")

        if ("browser" in low_goal and "research" in low_goal) and len(subtasks) > 1:
            if not any(s.specialist in {"BrowserAgent", "BrowserResearchAgent", "ResearchAgent"} for s in subtasks):
                errors.append("Goal requires browser research, but no Browser/Research agent was assigned.")

        if ("pdf" in low_goal or ".pdf" in low_goal) and ("excel" in low_goal or ".xlsx" in low_goal):
            skills = {str((s.params or {}).get("skill") or "") for s in subtasks if s.action == "run_skill"}
            if "create_pdf" not in skills and not any(str((s.params or {}).get("path") or "").lower().endswith(".pdf") for s in subtasks):
                errors.append("Goal requested PDF output, but no PDF generation subtask is in the plan.")

        from .task_lifecycle import extract_goal_requirements

        req_all = extract_goal_requirements(goal)
        if req_all.get("expects_exact_content"):
            for s in subtasks:
                if s.action == "file_write" and "MH Assistant Live Execution" in str((s.params or {}).get("content") or ""):
                    errors.append("Plan substituted generic placeholder instead of user's exact requested content.")

        req_apps = req_all.get("open_apps") or []
        for ra in req_apps:
            app_n = str(ra.get("app") or "").lower()
            if not any(
                s.action == "launch_app" and str((s.params or {}).get("app") or "").lower() == app_n
                for s in subtasks
            ):
                errors.append(f"Goal requested opening file in '{app_n}', but no launch_app subtask was planned.")
        return errors

    def decompose_goal(self, goal: str) -> list[SubtaskSpec]:
        """Decompose compound English/Hinglish objectives into dependency-ordered SubtaskSpecs without AI calls."""
        import re

        raw = (goal or "").strip()
        if not raw:
            return []

        low_all = raw.lower()
        word_nums = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5}

        # 1. Strip meta-instructions about UI/Task Details/View actions so they never create spurious subtasks
        content_lines: list[str] = []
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
            content_lines.append(s_ln)
        cleaned_raw = "\n".join(content_lines) or raw
        from .language_translator import fix_typos_preserving_entities, _DEVANAGARI_PHRASES, _mask_protected_spans, _unmask_spans

        cleaned_raw, _ = fix_typos_preserving_entities(cleaned_raw)
        if re.search(r"[\u0900-\u097F]", cleaned_raw):
            _m, _tok = _mask_protected_spans(cleaned_raw)
            for _hi, _en in _DEVANAGARI_PHRASES:
                _m = _m.replace(_hi, f" {_en} ")
            cleaned_raw = _unmask_spans(re.sub(r"[ \t]{2,}", " ", _m).strip(), _tok)
        low_clean = cleaned_raw.lower()

        # 2. Detect multi-line / compound folder + files + write + read + verify objective
        has_folder_intent = ("folder" in low_clean or ("project" in low_clean and "desktop" in low_clean)) and any(v in low_clean for v in ("create", "make", "banao"))
        named_files = re.findall(
            r"\b([A-Za-z0-9_-]+\.(?:txt|md|json|csv|py|log|docx|xlsx|pptx|pdf))\b",
            cleaned_raw,
        )
        # Deduplicate preserving order
        named_files = list(dict.fromkeys(named_files))
        m_cnt = re.search(r"\b(\d+|one|two|three|four|five|ek|do|teen|char|paanch)\s+files?\b", low_clean)
        requested_count = (
            int(m_cnt.group(1)) if (m_cnt and m_cnt.group(1).isdigit()) else word_nums.get(m_cnt.group(1), 0)
        ) if m_cnt else 0

        if has_folder_intent and (named_files or requested_count > 0):
            from .task_lifecycle import extract_goal_requirements

            req = extract_goal_requirements(cleaned_raw)
            req_folders: list[str] = list(req.get("folders") or [])
            req_files: list[str] = list(req.get("files") or [])
            req_contents: dict[str, str] = dict(req.get("contents") or {})

            if not req_folders:
                if requested_count > 0 and re.search(r"\b(?:a|ek)\s+folder\b", low_clean):
                    req_folders = ["Desktop/MH_Folder_1"]
                else:
                    return []

            # Extract structured table/sheet/title metadata from markdown prompt when present
            unq_raw = cleaned_raw.replace("`", "").replace("**", "")
            m_sheet = (
                re.search(r"Sheet\s*name\s*:\s*([A-Za-z0-9 _-]+)", unq_raw, flags=re.IGNORECASE)
                or re.search(r"worksheet\s+named\s+([A-Za-z0-9_-]+)", unq_raw, flags=re.IGNORECASE)
            )
            sheet_name = m_sheet.group(1).strip()[:31] if m_sheet else "Sheet1"
            m_title = (
                re.search(r"Title\s*:\s*([^\r\n]+)", unq_raw, flags=re.IGNORECASE)
                or re.search(r"^\s*[-*]\s*([^\r\n]*(?:Report|Performance|Summary)[^\r\n]*)$", unq_raw, flags=re.IGNORECASE | re.MULTILINE)
            )
            doc_title = m_title.group(1).strip() if m_title else "MH Assistant Report"

            md_table_rows: list[list[str]] = []
            for ln in unq_raw.splitlines():
                s = ln.strip()
                if s.startswith("|") and s.endswith("|"):
                    cells = [c.strip() for c in s.strip("|").split("|")]
                    if cells and all(re.fullmatch(r":?-{2,}:?", c or "---") for c in cells):
                        continue
                    if cells:
                        md_table_rows.append(cells)

            from .office_pdf import StructuredReportData

            # Also parse dash/colon customer-amount lines (e.g., "Rahul - 1000" or "Priya: 1250")
            if len(md_table_rows) < 2:
                kv_rows: list[list[str]] = []
                for ln in unq_raw.splitlines():
                    m_kv = re.match(r"^\s*(?:[-*]\s*)?([A-Za-z][A-Za-z0-9 ._-]{1,40})\s*(?:-|—|:)\s*(?:rs\.?|₹|inr)?\s*(\d+(?:\.\d+)?)\s*$", ln.strip(), flags=re.IGNORECASE)
                    if m_kv:
                        kv_rows.append([m_kv.group(1).strip(), m_kv.group(2).strip()])
                if len(kv_rows) >= 2:
                    md_table_rows = [["Customer", "Amount"], *kv_rows]

            report_data: StructuredReportData | None = None
            if len(md_table_rows) >= 2:
                try:
                    report_data = StructuredReportData.from_table_rows(
                        title=doc_title,
                        md_table_rows=md_table_rows,
                    )
                except ValueError:
                    report_data = None

            if report_data is not None:
                xlsx_rows = report_data.to_xlsx_rows()
                docx_payload = report_data.to_docx_payload()
                pdf_payload = report_data.to_pdf_payload()
                doc_table = docx_payload["table_rows"]
                doc_paragraphs = docx_payload["paragraphs"]
                pdf_lines = pdf_payload["lines"]
            else:
                xlsx_rows = [["Item", "Quantity", "Rate", "Amount"], ["Sample", 2, 500, "=B2*C2"], ["Total", "", "", "=SUM(D2:D2)"]]
                doc_table = None
                doc_paragraphs = [
                    "Business Analysis: Summary of generated report data.",
                    "Conclusion: Report generated and verified.",
                ]
                pdf_lines = list(doc_paragraphs)

            subtasks: list[SubtaskSpec] = []
            folder_sid_map: dict[str, str] = {}
            for idx, f_rel in enumerate(req_folders, 1):
                fsid = f"sub-{idx}"
                parent_rel = str(Path(f_rel).parent).replace("\\", "/")
                deps = [folder_sid_map[parent_rel]] if parent_rel in folder_sid_map else ([] if idx == 1 else [f"sub-{idx - 1}"])
                folder_sid_map[f_rel] = fsid
                subtasks.append(
                    SubtaskSpec(
                        subtask_id=fsid,
                        specialist="FilesDocumentsAgent",
                        action="create_folder",
                        params={"path": f_rel},
                        dependencies=deps,
                        resource_keys=[f"folder:{f_rel}"],
                    )
                )

            default_parent = req_folders[-1]
            target_file_paths = req_files if req_files else [
                f"{default_parent}/{fn}"
                for fn in (named_files if named_files else [f"file_{i}.txt" for i in range(1, max(1, min(requested_count, 10)) + 1)])
            ]

            research_sid: str | None = None
            wants_web_research = (
                ("research" in low_clean or "browser" in low_clean)
                and report_data is None
                and any(Path(fp).suffix.lower() in {".xlsx", ".docx", ".pdf"} for fp in target_file_paths)
            )
            if wants_web_research:
                m_city = re.search(r"\bin\s+([A-Z][a-zA-Z]+)\b", cleaned_raw)
                r_city = m_city.group(1) if m_city else "Indore"
                r_amenity = "cafe" if "cafe" in low_clean else "restaurant"
                m_lim = re.search(r"\btop\s+(\d+)\b", low_clean)
                r_limit = max(5, min(25, int(m_lim.group(1)))) if m_lim else 15
                research_sid = "sub-research-1"
                subtasks.append(
                    SubtaskSpec(
                        subtask_id=research_sid,
                        specialist="BrowserAgent",
                        action="run_skill",
                        params={
                            "skill": "web_business_research",
                            "query": f"{r_amenity}s in {r_city}",
                            "city": r_city,
                            "amenity": r_amenity,
                            "limit": r_limit,
                            "open_browser": True,
                        },
                        dependencies=[],
                        resource_keys=["browser:research"],
                    )
                )

            write_sids: list[str] = []
            for idx, fpath in enumerate(target_file_paths, 1):
                wsid = f"sub-write-{idx}"
                fn = Path(fpath).name
                ext = Path(fn).suffix.lower()
                stem = Path(fn).stem
                parent_rel = str(Path(fpath).parent).replace("\\", "/")
                parent_dep = folder_sid_map.get(parent_rel) or subtasks[-1].subtask_id
                write_deps = [parent_dep, research_sid] if research_sid else [parent_dep]
                if ext == ".xlsx":
                    subtasks.append(
                        SubtaskSpec(
                            subtask_id=wsid,
                            specialist="DataExcelAgent",
                            action="run_skill",
                            params={
                                "skill": "create_xlsx",
                                "path": fpath,
                                "sheet_name": "Cafe Database" if "cafe" in low_clean else sheet_name,
                                "rows": xlsx_rows,
                            },
                            dependencies=write_deps,
                            resource_keys=[f"file:{fpath}"],
                        )
                    )
                elif ext == ".docx":
                    subtasks.append(
                        SubtaskSpec(
                            subtask_id=wsid,
                            specialist="FilesDocumentsAgent",
                            action="run_skill",
                            params={
                                "skill": "create_docx",
                                "path": fpath,
                                "title": f"{r_city} {r_amenity.title()} Research Report" if research_sid else doc_title,
                                "paragraphs": doc_paragraphs,
                                "table_rows": doc_table,
                                "require_table": (report_data is not None or bool(research_sid)),
                            },
                            dependencies=write_deps,
                            resource_keys=[f"file:{fpath}"],
                        )
                    )
                elif ext == ".pdf":
                    subtasks.append(
                        SubtaskSpec(
                            subtask_id=wsid,
                            specialist="FilesDocumentsAgent",
                            action="run_skill",
                            params={
                                "skill": "create_pdf",
                                "path": fpath,
                                "title": f"{r_city} {r_amenity.title()} Research Report" if research_sid else doc_title,
                                "lines": pdf_lines,
                                "table_rows": doc_table,
                                "require_table": (report_data is not None or bool(research_sid)),
                            },
                            dependencies=write_deps,
                            resource_keys=[f"file:{fpath}"],
                        )
                    )
                elif ext == ".pptx":
                    subtasks.append(
                        SubtaskSpec(
                            subtask_id=wsid,
                            specialist="FilesDocumentsAgent",
                            action="run_skill",
                            params={"skill": "create_pptx", "path": fpath},
                            dependencies=[parent_dep],
                            resource_keys=[f"file:{fpath}"],
                        )
                    )
                else:
                    content = req_contents.get(fpath) or (
                        f"{stem} — MH Assistant Live Execution\n"
                        f"Project Folder: {Path(parent_rel).name}\n"
                        f"File: {fn}\n"
                        f"Summary: Relevant information for {stem} generated from task objective.\n"
                    )
                    subtasks.append(
                        SubtaskSpec(
                            subtask_id=wsid,
                            specialist="FilesDocumentsAgent",
                            action="file_write",
                            params={"path": fpath, "content": content},
                            dependencies=write_deps,
                            resource_keys=[f"file:{fpath}"],
                        )
                    )
                write_sids.append(wsid)

            last_deps = list(write_sids)
            open_sids: list[str] = []
            for idx, oa in enumerate(req.get("open_apps") or [], 1):
                app_n = str(oa.get("app") or "").lower()
                raw_target = str(oa.get("file") or "")
                matched_fp = next(
                    (fp for fp in target_file_paths if Path(fp).name.lower() == Path(raw_target).name.lower()),
                    raw_target or (target_file_paths[-1] if target_file_paths else ""),
                )
                dep_w = next(
                    (wsid for wsid, fp in zip(write_sids, target_file_paths) if fp == matched_fp),
                    write_sids[-1] if write_sids else "",
                )
                osid = f"sub-open-{idx}"
                subtasks.append(
                    SubtaskSpec(
                        subtask_id=osid,
                        specialist="ComputerOperatorAgent",
                        action="launch_app",
                        params={"app": app_n, "file_path": matched_fp},
                        dependencies=[dep_w] if dep_w else [],
                        resource_keys=[f"app:{app_n}:{matched_fp}"],
                    )
                )
                open_sids.append(osid)
            if open_sids:
                last_deps = [*last_deps, *open_sids]

            wants_read = any(k in low_clean for k in ("read", "padho", "dobara", "verify"))
            if wants_read:
                read_sids: list[str] = []
                for idx, (wsid, fpath) in enumerate(zip(write_sids, target_file_paths, strict=True), 1):
                    rsid = f"sub-read-{idx}"
                    ext = Path(fpath).suffix.lower()
                    if ext in {".xlsx", ".docx", ".pdf"}:
                        qa_params: dict[str, Any] = {"skill": "verify_office_pdf", "path": fpath}
                        if ext == ".xlsx":
                            qa_params["expected_sheet"] = "Cafe Database" if (research_sid and "cafe" in low_clean) else sheet_name
                            qa_params["expected_min_rows"] = 5 if research_sid else len(xlsx_rows)
                            qa_params["require_formulas"] = not bool(research_sid)
                        elif ext in {".docx", ".pdf"}:
                            terms_list = [doc_title.split("—")[0].strip()] if doc_title else []
                            terms_list.extend(["Business Analysis", "Conclusion"] if not research_sid else ["Executive Summary", "Business Opportunity Analysis"])
                            qa_params["expected_terms"] = [t for t in terms_list if t]
                            if report_data is not None:
                                qa_params["expected_customers"] = report_data.expected_customers()
                                qa_params["expected_metrics"] = report_data.expected_metrics()
                                if ext == ".docx":
                                    qa_params["expected_table_rows"] = len(report_data.records)
                        subtasks.append(
                            SubtaskSpec(
                                subtask_id=rsid,
                                specialist="QAAgent",
                                action="run_skill",
                                params=qa_params,
                                dependencies=[wsid, research_sid] if research_sid else [wsid],
                                resource_keys=[f"read:{fpath}"],
                            )
                        )
                    else:
                        subtasks.append(
                            SubtaskSpec(
                                subtask_id=rsid,
                                specialist="QAAgent",
                                action="file_read",
                                params={"path": fpath},
                                dependencies=[wsid],
                                resource_keys=[f"read:{fpath}"],
                            )
                        )
                    read_sids.append(rsid)
                last_deps = read_sids

                docx_f = next((p for p in target_file_paths if Path(p).suffix.lower() == ".docx"), None)
                pdf_f = next((p for p in target_file_paths if Path(p).suffix.lower() == ".pdf"), None)
                if docx_f and pdf_f and report_data is not None:
                    subtasks.append(
                        SubtaskSpec(
                            subtask_id="sub-qa-cross",
                            specialist="QAAgent",
                            action="run_skill",
                            params={
                                "skill": "verify_cross_format",
                                "docx_path": docx_f,
                                "pdf_path": pdf_f,
                                "expected_customers": report_data.expected_customers(),
                                "expected_metrics": report_data.expected_metrics(),
                                "expected_terms": [doc_title.split("—")[0].strip(), "Business Analysis", "Conclusion"],
                            },
                            dependencies=list(write_sids),
                            resource_keys=[f"qa-cross:{docx_f}:{pdf_f}"],
                        )
                    )
                    last_deps = [*read_sids, "sub-qa-cross"]

            if any(k in low_clean for k in ("verify", "check output", "teeno")):
                subtasks.append(
                    SubtaskSpec(
                        subtask_id="sub-verify",
                        specialist="QAAgent",
                        action="file_list",
                        params={"path": req_folders[0]},
                        dependencies=last_deps,
                        resource_keys=[f"qa:{req_folders[0]}"],
                    )
                )
            return subtasks

        # 2B. Research + Multi-Format Report without explicit folder creation (e.g., Indore business research)
        is_read_only_audit = any(
            phrase in low_clean
            for phrase in (
                "read-only",
                "read only",
                "forensic verification",
                "forensic audit",
                "koi naya research task start mat karo",
                "existing files modify mat karo",
                "do not modify",
                "no code changes",
            )
        )
        wants_research_doc = (
            not is_read_only_audit
            and ("research" in low_clean or "browser" in low_clean)
            and any(k in low_clean for k in ("excel", ".xlsx", "word", ".docx", "pdf", "report"))
        )
        if wants_research_doc:
            m_topic = re.search(r"Topic\s*:\s*([^\r\n]+)", cleaned_raw, flags=re.IGNORECASE)
            topic_txt = m_topic.group(1).strip() if m_topic else cleaned_raw[:100]
            m_city = re.search(r"\b(?:in|for|ke)\s+([A-Z][a-zA-Z]+)\b", cleaned_raw)
            r_city = m_city.group(1) if m_city and m_city.group(1).lower() not in {"topic", "excel", "word", "pdf", "browser"} else (
                "Indore" if "indore" in low_clean else "Indore"
            )
            r_amenity = "cafe" if "cafe" in low_clean else ("digital marketing video production" if ("digital marketing" in low_clean or "video production" in low_clean) else "business")
            m_explicit_xlsx = re.search(r"([A-Za-z]:\\[^\r\n\"']+\.xlsx)", cleaned_raw, flags=re.IGNORECASE)
            folder_out = str(Path(m_explicit_xlsx.group(1)).parent) if m_explicit_xlsx else "Desktop/MH_Research_Report"
            subtasks = [
                SubtaskSpec(
                    subtask_id="sub-folder-1",
                    specialist="FilesDocumentsAgent",
                    action="create_folder",
                    params={"path": folder_out},
                    dependencies=[],
                    resource_keys=[f"folder:{folder_out}"],
                ),
                SubtaskSpec(
                    subtask_id="sub-research-1",
                    specialist="BrowserAgent",
                    action="run_skill",
                    params={
                        "skill": "web_business_research",
                        "query": f"{topic_txt} {r_city}".strip(),
                        "city": r_city,
                        "amenity": r_amenity,
                        "limit": 10,
                        "open_browser": True,
                    },
                    dependencies=[],
                    resource_keys=["browser:research"],
                ),
            ]
            write_sids: list[str] = []
            qa_sids: list[str] = []
            formats: list[tuple[str, str, str]] = []
            if "excel" in low_clean or ".xlsx" in low_clean:
                formats.append(("DataExcelAgent", "create_xlsx", f"{folder_out}/Research_Data.xlsx"))
            if "word" in low_clean or ".docx" in low_clean or "report" in low_clean:
                formats.append(("FilesDocumentsAgent", "create_docx", f"{folder_out}/Research_Report.docx"))
            if "pdf" in low_clean:
                formats.append(("FilesDocumentsAgent", "create_pdf", f"{folder_out}/Research_Report.pdf"))
            for idx, (sp, sk, fp) in enumerate(formats, 1):
                wsid = f"sub-write-{idx}"
                qsid = f"sub-read-{idx}"
                wparams: dict[str, Any] = {"skill": sk, "path": fp}
                if sk == "create_xlsx":
                    wparams["sheet_name"] = "Research Summary"
                    wparams["rows"] = [["Source", "Topic", "Finding"]]
                else:
                    wparams["title"] = f"{r_city} Business Research Report"
                    wparams["require_table"] = True
                subtasks.append(
                    SubtaskSpec(
                        subtask_id=wsid,
                        specialist=sp,
                        action="run_skill",
                        params=wparams,
                        dependencies=["sub-folder-1", "sub-research-1"],
                        resource_keys=[f"file:{fp}"],
                    )
                )
                write_sids.append(wsid)
                subtasks.append(
                    SubtaskSpec(
                        subtask_id=qsid,
                        specialist="QAAgent",
                        action="run_skill",
                        params={"skill": "verify_office_pdf", "path": fp, "expected_terms": [r_city]},
                        dependencies=[wsid, "sub-research-1"],
                        resource_keys=[f"read:{fp}"],
                    )
                )
                qa_sids.append(qsid)
            return subtasks

        # 3. General compound clause splitter (newlines, periods, conjunctions)
        parts = [
            p.strip()
            for p in re.split(r"[\r\n.]+|\b(?:and|aur|then|phir|uske baad|after that)\b|,", cleaned_raw, flags=re.IGNORECASE)
            if p.strip()
        ]
        subtasks = []
        prev_id: str | None = None
        folder_ctx = "Desktop"
        created_files: list[tuple[str, str]] = []  # (subtask_id, path)

        for idx, part in enumerate(parts, 1):
            low = part.lower()
            sid = f"sub-{idx}"
            # Do NOT match filenames like Status.txt as system_status()
            if (
                not re.search(r"\b[a-z0-9_-]+\.[a-z]{2,5}\b", low)
                and any(k in low for k in ("system status", "pc status", "check status", "cpu", "ram", "battery"))
            ):
                subtasks.append(SubtaskSpec(subtask_id=sid, specialist="ComputerOperatorAgent", action="system_status", resource_keys=["sys"]))
            elif any(k in low for k in ("list windows", "open windows")):
                subtasks.append(SubtaskSpec(subtask_id=sid, specialist="ComputerOperatorAgent", action="list_windows", resource_keys=["win"]))
            elif (
                "folder" in low
                and any(k in low for k in ("create", "make", "banao", "banaye"))
                and not any(neg in low for neg in ("nahi banana", "nahi banao", "mat banana", "mat banao", "no extra"))
                and "folder structure" not in low
            ):
                m = re.search(r"\b([A-Za-z0-9_.-]+)\s+folder\b", part, flags=re.IGNORECASE) or re.search(
                    r"(?:folder\s+(?:named\s+)?|named\s+)([a-z0-9 _.-]+)$", part, flags=re.IGNORECASE
                )
                fname = m.group(1).strip() if m else ""
                bad_names = {"a", "an", "ek", "new", "the", "create", "make", "banao", "requested", "existing", "correct", "extra", "sirf", "koi"}
                if not fname or fname.lower() in bad_names:
                    continue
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
                m_cnt_p = re.search(r"\b(\d+|one|two|three|four|five|ek|do|teen|char|paanch)\s+files?\b", low)
                tok = m_cnt_p.group(1) if m_cnt_p else "1"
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
                for fsid, fpath in created_files:
                    for st in subtasks:
                        if st.subtask_id == fsid:
                            st.params["content"] = f"Relevant content for {Path(fpath).name}: {part[:120]}"
                continue
            elif any(v in low for v in ("read", "padho")) and ("file" in low or "teeno" in low) and created_files:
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
            goal_clean = (brief.goal or "").strip()
            low_goal = goal_clean.lower()
            is_ambiguous = (
                len(goal_clean) < 3
                or low_goal in {"do work", "work", "help", "task", "kaam karo", "kuch karo", "test"}
            )
            if not is_ambiguous:
                # Unknown-task research: check Personal Knowledge Base & public docs before asking user
                allow_web = bool((brief.context or {}).get("allow_web_research", True))
                dossier = self.research_engine.investigate(goal_clean, allow_web=allow_web)
                if dossier.known_facts or dossier.researched_facts:
                    facts_txt = "\n".join(
                        dossier.known_facts[:3] + [f"{r['source']}: {r['summary']}" for r in dossier.researched_facts[:2]]
                    )
                    if dossier.researched_facts:
                        self.research_engine.save_workflow_knowledge(
                            title=f"Research: {goal_clean[:60]}",
                            summary=facts_txt,
                            source_ref=str(dossier.researched_facts[0].get("source") or "external_research"),
                        )
                    self._emit(tid, "completed", "research_knowledge", 100, facts_txt)
                    return CoordinatorDeliverable(
                        task_id=tid,
                        status="completed",
                        summary=facts_txt,
                        specialists_used=["ResearchAgent", "KnowledgeManagementAgent"],
                        verified=True,
                    )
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

        # Plan Validation Gate: reject incomplete, dummy-substituted, or invalid plans before execution
        plan_errors = self.validate_plan(brief.goal, subtasks)
        if plan_errors:
            err_msg = "; ".join(plan_errors)
            self._emit(tid, "failed", "plan_validation_gate", 20, f"Plan rejected: {err_msg}", error=err_msg)
            return CoordinatorDeliverable(
                task_id=tid,
                status="failed",
                summary=f"Plan validation failed: {err_msg}",
                clarification_question=err_msg,
                verified=False,
            )

        desktop_dir = Path.home() / "Desktop"
        pre_desktop_snapshot = (
            {p.resolve() for p in desktop_dir.iterdir()} if desktop_dir.is_dir() else set()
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

            raw_results = await asyncio.gather(
                *(self._dispatch_one(s, shared_context) for s in batch),
                return_exceptions=True,
            )
            results: list[HandoffResult] = []
            for s, r in zip(batch, raw_results, strict=True):
                if isinstance(r, BaseException):
                    results.append(
                        HandoffResult(
                            subtask_id=s.subtask_id,
                            specialist=self.resolve_specialist(s.specialist),
                            status="failed",
                            confidence=0.0,
                            error=f"RuntimeException ({type(r).__name__}): {r}",
                        )
                    )
                else:
                    results.append(r)
            subtask_by_id = {s.subtask_id: s for s in subtasks}
            audit = getattr(getattr(self.local_engine, "router", None), "audit", None)
            for sub, res in zip(batch, results, strict=True):
                if audit is not None:
                    audit.log(
                        "specialist_subtask_result",
                        task_id=tid,
                        subtask_id=sub.subtask_id,
                        specialist=res.specialist,
                        action=sub.action,
                        skill=(sub.params or {}).get("skill"),
                        path=(sub.params or {}).get("path"),
                        rows_received=len((sub.params or {}).get("table_rows") or []),
                        status=res.status,
                        error=res.error[:200] if res.error else "",
                    )
                # QA failure -> RecoveryAgent regenerates defective upstream deliverable before re-running QA
                is_qa_verify = (
                    self.resolve_specialist(sub.specialist) == "QAAgent"
                    and sub.action == "run_skill"
                    and str((sub.params or {}).get("skill") or "") in {"verify_office_pdf", "verify_cross_format"}
                )
                if res.status == "failed":
                    first_err = res.error or "Subtask failed"
                    rec_plan = self.recovery_engine.diagnose_and_plan_recovery(
                        subtask_action=sub.action,
                        params=sub.params,
                        error_text=first_err,
                        attempt=1,
                        is_qa_verify=is_qa_verify,
                    )
                    strategy = str(rec_plan.get("strategy") or "safe_stop")
                    try:
                        from .persistence import get_operator_db
                        _rec_db = get_operator_db()
                    except Exception:
                        _rec_db = None

                    async def _safe_retry(target_sub: SubtaskSpec) -> HandoffResult:
                        try:
                            return await self._dispatch_one(target_sub, shared_context)
                        except BaseException as exc:  # noqa: BLE001
                            return HandoffResult(
                                subtask_id=target_sub.subtask_id,
                                specialist=self.resolve_specialist(target_sub.specialist),
                                status="failed",
                                confidence=0.0,
                                error=f"RuntimeException ({type(exc).__name__}): {exc}",
                            )

                    if strategy == "regenerate_upstream_deliverable" and is_qa_verify:
                        gen_deps = [
                            subtask_by_id[d]
                            for d in sub.dependencies
                            if d in subtask_by_id and subtask_by_id[d].action in {"run_skill", "file_write"}
                        ]
                        if gen_deps:
                            self._emit(
                                tid,
                                "debugging",
                                f"recover:{sub.subtask_id}",
                                pct,
                                f"RecoveryAgent regenerating defective output for '{sub.subtask_id}' (strategy={strategy})...",
                                subagents=sorted({*assigned_agents, "RecoveryAgent"}),
                                plan_steps=_snapshot_steps(),
                                completed_count=len(completed_ids),
                                total_count=len(subtasks),
                                error=first_err,
                            )
                            for gsub in gen_deps:
                                gres = await _safe_retry(gsub)
                                handoffs.append(gres)
                                if "RecoveryAgent" not in used_specialists:
                                    used_specialists.append("RecoveryAgent")
                            res = await _safe_retry(sub)
                    elif strategy == "ensure_parent_dir_and_retry":
                        raw_target = str((sub.params or {}).get("path") or "").strip()
                        if raw_target:
                            from pathlib import Path as _P
                            parent_p = str(_P(raw_target).parent)
                            self._emit(
                                tid,
                                "debugging",
                                f"recover:{sub.subtask_id}",
                                pct,
                                f"RecoveryAgent creating missing parent '{parent_p}' before retry...",
                                subagents=sorted({*assigned_agents, "RecoveryAgent"}),
                                plan_steps=_snapshot_steps(),
                                completed_count=len(completed_ids),
                                total_count=len(subtasks),
                                error=first_err,
                            )
                            await self.local_engine.execute_action(
                                "create_folder",
                                {"path": parent_p},
                                source="RecoveryAgent",
                                confirmed=True,
                            )
                            if "RecoveryAgent" not in used_specialists:
                                used_specialists.append("RecoveryAgent")
                            res = await _safe_retry(sub)
                    elif strategy == "backoff_retry":
                        self._emit(
                            tid,
                            "debugging",
                            f"retry:{sub.action}",
                            pct,
                            f"Retrying '{sub.subtask_id}' after {rec_plan['category'].value} error...",
                            subagents=assigned_agents,
                            plan_steps=_snapshot_steps(),
                            completed_count=len(completed_ids),
                            total_count=len(subtasks),
                            error=first_err,
                        )
                        await asyncio.sleep(0.02)
                        res = await _safe_retry(sub)
                    else:
                        # Non-reversible error (PERMISSION / DEPENDENCY / COMMAND) -> Safe Stop, never blindly repeat
                        res.error = f"{first_err} | Safe stop: {rec_plan.get('next_required_action', '')}".strip(" |")

                    recovered_ok = res.status == "completed"
                    self.recovery_engine.persist_recovery_event(
                        _rec_db,
                        task_id=tid,
                        subtask_id=sub.subtask_id,
                        category=rec_plan["category"],
                        root_cause=str(rec_plan.get("root_cause") or first_err),
                        strategy=strategy,
                        recovered=recovered_ok,
                        attempt=1,
                        detail={"next_required_action": rec_plan.get("next_required_action", "")},
                    )
                    if recovered_ok and self.memory_engine is not None and getattr(self.memory_engine, "enabled", False):
                        self.memory_engine.record_error_fix(
                            first_err,
                            f"Recovered via {strategy} on {res.specialist}:{sub.action}",
                            specialist=res.specialist,
                            verified=True,
                        )

                handoffs.append(res)
                tokens_used += res.tokens_used
                if res.specialist not in used_specialists:
                    used_specialists.append(res.specialist)
                try:
                    from .agents import AgentMessage

                    self.message_bus.post(
                        AgentMessage(
                            task_id=tid,
                            sender_agent=res.specialist,
                            receiver_agent="MainAgentCoordinator",
                            message_type="result_delivery" if res.status == "completed" else "failure_notification",
                            input_data={"subtask_id": sub.subtask_id, "action": sub.action},
                            output_data=dict(res.data) if isinstance(res.data, dict) else {},
                            evidence_refs=[str(res.data.get("path"))] if isinstance(res.data, dict) and res.data.get("path") else [],
                            status=res.status,
                            error=res.error,
                        )
                    )
                    if sub.action == "run_skill" and (sub.params or {}).get("skill"):
                        self.skill_registry.record_evaluation(
                            str(sub.params["skill"]),
                            success=(res.status == "completed"),
                            failure_type="" if res.status == "completed" else (res.error or "skill_error")[:120],
                        )
                    if getattr(self.message_bus, "db", None) is not None and hasattr(self.message_bus.db, "record_agent_performance"):
                        self.message_bus.db.record_agent_performance(
                            agent_id=res.specialist,
                            success=(res.status == "completed"),
                            last_error="" if res.status == "completed" else res.error,
                        )
                except Exception:
                    pass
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
                        min(99, max(0, pct)),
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
            is_folder = st.action == "create_folder"
            is_file = st.action == "file_write" or (
                st.action == "run_skill"
                and str((st.params or {}).get("skill") or "") in {"create_docx", "create_xlsx", "create_pptx", "create_pdf"}
            )
            if not (is_folder or is_file):
                continue
            raw_p = str((st.params or {}).get("path") or "").strip()
            if not raw_p:
                continue
            resolved_p = str(router._resolve_user_path(raw_p)) if router is not None else raw_p
            if is_folder:
                exp_folders.append(resolved_p)
            else:
                exp_files.append(resolved_p)

        task_created_paths: list[str] = []
        for h in handoffs:
            if h.status == "completed" and isinstance(h.data, dict):
                cp = h.data.get("created") or h.data.get("path")
                if isinstance(cp, str) and cp.strip() and cp not in task_created_paths:
                    # Only track created/written outputs, not read/list paths
                    st_match = next((s for s in subtasks if s.subtask_id == h.subtask_id), None)
                    if st_match and st_match.action in {"create_folder", "file_write", "run_skill"}:
                        task_created_paths.append(cp)
        if desktop_dir.is_dir():
            for p in desktop_dir.iterdir():
                if p.resolve() not in pre_desktop_snapshot and str(p) not in task_created_paths:
                    task_created_paths.append(str(p))

        app_launch_evidence: list[dict[str, Any]] = []
        for h in handoffs:
            st_match = next((s for s in subtasks if s.subtask_id == h.subtask_id), None)
            if st_match and st_match.action == "launch_app" and isinstance(h.data, dict):
                app_launch_evidence.append({
                    "app": h.data.get("app") or (st_match.params or {}).get("app"),
                    "file_path": h.data.get("file_path") or (st_match.params or {}).get("file_path") or "",
                    "pid": h.data.get("pid"),
                    "status": h.status,
                })

        ver = verify_task_completion(
            expected_folders=exp_folders,
            expected_files=exp_files,
            expected_contents={
                str(router._resolve_user_path(str((_rst.params or {}).get("path") or "")))
                if router is not None
                else str((_rst.params or {}).get("path") or ""): str((_rst.params or {}).get("content") or "")
                for st in subtasks
                for _rst in (self._resolve_handoff_params(st, shared_context),)
                if _rst.action == "file_write" and (_rst.params or {}).get("path") and (_rst.params or {}).get("content")
            },
            original_goal=brief.goal,
            path_resolver=(router._resolve_user_path if router is not None else None),
            task_created_paths=task_created_paths,
            app_launch_evidence=app_launch_evidence,
        )
        if not ver["verified"]:
            parts_note: list[str] = []
            missing_list = [*ver["missing_folders"], *ver["missing_files"]]
            if missing_list:
                parts_note.append(f"Missing outputs: {', '.join(missing_list)}")
            if ver.get("content_mismatches"):
                parts_note.append(f"Content mismatch: {', '.join(ver['content_mismatches'])}")
            if ver.get("unexpected_items"):
                parts_note.append(f"Unexpected items: {', '.join(ver['unexpected_items'])}")
            if ver.get("missing_app_launches"):
                parts_note.append(f"Missing app launch: {', '.join(ver['missing_app_launches'])}")
            missing_note = "; ".join(parts_note) or "Verification failed."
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

    @staticmethod
    def _resolve_handoff_params(
        subtask: SubtaskSpec, shared_context: dict[str, Any] | None
    ) -> SubtaskSpec:
        """Resolve {{subtask_id.key}} refs and search_files matches from prior specialist handoffs."""
        if not shared_context:
            return subtask
        import re
        from pathlib import Path

        params = dict(subtask.params or {})
        for k, v in list(params.items()):
            if isinstance(v, str) and "{{" in v:
                def _sub(m: re.Match[str]) -> str:
                    ref = m.group(1).strip()
                    parts = ref.split(".", 1)
                    if len(parts) == 2 and isinstance(shared_context.get(parts[0]), dict):
                        val = shared_context[parts[0]].get(parts[1])
                        if isinstance(val, list) and val:
                            return str(val[0])
                        if val is not None:
                            return str(val)
                    return m.group(0)

                params[k] = re.sub(r"\{\{([^}]+)\}\}", _sub, v)

        if subtask.action in {"file_read", "file_list"}:
            raw_p = str(params.get("path") or "").strip()
            target_name = Path(raw_p).name.lower() if raw_p else ""
            discovered_paths: list[str] = []
            for dep_id in subtask.dependencies:
                dep_data = shared_context.get(dep_id)
                if isinstance(dep_data, dict):
                    for m in (dep_data.get("matches") or []):
                        if isinstance(m, str) and m.strip():
                            discovered_paths.append(m.strip())
                    if isinstance(dep_data.get("path"), str) and subtask.action == "file_list":
                        discovered_paths.append(dep_data["path"])
            if not discovered_paths:
                for ctx_val in shared_context.values():
                    if isinstance(ctx_val, dict):
                        for m in (ctx_val.get("matches") or []):
                            if isinstance(m, str) and m.strip():
                                discovered_paths.append(m.strip())
            if discovered_paths:
                exact = next((p for p in discovered_paths if Path(p).name.lower() == target_name), None)
                if exact:
                    params["path"] = exact
                elif not raw_p:
                    params["path"] = discovered_paths[0]

        # Inject live web_business_research outputs into downstream Excel/Word/PDF/References/QA subtasks
        for dep_id in subtask.dependencies:
            dep_data = shared_context.get(dep_id)
            if isinstance(dep_data, dict) and dep_data.get("skill") == "web_business_research":
                sk = str(params.get("skill") or "")
                has_real_rows = bool(dep_data.get("verified")) and int(dep_data.get("count") or 0) > 0
                if sk == "create_xlsx" and has_real_rows and dep_data.get("xlsx_rows"):
                    params["rows"] = dep_data["xlsx_rows"]
                elif sk == "create_docx" and has_real_rows:
                    if dep_data.get("table_rows"):
                        params["table_rows"] = dep_data["table_rows"]
                        params["require_table"] = True
                    if dep_data.get("paragraphs"):
                        params["paragraphs"] = dep_data["paragraphs"]
                elif sk == "create_pdf":
                    if dep_data.get("table_rows"):
                        params["table_rows"] = dep_data["table_rows"]
                        params["require_table"] = True
                    if dep_data.get("lines"):
                        params["lines"] = dep_data["lines"]
                elif subtask.action == "file_write" and any(
                    k in str(params.get("path") or "").lower() for k in ("source", "reference", "url")
                ):
                    if dep_data.get("source_references_text"):
                        params["content"] = dep_data["source_references_text"]
                elif sk == "verify_office_pdf":
                    ext_qa = Path(str(params.get("path") or "")).suffix.lower()
                    if ext_qa in {".docx", ".pdf"} and dep_data.get("expected_terms"):
                        params["expected_terms"] = dep_data["expected_terms"]
                        if ext_qa == ".docx" and dep_data.get("count"):
                            params["expected_table_rows"] = int(dep_data["count"])

        if params == subtask.params:
            return subtask
        return SubtaskSpec(
            subtask_id=subtask.subtask_id,
            specialist=subtask.specialist,
            action=subtask.action,
            params=params,
            dependencies=list(subtask.dependencies),
            resource_keys=list(subtask.resource_keys),
            success_criteria=subtask.success_criteria,
            estimated_tokens=subtask.estimated_tokens,
        )

    async def _dispatch_one(self, subtask: SubtaskSpec, shared_context: dict[str, Any] | None = None) -> HandoffResult:
        resolved_subtask = self._resolve_handoff_params(subtask, shared_context)
        resolved = self.resolve_specialist(resolved_subtask.specialist)
        worker = self.workers.get(resolved)
        if worker is None:
            return HandoffResult(
                subtask_id=resolved_subtask.subtask_id,
                specialist=resolved_subtask.specialist,
                status="failed",
                confidence=0.0,
                error=f"Unknown specialist '{resolved_subtask.specialist}'.",
            )
        hints: list[str] = []
        if self.memory_engine is not None and getattr(self.memory_engine, "enabled", False):
            hints = self.memory_engine.get_context_for_specialist(resolved_subtask.action, resolved)
        return await worker.execute(resolved_subtask, memory_hints=hints)
