"""Autonomous AI Computer Operator Agent (Antigravity-style) inside MH Assistant."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from mh_protocol import (
    ActionRequest,
    ActionResult,
    ActionStatus,
    ExecutionPlan,
    PlannedStep,
)
from .ai_planner import (
    CloudLLMPlannerProvider,
    SafePlanExecutor,
    append_conversation_turn,
    get_conversation_context,
    read_screen_context,
)
from .audit_log import AuditLogger
from .command_router import CommandRouter


@dataclass
class AgentRunResult:
    """Final verified result returned by AutonomousAIAgent."""

    spoken_reply: str
    reply_lang: str = "en-IN"
    status: str = "complete"
    results: list[ActionResult] = field(default_factory=list)
    iterations: int = 1


class AutonomousAIAgent:
    """Multi-step autonomous ReAct + parallel sub-agent computer operator."""

    def __init__(
        self,
        router: CommandRouter,
        audit: AuditLogger,
        provider: CloudLLMPlannerProvider | None = None,
        max_iterations: int = 5,
    ) -> None:
        self.router = router
        self.audit = audit
        self.provider = provider or CloudLLMPlannerProvider()
        self.executor = SafePlanExecutor(router, audit)
        self.max_iterations = max(1, min(max_iterations, 8))
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    async def run(
        self,
        goal: str,
        pc_context: str = "",
        language_mode: str = "Auto",
        conversation_id: str | None = None,
        approval_callback: Callable[[PlannedStep], Awaitable[bool]] | None = None,
        on_progress: Callable[[str, str], Awaitable[None]] | None = None,
    ) -> AgentRunResult:
        """Execute user goal autonomously: Plan -> Execute -> Observe -> Debug/Retry -> Verify."""
        self._cancelled = False
        conv_id = conversation_id or "default"
        all_results: list[ActionResult] = []
        observations: list[dict[str, Any]] = []
        last_reply = ""
        last_lang = "en-IN"

        if on_progress:
            await on_progress("planning", "Understanding & planning on PC...")

        for iteration in range(1, self.max_iterations + 1):
            if self._cancelled:
                return AgentRunResult(
                    spoken_reply="Task cancelled.",
                    reply_lang=last_lang,
                    status="cancelled",
                    results=all_results,
                    iterations=iteration,
                )

            iter_goal = goal if iteration == 1 else (
                f"Original user goal: {goal}\n"
                f"Previous execution observations (iteration {iteration - 1}):\n"
                + json.dumps(observations[-4:], ensure_ascii=False)
                + "\nIf any step failed, diagnose and fix it with an alternative command/approach. "
                "If the goal is now fully satisfied, return steps=[] with the final verified spoken_reply."
            )

            plan: ExecutionPlan = await self.provider.generate_plan(
                iter_goal,
                pc_context,
                language_mode=language_mode,
                conversation_id=conv_id if iteration == 1 else None,
            )
            last_lang = plan.reply_lang or last_lang
            if plan.spoken_reply:
                last_reply = plan.spoken_reply

            if not plan.steps:
                if iteration == 1 and not all_results:
                    return AgentRunResult(
                        spoken_reply=last_reply or "Done.",
                        reply_lang=last_lang,
                        status="complete",
                        results=all_results,
                        iterations=iteration,
                    )
                break

            step_names = ", ".join(s.action for s in plan.steps[:3])
            if on_progress:
                await on_progress("executing", f"Step {iteration}: Running {step_names}...")

            # Run independent read/inspect steps in parallel sub-agents when safe,
            # otherwise run sequentially with SafePlanExecutor.
            read_only_actions = {"system_status", "list_windows", "read_screen", "file_list", "search_files", "web_fetch"}
            can_parallel = len(plan.steps) > 1 and all(s.action in read_only_actions for s in plan.steps)

            if can_parallel:
                async def _run_sub(step: PlannedStep) -> ActionResult:
                    req = ActionRequest(
                        request_id=f"{plan.plan_id}:{step.step_id}",
                        action=step.action,
                        params=step.params,
                        approved=True,
                    )
                    return await self.router.execute(req)

                step_results = list(await asyncio.gather(*[_run_sub(s) for s in plan.steps]))
            else:
                step_results = await self.executor.execute_plan(plan, approval_callback=approval_callback)

            all_results.extend(step_results)
            for r in step_results:
                observations.append(
                    {
                        "action": r.action,
                        "status": r.status.value,
                        "data": r.data,
                        "error": r.error,
                    }
                )

            # Stop immediately if waiting for owner approval or denied by policy
            if any(r.status in {ActionStatus.WAITING_APPROVAL, ActionStatus.DENIED} for r in step_results):
                return AgentRunResult(
                    spoken_reply="Is risky action ke liye aapki approval chahiye — screen par Approve ya Cancel karein.",
                    reply_lang="en-IN",
                    status="waiting_approval",
                    results=all_results,
                    iterations=iteration,
                )

            has_failure = any(r.status != ActionStatus.COMPLETED for r in step_results)
            if not has_failure:
                # Single-iteration success — summarize verified output cleanly
                break

            if on_progress:
                await on_progress("debugging", f"Error detected, auto-recovering (attempt {iteration + 1})...")

        if on_progress:
            await on_progress("verifying", "Verifying results...")

        final_reply = last_reply or "Task completed."
        if all_results:
            has_err = any(r.status != ActionStatus.COMPLETED for r in all_results)
            has_data = any(r.data for r in all_results if r.action in {"system_status", "list_windows", "read_screen", "file_list", "file_read", "search_files", "run_terminal"})
            if has_err or has_data or len(all_results) > 1:
                final_reply = await self.provider.summarize_tool_results(
                    goal,
                    all_results,
                    final_reply,
                    language_mode=language_mode,
                    conversation_id=conv_id,
                )

        if conversation_id:
            append_conversation_turn(conv_id, "Assistant", final_reply)
        self.audit.log(
            "autonomous_agent_run",
            goal=goal[:120],
            iterations=len(observations),
            ok=not any(r.status != ActionStatus.COMPLETED for r in all_results),
        )
        return AgentRunResult(
            spoken_reply=final_reply,
            reply_lang=last_lang,
            status="complete" if not any(r.status == ActionStatus.FAILED for r in all_results) else "failed",
            results=all_results,
            iterations=max(1, len(observations)),
        )
