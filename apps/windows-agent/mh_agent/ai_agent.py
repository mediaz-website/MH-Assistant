"""SIYA Autonomous Multi-Agent AI Computer Operator (Antigravity-style) inside MH Assistant."""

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
from .fast_local_planner import (
    format_fast_hinglish_reply,
    resolve_local_plan,
    suggest_alternate_step,
)
from .task_manager import TaskManager, build_task_event
from .audit_log import AuditLogger
from .command_router import CommandRouter
from .tool_discovery import discover_available_tools


SUBAGENT_FOR_ACTION: dict[str, str] = {
    "web_fetch": "ResearchAgent",
    "search_files": "ResearchAgent",
    "file_list": "ResearchAgent",
    "file_read": "CodingAgent",
    "file_write": "CodingAgent",
    "run_terminal": "CodingAgent",
    "browser_open": "BrowserAgent",
    "browser_automate": "BrowserAgent",
    "create_folder": "FilesAgent",
    "file_rename": "FilesAgent",
    "file_move": "FilesAgent",
    "file_delete": "FilesAgent",
    "launch_app": "ComputerControlAgent",
    "close_app": "ComputerControlAgent",
    "focus_window": "ComputerControlAgent",
    "gui_input": "ComputerControlAgent",
    "clipboard_op": "DataAgent",
    "system_status": "SystemMonitoringAgent",
    "list_windows": "SystemMonitoringAgent",
    "read_screen": "SystemMonitoringAgent",
    "ai_tool_consult": "ResearchAgent",
}


def classify_subagent(action: str, context: str = "") -> str:
    low = (context or "").lower()
    if any(k in low for k in ("premiere", "after effects", "photoshop", "capcut", "render", "timeline", "edit video")):
        if action in {"launch_app", "focus_window", "gui_input", "read_screen"}:
            return "EditingAgent"
    if any(k in low for k in ("excel", "csv", "sheet", "form", "data entry", "fill")):
        if action in {"gui_input", "clipboard_op", "file_write", "browser_automate"}:
            return "DataAgent"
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
    quality_verified: bool = True


class AutonomousAIAgent:
    """SIYA Multi-step autonomous ReAct + specialized parallel sub-agent computer operator."""

    def __init__(
        self,
        router: CommandRouter,
        audit: AuditLogger,
        provider: CloudLLMPlannerProvider | None = None,
        memory: PersistentAIMemory | None = None,
        task_manager: TaskManager | None = None,
        memory_engine: Any = None,
        max_iterations: int = 10,
    ) -> None:
        self.router = router
        self.audit = audit
        self.provider = provider or CloudLLMPlannerProvider()
        self.memory = memory or PersistentAIMemory()
        self.task_manager = task_manager
        self.memory_engine = memory_engine
        self.executor = SafePlanExecutor(router, audit)
        self.max_iterations = max(1, min(max_iterations, 30))
        self._cancelled = False
        self._paused = False
        self._pause_reason = ""
        self._path_locks: dict[str, asyncio.Lock] = {}

    def cancel(self) -> None:
        self._cancelled = True

    def pause(self, reason: str = "Paused by user") -> None:
        self._paused = True
        self._pause_reason = reason

    def resume(self) -> None:
        self._paused = False
        self._pause_reason = ""

    def on_network_lost(self) -> None:
        self.pause("Network disconnected — task safely paused at checkpoint")

    def _lock_for_path(self, raw_path: str) -> asyncio.Lock:
        key = raw_path.strip().lower() or "__global__"
        if key not in self._path_locks:
            self._path_locks[key] = asyncio.Lock()
        return self._path_locks[key]

    async def run(
        self,
        goal: str,
        pc_context: str = "",
        language_mode: str = "Auto",
        conversation_id: str | None = None,
        approval_callback: Callable[[PlannedStep], Awaitable[bool]] | None = None,
        on_progress: Callable[[str, str], Awaitable[None]] | None = None,
        on_event: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        long_running: bool = False,
        resume_task_id: str | None = None,
    ) -> AgentRunResult:
        """Execute user goal autonomously: Understand -> Plan -> Parallel/Seq Execute -> Self-Correct -> Quality Control -> Verify."""
        self._cancelled = False
        self._paused = False
        self._pause_reason = ""
        conv_id = conversation_id or "default"
        task_id = resume_task_id or f"siya-{abs(hash(goal)) % 100000}"
        max_iters = min(30, max(self.max_iterations, 20)) if long_running else self.max_iterations

        all_results: list[ActionResult] = []
        observations: list[dict[str, Any]] = []
        start_iter = 1
        if resume_task_id:
            ckpt = self.memory.load_checkpoint(resume_task_id)
            if ckpt and isinstance(ckpt.get("observations"), list):
                observations = list(ckpt["observations"])
                start_iter = int(ckpt.get("iteration") or 1) + 1

        plan_steps_log: list[dict[str, Any]] = []
        subagents_used: list[str] = []
        tech_logs: list[str] = []
        last_reply = ""
        last_lang = "en-IN"
        tried_methods: set[str] = set()
        failed_methods: set[str] = set()
        used_fast_local = False
        execution_method = "ai_planner"
        pending_fallback_plan: ExecutionPlan | None = None
        current_action_name = ""

        def _log(msg: str) -> None:
            stamp = time.strftime("%H:%M:%S")
            tech_logs.append(f"[{stamp}] {redact_secrets(msg)}")

        async def _emit(
            stage: str,
            detail: str,
            extra: dict[str, Any] | None = None,
            *,
            progress: int = 25,
            error: str | None = None,
            result: Any | None = None,
        ) -> None:
            done_steps = sum(1 for s in plan_steps_log if str(s.get("status") or "").lower() in {"completed", "verified"})
            std_ev = (
                self.task_manager.emit_event(
                    task_id=task_id,
                    status=stage,
                    current_action=current_action_name,
                    execution_method=execution_method,
                    progress=progress,
                    message=detail,
                    error=error,
                    result=result,
                    subagents=list(subagents_used),
                    plan_steps=list(plan_steps_log),
                    completed_count=done_steps,
                    total_count=len(plan_steps_log),
                )
                if self.task_manager is not None
                else build_task_event(
                    task_id=task_id,
                    status=stage,
                    current_action=current_action_name,
                    execution_method=execution_method,
                    progress=progress,
                    message=detail,
                    error=error,
                    result=result,
                    subagents=list(subagents_used),
                    plan_steps=list(plan_steps_log),
                    completed_count=done_steps,
                    total_count=len(plan_steps_log),
                )
            )
            if on_progress:
                await on_progress(stage, detail)
            if on_event:
                payload = {
                    **std_ev,
                    "stage": stage,
                    "detail": detail,
                    "plan_steps": plan_steps_log,
                    "subagents": subagents_used,
                    "logs": tech_logs[-20:],
                }
                if extra:
                    payload.update(extra)
                await on_event(payload)

        tools_info = discover_available_tools()
        mem_ctx = self.memory.get_context_summary(goal)
        local_mem_hints: list[str] = []
        if self.memory_engine is not None and getattr(self.memory_engine, "enabled", False):
            await _emit("planning", "Checking previous workflow...")
            local_mem_hints = self.memory_engine.search_relevant_memories(goal).get("hints") or []
            if local_mem_hints:
                await _emit("planning", "Found a matching saved preference. Applying your saved settings...")
        tools_ctx = (
            f"Discovered Tools -> Actions: {', '.join(tools_info['builtin_actions'])}; "
            f"Playwright Browser: {tools_info['playwright_browser']}; "
            f"Windows UIA: {tools_info['windows_uia']}"
        )
        hints_block = ("\nSaved User Memory:\n" + "\n".join(f"- {h}" for h in local_mem_hints)) if local_mem_hints else ""
        full_ctx = "\n".join(p for p in (pc_context, mem_ctx + hints_block, tools_ctx) if p)

        _log(f"SIYA starting run (task_id={task_id}, max_iters={max_iters}): {goal[:120]}")
        await _emit("planning", "Understanding & planning on PC...")

        for iteration in range(start_iter, max_iters + 1):
            if self._paused:
                reason = self._pause_reason or "Task paused."
                _log(reason)
                self.memory.save_checkpoint(task_id, goal, max(0, iteration - 1), observations)
                self.memory.record_task(goal, "paused", reason, [r.action for r in all_results])
                await _emit("paused", reason, {"task_id": task_id})
                return AgentRunResult(
                    spoken_reply=f"{reason} (Task ID: {task_id})",
                    reply_lang="en-IN",
                    status="paused",
                    results=all_results,
                    iterations=max(0, iteration - 1),
                    plan_steps=plan_steps_log,
                    subagents_used=subagents_used,
                    logs=tech_logs,
                    quality_verified=False,
                )

            if self._cancelled:
                _log("Cancelled by user.")
                self.memory.save_checkpoint(task_id, goal, iteration - 1, observations)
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
                    quality_verified=False,
                )

            if pending_fallback_plan is not None:
                plan = pending_fallback_plan
                pending_fallback_plan = None
                execution_method = "alternate_recovery"
            elif iteration == 1 and not observations:
                fast_plan = resolve_local_plan(goal, language_mode=language_mode, request_id=task_id)
                if fast_plan is not None:
                    plan = fast_plan
                    used_fast_local = True
                    execution_method = "local_fast"
                    _log(f"Fast local route (0 API calls): {fast_plan.plan_id}")
                else:
                    execution_method = "ai_planner"
                    plan = await self.provider.generate_plan(
                        goal,
                        full_ctx,
                        language_mode=language_mode,
                        conversation_id=conv_id,
                    )
            else:
                iter_goal = (
                    f"Original user goal: {goal}\n"
                    f"Previous execution observations (iteration {iteration - 1}):\n"
                    + json.dumps(observations[-6:], ensure_ascii=False)
                    + "\nPreviously failed methods (DO NOT repeat these exact calls): "
                    + json.dumps(sorted(failed_methods)[-6:], ensure_ascii=False)
                    + "\nEvaluate what succeeded and what failed. Choose an ALTERNATE method if needed, "
                    "or return steps=[] with the final spoken_reply if the goal is satisfied."
                )
                plan = await self.provider.generate_plan(
                    iter_goal,
                    full_ctx,
                    language_mode=language_mode,
                    conversation_id=None,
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
                        quality_verified=True,
                    )
                break

            # Filter out any exact (action, params) method that already failed
            filtered_steps: list[PlannedStep] = []
            for s in plan.steps:
                m_key = f"{s.action}:{json.dumps(s.params, sort_keys=True)}"
                if m_key in failed_methods:
                    _log(f"Skipping repeated failed method: {s.action}")
                    continue
                tried_methods.add(m_key)
                filtered_steps.append(s)
            if not filtered_steps:
                _log("No new non-failed steps to try; stopping retry loop.")
                break
            plan = ExecutionPlan(
                plan_id=plan.plan_id,
                goal=plan.goal,
                spoken_reply=plan.spoken_reply,
                reply_lang=plan.reply_lang,
                steps=filtered_steps,
            )

            for s in plan.steps:
                role = classify_subagent(s.action, f"{goal} {s.params}")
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

            step_names = ", ".join(f"{classify_subagent(s.action, goal)}:{s.action}" for s in plan.steps[:3])
            current_action_name = plan.steps[0].action if plan.steps else ""
            _log(f"Iteration {iteration} plan: {step_names}")
            await _emit("executing", f"Step {iteration}: {step_names}", progress=min(85, 25 + iteration * 15))

            # Parallel wave execution for independent non-approval steps with per-path write locks
            parallel_safe = {
                "system_status", "list_windows", "read_screen",
                "file_list", "file_read", "search_files", "web_fetch",
                "create_folder", "file_write", "browser_open",
            }
            has_discovery = any(s.action in {"search_files", "file_list"} for s in plan.steps)
            has_file_dep = any(s.action in {"file_read", "file_write", "file_rename", "file_move", "file_delete"} for s in plan.steps)
            write_targets = [
                str(s.params.get("path") or s.params.get("src") or "").strip().lower()
                for s in plan.steps
                if s.action in {"file_write", "create_folder"}
            ]
            has_write_conflict = len(write_targets) != len(set(write_targets))
            can_parallel = (
                len(plan.steps) > 1
                and not has_write_conflict
                and not (has_discovery and has_file_dep)
                and all(s.action in parallel_safe for s in plan.steps)
            )

            def _resolve_step_paths_from_observations(step: PlannedStep) -> None:
                if step.action not in {"file_read", "file_list"}:
                    return
                raw_p = str(step.params.get("path") or "").strip()
                if not raw_p:
                    return
                from pathlib import Path
                raw_name = Path(raw_p).name.lower()
                discovered: list[str] = []
                for obs in reversed(observations):
                    d = obs.get("data")
                    if not isinstance(d, dict):
                        continue
                    for m in (d.get("matches") or []):
                        if isinstance(m, str) and m.strip():
                            discovered.append(m.strip())
                    if obs.get("action") == "file_list" and isinstance(d.get("path"), str):
                        for item in (d.get("items") or []):
                            if isinstance(item, dict) and item.get("name"):
                                discovered.append(str(Path(d["path"]) / str(item["name"])))
                exact = next((p for p in discovered if Path(p).name.lower() == raw_name), None)
                if exact and exact != raw_p:
                    step.params = {**step.params, "path": exact}

            for s in plan.steps:
                _resolve_step_paths_from_observations(s)

            if can_parallel:
                _log(f"Dispatching {len(plan.steps)} parallel sub-agents.")

                async def _run_sub(step: PlannedStep) -> ActionResult:
                    p_key = str(step.params.get("path") or "")
                    async with self._lock_for_path(p_key):
                        req = ActionRequest(
                            request_id=f"{plan.plan_id}:{step.step_id}",
                            action=step.action,
                            params=step.params,
                            approved=True,
                        )
                        return await self.router.execute(req)

                step_results = list(await asyncio.gather(*[_run_sub(s) for s in plan.steps]))
                for r in step_results:
                    for ps in plan_steps_log:
                        if ps["action"] == r.action and ps["status"] == "pending":
                            ps["status"] = r.status.value
                            break
            else:
                async def _on_step_done(step: PlannedStep, r: ActionResult) -> None:
                    for ps in plan_steps_log:
                        if ps["id"] == step.step_id and ps["action"] == r.action and ps["status"] == "pending":
                            ps["status"] = r.status.value
                            break
                    observations.append(
                        {
                            "action": r.action,
                            "subagent": classify_subagent(r.action, goal),
                            "status": r.status.value,
                            "data": r.data,
                            "error": r.error,
                        }
                    )
                    # Resolve any subsequent steps in the same plan using newly discovered files
                    for next_s in plan.steps:
                        if next_s.step_id != step.step_id:
                            _resolve_step_paths_from_observations(next_s)
                    await _emit("executing", f"Step {iteration}: {step.action} -> {r.status.value}", progress=min(88, 30 + iteration * 15))

                step_results = await self.executor.execute_plan(
                    plan,
                    approval_callback=approval_callback,
                    on_step_update=_on_step_done,
                )

            all_results.extend(step_results)
            for r in step_results:
                if can_parallel:
                    observations.append(
                        {
                            "action": r.action,
                            "subagent": classify_subagent(r.action, goal),
                            "status": r.status.value,
                            "data": r.data,
                            "error": r.error,
                        }
                    )
                _log(f"SubAgent {classify_subagent(r.action, goal)} -> {r.action}: {r.status.value}" + (f" ({r.error})" if r.error else ""))

            self.memory.save_checkpoint(task_id, goal, iteration, observations)

            handoff_reasons = [
                str(r.data.get("handoff_reason") or "OTP/CAPTCHA verification required")
                for r in step_results
                if isinstance(r.data, dict) and r.data.get("handoff_required")
            ]
            if handoff_reasons:
                reason = handoff_reasons[0]
                await _emit("waiting_handoff", reason, {"task_id": task_id})
                self.memory.record_task(goal, "waiting_handoff", reason, [r.action for r in all_results])
                return AgentRunResult(
                    spoken_reply=f"{reason}. Kripya browser/screen par complete karke Resume karein.",
                    reply_lang="en-IN",
                    status="waiting_handoff",
                    results=all_results,
                    iterations=iteration,
                    plan_steps=plan_steps_log,
                    subagents_used=subagents_used,
                    logs=tech_logs,
                    quality_verified=False,
                )

            if any(r.status == ActionStatus.WAITING_APPROVAL for r in step_results):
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
                    quality_verified=False,
                )

            if any(r.status == ActionStatus.DENIED for r in step_results) and not any(r.status == ActionStatus.COMPLETED for r in step_results):
                denied_err = next((r.error for r in step_results if r.status == ActionStatus.DENIED and r.error), "Action denied by access policy or outside approved directories.")
                await _emit("failed", denied_err, error=denied_err)
                self.memory.record_task(goal, "failed", denied_err, [r.action for r in all_results])
                return AgentRunResult(
                    spoken_reply=f"Action blocked/denied: {denied_err}",
                    reply_lang=last_lang,
                    status="failed",
                    results=all_results,
                    iterations=iteration,
                    plan_steps=plan_steps_log,
                    subagents_used=subagents_used,
                    logs=tech_logs,
                    quality_verified=False,
                )

            has_failure = any(r.status != ActionStatus.COMPLETED for r in step_results)
            if not has_failure:
                break

            # Record failed methods so they are never repeated, and check for a fast alternate recovery method
            for idx_r, r in enumerate(step_results):
                if r.status != ActionStatus.COMPLETED:
                    f_params = plan.steps[idx_r].params if idx_r < len(plan.steps) else {}
                    f_key = f"{r.action}:{json.dumps(f_params, sort_keys=True)}"
                    failed_methods.add(f_key)
                    if pending_fallback_plan is None:
                        alt = suggest_alternate_step(r.action, f_params, r.error or "", tried_methods)
                        if alt is not None:
                            pending_fallback_plan = ExecutionPlan(
                                plan_id=f"alt-iter-{iteration + 1}",
                                goal=goal,
                                spoken_reply="Pehla method fail hua, alternate tareeka try kar raha hoon.",
                                reply_lang=last_lang,
                                steps=[alt],
                            )
                            _log(f"Selected alternate recovery method: {alt.action}")

            await _emit("debugging", f"Error detected, self-correcting (attempt {iteration + 1})...")

        await _emit("verifying", "Quality control & verifying results...")

        # Quality Control Gate
        recovered_ok = bool(all_results) and all_results[-1].status == ActionStatus.COMPLETED
        quality_ok = bool(all_results) and (all(r.status == ActionStatus.COMPLETED for r in all_results) or recovered_ok)
        final_reply = last_reply or "Task completed."
        if all_results:
            has_err = any(r.status != ActionStatus.COMPLETED for r in all_results)
            has_data = any(
                r.data for r in all_results
                if r.action in {"system_status", "list_windows", "read_screen", "file_list", "file_read", "search_files", "run_terminal", "web_fetch", "browser_automate"}
            )
            if used_fast_local and all_results[-1].status == ActionStatus.COMPLETED:
                final_reply = format_fast_hinglish_reply(all_results, final_reply)
            elif has_err or has_data or len(all_results) > 1:
                final_reply = await self.provider.summarize_tool_results(
                    goal,
                    all_results,
                    final_reply,
                    language_mode=language_mode,
                    conversation_id=conv_id,
                )

        if conversation_id:
            append_conversation_turn(conv_id, "Assistant", final_reply)
        final_status = "complete" if (recovered_ok or not any(r.status == ActionStatus.FAILED for r in all_results)) else "failed"
        if quality_ok:
            self.memory.record_successful_workflow(goal, [r.action for r in all_results])
            self.memory.clear_checkpoint(task_id)
        self.memory.record_task(goal, final_status, final_reply, [r.action for r in all_results])
        if self.memory_engine is not None and getattr(self.memory_engine, "enabled", False):
            if final_status == "complete" and quality_ok:
                await _emit("executing", "Saving verified workflow...")
            self.memory_engine.enqueue_task_outcome(
                goal=goal,
                steps=[{"action": r.action, "status": r.status.value} for r in all_results],
                status="completed" if final_status == "complete" else "failed",
                verified=bool(quality_ok and final_status == "complete"),
                app_dependency=",".join(subagents_used),
            )
            if final_status == "complete" and quality_ok:
                await _emit("executing", "Memory updated.")
        self.audit.log(
            "autonomous_agent_run",
            goal=goal[:120],
            iterations=len(observations),
            subagents=subagents_used,
            quality_verified=quality_ok,
            ok=final_status == "complete",
        )
        await _emit("complete" if final_status == "complete" else "failed", final_reply)
        return AgentRunResult(
            spoken_reply=final_reply,
            reply_lang=last_lang,
            status=final_status,
            results=all_results,
            iterations=max(1, len(observations)),
            plan_steps=plan_steps_log,
            subagents_used=subagents_used,
            logs=tech_logs,
            quality_verified=quality_ok,
        )
