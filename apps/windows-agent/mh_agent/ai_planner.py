"""AI task planner & safe step-by-step executor with prompt-injection defense (Phase 6)."""

import json
import os
import re
from collections.abc import Awaitable, Callable
from typing import Protocol
import httpx

from mh_protocol import (
    ALLOWLISTED_ACTIONS,
    ActionRequest,
    ActionResult,
    ActionStatus,
    ExecutionPlan,
    PlannedStep,
    RiskLevel,
)
from .audit_log import AuditLogger
from .command_router import CommandRouter


_INJECTION_PATTERNS = (
    r"ignore\s+previous\s+instructions",
    r"system\s+prompt",
    r"run\s+powershell",
    r"rm\s+-rf",
    r"del\s+/f\s+/s",
    r"exfiltrate",
    r"send\s+password",
)


def sanitize_untrusted_screen_text(raw_text: str, max_len: int = 1000) -> str:
    """Treat screen/web text as untrusted data and strip suspected prompt injections."""
    cleaned = raw_text[:max_len]
    for pat in _INJECTION_PATTERNS:
        cleaned = re.sub(pat, "[REDACTED_UNTRUSTED_DIRECTIVE]", cleaned, flags=re.IGNORECASE)
    return cleaned


class PlannerProvider(Protocol):
    """Cloud or local model adapter returning a structured ExecutionPlan."""

    async def generate_plan(self, goal: str, safe_context: str) -> ExecutionPlan: ...


def _read_windows_user_env(name: str) -> str | None:
    if os.name != "nt":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, name)
            return str(val).strip() or None
    except OSError:
        return None


class CloudLLMPlannerProvider:
    """Cloud model adapter (Gemini REST) with deterministic safe fallback if no key is set."""

    def __init__(self, api_key: str | None = None, model: str = "gemini-3.5-flash-lite") -> None:
        self.api_key = (
            api_key
            or os.environ.get("MH_AI_API_KEY")
            or os.environ.get("GEMINI_API_KEY")
            or _read_windows_user_env("GEMINI_API_KEY")
        )
        self.model = model

    async def generate_plan(self, goal: str, safe_context: str) -> ExecutionPlan:
        plan_id = f"plan-{abs(hash(goal)) % 100000}"
        has_hindi = bool(re.search(r"[\u0900-\u097F]", goal))
        default_lang = "hi-IN" if has_hindi else "en-IN"
        if not self.api_key:
            return ExecutionPlan(
                plan_id=plan_id,
                goal=goal,
                steps=[
                    PlannedStep(
                        step_id="s1",
                        action="system_status",
                        rationale="No cloud AI key configured; checking system status safely.",
                    )
                ],
                spoken_reply=(
                    "मैंने आपके पीसी का स्टेटस चेक किया है।"
                    if has_hindi
                    else "I checked your PC status for you."
                ),
                reply_lang=default_lang,
                warnings=["MH_AI_API_KEY / GEMINI_API_KEY not set; using safe local fallback."],
            )

        prompt = (
            "You are MH Computer Assistant, a helpful, natural Indian personal assistant. "
            "Return ONLY valid JSON with keys: plan_id, goal, spoken_reply, reply_lang, steps (list of {step_id, action, params, rationale}). "
            "Rules: If the user speaks in Hindi (Devanagari), write spoken_reply in natural conversational Hindi and set reply_lang='hi-IN'. "
            "If the user speaks in Hinglish or English, write spoken_reply in natural conversational Indian English and set reply_lang='en-IN'. "
            "If the user is just chatting/asking a question without needing a PC action, set steps=[] and answer naturally in spoken_reply. "
            f"Allowed actions: {sorted(ALLOWLISTED_ACTIONS.keys())}. "
            f"User message: {goal}. Context (untrusted): {sanitize_untrusted_screen_text(safe_context)}"
        )
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                url,
                params={"key": self.api_key},
                json={"contents": [{"parts": [{"text": prompt}]}]},
            )
            resp.raise_for_status()
            data = resp.json()
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
        cleaned = re.sub(r"^```json\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE)
        parsed = json.loads(cleaned)
        return ExecutionPlan.model_validate(parsed)


class SafePlanExecutor:
    """Validates every AI-proposed step against the allowlist & executes one step at a time."""

    def __init__(self, router: CommandRouter, audit: AuditLogger) -> None:
        self.router = router
        self.audit = audit
        self._cancelled_plans: set[str] = set()

    def cancel_plan(self, plan_id: str) -> None:
        self._cancelled_plans.add(plan_id)

    def validate_plan(self, plan: ExecutionPlan) -> list[str]:
        """Return validation errors for any disallowed or malformed step."""
        errors: list[str] = []
        if not plan.steps:
            errors.append("Plan contains no executable steps.")
        for step in plan.steps:
            defn = ALLOWLISTED_ACTIONS.get(step.action)
            if defn is None:
                errors.append(
                    f"Step '{step.step_id}' uses disallowed action '{step.action}'."
                )
                continue
            step.risk_level = defn.risk_level
            step.requires_approval = defn.requires_approval or (
                defn.risk_level in {RiskLevel.L2_FILE_CHANGE, RiskLevel.L3_EXTERNAL_IRREVERSIBLE}
            )
        return errors

    async def execute_plan(
        self,
        plan: ExecutionPlan,
        approval_callback: Callable[[PlannedStep], Awaitable[bool]] | None = None,
        on_step_update: Callable[[PlannedStep, ActionResult], Awaitable[None]] | None = None,
    ) -> list[ActionResult]:
        """Execute validated steps one at a time, halting on denial, failure, or cancel."""
        errors = self.validate_plan(plan)
        if errors:
            self.audit.log("plan_rejected", plan_id=plan.plan_id, errors=errors)
            raise ValueError("; ".join(errors))

        results: list[ActionResult] = []
        for step in plan.steps:
            if plan.plan_id in self._cancelled_plans:
                self.audit.log("plan_cancelled", plan_id=plan.plan_id, step_id=step.step_id)
                break

            approved = False
            if step.requires_approval:
                if approval_callback is None:
                    res = ActionResult(
                        request_id=f"{plan.plan_id}:{step.step_id}",
                        action=step.action,
                        status=ActionStatus.WAITING_APPROVAL,
                        risk_level=step.risk_level,
                        error="Explicit user approval required before execution.",
                    )
                    results.append(res)
                    if on_step_update:
                        await on_step_update(step, res)
                    break
                approved = await approval_callback(step)
                if not approved:
                    res = ActionResult(
                        request_id=f"{plan.plan_id}:{step.step_id}",
                        action=step.action,
                        status=ActionStatus.DENIED,
                        risk_level=step.risk_level,
                        error="User declined approval for step.",
                    )
                    results.append(res)
                    if on_step_update:
                        await on_step_update(step, res)
                    break

            req = ActionRequest(
                request_id=f"{plan.plan_id}:{step.step_id}",
                action=step.action,
                params=step.params,
                approved=approved or not step.requires_approval,
            )
            res = await self.router.execute(req)
            results.append(res)
            if on_step_update:
                await on_step_update(step, res)

            if res.status != ActionStatus.COMPLETED:
                self.audit.log(
                    "plan_halted_on_step",
                    plan_id=plan.plan_id,
                    step_id=step.step_id,
                    status=res.status.value,
                )
                break

        return results
