"""Manager-Supervised Collaborative Multi-Agent Orchestrator.

Extends the existing `AgentMessageBus`, `AgentRegistry`, `ScreenObserverAgent`,
and `ComputerOperatorAgent` without creating any duplicate agents or message bus.
Enforces permissions, delegation depth, dedup, cancellation, app locks, and
honest OCR confidence classification.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from .base import AgentMessage
from .message_bus import AgentMessageBus, AssistanceRequest, AssistanceResponse

# Centralized Capability & Collaboration Matrix for all 13 MH Assistant agents.
DEFAULT_COLLABORATION_MATRIX: dict[str, dict[str, Any]] = {
    "AgenticAIManager": {
        "capabilities": ["task_planning", "delegation", "collaboration_supervision", "verification_gate"],
        "can_request_from": ["*"],
        "provides_assistance_for": ["delegation", "task_planning"],
        "requires_permission": [],
    },
    "BrowserResearchAgent": {
        "capabilities": ["internet_research", "lead_discovery", "public_contact_extraction", "source_attribution"],
        "can_request_from": ["ScreenObserverAgent", "ComputerOperatorAgent", "DataExcelAgent", "KnowledgeManagementAgent", "RecoveryAgent"],
        "provides_assistance_for": ["internet_research", "source_evidence_lookup", "lead_discovery"],
        "requires_permission": ["public_web"],
    },
    "ScreenObserverAgent": {
        "capabilities": ["screen_observation", "ocr_text_extraction", "ui_element_detection", "page_state_observation", "visual_verification"],
        "can_request_from": ["KnowledgeManagementAgent"],
        "provides_assistance_for": ["visual_extraction", "screen_observation", "ocr_text_extraction", "visual_verification"],
        "requires_permission": ["observe_screen"],
    },
    "ComputerOperatorAgent": {
        "capabilities": ["mouse_click", "keyboard_input", "scroll", "copy_paste", "window_switch", "browser_navigation", "app_interaction"],
        "can_request_from": ["ScreenObserverAgent", "RecoveryAgent"],
        "provides_assistance_for": ["scroll", "click", "copy_paste", "browser_navigation", "window_switch", "computer_operation"],
        "requires_permission": ["computer_control"],
    },
    "DataExcelAgent": {
        "capabilities": ["data_cleaning", "deduplication", "categorization", "excel_workbook", "google_sheets"],
        "can_request_from": ["BrowserResearchAgent", "FilesDocumentsAgent", "QAAgent"],
        "provides_assistance_for": ["excel_workbook", "data_cleaning", "lead_export"],
        "requires_permission": ["filesystem_write"],
    },
    "FilesDocumentsAgent": {
        "capabilities": ["file_operations", "document_extraction", "docx_pdf", "file_conversion"],
        "can_request_from": ["ComputerOperatorAgent", "DataExcelAgent", "QAAgent"],
        "provides_assistance_for": ["file_operations", "document_extraction", "docx_pdf"],
        "requires_permission": ["filesystem_write"],
    },
    "QAAgent": {
        "capabilities": ["output_verification", "spreadsheet_validation", "research_quality_check"],
        "can_request_from": ["ScreenObserverAgent", "ComputerOperatorAgent", "BrowserResearchAgent"],
        "provides_assistance_for": ["output_verification", "spreadsheet_validation"],
        "requires_permission": ["filesystem_read"],
    },
    "RecoveryAgent": {
        "capabilities": ["error_analysis", "recovery_strategy", "retry_management", "agent_reassignment"],
        "can_request_from": ["ScreenObserverAgent", "SystemAgent", "AgenticAIManager"],
        "provides_assistance_for": ["error_analysis", "recovery_strategy"],
        "requires_permission": [],
    },
    "CodingAgent": {
        "capabilities": ["code_generation", "debugging", "testing", "git_operations"],
        "can_request_from": ["ComputerOperatorAgent", "FilesDocumentsAgent", "QAAgent"],
        "provides_assistance_for": ["code_generation", "debugging"],
        "requires_permission": ["filesystem_write"],
    },
    "KnowledgeManagementAgent": {
        "capabilities": ["kb_retrieval", "shared_context", "knowledge_organization"],
        "can_request_from": ["FilesDocumentsAgent"],
        "provides_assistance_for": ["kb_retrieval", "business_context"],
        "requires_permission": ["kb_read"],
    },
    "SystemAgent": {
        "capabilities": ["system_info", "system_health", "service_management"],
        "can_request_from": ["RecoveryAgent"],
        "provides_assistance_for": ["system_health", "service_management"],
        "requires_permission": ["system_read"],
    },
    "MediaAgent": {
        "capabilities": ["image_workflow", "video_workflow", "media_organization"],
        "can_request_from": ["ComputerOperatorAgent", "FilesDocumentsAgent"],
        "provides_assistance_for": ["image_workflow", "video_workflow"],
        "requires_permission": ["filesystem_write"],
    },
    "APIIntegrationAgent": {
        "capabilities": ["api_discovery", "api_integration", "connectivity_check"],
        "can_request_from": ["SystemAgent", "RecoveryAgent"],
        "provides_assistance_for": ["api_integration", "connectivity_check"],
        "requires_permission": ["network_api"],
    },
}

_SENSITIVE_SCREEN_TERMS: tuple[str, ...] = (
    "password", "one-time password", "enter otp", "2fa code", "cvv", "secret key", "private key",
)


def classify_ocr_confidence(text: str, confidence: float | None = None) -> dict[str, Any]:
    """Classify OCR text honestly: clear | partial | uncertain | unavailable (never fabricates)."""
    cleaned = (text or "").strip()
    if not cleaned:
        return {"clarity": "unavailable", "text": "", "confidence": 0.0, "verified": False}
    if any(term in cleaned.lower() for term in _SENSITIVE_SCREEN_TERMS):
        return {"clarity": "blocked_sensitive", "text": "", "confidence": 0.0, "verified": False}
    if confidence is not None:
        if confidence >= 0.85:
            return {"clarity": "clear", "text": cleaned, "confidence": round(confidence, 3), "verified": False}
        if confidence >= 0.55:
            return {"clarity": "partial", "text": cleaned, "confidence": round(confidence, 3), "verified": False}
        return {"clarity": "uncertain", "text": cleaned, "confidence": round(confidence, 3), "verified": False}
    # Heuristic fallback when OCR engine provides no numeric score
    weird_ratio = sum(1 for c in cleaned if c in "~`|\\") / max(1, len(cleaned))
    if weird_ratio > 0.05 or len(cleaned) < 4:
        return {"clarity": "uncertain", "text": cleaned, "confidence": 0.4, "verified": False}
    return {"clarity": "clear", "text": cleaned, "confidence": 0.85, "verified": False}


class CollaborationOrchestrator:
    """Central Manager-supervised A2A collaboration coordinator."""

    def __init__(
        self,
        message_bus: AgentMessageBus,
        *,
        matrix: dict[str, dict[str, Any]] | None = None,
        enabled: bool = True,
        max_delegation_depth: int = 3,
        timeout_sec: float = 30.0,
    ) -> None:
        self.bus = message_bus
        self.matrix = matrix or dict(DEFAULT_COLLABORATION_MATRIX)
        self.enabled = enabled
        self.max_delegation_depth = max_delegation_depth
        self.timeout_sec = timeout_sec
        self._handlers: dict[str, Callable[[AssistanceRequest], dict[str, Any]]] = {}

    def register_handler(self, agent_id: str, handler: Callable[[AssistanceRequest], dict[str, Any]]) -> None:
        self._handlers[agent_id] = handler

    def resolve_target_agent(self, capability: str, preferred_agent: str = "") -> str:
        if preferred_agent and preferred_agent in self.matrix:
            return preferred_agent
        cap = (capability or "").strip().lower()
        for aid, spec in self.matrix.items():
            if cap in {c.lower() for c in spec.get("provides_assistance_for", [])}:
                return aid
            if cap in {c.lower() for c in spec.get("capabilities", [])}:
                return aid
        return ""

    def is_authorized(self, requester: str, target: str) -> bool:
        spec = self.matrix.get(requester)
        if spec is None:
            return False
        allowed = spec.get("can_request_from", [])
        return "*" in allowed or target in allowed

    def request_assistance(
        self,
        req: AssistanceRequest,
        *,
        screen_permission_granted: bool = False,
        computer_app_name: str = "",
    ) -> AssistanceResponse:
        """Manager-supervised assistance request with loop, dedup, permission, lock & cancel checks."""
        if not self.enabled:
            return self._record(req, AssistanceResponse(request_id=req.request_id, task_id=req.task_id, agent_id="AgenticAIManager", action_performed="authorization_check", status="rejected", error="Agent collaboration is disabled by policy."))

        if self.bus.is_cancelled(req.task_id):
            return self._record(req, AssistanceResponse(request_id=req.request_id, task_id=req.task_id, agent_id="AgenticAIManager", action_performed="cancellation_check", status="cancelled", error=f"Task {req.task_id} was cancelled."))

        if req.depth >= self.max_delegation_depth:
            return self._record(req, AssistanceResponse(request_id=req.request_id, task_id=req.task_id, agent_id="AgenticAIManager", action_performed="depth_check", status="depth_exceeded", error=f"Delegation depth {req.depth} exceeded limit {self.max_delegation_depth}."))

        if not self.bus.mark_request_seen(req):
            return self._record(req, AssistanceResponse(request_id=req.request_id, task_id=req.task_id, agent_id="AgenticAIManager", action_performed="dedup_check", status="duplicate", error="Duplicate assistance request suppressed."))

        target = self.resolve_target_agent(req.target_capability, req.target_agent)
        if not target:
            return self._record(req, AssistanceResponse(request_id=req.request_id, task_id=req.task_id, agent_id="AgenticAIManager", action_performed="resolve_agent", status="rejected", error=f"No specialist registered for capability '{req.target_capability}'."))

        if not self.is_authorized(req.requesting_agent, target):
            return self._record(req, AssistanceResponse(request_id=req.request_id, task_id=req.task_id, agent_id="AgenticAIManager", action_performed="permission_check", status="rejected", error=f"{req.requesting_agent} is not permitted to request assistance from {target}."))

        # ScreenObserver privacy & permission gate
        if target == "ScreenObserverAgent" and not screen_permission_granted:
            return self._record(req, AssistanceResponse(request_id=req.request_id, task_id=req.task_id, agent_id=target, action_performed="screen_permission_check", status="blocked", error="Screen observation permission is OFF."))

        # ComputerOperator app-level concurrency lock
        lock_acquired = False
        if target == "ComputerOperatorAgent" and computer_app_name:
            if not self.bus.acquire_app_lock(computer_app_name, req.requesting_agent):
                return self._record(req, AssistanceResponse(request_id=req.request_id, task_id=req.task_id, agent_id=target, action_performed="app_lock_check", status="blocked", error=f"App '{computer_app_name}' is currently locked by another agent."))
            lock_acquired = True

        # Persist assistance_request message
        self.bus.post(AgentMessage(
            task_id=req.task_id,
            sender_agent=req.requesting_agent,
            receiver_agent=target,
            message_type="assistance_request",
            input_data=req.to_dict(),
            status="pending",
            timestamp=time.time(),
        ))

        try:
            handler = self._handlers.get(target)
            if handler is None:
                return self._record(req, AssistanceResponse(request_id=req.request_id, task_id=req.task_id, agent_id=target, action_performed=req.target_capability, status="blocked", error=f"No live handler bound for {target}."))
            out = handler(req) or {}
            resp = AssistanceResponse(
                request_id=req.request_id,
                task_id=req.task_id,
                agent_id=target,
                action_performed=str(out.get("action_performed") or req.target_capability),
                status=str(out.get("status") or "completed"),
                result=dict(out.get("result") or {}),
                source_evidence=list(out.get("source_evidence") or ([req.current_url] if req.current_url else [])),
                error=str(out.get("error") or ""),
                verification_status=str(out.get("verification_status") or "unverified"),
            )
            if resp.status == "completed" and target == "ComputerOperatorAgent":
                # Invalidate cached observations after a UI/browser action changed the screen
                self.bus.invalidate_observations(req.task_id)
            return self._record(req, resp)
        except Exception as exc:
            return self._record(req, AssistanceResponse(request_id=req.request_id, task_id=req.task_id, agent_id=target, action_performed=req.target_capability, status="failed", error=str(exc)))
        finally:
            if lock_acquired:
                self.bus.release_app_lock(computer_app_name, req.requesting_agent)

    def _record(self, req: AssistanceRequest, resp: AssistanceResponse) -> AssistanceResponse:
        self.bus.post(AgentMessage(
            task_id=req.task_id,
            sender_agent=resp.agent_id,
            receiver_agent=req.requesting_agent,
            message_type="assistance_response",
            input_data={"request_id": req.request_id, "capability": req.target_capability},
            output_data=resp.to_dict(),
            evidence_refs=resp.source_evidence,
            status=resp.status,
            error=resp.error,
            timestamp=time.time(),
        ))
        return resp

    def get_live_agent_statuses(self, task_id: str) -> list[dict[str, Any]]:
        """Derive truthful, non-mocked per-agent statuses strictly from MessageBus history."""
        msgs = self.bus.list_for_task(task_id)
        latest: dict[str, dict[str, Any]] = {}
        for m in msgs:
            aid = str(m.get("sender_agent") or "")
            if not aid:
                continue
            latest[aid] = {
                "agent_id": aid,
                "message_type": m.get("message_type"),
                "status": m.get("status"),
                "error": m.get("error") or "",
                "timestamp": m.get("created_at"),
            }
        return list(latest.values())
