"""Central Agentic Intelligence Controller unifying Desktop UI, Voice, and HTTP/WS execution."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from .capability_registry import CapabilityRegistry
from .hybrid_engine import HybridExecutionEngine, HybridTaskState, RouteKind
from .language_translator import format_human_reply, translate_and_normalize
from .model_router import MultiModelRouter
from .multi_agent import CoordinatorDeliverable, MainAgentCoordinator
from .persistence import OperatorDatabase, get_operator_db


@dataclass
class AgenticResult:
    task_id: str
    status: str
    verified: bool
    human_reply: str
    summary: str
    intent_type: str
    style: str
    normalized_english: str
    files_created: list[str] = field(default_factory=list)
    specialists_used: list[str] = field(default_factory=list)
    model_provider: str = ""
    model_id: str = ""
    model_tier: str = ""
    research_used: bool = False
    research_sources: list[str] = field(default_factory=list)
    clarification_question: str = ""
    completed_steps: list[str] = field(default_factory=list)
    failed_steps: list[str] = field(default_factory=list)


_AMBIGUOUS_INPUTS = {
    "", "do work", "work", "help", "task", "kaam karo", "kuch karo", "test", "karo", "do something",
}


class CentralAgenticController:
    """Single source of truth orchestrating UNDERSTAND -> RESEARCH -> PLAN -> EXECUTE -> VERIFY -> DELIVER."""

    def __init__(
        self,
        *,
        coordinator: MainAgentCoordinator,
        hybrid_engine: HybridExecutionEngine,
        db: OperatorDatabase | None = None,
        allowed_providers: set[str] | None = None,
    ) -> None:
        self.coordinator = coordinator
        self.hybrid_engine = hybrid_engine
        self.db = db or get_operator_db()
        self.capability_registry: CapabilityRegistry = coordinator.capability_registry
        self.agent_registry = coordinator.agent_registry
        self.skill_registry = coordinator.skill_registry
        self.message_bus = coordinator.message_bus
        self.model_router = MultiModelRouter(db=self.db, allowed_providers=allowed_providers)

    def _emit_lifecycle(
        self,
        task_id: str,
        status: str,
        action: str,
        progress: int,
        message: str,
        *,
        subagents: list[str] | None = None,
        error: str | None = None,
    ) -> None:
        tm = getattr(self.coordinator, "task_manager", None) or getattr(self.hybrid_engine, "task_manager", None)
        if tm is not None and hasattr(tm, "emit_event"):
            try:
                tm.emit_event(
                    task_id=task_id,
                    status=status,
                    current_action=action,
                    progress=progress,
                    message=message,
                    subagents=subagents or ["CentralAgenticController"],
                    error=error,
                )
            except Exception:
                pass

    async def handle_objective(
        self,
        user_text: str,
        *,
        task_id: str | None = None,
        source: str = "desktop_ui",
        allow_web_research: bool = True,
        preferred_provider: str | None = None,
        preferred_agent: str | None = None,
        language_mode: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> AgenticResult:
        tid = task_id or f"ag-{int(time.time() * 1000)}"
        raw_clean = (user_text or "").strip()
        if len(raw_clean) < 2 or raw_clean.lower() in _AMBIGUOUS_INPUTS:
            clarify = (
                "Kripya clear batayein ki aapko kaunsa task karwana hai (jaise folder/file ka naam, app, ya exact goal)."
                if raw_clean
                else "Aapka command khali hai. Kripya batayein ki main laptop par kya task karoon."
            )
            self._emit_lifecycle(tid, "WAITING_FOR_USER", "clarify", 15, clarify)
            self._persist_decision(
                task_id=tid,
                command=user_text,
                intent_type="clarification_needed",
                assigned_agents=["CentralAgenticController"],
                verification_status="waiting_for_user",
            )
            return AgenticResult(
                task_id=tid,
                status="waiting_for_user",
                verified=False,
                human_reply=clarify,
                summary="Clarification required.",
                intent_type="clarification_needed",
                style="hinglish" if raw_clean else "english",
                normalized_english=raw_clean,
                specialists_used=["CentralAgenticController"],
                clarification_question=clarify,
            )

        self._emit_lifecycle(tid, "UNDERSTANDING", "understand_objective", 10, f"Understanding: {raw_clean[:80]}")
        sel_agent = (preferred_agent or "auto").strip()
        if sel_agent and sel_agent.lower() != "auto":
            ag_obj = self.agent_registry.get(sel_agent)
            if ag_obj is None or not ag_obj.availability:
                msg = f"Selected agent '{sel_agent}' is currently unavailable."
                self._emit_lifecycle(tid, "BLOCKED", "agent_unavailable", 100, msg, subagents=[sel_agent], error=msg)
                return AgenticResult(
                    task_id=tid,
                    status="blocked",
                    verified=False,
                    human_reply=msg,
                    summary=msg,
                    intent_type="agent_unavailable",
                    style="english",
                    normalized_english=raw_clean,
                    specialists_used=[sel_agent],
                )
        tr = translate_and_normalize(user_text)
        q_exec = tr.normalized_english or raw_clean
        eff_lang = language_mode or tr.style.title()

        selected_tools = self.capability_registry.select_tools_for_goal(q_exec)
        model_spec = self.model_router.select_model(q_exec, preferred_provider=preferred_provider)

        # 0. CENTRALIZED AUTHORIZATION & APPROVAL-BEFORE-EXECUTION GATE (runs BEFORE Steps 1-4!)
        from .autonomy_policy import (
            SessionConversationManager,
            assess_action_risk,
            classify_user_intent_13,
            generate_conversational_reply,
            get_live_pc_state_summary,
        )
        if not hasattr(self, "_session_mgr"):
            self._session_mgr = SessionConversationManager()
        sess_id = str((context or {}).get("session_id") or (context or {}).get("chat_id") or "default")
        pending_apr = self._session_mgr.get_pending_approval(sess_id)
        intent_13 = classify_user_intent_13(
            user_text,
            has_pending_approval=pending_apr is not None,
            has_recent_context=bool(self._session_mgr.get_recent_context(sess_id)),
        )
        self._session_mgr.record_turn(sess_id, "user", user_text)

        # 0A. Handle chat-based approval response BEFORE any new planning/execution
        if intent_13 == "approval_response" and pending_apr is not None:
            res_apr = self._session_mgr.resolve_approval(sess_id, user_text)
            apr_reply = (
                f"Approved! Proceeding with: {pending_apr.action_description}"
                if res_apr.get("status") == "approved"
                else (
                    f"Cancelled: {pending_apr.action_description} will NOT be executed."
                    if res_apr.get("status") == "rejected"
                    else f"Approval expired or unclear ({res_apr.get('status')}). No action executed."
                )
            )
            self._session_mgr.record_turn(sess_id, "assistant", apr_reply)
            return AgenticResult(
                task_id=pending_apr.task_id,
                status=str(res_apr.get("status") or "cancelled"),
                verified=bool(res_apr.get("ok")),
                human_reply=apr_reply,
                summary=apr_reply,
                intent_type="approval_response",
                style=tr.style,
                normalized_english=q_exec,
                specialists_used=["AgenticAIManager"],
                model_provider="local_deterministic",
                model_id="autonomy_policy",
                model_tier="lightweight",
            )

        # 0B. Block consequential actions BEFORE Step 1 (hybrid_engine) or Step 2 (coordinator) can run!
        risk = assess_action_risk(user_text)
        if risk["requires_approval"]:
            self._session_mgr.request_approval(
                session_id=sess_id,
                task_id=tid,
                action_description=user_text[:180],
                category=risk["category"],
                target=user_text[:120],
                consequence=risk["reason"],
            )
            ask_msg = (
                f"Ye action consequential hai ({risk['category']}): {risk['reason']}\n"
                f"Action: {user_text[:160]}\n"
                f"Kya aap approve karte hain? (Reply **Approve** ya **Reject**)"
            )
            self._session_mgr.record_turn(sess_id, "assistant", ask_msg)
            self._emit_lifecycle(tid, "WAITING_FOR_USER", "approval_required", 15, ask_msg)
            return AgenticResult(
                task_id=tid,
                status="waiting_for_user",
                verified=False,
                human_reply=ask_msg,
                summary=ask_msg,
                intent_type="approval_required",
                style=tr.style,
                normalized_english=q_exec,
                specialists_used=["AgenticAIManager"],
                model_provider="local_deterministic",
                model_id="autonomy_policy",
                model_tier="lightweight",
                clarification_question=ask_msg,
            )

        # 0C. Live PC state questions answer immediately from real psutil snapshot (never executes a task)
        if intent_13 == "pc_state_question":
            pc_reply = get_live_pc_state_summary(style=tr.style)
            self._session_mgr.record_turn(sess_id, "assistant", pc_reply)
            return AgenticResult(
                task_id=tid,
                status="completed",
                verified=True,
                human_reply=pc_reply,
                summary=pc_reply,
                intent_type="pc_state_question",
                style=tr.style,
                normalized_english=q_exec,
                specialists_used=["SystemAgent"],
                model_provider="local_deterministic",
                model_id="live_pc_inspector",
                model_tier="lightweight",
            )

        # 0D. Normal conversation & knowledge questions route to the REAL configured LLM pipeline first
        if intent_13 in {"normal_conversation", "knowledge_question"}:
            from .agents.collaboration import DEFAULT_COLLABORATION_MATRIX
            sys_ctx = f"{len(DEFAULT_COLLABORATION_MATRIX)} specialist agents: {', '.join(DEFAULT_COLLABORATION_MATRIX.keys())}."
            llm_out = generate_conversational_reply(
                user_text,
                history=self._session_mgr.get_recent_context(sess_id)[:-1],
                style=tr.style,
                system_context=sys_ctx,
            )
            if llm_out.get("ok"):
                reply_txt = llm_out["reply"]
                self._session_mgr.record_turn(sess_id, "assistant", reply_txt)
                self._persist_decision(
                    task_id=tid,
                    command=user_text,
                    intent_type=intent_13,
                    model_provider=str(llm_out["provider"]),
                    model_id=str(llm_out["model"]),
                    model_tier="conversational",
                    assigned_agents=["AgenticAIManager"],
                    verification_status="completed",
                )
                return AgenticResult(
                    task_id=tid,
                    status="completed",
                    verified=True,
                    human_reply=reply_txt,
                    summary=reply_txt,
                    intent_type=intent_13,
                    style=tr.style,
                    normalized_english=q_exec,
                    specialists_used=["AgenticAIManager"],
                    model_provider=str(llm_out["provider"]),
                    model_id=str(llm_out["model"]),
                    model_tier="conversational",
                )

        # 1. Deterministic simple local command first (no unnecessary multi-agent or AI research)
        # Prefer original user_text for structured decomposition so exact multiline content is never altered by translation.
        planned = self.coordinator.decompose_goal(user_text) or self.coordinator.decompose_goal(q_exec)
        decision = self.hybrid_engine.router.classify(q_exec, language_mode=eff_lang)
        has_structured_deliverables = any(
            s.action in {"create_folder", "file_write", "run_skill"} for s in planned
        )
        if decision.route == RouteKind.DIRECT_LOCAL and not has_structured_deliverables:
            ctx = await self.hybrid_engine.submit_and_run(
                q_exec,
                language_mode=eff_lang,
                context_data=context,
            )
            ok = ctx.state == HybridTaskState.COMPLETED
            created_local = [
                str(r.data["path"])
                for r in ctx.completed_steps.values()
                if isinstance(r.data, dict) and r.data.get("path")
            ]
            reply = format_human_reply(
                style=tr.style,
                status="verified" if ok else ctx.state.value,
                summary=ctx.error or (ctx.plan.spoken_reply if ctx.plan else "Done"),
                files_created=created_local,
                error=ctx.error,
                verified=bool(ok),
            )
            used_sp = [sel_agent] if (sel_agent and sel_agent.lower() != "auto") else ["ComputerOperatorAgent"]
            self._persist_decision(
                task_id=ctx.task_id,
                command=user_text,
                intent_type="direct_local",
                model_provider="local_deterministic",
                model_id="command_router",
                model_tier="lightweight",
                selected_tools=[getattr(decision, "action", None) or (decision.steps[0].action if getattr(decision, "steps", None) else "local")],
                assigned_agents=used_sp,
                verification_status="verified" if ok else ctx.state.value,
            )
            return AgenticResult(
                task_id=ctx.task_id,
                status=ctx.state.value,
                verified=ok,
                human_reply=reply,
                summary=ctx.error or (ctx.plan.spoken_reply if ctx.plan else ctx.state.value),
                intent_type="direct_local",
                style=tr.style,
                normalized_english=q_exec,
                files_created=created_local,
                specialists_used=used_sp,
                model_provider="local_deterministic",
                model_id="command_router",
                model_tier="lightweight",
                completed_steps=list(ctx.completed_steps.keys()),
            )

        # 2. Structured multi-step decomposition (only when real deliverables/research steps exist)
        if planned and has_structured_deliverables:
            deliv: CoordinatorDeliverable = await self.coordinator.execute_objective(
                user_text,
                task_id=tid,
                context={**(context or {}), "allow_web_research": allow_web_research},
                subtasks=planned,
            )
            created_files = [
                str(h.data.get("path") or h.data.get("created"))
                for h in deliv.handoffs
                if h.status == "completed" and isinstance(h.data, dict) and (h.data.get("path") or h.data.get("created"))
            ]
            reply = format_human_reply(
                style=tr.style,
                status="verified" if deliv.verified else deliv.status,
                summary=deliv.summary,
                files_created=created_files,
                error="" if deliv.verified else deliv.summary,
                clarification_question=deliv.clarification_question,
                verified=bool(deliv.verified),
            )
            self._persist_decision(
                task_id=deliv.task_id,
                command=user_text,
                intent_type="multi_agent_planned",
                research_used=any(s.specialist == "BrowserAgent" for s in planned),
                research_sources=[],
                model_provider="local_deterministic",
                model_id="smart_decomposer",
                model_tier="lightweight",
                selected_tools=selected_tools,
                assigned_agents=deliv.specialists_used,
                verification_status="verified" if deliv.verified else deliv.status,
            )
            return AgenticResult(
                task_id=deliv.task_id,
                status=deliv.status,
                verified=deliv.verified,
                human_reply=reply,
                summary=deliv.summary,
                intent_type="multi_agent_planned",
                style=tr.style,
                normalized_english=q_exec,
                files_created=created_files,
                specialists_used=deliv.specialists_used,
                model_provider="local_deterministic",
                model_id="smart_decomposer",
                model_tier="lightweight",
                research_used=any(s.specialist == "BrowserAgent" for s in planned),
                clarification_question=deliv.clarification_question,
            )

        # 2B. Fallback deterministic replies (ONLY reached if no LLM provider key configured or provider failed)
        low_u = user_text.strip().lower()
        is_greeting = low_u.strip("!.?, ") in {"hi", "hii", "hiii", "hello", "hey", "namaste", "good morning", "good afternoon", "good evening", "kaise ho", "kya haal hai"}
        asks_agents = (
            ("agent" in low_u or "agents" in low_u)
            and any(k in low_u for k in ("kon", "kaun", "which", "list", "kitne", "how many", "what are", "batao", "show", "connected", "available", "hamre", "hamare", "apne"))
        )
        asks_capabilities = any(
            phrase in low_u
            for phrase in (
                "kya kya kaam",
                "kya kaam kar sakte",
                "kya kar sakte ho",
                "kya kar sakti ho",
                "what can you do",
                "your capabilities",
                "your features",
                "tum kya kya",
                "how to use",
                "kaise use",
            )
        )
        if is_greeting or asks_agents or asks_capabilities:
            from .agents.collaboration import DEFAULT_COLLABORATION_MATRIX
            if is_greeting:
                if tr.style == "hindi":
                    conv_reply = "नमस्ते! मैं MH Assistant हूँ। आप मुझसे कोई भी सवाल पूछ सकते हैं, प्लानिंग/स्ट्रैटेजी बनवा सकते हैं, या कोई कंप्यूटर/रिसर्च टास्क दे सकते हैं।"
                elif tr.style == "hinglish":
                    conv_reply = "Hi! Main MH Assistant hoon. Koi bhi sawal puchho, planning ya strategy banwani ho, ya koi computer/research task karwana ho — bas batao!"
                else:
                    conv_reply = "Hi! I'm MH Assistant. Ask me any question, plan a strategy, or give me a computer/research task — I'm ready to help."
            elif asks_capabilities:
                try:
                    from .lead_gen_engine import BROWSER_RESEARCH_SKILLS
                    from .universal_lead_agent import UNIVERSAL_LEAD_SKILLS
                    skill_total = len(BROWSER_RESEARCH_SKILLS) + len(UNIVERSAL_LEAD_SKILLS)
                except Exception:
                    skill_total = 43
                lines = [
                    f"Main **MH Assistant (v2.35)** hoon — **{len(DEFAULT_COLLABORATION_MATRIX)} Specialist Agents** aur **{skill_total} Browser/Lead Skills** ke saath:",
                    "1. **Computer Operation:** Apps open/close, window switching, scroll, click, typing, copy/paste, system health.",
                    "2. **Files & Documents:** Folders, TXT, DOCX, PDF creation, read-back verification, rename/move/copy.",
                    "3. **Excel & Data:** Multi-sheet `.xlsx` (including 9-sheet bulk lead workbooks with filters & hyperlinks), formulas, CSV, Google Sheets API (when authorized).",
                    "4. **Universal Web & Lead Research:** Business Intelligence, dynamic strategy per industry, 5-tier buyer intent, public contact discovery, dedup & scoring.",
                    "5. **Screen Observation:** Permission-based visual reading, active window, UI element & error dialog detection (OCR confidence tagged).",
                    "6. **Coding & Diagnostics:** Code inspection, editing, debugging, tests & system checks.",
                    "7. **Planning, Q&A & Strategy:** ChatGPT/Gemini ki tarah kisi bhi topic par planning, strategy aur direct answers.",
                    "8. **QA & Recovery:** Har task output ko disk par verify karna aur recoverable errors ko retry karna.",
                    "9. **Remote, Voice & Mobile:** Android app, QR pairing, voice commands, Wake-on-LAN & Cloudflare relay.",
                ]
                conv_reply = "\n".join(lines)
            else:
                lines = [f"Hamare paas **{len(DEFAULT_COLLABORATION_MATRIX)} Specialist Agents** hain:" if tr.style == "hinglish" else f"We have **{len(DEFAULT_COLLABORATION_MATRIX)} Specialist Agents**:"]
                for i, (aid, spec) in enumerate(DEFAULT_COLLABORATION_MATRIX.items(), 1):
                    caps = ", ".join(spec.get("capabilities", [])[:3])
                    lines.append(f"{i}. **{aid}** — {caps}")
                lines.append("Jab kisi task mein zaroorat hoti hai, Agentic AI Manager inhe automatically coordinate karta hai.")
                conv_reply = "\n".join(lines)
            self._persist_decision(
                task_id=tid,
                command=user_text,
                intent_type="conversational_reply",
                model_provider="local_deterministic",
                model_id="agentic_conversational",
                model_tier="lightweight",
                assigned_agents=["AgenticAIManager"],
                verification_status="completed",
            )
            return AgenticResult(
                task_id=tid,
                status="completed",
                verified=True,
                human_reply=conv_reply,
                summary=conv_reply,
                intent_type="conversational_reply",
                style=tr.style,
                normalized_english=q_exec,
                specialists_used=["AgenticAIManager"],
                model_provider="local_deterministic",
                model_id="agentic_conversational",
                model_tier="lightweight",
            )

        # 3. Unfamiliar / Research / Knowledge-Gap Task -> KB first, then public web
        dossier = self.coordinator.research_engine.investigate(q_exec, allow_web=allow_web_research)
        sources = [str(r.get("source") or "") for r in dossier.researched_facts if r.get("source")]
        if dossier.known_facts or dossier.researched_facts:
            deliv = await self.coordinator.execute_objective(
                q_exec,
                task_id=tid,
                context={**(context or {}), "allow_web_research": allow_web_research},
                subtasks=[],
            )
            reply = (
                deliv.summary.strip()
                if deliv.summary and deliv.summary.strip() and "verified" not in deliv.summary.strip().lower()[:15]
                else format_human_reply(
                    style=tr.style,
                    status="verified" if deliv.verified else deliv.status,
                    summary=deliv.summary,
                    verified=bool(deliv.verified),
                )
            )
            self._persist_decision(
                task_id=deliv.task_id,
                command=user_text,
                intent_type="research_resolved",
                research_used=True,
                research_sources=sources,
                model_provider=model_spec.provider,
                model_id=model_spec.model_id,
                model_tier=model_spec.tier,
                selected_tools=selected_tools or ["research_engine"],
                assigned_agents=deliv.specialists_used,
                verification_status="verified" if deliv.verified else deliv.status,
            )
            return AgenticResult(
                task_id=deliv.task_id,
                status=deliv.status,
                verified=deliv.verified,
                human_reply=reply,
                summary=deliv.summary,
                intent_type="research_resolved",
                style=tr.style,
                normalized_english=q_exec,
                specialists_used=deliv.specialists_used,
                model_provider=model_spec.provider,
                model_id=model_spec.model_id,
                model_tier=model_spec.tier,
                research_used=True,
                research_sources=sources,
            )

        # 4. Fallback to HybridExecutionEngine (AI planning + local execution)
        ctx = await self.hybrid_engine.submit_and_run(q_exec)
        ok = ctx.state == HybridTaskState.COMPLETED
        reply = format_human_reply(
            style=tr.style,
            status="verified" if ok else ctx.state.value,
            summary=ctx.error or "Done",
            error=ctx.error,
            verified=bool(ok),
        )
        self._persist_decision(
            task_id=ctx.task_id,
            command=user_text,
            intent_type="hybrid_ai_fallback",
            research_used=False,
            model_provider=model_spec.provider,
            model_id=model_spec.model_id,
            model_tier=model_spec.tier,
            selected_tools=selected_tools,
            assigned_agents=["MainAgent"],
            verification_status="verified" if ok else ctx.state.value,
        )
        return AgenticResult(
            task_id=ctx.task_id,
            status=ctx.state.value,
            verified=ok,
            human_reply=reply,
            summary=ctx.error or ctx.state.value,
            intent_type="hybrid_ai_fallback",
            style=tr.style,
            normalized_english=q_exec,
            specialists_used=["MainAgent"],
            model_provider=model_spec.provider,
            model_id=model_spec.model_id,
            model_tier=model_spec.tier,
        )

    def _persist_decision(self, **kwargs: Any) -> None:
        try:
            self.db.record_agentic_decision(**kwargs)
        except Exception:
            pass
