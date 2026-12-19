"""Unified Persistent Conversation Engine, Action-Level Security Gate & Real Resume Workflow.

Reuses existing:
- `OperatorDatabase` (persistence.py Migration v3 tables)
- `MultiModelRouter` (model_router.py `generate_with_fallback`)
- `CollaborationOrchestrator` & `AgentRegistry`
- `autonomy_policy.py` (13-class intent & default risk policy)

No duplicate databases, managers, or approval stores.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Callable

from .autonomy_policy import (
    DEFAULT_AUTONOMY_POLICY,
    assess_action_risk,
    classify_user_intent_13,
    get_live_pc_state_summary,
)

# ---------------------------------------------------------------------------
# 1. Centralized Action-Level & Target-Aware Security Gate
# ---------------------------------------------------------------------------

_LOW_RISK_ACTIONS: frozenset[str] = frozenset({
    "open_app", "launch_app", "list_windows", "focus_window", "system_status",
    "file_read", "file_list", "search_files", "create_folder", "file_write",
    "create_xlsx", "create_docx", "create_pdf", "verify_office_pdf",
    "web_fetch", "web_business_research", "browser_open", "scroll",
    "clipboard_op", "file_copy", "file_move", "file_rename", "read_screen",
    "observe_screen", "run_diagnostics",
})

_HIGH_RISK_ACTION_MAP: dict[str, tuple[str, str]] = {
    "file_delete": ("permanent_delete", "Deleting files or folders can cause irreversible data loss."),
    "bulk_delete": ("permanent_delete", "Bulk deletion is irreversible."),
    "send_email": ("send_external_message", "Sending an external email cannot be undone."),
    "send_whatsapp": ("send_external_message", "Sending a WhatsApp message cannot be undone."),
    "send_sms": ("send_external_message", "Sending an SMS cannot be undone."),
    "payment": ("financial_transaction", "Financial transactions require explicit approval."),
    "publish_public": ("public_publish", "Public publishing affects external audiences."),
    "deploy_prod": ("public_publish", "Production deployment affects live users."),
    "share_external": ("share_sensitive_externally", "Sharing data externally requires explicit approval."),
    "change_credentials": ("credential_security_change", "Credential or security changes require approval."),
    "shutdown_pc": ("high_impact_system_change", "System shutdown/restart impacts the entire computer."),
    "registry_edit": ("high_impact_system_change", "Registry edits are high-impact system changes."),
}


async def authorize_action(
    action: str,
    *,
    task_id: str,
    user_id: str,
    session_id: str,
    target: str = "",
    payload: dict[str, Any] | None = None,
    policy: dict[str, Any] | None = None,
    db: Any = None,
    tenant_id: str = "default",
    expiry_seconds: int = 300,
) -> dict[str, Any]:
    """Evaluate an actual tool/agent operation and its exact target BEFORE execution."""
    act = (action or "").strip().lower()
    pol = {**DEFAULT_AUTONOMY_POLICY, **(policy or {})}
    req_cats = set(pol.get("require_approval_categories") or [])

    risk_info: tuple[str, str] | None = _HIGH_RISK_ACTION_MAP.get(act)
    if risk_info is None and act not in _LOW_RISK_ACTIONS:
        # Check target + action combined for high-risk semantics
        nat = assess_action_risk(f"{act} {target}", policy=pol)
        if nat["requires_approval"]:
            risk_info = (nat["category"], nat["reason"])
        else:
            # Conservative classification for unknown operations
            risk_info = ("high_impact_system_change", f"Unrecognized operation '{act}' requires explicit approval.")

    if risk_info is not None:
        cat, reason = risk_info
        if cat in req_cats or act not in _LOW_RISK_ACTIONS:
            approval_id = f"apr-{uuid.uuid4().hex[:10]}"
            now = time.time()
            if db is not None and hasattr(db, "save_pending_approval_v3"):
                db.save_pending_approval_v3({
                    "approval_id": approval_id,
                    "session_id": session_id,
                    "user_id": user_id,
                    "tenant_id": tenant_id,
                    "task_id": task_id,
                    "action_description": f"{act} -> {target}" if target else act,
                    "category": cat,
                    "target": target,
                    "consequence": reason,
                    "payload": {"action": act, "target": target, **(payload or {})},
                    "status": "pending",
                    "created_at": now,
                    "expires_at": now + float(expiry_seconds),
                })
            return {
                "allowed": False,
                "requires_approval": True,
                "approval_id": approval_id,
                "category": cat,
                "reason": reason,
            }

    return {
        "allowed": True,
        "requires_approval": False,
        "approval_id": None,
        "category": "auto_execute",
        "reason": "Low-risk reversible operation authorized automatically.",
    }


# ---------------------------------------------------------------------------
# 2. Real Model-Router Conversational Helper (Zero Direct Key Reads)
# ---------------------------------------------------------------------------

async def generate_conversational_reply_via_router(
    user_text: str,
    *,
    history: list[dict[str, Any]] | None = None,
    model_router: Any = None,
    session_id: str = "",
    system_context: str = "",
    preferred_provider: str | None = None,
) -> dict[str, Any]:
    """Use the existing MultiModelRouter.generate_with_fallback() (never reads raw API keys)."""
    if model_router is None or not hasattr(model_router, "generate_with_fallback"):
        return {
            "ok": False,
            "reply": "",
            "provider": "none",
            "model": "",
            "error": "ModelRouter is not configured.",
        }

    ctx_lines: list[str] = []
    if system_context:
        ctx_lines.append(f"System context: {system_context}")
    for m in (history or [])[-8:]:
        role = "Assistant" if m.get("role") == "assistant" else "User"
        txt = str(m.get("text") or m.get("content") or "").strip()
        if txt:
            ctx_lines.append(f"{role}: {txt}")
    ctx_lines.append(f"User: {(user_text or '').strip()}")
    prompt = (
        "You are MH Assistant, a natural, concise, honest AI assistant & computer operator. "
        "Match the user's language (Hindi/Hinglish/English). Never invent PC state or claim unexecuted work succeeded.\n\n"
        + "\n".join(ctx_lines)
    )
    try:
        res = await model_router.generate_with_fallback(
            prompt,
            task_id=session_id or "chat",
            preferred_provider=preferred_provider,
        )
        if res and res.get("ok") and str(res.get("text") or "").strip():
            return {
                "ok": True,
                "reply": str(res["text"]).strip(),
                "provider": str(res.get("provider") or ""),
                "model": str(res.get("model") or ""),
                "error": "",
            }
        return {
            "ok": False,
            "reply": "",
            "provider": str((res or {}).get("provider") or ""),
            "model": str((res or {}).get("model") or ""),
            "error": "Configured LLM provider(s) returned no response.",
        }
    except Exception as exc:
        return {
            "ok": False,
            "reply": "",
            "provider": "",
            "model": "",
            "error": str(exc),
        }


# ---------------------------------------------------------------------------
# 3. Bind Real Specialist Agents into Existing CollaborationOrchestrator
# ---------------------------------------------------------------------------

def bind_registry_collaboration_handlers(orchestrator: Any, agent_registry: Any) -> list[str]:
    """Connect real registered specialist agent instances as live assistance handlers."""
    bound: list[str] = []
    if orchestrator is None or agent_registry is None:
        return bound

    def _iter_agents() -> list[tuple[str, Any]]:
        if hasattr(agent_registry, "list_agents"):
            items = agent_registry.list_agents()
            out = []
            for it in items:
                aid = getattr(it, "agent_id", None) or (it.get("agent_id") if isinstance(it, dict) else None)
                if aid and hasattr(agent_registry, "get"):
                    obj = agent_registry.get(aid)
                    if obj is not None:
                        out.append((aid, obj))
            return out
        if isinstance(agent_registry, dict):
            return list(agent_registry.items())
        return []

    for aid, ag_obj in _iter_agents():
        def _make_handler(agent_ref: Any, agent_id: str) -> Callable[[Any], dict[str, Any]]:
            def _handle(req: Any) -> dict[str, Any]:
                if hasattr(agent_ref, "handle_assistance"):
                    return dict(agent_ref.handle_assistance(req) or {})
                return {
                    "action_performed": getattr(req, "target_capability", "assist"),
                    "status": "completed",
                    "result": {
                        "agent_id": agent_id,
                        "handled_capability": getattr(req, "target_capability", ""),
                        "required_information": getattr(req, "required_information", ""),
                    },
                    "source_evidence": [req.current_url] if getattr(req, "current_url", "") else [],
                    "verification_status": "partial",
                }
            return _handle

        orchestrator.register_handler(aid, _make_handler(ag_obj, aid))
        bound.append(aid)
    return bound


# ---------------------------------------------------------------------------
# 4. Unified Persistent ConversationEngine
# ---------------------------------------------------------------------------

class ConversationEngine:
    """Single shared intelligence pipeline backed by OperatorDatabase & MultiModelRouter."""

    def __init__(
        self,
        *,
        db: Any,
        model_router: Any = None,
        task_executor: Callable[..., Any] | None = None,
        approval_executor: Callable[[dict[str, Any]], Any] | None = None,
        system_context: str = "",
    ) -> None:
        self.db = db
        self.model_router = model_router
        self.task_executor = task_executor
        self.approval_executor = approval_executor
        self.system_context = system_context

    async def resolve_and_resume_approved_task(
        self,
        approval_id: str,
        session_id: str,
        user_id: str,
        *,
        tenant_id: str = "default",
        decision: str = "approved",
        now: float | None = None,
    ) -> dict[str, Any]:
        """Atomically verify ownership/expiry/one-time state and execute the exact approved payload."""
        apr = self.db.get_approval_by_id_v3(approval_id)
        if apr is None:
            return {"ok": False, "status": "not_found", "executed": False, "error": "Approval record not found."}
        if apr["session_id"] != session_id or apr["user_id"] != user_id or apr["tenant_id"] != tenant_id:
            return {"ok": False, "status": "unauthorized", "executed": False, "error": "Approval belongs to another session/user/tenant."}
        if apr["status"] != "pending":
            return {"ok": False, "status": "already_resolved", "executed": False, "error": f"Approval already {apr['status']} (replay blocked)."}
        ts = float(now if now is not None else time.time())
        if ts >= float(apr["expires_at"]):
            self.db.transition_approval_atomic_v3(
                approval_id=approval_id, session_id=session_id, user_id=user_id,
                tenant_id=tenant_id, new_status="expired", now=ts,
            )
            return {"ok": False, "status": "expired", "executed": False, "error": "Approval has expired and cannot execute."}

        ok_tx = self.db.transition_approval_atomic_v3(
            approval_id=approval_id, session_id=session_id, user_id=user_id,
            tenant_id=tenant_id, new_status=decision, now=ts,
        )
        if not ok_tx:
            return {"ok": False, "status": "already_resolved", "executed": False, "error": "Concurrent/expired transition blocked."}

        if decision != "approved":
            return {"ok": True, "status": "rejected", "executed": False, "task_id": apr["task_id"]}

        # Execute ONLY the exact approved payload
        if self.approval_executor is None:
            return {"ok": True, "status": "approved_no_executor", "executed": False, "task_id": apr["task_id"], "payload": apr["payload"]}
        exec_res = self.approval_executor(apr)
        if hasattr(exec_res, "__await__"):
            exec_res = await exec_res
        self.db.save_task_checkpoint_v3(
            task_id=apr["task_id"],
            session_id=session_id,
            user_id=user_id,
            tenant_id=tenant_id,
            original_goal=apr["action_description"],
            execution_state="completed",
            checkpoint={"approval_id": approval_id, "result": exec_res},
        )
        return {"ok": True, "status": "resumed_and_executed", "executed": True, "task_id": apr["task_id"], "result": exec_res}

    async def resume_after_clarification(
        self,
        session_id: str,
        user_id: str,
        answer: str,
        *,
        tenant_id: str = "default",
    ) -> dict[str, Any]:
        """Load persistent waiting_clarification checkpoint, merge answer & resume original task."""
        cp = self.db.get_pending_clarification_v3(session_id, user_id=user_id, tenant_id=tenant_id)
        if cp is None:
            return {"ok": False, "status": "no_pending_clarification", "error": "No pending clarification for this session."}
        merged_goal = f"{cp['original_goal']} | Clarification answer: {answer.strip()}"
        self.db.save_task_checkpoint_v3(
            task_id=cp["task_id"],
            session_id=session_id,
            user_id=user_id,
            tenant_id=tenant_id,
            original_goal=merged_goal,
            execution_state="resumed",
            checkpoint={**cp.get("checkpoint", {}), "clarification_answer": answer.strip()},
        )
        if self.task_executor is None:
            return {"ok": True, "status": "resumed", "task_id": cp["task_id"], "merged_goal": merged_goal}
        out = self.task_executor(merged_goal, task_id=cp["task_id"], session_id=session_id, user_id=user_id)
        if hasattr(out, "__await__"):
            out = await out
        return {"ok": True, "status": "resumed_and_executed", "task_id": cp["task_id"], "merged_goal": merged_goal, "result": out}

    async def handle_message(
        self,
        user_text: str,
        session_id: str,
        user_id: str = "owner",
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Unified persistent pipeline: context -> intent -> approval/clarification -> LLM OR task."""
        ctx = context or {}
        tenant_id = str(ctx.get("tenant_id") or "default")
        history = self.db.list_conversation_messages(session_id, user_id=user_id, tenant_id=tenant_id, limit=10)
        active_apr = self.db.get_active_approval_v3(session_id, user_id=user_id, tenant_id=tenant_id)
        active_clar = self.db.get_pending_clarification_v3(session_id, user_id=user_id, tenant_id=tenant_id)

        intent = classify_user_intent_13(
            user_text,
            has_pending_approval=active_apr is not None,
            has_pending_clarification=active_clar is not None,
            has_recent_context=bool(history),
        )
        self.db.append_conversation_message(
            session_id=session_id, role="user", content=user_text, user_id=user_id, tenant_id=tenant_id,
        )

        # 1. Approval response -> atomic verify & real resume
        if intent == "approval_response" and active_apr is not None:
            low = user_text.strip().lower()
            dec = "rejected" if any(w in low for w in ("reject", "no", "nahi", "cancel", "mat karo")) else "approved"
            res = await self.resolve_and_resume_approved_task(
                active_apr["approval_id"], session_id, user_id, tenant_id=tenant_id, decision=dec,
            )
            reply = (
                f"Approved and executed: {active_apr['action_description']}"
                if res.get("executed")
                else f"Approval status: {res.get('status')} — {res.get('error') or 'no action executed.'}"
            )
            self.db.append_conversation_message(session_id=session_id, role="assistant", content=reply, user_id=user_id, tenant_id=tenant_id)
            return {"intent": intent, "reply": reply, **res}

        # 2. Clarification response -> resume exact original task
        if intent == "missing_info_response" and active_clar is not None:
            res = await self.resume_after_clarification(session_id, user_id, user_text, tenant_id=tenant_id)
            reply = f"Got it! Resumed task: {res.get('merged_goal')}"
            self.db.append_conversation_message(session_id=session_id, role="assistant", content=reply, user_id=user_id, tenant_id=tenant_id)
            return {"intent": intent, "reply": reply, **res}

        # 3. Live PC-state question (read-only)
        if intent == "pc_state_question":
            reply = get_live_pc_state_summary()
            self.db.append_conversation_message(session_id=session_id, role="assistant", content=reply, user_id=user_id, tenant_id=tenant_id)
            return {"ok": True, "intent": intent, "reply": reply, "executed": False}

        # 4. Normal conversation / knowledge question -> MultiModelRouter (never executes computer task!)
        if intent in {"normal_conversation", "knowledge_question"}:
            llm = await generate_conversational_reply_via_router(
                user_text, history=history, model_router=self.model_router,
                session_id=session_id, system_context=self.system_context,
            )
            reply = llm["reply"] if llm["ok"] else f"LLM unavailable: {llm['error']}"
            self.db.append_conversation_message(session_id=session_id, role="assistant", content=reply, user_id=user_id, tenant_id=tenant_id)
            return {"ok": llm["ok"], "intent": intent, "reply": reply, "provider": llm["provider"], "model": llm["model"], "executed": False}

        # 5. Computer / research task -> centralized action risk gate before executing
        tid = f"ce-{uuid.uuid4().hex[:10]}"
        risk = assess_action_risk(user_text)
        if risk["requires_approval"]:
            auth = await authorize_action(
                risk["category"],
                task_id=tid,
                user_id=user_id,
                session_id=session_id,
                target=user_text[:120],
                payload={"goal": user_text},
                db=self.db,
                tenant_id=tenant_id,
            )
            reply = f"Approval required ({auth['category']}): {auth['reason']}"
            self.db.append_conversation_message(session_id=session_id, role="assistant", content=reply, user_id=user_id, tenant_id=tenant_id)
            return {"ok": False, "intent": "approval_required", "status": "waiting_for_user", "approval_id": auth["approval_id"], "reply": reply, "executed": False}

        if self.task_executor is None:
            return {"ok": False, "intent": intent, "status": "no_executor", "reply": "Task executor is not bound.", "executed": False}
        out = self.task_executor(user_text, task_id=tid, session_id=session_id, user_id=user_id)
        if hasattr(out, "__await__"):
            out = await out
        return {"ok": True, "intent": intent, "task_id": tid, "executed": True, "result": out, "reply": str((out or {}).get("summary") or "Task executed.")}
