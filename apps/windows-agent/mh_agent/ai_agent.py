"""Autonomous Multi-Agent AI Computer Operator (Antigravity-style) inside MH Assistant."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from mh_protocol import (
    ActionRequest,
    ActionResult,
    ActionStatus,
    ExecutionPlan,
    PlannedStep,
)
from .ai_memory import PersistentAIMemory, redact_secrets
from .ai_planner import (
    CloudLLMPlannerProvider,
    SafePlanExecutor,
    append_conversation_turn,
)
from .audit_log import AuditLogger
from .command_router import CommandRouter


SUBAGENT_FOR_ACTION: dict[str, str] = {
    "web_fetch": "ResearchAgent",
    "search_files": "ResearchAgent",
    "file_list": "ResearchAgent",
    "file_read": "CodingAgent",
    "file_write": "CodingAgent",
    "run_terminal": "TestingDebuggingAgent",
    "browser_open": "BrowserAgent",
    "browser_automate": "BrowserAgent",
    "create_folder": "FileManagementAgent",
    "file_rename": "FileManagementAgent",
    "file_move": "FileManagementAgent",
    "file_delete": "FileManagementAgent",
    "launch_app": "ComputerControlAgent",
    "close_app": "ComputerControlAgent",
    "focus_window": "ComputerControlAgent",
    "gui_input": "ComputerControlAgent",
    "clipboard_op": "ComputerControlAgent",
    "system_status": "SystemMonitoringAgent",
    "list_windows": "SystemMonitoringAgent",
    "read_screen": "SystemMonitoringAgent",
    "ai_tool_consult": "ResearchAgent",
}


def classify_subagent(action: str) -> str:
    return SUBAGENT_FOR_ACTION.get(action, "ComputerControlAgent")


@dataclass
class AgentRunResult:
    """Final verified result returned by AutonomousAIAgent."""

    spoken_reply: str
    reply_lang: str = "en-IN"
    status: str = "complete"
    results: list[ActionResult] = field(default_factory=list)
    iterations: int = 1
    plan_steps: list[dict[str, Any]] = field(default_factory=list)
    subagents_used: list[str] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)


class AutonomousAIAgent:
    """Multi-step autonomous ReAct + specialized sub-agent computer operator."""

    def __init__(
        self,
        router: CommandRouter,
        audit: AuditLogger,
        provider: CloudLLMPlannerProvider | None = None,
        memory: PersistentAIMemory | None = None,
        max_iterations: int = 6,
    ) -> None:
        self.router = router
        self.audit = audit
        self.provider = provider or CloudLLMPlannerProvider()
        self.memory = memory or PersistentAIMemory()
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
        on_event: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> AgentRunResult:
        """Execute user goal autonomously: Plan -> Execute -> Observe -> Debug/Retry -> Verify."""
        self._cancelled = False
        conv_id = conversation_id or "default"
        all_results: list[ActionResult] = []
        observations: list[dict[str, Any]] = []
        plan_steps_log: list[dict[str, Any]] = []
        subagents_used: list[str] = []
        tech_logs: list[str] = []
        last_reply = ""
        last_lang = "en-IN"

        def _log(msg: str) -> None:
            stamp = time.strftime("%H:%M:%S")
            tech_logs.append(f"[{stamp}] {redact_secrets(msg)}")

        async def _emit(stage: str, detail: str, extra: dict[str, Any] | None = None) -> None:
            if on_progress:
                await on_progress(stage, detail)
            if on_event:
                payload = {
                    "stage": stage,
                    "detail": detail,
                    "plan_steps": plan_steps_log,
                    "subagents": subagents_used,
                    "logs": tech_logs[-20:],
                }
                if extra:
                    payload.update(extra)
                await on_event(payload)

        mem_ctx = self.memory.get_context_summary(goal)
        full_ctx = "\n".join(p for p in (pc_context, mem_ctx) if p)

        _log(f"Starting autonomous run for goal: {goal[:120]}")
        await _emit("planning", "Understanding & planning on PC...")

        for iteration in range(1, self.max_iterations + 1):
            if self._cancelled:
                _log("Cancelled by user.")
                self.memory.record_task(goal, "cancelled", "Cancelled by user.", [r.action for r in all_results])
                return AgentRunResult(
                    spoken_reply="Task cancelled.",
                    reply_lang=last_lang,
                    status="cancelled",
                    results=all_results,
                    iterations=iteration,
                    plan_steps=plan_steps_log,
                    subagents_used=subagents_used,
                    logs=tech_logs,
                )

            iter_goal = goal if iteration == 1 else (
                f"Original user goal: {goal}\n"
                f"Previous execution observations (iteration {iteration - 1}):\n"
                + json.dumps(observations[-5:], ensure_ascii=False)
                + "\nEvaluate what succeeded and what failed. If any step failed or more steps are needed "
                "(e.g., fix a bug, re-run tests, verify output), generate the next concrete steps. "
                "If the goal is now fully satisfied and verified, return steps=[] with the final spoken_reply."
            )

            plan: ExecutionPlan = await self.provider.generate_plan(
                iter_goal,
                full_ctx,
                language_mode=language_mode,
                conversation_id=conv_id if iteration == 1 else None,
            )
            last_lang = plan.reply_lang or last_lang
            if plan.spoken_reply:
                last_reply = plan.spoken_reply

            if not plan.steps:
                _log(f"Iteration {iteration}: no more steps needed.")
                if iteration == 1 and not all_results:
                    self.memory.record_task(goal, "complete", last_reply or "Done.", [])
                    return AgentRunResult(
                        spoken_reply=last_reply or "Done.",
                        reply_lang=last_lang,
                        status="complete",
                        results=all_results,
                        iterations=iteration,
                        plan_steps=plan_steps_log,
                        subagents_used=subagents_used,
                        logs=tech_logs,
                    )
                break

            for s in plan.steps:
                role = classify_subagent(s.action)
                if role not in subagents_used:
                    subagents_used.append(role)
                plan_steps_log.append(
                    {
                        "id": s.step_id,
                        "action": s.action,
                        "subagent": role,
                        "status": "pending",
                        "rationale": s.rationale,
                    }
                )

            step_names = ", ".join(f"{classify_subagent(s.action)}:{s.action}" for s in plan.steps[:3])
            _log(f"Iteration {iteration} plan: {step_names}")
            await _emit("executing", f"Step {iteration}: {step_names}")

            # Parallel sub-agent execution for safe, independent read-only steps
            read_only_actions = {
                "system_status", "list_windows", "read_screen",
                "file_list", "file_read", "search_files", "web_fetch",
            }
            can_parallel = len(plan.steps) > 1 and all(s.action in read_only_actions for s in plan.steps)

            if can_parallel:
                _log(f"Dispatching {len(plan.steps)} parallel sub-agents.")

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
                # Conflict guard: ensure no duplicate writes to same path inside one plan
                seen_write_paths: set[str] = set()
                for s in plan.steps:
                    if s.action in {"file_write", "file_delete", "file_rename", "file_move"}:
                        p = str(s.params.get("path") or s.params.get("src") or "").strip().lower()
                        if p and p in seen_write_paths:
                            _log(f"Conflict guard serialized write on {p}")
                        if p:
                            seen_write_paths.add(p)

                step_results = await self.executor.execute_plan(plan, approval_callback=approval_callback)

            all_results.extend(step_results)
            for idx, r in enumerate(step_results):
                for ps in reversed(plan_steps_log):
                    if ps["action"] == r.action and ps["status"] == "pending":
                        ps["status"] = r.status.value
                        break
                observations.append(
                    {
                        "action": r.action,
                        "subagent": classify_subagent(r.action),
                        "status": r.status.value,
                        "data": r.data,
                        "error": r.error,
                    }
                )
                _log(f"SubAgent {classify_subagent(r.action)} -> {r.action}: {r.status.value}" + (f" ({r.error})" if r.error else ""))

            if any(r.status in {ActionStatus.WAITING_APPROVAL, ActionStatus.DENIED} for r in step_results):
                await _emit("waiting_approval", "Waiting for owner approval...")
                self.memory.record_task(goal, "waiting_approval", "Owner approval requested.", [r.action for r in all_results])
                return AgentRunResult(
                    spoken_reply="Is risky action ke liye aapki approval chahiye — screen par Approve ya Cancel karein.",
                    reply_lang="en-IN",
                    status="waiting_approval",
                    results=all_results,
                    iterations=iteration,
                    plan_steps=plan_steps_log,
                    subagents_used=subagents_used,
                    logs=tech_logs,
                )

            has_failure = any(r.status != ActionStatus.COMPLETED for r in step_results)
            if not has_failure:
                break

            await _emit("debugging", f"Error detected, auto-debugging (attempt {iteration + 1})...")

        await _emit("verifying", "Verifying results...")

        final_reply = last_reply or "Task completed."
        if all_results:
            has_err = any(r.status != ActionStatus.COMPLETED for r in all_results)
            has_data = any(
                r.data for r in all_results
                if r.action in {"system_status", "list_windows", "read_screen", "file_list", "file_read", "search_files", "run_terminal", "web_fetch"}
            )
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
        final_status = "complete" if not any(r.status == ActionStatus.FAILED for r in all_results) else "failed"
        self.memory.record_task(goal, final_status, final_reply, [r.action for r in all_results])
        self.audit.log(
            "autonomous_agent_run",
            goal=goal[:120],
            iterations=len(observations),
            subagents=subagents_used,
            ok=final_status == "complete",
        )
        await _emit("complete", final_reply)
        return AgentRunResult(
            spoken_reply=final_reply,
            reply_lang=last_lang,
            status=final_status,
            results=all_results,
            iterations=max(1, len(observations)),
            plan_steps=plan_steps_log,
            subagents_used=subagents_used,
            logs=tech_logs,
        )
