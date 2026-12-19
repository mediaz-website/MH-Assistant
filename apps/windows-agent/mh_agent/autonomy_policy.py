"""Unified 13-Class Intent Understanding, Session Context, Autonomy & Risk Policy,
and Expiring Chat-Based Approval / Clarification Engine for MH Assistant.

Extends existing `CentralAgenticController` and `ApprovalManager` without duplicating them.
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

# ---------------------------------------------------------------------------
# 1. Unified 13-Class Intent Taxonomy
# ---------------------------------------------------------------------------

INTENT_CLASSES: tuple[str, ...] = (
    "normal_conversation",
    "knowledge_question",
    "pc_state_question",
    "simple_computer_task",
    "complex_computer_task",
    "web_research",
    "business_research_lead_gen",
    "multi_agent_task",
    "follow_up_instruction",
    "correction_or_recovery",
    "approval_response",
    "missing_info_response",
    "mixed_conversation_and_execution",
)

_APPROVE_WORDS = frozenset({"approve", "approved", "yes", "haan", "han", "ha", "ok go ahead", "bhej do", "kar do", "proceed", "confirm"})
_REJECT_WORDS = frozenset({"reject", "rejected", "no", "nahi", "na", "cancel", "stop", "mat karo", "abort", "deny"})


def classify_user_intent_13(
    text: str,
    *,
    has_pending_approval: bool = False,
    has_pending_clarification: bool = False,
    has_recent_context: bool = False,
) -> str:
    """Dynamically classify any Hindi/Hinglish/English message into 1 of 13 intents."""
    raw = (text or "").strip()
    low = raw.lower().strip("!.?, ")

    if has_pending_approval and (low in _APPROVE_WORDS or low in _REJECT_WORDS or any(w in low for w in ("approve", "reject", "haan bhej", "nahi mat"))):
        return "approval_response"
    if has_pending_clarification and raw:
        return "missing_info_response"

    if any(p in low for p in ("problem aayi", "galat tha", "fix karo", "correct karo", "sahi karo", "try again", "retry", "dubara karo", "dobara")):
        return "correction_or_recovery"

    if any(p in low for p in ("kya chal raha hai", "running apps", "running processes", "cpu", "ram", "battery", "system status", "laptop me kya", "active window", "disk space")):
        return "pc_state_question"

    if has_recent_context and any(p in low for p in ("isko bhi", "pichhle wale", "pichle wale", "wahi file", "ab iski", "same file", "ismein ek aur", "isme ek aur", "that file", "previous one", "add another sheet")):
        return "follow_up_instruction"

    is_greeting = (
        low in {"hi", "hii", "hiii", "hello", "hey", "namaste", "good morning", "good afternoon", "good evening", "kaise ho", "kya haal hai"}
        or any(low.startswith(g) for g in ("hi,", "hi ", "hello,", "hello ", "hey,", "hey ", "namaste,")) and len(low.split()) <= 5 and any(k in low for k in ("kaise ho", "how are you", "kya haal", "good morning", "good afternoon", "good evening"))
    )
    if is_greeting:
        return "normal_conversation"

    has_lead_biz = any(p in low for p in ("potential customer", "potential client", "lead", "leads", "manufacturers", "distributors", "buyers", "prospects"))
    has_research = any(p in low for p in ("research", "search", "find online", "discover", "web search", "google"))
    has_exec = any(p in low for p in ("folder banao", "file banao", "create folder", "create file", "excel", ".xlsx", "docx", "pdf", "open ", "launch ", "save ", "rename", "move", "copy", "delete", "bhej", "send email", "whatsapp"))
    has_conv_q = any(p in low for p in ("kya hota hai", "what is", "explain", "kaise", "why ", "kyu ", "kyun ", "tum kya kar", "what can you do", "kon kon se agent", "which agents", "strategy", "plan batao"))

    if has_lead_biz and (has_research or "find " in low or "dhundo" in low):
        return "business_research_lead_gen"
    if has_exec and has_conv_q:
        return "mixed_conversation_and_execution"
    if has_exec and sum(1 for k in ("folder", "file", "excel", "docx", "pdf", "research", "verify", "notepad", "report") if k in low) >= 3:
        return "multi_agent_task"
    if has_research and not has_exec:
        return "web_research"
    if has_exec:
        if any(k in low for k in ("excel", ".xlsx", "multi-sheet", "report", "and ", "aur ")):
            return "complex_computer_task"
        return "simple_computer_task"
    if has_conv_q or low.endswith("?"):
        return "knowledge_question"
    return "normal_conversation"


# ---------------------------------------------------------------------------
# 2. Configurable Autonomy & Risk Decision Policy
# ---------------------------------------------------------------------------

DEFAULT_AUTONOMY_POLICY: dict[str, Any] = {
    "mode": "balanced_autonomous",  # conservative | balanced_autonomous | high_autonomy
    "approval_expiry_seconds": 300,
    "max_retries": 2,
    "max_context_turns": 8,
    "auto_approve_categories": [
        "open_app",
        "read_file",
        "web_search",
        "create_folder",
        "create_file",
        "write_document",
        "create_excel",
        "sort_filter_data",
        "copy_move_safe",
        "ui_navigate_scroll",
        "diagnostics",
        "retry_safe",
        "verify_output",
        "delegate_agent",
    ],
    "require_approval_categories": [
        "permanent_delete",
        "send_external_message",
        "financial_transaction",
        "public_publish",
        "share_sensitive_externally",
        "credential_security_change",
        "high_impact_system_change",
    ],
}

_CONSEQUENTIAL_PATTERNS: tuple[tuple[str, str, str], ...] = (
    (r"\b(delete|remove|wipe|rm\s+-rf|rmdir|format)\b.*\b(permanent|all|folder|file|everything|drive|disk)\b", "permanent_delete", "Permanent deletion can cause irreversible data loss."),
    (r"\b(send\s+email|email\s+bhej|whatsapp\s+bhej|send\s+whatsapp|send\s+sms|send\s+message\s+to)\b", "send_external_message", "Sending an external communication cannot be undone."),
    (r"\b(pay|payment|purchase|buy\s+now|checkout|transfer\s+money|upi)\b", "financial_transaction", "Financial transactions require explicit confirmation."),
    (r"\b(publish\s+public|post\s+public|upload\s+to\s+public|deploy\s+production|merge\s+into\s+master)\b", "public_publish", "Public publishing or production deploy affects external users."),
    (r"\b(change\s+password|rotate\s+key|grant\s+admin|disable\s+firewall|revoke\s+token)\b", "credential_security_change", "Security and credential changes require explicit approval."),
    (r"\b(shutdown|restart\s+pc|registry\s+edit|regedit|uninstall)\b", "high_impact_system_change", "High-impact system changes affect the whole computer."),
)


def assess_action_risk(text: str, policy: dict[str, Any] | None = None) -> dict[str, Any]:
    """Classify whether an instruction can execute autonomously or requires chat approval."""
    pol = {**DEFAULT_AUTONOMY_POLICY, **(policy or {})}
    low = (text or "").strip().lower()
    req_cats = set(pol.get("require_approval_categories") or [])

    for pat, cat, reason in _CONSEQUENTIAL_PATTERNS:
        if re.search(pat, low) and cat in req_cats:
            return {
                "requires_approval": True,
                "risk_level": "high",
                "category": cat,
                "reason": reason,
            }
    return {
        "requires_approval": False,
        "risk_level": "low",
        "category": "auto_execute",
        "reason": "Reversible, low-risk local/research operation.",
    }


def apply_sensible_defaults(params: dict[str, Any], *, objective: str = "") -> tuple[dict[str, Any], list[str]]:
    """Fill missing minor details with sensible defaults so the user isn't interrupted unnecessarily."""
    out = dict(params or {})
    assumptions: list[str] = []
    if not out.get("format"):
        if "excel" in objective.lower() or "lead" in objective.lower() or "sheet" in objective.lower():
            out["format"] = "xlsx"
            assumptions.append("Defaulted output format to Excel (.xlsx).")
        elif "pdf" in objective.lower():
            out["format"] = "pdf"
        else:
            out["format"] = "docx" if "report" in objective.lower() else "txt"
            assumptions.append(f"Defaulted output format to .{out['format']}.")
    if not out.get("filename"):
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", (objective or "MH_Output")[:28]).strip("_") or "MH_Output"
        out["filename"] = f"{slug}.{out['format']}"
        assumptions.append(f"Chosen default filename '{out['filename']}'.")
    if not out.get("folder"):
        out["folder"] = "Desktop/MH_Assistant_Outputs"
        assumptions.append("Defaulted output folder to Desktop/MH_Assistant_Outputs.")
    return out, assumptions


# ---------------------------------------------------------------------------
# 3. Expiring Chat-Based Approval & Clarification Store
# ---------------------------------------------------------------------------

@dataclass
class PendingApproval:
    approval_id: str
    session_id: str
    task_id: str
    action_description: str
    category: str
    target: str
    consequence: str
    payload: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    expires_at: float = field(default_factory=lambda: time.time() + 300.0)
    status: str = "pending"  # pending | approved | rejected | expired

    def is_expired(self, now: float | None = None) -> bool:
        return (now if now is not None else time.time()) >= self.expires_at

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SessionConversationManager:
    """Tracks per-session conversation turns, pending approvals & clarifications."""

    def __init__(self, *, max_turns: int = 8, default_expiry_sec: int = 300) -> None:
        self.max_turns = max_turns
        self.default_expiry_sec = default_expiry_sec
        self._turns: dict[str, list[dict[str, str]]] = {}
        self._last_artifact: dict[str, dict[str, Any]] = {}
        self._pending_approvals: dict[str, PendingApproval] = {}
        self._pending_clarifications: dict[str, dict[str, Any]] = {}

    def record_turn(self, session_id: str, role: str, text: str) -> None:
        buf = self._turns.setdefault(session_id, [])
        buf.append({"role": role, "text": (text or "")[:1200]})
        if len(buf) > self.max_turns * 2:
            self._turns[session_id] = buf[-(self.max_turns * 2):]

    def get_recent_context(self, session_id: str) -> list[dict[str, str]]:
        return list(self._turns.get(session_id, [])[-self.max_turns:])

    def set_last_artifact(self, session_id: str, artifact: dict[str, Any]) -> None:
        self._last_artifact[session_id] = dict(artifact)

    def get_last_artifact(self, session_id: str) -> dict[str, Any] | None:
        art = self._last_artifact.get(session_id)
        return dict(art) if art is not None else None

    def request_approval(
        self,
        *,
        session_id: str,
        task_id: str,
        action_description: str,
        category: str,
        target: str,
        consequence: str,
        payload: dict[str, Any] | None = None,
        expiry_seconds: int | None = None,
    ) -> PendingApproval:
        now = time.time()
        exp = now + float(expiry_seconds if expiry_seconds is not None else self.default_expiry_sec)
        pa = PendingApproval(
            approval_id=f"apr-{uuid.uuid4().hex[:8]}",
            session_id=session_id,
            task_id=task_id,
            action_description=action_description,
            category=category,
            target=target,
            consequence=consequence,
            payload=dict(payload or {}),
            created_at=now,
            expires_at=exp,
        )
        self._pending_approvals[session_id] = pa
        return pa

    def get_pending_approval(self, session_id: str) -> PendingApproval | None:
        pa = self._pending_approvals.get(session_id)
        if pa is None:
            return None
        if pa.status == "pending" and pa.is_expired():
            pa.status = "expired"
        return pa if pa.status == "pending" else None

    def resolve_approval(self, session_id: str, decision_text: str, *, now: float | None = None) -> dict[str, Any]:
        pa = self._pending_approvals.get(session_id)
        if pa is None:
            return {"ok": False, "status": "no_pending_approval", "execute": False}
        if pa.is_expired(now):
            pa.status = "expired"
            return {"ok": False, "status": "expired", "execute": False, "approval": pa.to_dict()}
        low = (decision_text or "").strip().lower().strip("!.?, ")
        if low in _APPROVE_WORDS or "approve" in low or "haan bhej" in low:
            pa.status = "approved"
            return {"ok": True, "status": "approved", "execute": True, "approval": pa.to_dict()}
        if low in _REJECT_WORDS or "reject" in low or "nahi mat" in low:
            pa.status = "rejected"
            return {"ok": True, "status": "rejected", "execute": False, "approval": pa.to_dict()}
        return {"ok": False, "status": "unclear", "execute": False, "approval": pa.to_dict()}

    def set_pending_clarification(self, session_id: str, task_id: str, original_goal: str, question: str) -> None:
        self._pending_clarifications[session_id] = {
            "task_id": task_id,
            "original_goal": original_goal,
            "question": question,
            "created_at": time.time(),
        }

    def pop_pending_clarification(self, session_id: str) -> dict[str, Any] | None:
        return self._pending_clarifications.pop(session_id, None)


# ---------------------------------------------------------------------------
# 4. Live PC State Inspector (Read-Only, Truthful)
# ---------------------------------------------------------------------------

def get_live_pc_state_summary(style: str = "hinglish") -> str:
    """Return real, live CPU/RAM/disk/top-process snapshot using psutil."""
    import psutil

    cpu = psutil.cpu_percent(interval=0.1)
    vm = psutil.virtual_memory()
    procs: list[tuple[str, float]] = []
    seen: set[str] = set()
    for p in psutil.process_iter(["name", "memory_percent"]):
        try:
            name = str(p.info.get("name") or "").strip()
            mem = float(p.info.get("memory_percent") or 0.0)
            if name and name.lower() not in seen and name.lower() not in {"system idle process", "system"}:
                seen.add(name.lower())
                procs.append((name, mem))
        except Exception:
            continue
    procs.sort(key=lambda x: -x[1])
    top_names = ", ".join(n for n, _ in procs[:6]) or "No foreground apps detected"
    if style == "hindi":
        return f"अभी आपके लैपटॉप पर CPU {cpu:.0f}% और RAM {vm.percent:.0f}% ({vm.used // (1024**3)}/{vm.total // (1024**3)} GB) उपयोग हो रहा है।\nमुख्य चल रहे ऐप्स: {top_names}"
    if style == "hinglish":
        return f"Abhi aapke laptop par **CPU {cpu:.0f}%** aur **RAM {vm.percent:.0f}%** ({vm.used // (1024**3)}/{vm.total // (1024**3)} GB) use ho rahi hai.\nTop running apps/processes: {top_names}"
    return f"Live PC status: **CPU {cpu:.0f}%**, **RAM {vm.percent:.0f}%** ({vm.used // (1024**3)}/{vm.total // (1024**3)} GB).\nTop running processes: {top_names}"


# ---------------------------------------------------------------------------
# 5. Real LLM Conversational Pipeline (Groq / Gemini / OpenAI, Honest Fallback)
# ---------------------------------------------------------------------------

def generate_conversational_reply(
    user_text: str,
    *,
    history: list[dict[str, str]] | None = None,
    style: str = "hinglish",
    system_context: str = "",
    timeout_sec: float = 15.0,
) -> dict[str, Any]:
    """Call configured LLM provider with session history for natural ChatGPT/Gemini-style replies.

    Never fabricates PC state or task completion. Reports honestly when no provider key is set
    or a provider returns an error.
    """
    import os
    import httpx

    sys_prompt = (
        "You are MH Assistant (v2.35), a helpful, concise, human-like AI assistant and computer operator. "
        f"Respond naturally in the user's language/style ({style}). "
        "Never claim you completed or verified a computer task unless an execution tool actually did so. "
        "Never invent PC state, files, or research results. Keep answers concise and directly relevant."
    )
    if system_context:
        sys_prompt += f"\n\nLive system capabilities:\n{system_context}"

    messages: list[dict[str, str]] = [{"role": "system", "content": sys_prompt}]
    for turn in (history or [])[-8:]:
        r = "assistant" if turn.get("role") == "assistant" else "user"
        txt = str(turn.get("text") or "").strip()
        if txt:
            messages.append({"role": r, "content": txt})
    messages.append({"role": "user", "content": (user_text or "").strip()})

    # 1. Groq (OpenAI-compatible)
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    if groq_key:
        try:
            with httpx.Client(timeout=timeout_sec) as client:
                r = client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                    json={"model": os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"), "messages": messages, "temperature": 0.4},
                )
            if r.status_code == 200:
                txt = str(((r.json().get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
                if txt:
                    return {"ok": True, "provider": "groq", "model": os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"), "reply": txt, "error": ""}
            return {"ok": False, "provider": "groq", "model": "", "reply": "", "error": f"Groq HTTP {r.status_code}"}
        except Exception as exc:
            return {"ok": False, "provider": "groq", "model": "", "reply": "", "error": str(exc)}

    # 2. Gemini
    gem_key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if gem_key:
        model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
        contents = [
            {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
            for m in messages
            if m["role"] != "system"
        ]
        try:
            with httpx.Client(timeout=timeout_sec) as client:
                r = client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": gem_key},
                    json={"systemInstruction": {"parts": [{"text": sys_prompt}]}, "contents": contents},
                )
            if r.status_code == 200:
                cands = r.json().get("candidates") or []
                parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
                txt = "".join(str(p.get("text") or "") for p in parts).strip()
                if txt:
                    return {"ok": True, "provider": "gemini", "model": model, "reply": txt, "error": ""}
            return {"ok": False, "provider": "gemini", "model": model, "reply": "", "error": f"Gemini HTTP {r.status_code}"}
        except Exception as exc:
            return {"ok": False, "provider": "gemini", "model": model, "reply": "", "error": str(exc)}

    # 3. OpenAI
    oai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if oai_key:
        model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
        try:
            with httpx.Client(timeout=timeout_sec) as client:
                r = client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {oai_key}", "Content-Type": "application/json"},
                    json={"model": model, "messages": messages, "temperature": 0.4},
                )
            if r.status_code == 200:
                txt = str(((r.json().get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
                if txt:
                    return {"ok": True, "provider": "openai", "model": model, "reply": txt, "error": ""}
            return {"ok": False, "provider": "openai", "model": model, "reply": "", "error": f"OpenAI HTTP {r.status_code}"}
        except Exception as exc:
            return {"ok": False, "provider": "openai", "model": model, "reply": "", "error": str(exc)}

    return {
        "ok": False,
        "provider": "none",
        "model": "",
        "reply": "",
        "error": "No LLM provider API key configured (set GROQ_API_KEY, GEMINI_API_KEY, or OPENAI_API_KEY).",
    }
