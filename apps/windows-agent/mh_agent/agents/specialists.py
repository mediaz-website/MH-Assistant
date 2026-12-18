"""Concrete implementations of all 11 Specialist Agents reusing existing MH Assistant engines."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from mh_protocol import ActionStatus
from .base import AgentTaskRequest, AgentTaskResponse, BaseAgent


class _EngineBackedAgent(BaseAgent):
    """Shared execution wrapper enforcing explicit allowed_permissions against LocalActionEngine."""

    async def execute(self, task: AgentTaskRequest) -> AgentTaskResponse:
        t0 = time.monotonic()
        if not self._initialized:
            self.initialize()
        if task.action not in self.allowed_permissions:
            return AgentTaskResponse(
                task_id=task.task_id,
                agent_id=self.agent_id,
                status="blocked",
                error=f"Action '{task.action}' is outside {self.agent_id} allowed_permissions.",
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        if self.local_engine is None:
            return AgentTaskResponse(
                task_id=task.task_id,
                agent_id=self.agent_id,
                status="blocked",
                error=f"{self.agent_id} has no LocalActionEngine bound.",
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        self._active_tasks += 1
        try:
            res = await self.local_engine.execute_action(
                task.action,
                dict(task.inputs),
                source=self.agent_id,
                confirmed=True,
            )
            ok = res.status == ActionStatus.COMPLETED
            data = dict(res.data or {})
            ev: list[str] = []
            for k in ("path", "file_path", "created", "source_url"):
                if data.get(k):
                    ev.append(str(data[k]))
            for u in (data.get("source_urls") or [])[:5]:
                if u:
                    ev.append(str(u))
            resp = AgentTaskResponse(
                task_id=task.task_id,
                agent_id=self.agent_id,
                status="completed" if ok else "failed",
                output_data=data,
                evidence_refs=ev,
                error=str(res.error or ""),
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
            )
            resp.observation = self.observe(task, resp)
            resp.verification = self.verify(task, resp)
            if not ok:
                self._last_error = resp.error
            return resp
        except Exception as exc:  # noqa: BLE001
            self._last_error = str(exc)
            return AgentTaskResponse(
                task_id=task.task_id,
                agent_id=self.agent_id,
                status="failed",
                error=str(exc),
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        finally:
            self._active_tasks = max(0, self._active_tasks - 1)


class BrowserResearchAgent(_EngineBackedAgent):
    agent_id = "BrowserResearchAgent"
    agent_name = "Browser & Web Research Agent"
    description = "Web searches, browser navigation, data extraction, and source-verified online research."
    capabilities = ("web_search", "browser_automation", "url_fetch", "source_collection")
    supported_tasks = ("research", "browser", "website", "search", "web", "scrape", "indore", "companies")
    required_tools = ("browser_open", "browser_automate", "web_fetch", "run_skill")
    allowed_permissions = ("browser_open", "browser_automate", "web_fetch", "run_skill")
    role_instructions = "Collect real online evidence with source URLs; detect login/CAPTCHA blocks; never fabricate facts."


class ComputerOperatorAgent(_EngineBackedAgent):
    agent_id = "ComputerOperatorAgent"
    agent_name = "Windows Computer Operator Agent"
    description = "Desktop application launching, window focus, keyboard/mouse UI automation, and screen observation."
    capabilities = ("app_launch", "window_management", "gui_automation", "screen_observation")
    supported_tasks = ("open", "notepad", "photoshop", "premiere", "window", "click", "type", "screenshot", "app")
    required_tools = ("launch_app", "close_app", "focus_window", "gui_input", "list_windows", "read_screen", "system_status", "run_skill")
    allowed_permissions = ("system_status", "list_windows", "launch_app", "close_app", "focus_window", "gui_input", "read_screen", "run_skill")
    role_instructions = "Operate Windows apps safely via allowlisted actions and verify active window/process state."


class FilesDocumentsAgent(_EngineBackedAgent):
    agent_id = "FilesDocumentsAgent"
    agent_name = "Files & Documents Agent"
    description = "Folder trees, exact text files, Word (.docx), PowerPoint (.pptx), and PDF generation/read-back."
    capabilities = ("folder_management", "file_io", "docx_generation", "pdf_generation", "pptx_generation")
    supported_tasks = ("folder", "file", "txt", "docx", "word", "pdf", "pptx", "document", "report")
    required_tools = ("create_folder", "file_write", "file_read", "file_list", "file_move", "file_rename", "run_skill")
    allowed_permissions = ("create_folder", "file_write", "file_read", "file_list", "file_move", "file_rename", "run_skill")
    role_instructions = "Preserve exact requested paths and content; generate real DOCX/PDF packages, never plain-text fakes."


class DataExcelAgent(_EngineBackedAgent):
    agent_id = "DataExcelAgent"
    agent_name = "Data & Excel Agent"
    description = "Real OOXML Excel (.xlsx) workbooks, CSV analysis, formulas, and numerical metrics."
    capabilities = ("xlsx_generation", "excel_formulas", "csv_analysis", "data_aggregation")
    supported_tasks = ("excel", "xlsx", "csv", "spreadsheet", "formula", "total", "average", "table", "data")
    required_tools = ("file_read", "file_list", "clipboard_op", "run_skill")
    allowed_permissions = ("file_read", "file_list", "clipboard_op", "run_skill")
    role_instructions = "Create real openpyxl workbooks with formulas (=SUM, =AVERAGE, =MAX, =MIN) and verify values."


class MediaAgent(_EngineBackedAgent):
    agent_id = "MediaAgent"
    agent_name = "Media & Creative Workflow Agent"
    description = "Image/media organization, resizing, and supported creative application workflows."
    capabilities = ("image_processing", "media_organization", "creative_app_check")
    supported_tasks = ("media", "image", "photo", "video", "audio", "resize", "photoshop", "premiere")
    required_tools = ("file_list", "launch_app", "focus_window", "run_skill")
    allowed_permissions = ("file_list", "launch_app", "focus_window", "run_skill")
    role_instructions = "Check installed creative tools first; never claim unsupported audio/video transcoding."


class CodingAgent(_EngineBackedAgent):
    agent_id = "CodingAgent"
    agent_name = "Coding & Software Engineering Agent"
    description = "Source inspection, code editing, project summaries, log diagnostics, and pytest execution."
    capabilities = ("code_read_write", "project_analysis", "test_execution", "git_inspection")
    supported_tasks = ("code", "python", "script", "debug", "test", "pytest", "repo", "git")
    required_tools = ("file_read", "file_write", "file_list", "create_folder", "run_terminal", "run_skill")
    allowed_permissions = ("file_read", "file_write", "file_list", "create_folder", "run_terminal", "run_skill")
    role_instructions = "Inspect dependencies before editing, preserve compatibility, and verify with targeted tests."


class SystemAgent(_EngineBackedAgent):
    agent_id = "SystemAgent"
    agent_name = "Windows System & Diagnostics Agent"
    description = "Windows system health, process inspection, installed app discovery, and power/environment checks."
    capabilities = ("system_diagnostics", "process_inspection", "installed_apps_discovery", "environment_check")
    supported_tasks = ("system", "cpu", "ram", "battery", "process", "installed", "environment", "service", "health")
    required_tools = ("system_status", "list_windows", "run_skill")
    allowed_permissions = ("system_status", "list_windows", "run_skill")
    role_instructions = "Use safe read-only diagnostics first; require approval for destructive or privileged changes."


class KnowledgeManagementAgent(BaseAgent):
    agent_id = "KnowledgeManagementAgent"
    agent_name = "Knowledge & Memory Agent"
    description = "Personal Knowledge Base search/ingestion, user preferences, SOPs, and scoped memory."
    capabilities = ("kb_search", "memory_lookup", "preference_storage", "sop_indexing")
    supported_tasks = ("knowledge", "kb", "memory", "sop", "preference", "remember", "recall")
    required_tools = ("personal_kb", "memory_engine")
    allowed_permissions = ("kb_search", "memory_save", "memory_lookup")
    role_instructions = "Maintain user isolation; never store raw secrets, passwords, or API keys."

    def __init__(self, local_engine: Any = None, *, kb: Any = None, memory_engine: Any = None) -> None:
        super().__init__(local_engine=local_engine)
        self.kb = kb
        self.memory_engine = memory_engine

    async def execute(self, task: AgentTaskRequest) -> AgentTaskResponse:
        t0 = time.monotonic()
        if not self._initialized:
            self.initialize()
        if task.action == "kb_search" and self.kb is not None:
            hits = self.kb.search(str(task.inputs.get("query") or task.objective), top_k=int(task.inputs.get("top_k") or 3))
            return AgentTaskResponse(
                task_id=task.task_id,
                agent_id=self.agent_id,
                status="completed",
                output_data={"hits": hits, "count": len(hits)},
                evidence_refs=[str(h.get("source_ref") or h.get("title") or "") for h in hits],
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        if task.action == "memory_lookup" and self.memory_engine is not None:
            hints = self.memory_engine.get_context_for_specialist(task.objective, str(task.inputs.get("specialist") or "all"))
            return AgentTaskResponse(
                task_id=task.task_id,
                agent_id=self.agent_id,
                status="completed",
                output_data={"hints": hints},
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        return AgentTaskResponse(
            task_id=task.task_id,
            agent_id=self.agent_id,
            status="completed",
            output_data={"note": "KnowledgeManagementAgent ready"},
            duration_ms=round((time.monotonic() - t0) * 1000, 2),
        )


class QAAgent(_EngineBackedAgent):
    agent_id = "QAAgent"
    agent_name = "Independent Quality Assurance Agent"
    description = "Independent filesystem, XLSX/DOCX/PDF read-back, cross-format, and requirement-to-evidence QA."
    capabilities = ("independent_qa", "office_pdf_verification", "content_comparison", "no_extras_audit")
    supported_tasks = ("verify", "qa", "audit", "validate", "check", "inspect", "readback")
    required_tools = ("file_read", "file_list", "read_screen", "run_skill")
    allowed_permissions = ("file_read", "file_list", "read_screen", "run_skill")
    role_instructions = "Never trust creator agent claims; verify actual disk/app evidence against original user requirements."

    def verify_requirements(
        self,
        *,
        original_goal: str,
        expected_folders: list[str] | None = None,
        expected_files: list[str] | None = None,
        expected_contents: dict[str, str] | None = None,
        app_launch_evidence: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        from mh_agent.task_lifecycle import verify_task_completion

        return verify_task_completion(
            expected_folders=expected_folders,
            expected_files=expected_files,
            expected_contents=expected_contents,
            original_goal=original_goal,
            app_launch_evidence=app_launch_evidence,
        )


class RecoveryAgent(_EngineBackedAgent):
    agent_id = "RecoveryAgent"
    agent_name = "Failure Diagnosis & Recovery Agent"
    description = "Diagnoses failed actions, repairs missing prerequisites, switches strategy, and enforces retry bounds."
    capabilities = ("error_diagnosis", "parent_folder_repair", "strategy_switch", "bounded_retry")
    supported_tasks = ("recover", "retry", "repair", "fix", "diagnose")
    required_tools = ("file_read", "file_list", "create_folder", "run_skill")
    allowed_permissions = ("file_read", "file_list", "create_folder", "run_skill")
    role_instructions = "Never blindly repeat the same failed operation; diagnose root cause and switch strategy."


class APIIntegrationAgent(BaseAgent):
    agent_id = "APIIntegrationAgent"
    agent_name = "API & Model Provider Integration Agent"
    description = "Discovers configured AI/external API providers, tracks health/rate-limits, and selects fallbacks."
    capabilities = ("provider_discovery", "model_selection", "rate_limit_fallback", "health_check")
    supported_tasks = ("api", "provider", "model", "openai", "gemini", "groq", "anthropic", "ollama")
    required_tools = ("capability_registry", "model_router")
    allowed_permissions = ("provider_health", "select_model")
    role_instructions = "Never log or expose secret keys; respect configured provider privacy and rate limits."

    def __init__(self, local_engine: Any = None, *, model_router: Any = None, capability_registry: Any = None) -> None:
        super().__init__(local_engine=local_engine)
        self.model_router = model_router
        self.capability_registry = capability_registry

    async def execute(self, task: AgentTaskRequest) -> AgentTaskResponse:
        t0 = time.monotonic()
        if not self._initialized:
            self.initialize()
        if self.model_router is not None:
            health = self.model_router.provider_health()
            spec = self.model_router.select_model(task.objective)
            return AgentTaskResponse(
                task_id=task.task_id,
                agent_id=self.agent_id,
                status="completed",
                output_data={
                    "provider_health": health,
                    "selected_provider": spec.provider,
                    "selected_model": spec.model_id,
                    "tier": spec.tier,
                },
                evidence_refs=[f"{spec.provider}:{spec.model_id}"],
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        return AgentTaskResponse(
            task_id=task.task_id,
            agent_id=self.agent_id,
            status="blocked",
            error="MultiModelRouter not configured.",
            duration_ms=round((time.monotonic() - t0) * 1000, 2),
        )
