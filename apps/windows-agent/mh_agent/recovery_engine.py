"""Phase 06 Error Recovery & Result Verification: Signal collection, classification, retry, resume & verification."""

from __future__ import annotations

import asyncio
import shutil
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Awaitable, Callable

from mh_protocol import ActionResult, ActionStatus


class ErrorCategory(str, Enum):
    COMMAND = "command"
    PERMISSION = "permission"
    APP_CRASH = "app_crash"
    NETWORK = "network"
    DEPENDENCY = "dependency"
    WRONG_OUTPUT = "wrong_output"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class SuccessCriteria:
    expected_result: str
    required_files: list[str] = field(default_factory=list)
    must_contain_text: str = ""
    require_exit_zero: bool = True


@dataclass
class VerificationReport:
    verified: bool
    category: ErrorCategory | None = None
    summary: str = ""
    exact_blocker: str = ""
    next_required_action: str = ""
    signals: dict[str, Any] = field(default_factory=dict)


def classify_error(error_text: str) -> ErrorCategory:
    low = (error_text or "").lower()
    if any(k in low for k in ("permission", "access is denied", "unauthorized", "uac", "outside approved")):
        return ErrorCategory.PERMISSION
    if any(k in low for k in ("network", "timeout", "timed out", "connection", "dns", "502", "503", "429")):
        return ErrorCategory.NETWORK
    if any(k in low for k in ("not found", "missing", "no module", "dependency", "not installed")):
        return ErrorCategory.DEPENDENCY
    if any(k in low for k in ("crash", "terminated", "segfault", "killed", "exited unexpectedly")):
        return ErrorCategory.APP_CRASH
    if any(k in low for k in ("syntax", "invalid", "unknown action", "bad argument")):
        return ErrorCategory.COMMAND
    if any(k in low for k in ("mismatch", "empty output", "wrong output", "verification failed")):
        return ErrorCategory.WRONG_OUTPUT
    return ErrorCategory.UNKNOWN


def is_reversible_error(cat: ErrorCategory) -> bool:
    return cat in {ErrorCategory.NETWORK, ErrorCategory.APP_CRASH, ErrorCategory.UNKNOWN}


class RecoveryAndVerificationEngine:
    """Collects execution signals, verifies real outputs, retries safe errors, and guides recovery."""

    def __init__(self, *, max_attempts: int = 2, time_budget_sec: float = 30.0) -> None:
        self.max_attempts = max_attempts
        self.time_budget_sec = time_budget_sec
        self.failure_logs: list[dict[str, Any]] = []

    def verify_action_result(
        self,
        res: ActionResult,
        criteria: SuccessCriteria,
    ) -> VerificationReport:
        signals: dict[str, Any] = {
            "status": res.status.value,
            "duration_ms": res.duration_ms,
            "data_keys": list(res.data.keys()),
        }
        if criteria.require_exit_zero and res.status != ActionStatus.COMPLETED:
            cat = classify_error(res.error or res.status.value)
            return VerificationReport(
                verified=False,
                category=cat,
                summary=f"Action '{res.action}' did not complete ({res.status.value}).",
                exact_blocker=res.error or res.status.value,
                next_required_action=self._suggest_next_action(cat),
                signals=signals,
            )

        for req_path in criteria.required_files:
            p = Path(req_path)
            if not p.exists() or p.stat().st_size == 0:
                return VerificationReport(
                    verified=False,
                    category=ErrorCategory.WRONG_OUTPUT,
                    summary=f"Expected output file missing or empty: {p.name}",
                    exact_blocker=f"File missing/empty: {p}",
                    next_required_action="Check write path and re-run output generation.",
                    signals=signals,
                )
            if criteria.must_contain_text:
                txt = p.read_text(encoding="utf-8", errors="replace")
                if criteria.must_contain_text not in txt:
                    return VerificationReport(
                        verified=False,
                        category=ErrorCategory.WRONG_OUTPUT,
                        summary=f"Output file '{p.name}' did not contain expected content.",
                        exact_blocker=f"Missing '{criteria.must_contain_text}' in {p.name}",
                        next_required_action="Inspect generated document content.",
                        signals=signals,
                    )

        return VerificationReport(
            verified=True,
            summary=criteria.expected_result or "Verified output successfully.",
            signals=signals,
        )

    @staticmethod
    def _suggest_next_action(cat: ErrorCategory) -> str:
        mapping = {
            ErrorCategory.PERMISSION: "Grant required permission or choose an approved folder.",
            ErrorCategory.NETWORK: "Check internet/relay connection and retry.",
            ErrorCategory.DEPENDENCY: "Install missing app or dependency.",
            ErrorCategory.APP_CRASH: "Restart target app and resume from last checkpoint.",
            ErrorCategory.COMMAND: "Verify command parameters and target name.",
            ErrorCategory.WRONG_OUTPUT: "Inspect generated file/output and adjust inputs.",
            ErrorCategory.UNKNOWN: "Inspect diagnostics log for details.",
        }
        return mapping.get(cat, "Inspect diagnostics log.")

    @staticmethod
    def create_backup(file_path: Path, backup_dir: Path) -> Path:
        backup_dir.mkdir(parents=True, exist_ok=True)
        bak = backup_dir / f"{file_path.name}.{int(time.time())}.bak"
        shutil.copy2(file_path, bak)
        return bak

    async def execute_with_recovery(
        self,
        op: Callable[[], Awaitable[ActionResult]],
        criteria: SuccessCriteria,
        *,
        alternate_op: Callable[[], Awaitable[ActionResult]] | None = None,
    ) -> tuple[ActionResult, VerificationReport]:
        started = time.monotonic()
        last_res: ActionResult | None = None
        last_rep: VerificationReport | None = None

        for attempt in range(1, self.max_attempts + 1):
            if (time.monotonic() - started) > self.time_budget_sec:
                break
            res = await op()
            rep = self.verify_action_result(res, criteria)
            if rep.verified:
                return res, rep
            last_res, last_rep = res, rep
            self.failure_logs.append(
                {
                    "id": f"err-{uuid.uuid4().hex[:8]}",
                    "attempt": attempt,
                    "category": rep.category.value if rep.category else "unknown",
                    "blocker": rep.exact_blocker[:200],
                    "ts": time.time(),
                }
            )
            if rep.category and not is_reversible_error(rep.category):
                break
            await asyncio.sleep(0.02)

        if alternate_op is not None and (time.monotonic() - started) <= self.time_budget_sec:
            alt_res = await alternate_op()
            alt_rep = self.verify_action_result(alt_res, criteria)
            if alt_rep.verified:
                return alt_res, alt_rep
            last_res, last_rep = alt_res, alt_rep

        assert last_res is not None and last_rep is not None
        return last_res, last_rep

    def diagnose_and_plan_recovery(
        self,
        *,
        subtask_action: str,
        params: dict[str, Any] | None,
        error_text: str,
        attempt: int = 1,
        is_qa_verify: bool = False,
    ) -> dict[str, Any]:
        """Classify a runtime failure, identify root cause, and pick a changed strategy (or safe_stop)."""
        cat = classify_error(error_text)
        low = (error_text or "").lower()
        next_action = self._suggest_next_action(cat)

        if attempt > self.max_attempts:
            return {
                "category": cat,
                "reversible": False,
                "strategy": "safe_stop",
                "root_cause": f"Retry limit ({self.max_attempts}) reached: {error_text[:200]}",
                "next_required_action": next_action,
            }

        if cat == ErrorCategory.PERMISSION:
            return {
                "category": cat,
                "reversible": False,
                "strategy": "safe_stop",
                "root_cause": f"Permission/approval boundary blocked execution: {error_text[:200]}",
                "next_required_action": next_action,
            }

        if is_qa_verify or cat == ErrorCategory.WRONG_OUTPUT:
            return {
                "category": ErrorCategory.WRONG_OUTPUT if is_qa_verify else cat,
                "reversible": True,
                "strategy": "regenerate_upstream_deliverable",
                "root_cause": f"Output verification failed: {error_text[:200]}",
                "next_required_action": "Regenerate deliverable with RecoveryAgent and re-verify.",
            }

        if cat == ErrorCategory.DEPENDENCY and any(
            k in low for k in ("no such file", "parent", "directory", "cannot find the path")
        ) and subtask_action in {"file_write", "run_skill"}:
            return {
                "category": cat,
                "reversible": True,
                "strategy": "ensure_parent_dir_and_retry",
                "root_cause": f"Missing parent directory for {subtask_action}: {error_text[:200]}",
                "next_required_action": "Create missing parent folder and retry output generation.",
            }

        if cat in {ErrorCategory.DEPENDENCY, ErrorCategory.COMMAND}:
            return {
                "category": cat,
                "reversible": False,
                "strategy": "safe_stop",
                "root_cause": f"Non-reversible {cat.value} error: {error_text[:200]}",
                "next_required_action": next_action,
            }

        return {
            "category": cat,
            "reversible": True,
            "strategy": "backoff_retry",
            "root_cause": f"Transient {cat.value} failure: {error_text[:200]}",
            "next_required_action": next_action,
        }

    def persist_recovery_event(
        self,
        db: Any,
        *,
        task_id: str,
        subtask_id: str,
        category: ErrorCategory | str,
        root_cause: str,
        strategy: str,
        recovered: bool,
        attempt: int = 1,
        detail: dict[str, Any] | None = None,
    ) -> str:
        """Persist recovery attempt to OperatorDatabase and in-memory failure_logs."""
        ev_id = f"rec-{uuid.uuid4().hex[:10]}"
        cat_val = category.value if isinstance(category, ErrorCategory) else str(category)
        self.failure_logs.append(
            {
                "id": ev_id,
                "task_id": task_id,
                "subtask_id": subtask_id,
                "attempt": attempt,
                "category": cat_val,
                "root_cause": root_cause[:200],
                "strategy": strategy,
                "recovered": recovered,
                "ts": time.time(),
            }
        )
        if db is not None and hasattr(db, "record_recovery_event"):
            try:
                db.record_recovery_event(
                    event_id=ev_id,
                    task_id=task_id,
                    subtask_id=subtask_id,
                    error_category=cat_val,
                    root_cause=root_cause,
                    strategy=strategy,
                    recovered=recovered,
                    attempt=attempt,
                    detail=detail,
                )
            except Exception:
                pass
        return ev_id
