"""Independent ScreenObserverAgent — read-only visual observation & feedback specialist.

Strictly observes, understands, and reports screen state via ScreenObserverEngine.
Never executes mouse/keyboard actions. Communicates structured real-time feedback
to ComputerOperatorAgent and QAAgent over AgentMessageBus with deduplication.
"""

from __future__ import annotations

import time
from typing import Any

from ..screen_observer_engine import ObservationSnapshot, ScreenObserverEngine
from .base import AgentMessage, AgentTaskRequest, AgentTaskResponse, BaseAgent


class ScreenObserverAgent(BaseAgent):
    """Observes Windows screen visually and sends structured feedback to Operator & QA."""

    agent_id = "ScreenObserverAgent"
    agent_name = "Screen Observer & Visual Feedback Agent"
    description = (
        "Permission-controlled visual screen observer: detects active windows, UI elements, "
        "visible text (OCR), error dialogs, and compares before/after states for ComputerOperatorAgent."
    )
    capabilities = (
        "screen_observation",
        "active_window_detection",
        "ocr_text_extraction",
        "ui_element_detection",
        "error_dialog_detection",
        "before_after_comparison",
        "visual_feedback",
    )
    supported_tasks = (
        "observe screen",
        "screen state",
        "active window",
        "check screen",
        "verify screen",
        "error dialog",
        "detect popup",
        "visible text",
        "ocr",
        "screen dekh",
        "screen check",
    )
    required_tools = ("screen_observer_engine",)
    allowed_permissions = (
        "observe_screen",
        "detect_active_window",
        "verify_screen_state",
        "compare_before_after",
        "detect_error_dialog",
        "extract_screen_text",
    )
    role_instructions = (
        "Observe the Windows screen ONLY when user permission is ON. "
        "Never execute mouse or keyboard actions. Never capture secure/UAC screens. "
        "Report truthful screen state, detected errors, and expected-vs-actual comparison."
    )
    version = "1.0.0"

    def __init__(
        self,
        local_engine: Any = None,
        *,
        observer_engine: ScreenObserverEngine | None = None,
    ) -> None:
        super().__init__(local_engine)
        self.observer_engine = observer_engine or ScreenObserverEngine()
        self._last_msg_keys: dict[str, tuple[tuple[Any, ...], float]] = {}

    def set_permission(self, enabled: bool, *, reason: str = "user_toggle") -> None:
        self.observer_engine.set_permission(enabled, reason=reason)

    def is_permitted(self) -> bool:
        return self.observer_engine.is_permitted()

    def get_status(self) -> dict[str, Any]:
        st = super().get_status()
        st["observer_status"] = self.observer_engine.get_status()
        return st

    async def execute(self, task: AgentTaskRequest) -> AgentTaskResponse:
        t0 = time.perf_counter()
        self._active_tasks += 1
        try:
            action = (task.action or "observe_screen").strip().lower()
            # Enforce read-only role — refuse any input-execution action
            if action in {"mouse_click", "mouse_move", "type_text", "key_press", "hotkey", "launch_app"}:
                return AgentTaskResponse(
                    task_id=task.task_id,
                    agent_id=self.agent_id,
                    status="blocked",
                    error="ScreenObserverAgent is read-only and never executes mouse/keyboard actions.",
                    duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                )

            if not self.observer_engine.is_permitted():
                return AgentTaskResponse(
                    task_id=task.task_id,
                    agent_id=self.agent_id,
                    status="blocked",
                    output_data={
                        "current_screen_state": "permission_denied",
                        "recommended_next_action": "Enable Screen Observer permission first.",
                    },
                    error="Screen observation permission is OFF.",
                    duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                )

            expected_app = str(task.inputs.get("expected_app") or "")
            expected_text = str(task.inputs.get("expected_text") or "")
            before_snap = task.inputs.get("before_snapshot")
            if not isinstance(before_snap, ObservationSnapshot):
                before_snap = None
            force = bool(task.inputs.get("force", True))
            run_ocr = task.inputs.get("run_ocr")
            if run_ocr is not None:
                run_ocr = bool(run_ocr)

            snap = self.observer_engine.observe(
                expected_app=expected_app,
                expected_text=expected_text,
                force=force,
                run_ocr=run_ocr,
            )
            if snap.screen_state == "secure_blocked":
                return AgentTaskResponse(
                    task_id=task.task_id,
                    agent_id=self.agent_id,
                    status="blocked",
                    output_data=self.observer_engine.format_feedback(
                        snap, expected_app=expected_app, expected_text=expected_text, before=before_snap
                    ),
                    error=snap.error or "Secure/UAC screen blocked.",
                    duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                )

            feedback = self.observer_engine.format_feedback(
                snap,
                expected_app=expected_app,
                expected_text=expected_text,
                before=before_snap,
            )
            verified = bool(feedback["expected_vs_actual"]["verified"])
            return AgentTaskResponse(
                task_id=task.task_id,
                agent_id=self.agent_id,
                status="completed",
                output_data=feedback,
                evidence_refs=[snap.observation_id],
                observation=snap.to_dict(),
                verification={
                    "verified": verified,
                    "status": "PASS" if verified else "FAIL",
                    "evidence": [snap.observation_id],
                },
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
            )
        finally:
            self._active_tasks = max(0, self._active_tasks - 1)

    def send_feedback_to_operator(
        self,
        message_bus: Any,
        task_id: str,
        feedback: dict[str, Any],
        *,
        receiver_agent: str = "ComputerOperatorAgent",
        message_type: str = "result_delivery",
        dedupe_window_sec: float = 1.5,
    ) -> AgentMessage | None:
        """Post structured visual feedback over AgentMessageBus with duplicate suppression."""
        if message_bus is None:
            return None
        dedupe_key = (
            task_id,
            receiver_agent,
            feedback.get("current_screen_state"),
            feedback.get("active_application"),
            feedback.get("current_window"),
            len(feedback.get("detected_errors") or []),
            feedback.get("expected_vs_actual", {}).get("verified"),
        )
        now = time.time()
        prev = self._last_msg_keys.get(f"{task_id}:{receiver_agent}")
        if prev is not None and prev[0] == dedupe_key and (now - prev[1]) < dedupe_window_sec:
            return None
        self._last_msg_keys[f"{task_id}:{receiver_agent}"] = (dedupe_key, now)

        msg = AgentMessage(
            task_id=task_id,
            sender_agent=self.agent_id,
            receiver_agent=receiver_agent,
            message_type=message_type,
            input_data={"expected_vs_actual": feedback.get("expected_vs_actual", {})},
            output_data=feedback,
            evidence_refs=[str(feedback.get("observation_id") or "")] if feedback.get("observation_id") else [],
            status="delivered" if not feedback.get("error") else "blocked",
            error=str(feedback.get("error") or ""),
        )
        return message_bus.post(msg)

    def verify_after_action(
        self,
        message_bus: Any,
        task_id: str,
        before_snapshot: ObservationSnapshot | None,
        *,
        expected_app: str = "",
        expected_text: str = "",
        run_ocr: bool = False,
    ) -> dict[str, Any]:
        """Capture after-action snapshot, notify ComputerOperatorAgent & return QA handoff payload."""
        after_snap = self.observer_engine.observe(
            expected_app=expected_app,
            expected_text=expected_text,
            force=True,
            run_ocr=run_ocr,
        )
        feedback = self.observer_engine.format_feedback(
            after_snap,
            expected_app=expected_app,
            expected_text=expected_text,
            before=before_snapshot,
        )
        self.send_feedback_to_operator(
            message_bus,
            task_id,
            feedback,
            receiver_agent="ComputerOperatorAgent",
            message_type="result_delivery",
        )
        # Handoff summary to QAAgent for final verification
        self.send_feedback_to_operator(
            message_bus,
            task_id,
            feedback,
            receiver_agent="QAAgent",
            message_type="task_handoff",
        )
        return feedback
