"""Phase 7 tests: task states, bounded retries, idempotency, heartbeat, and diagnostics."""

from pathlib import Path
import pytest

from mh_agent.audit_log import AuditLogger
from mh_agent.reliability import ReliabilityManager
from mh_protocol import TaskLifecycleState


@pytest.mark.anyio
async def test_idempotency_prevents_duplicate_execution_and_bounded_retries(tmp_path: Path):
    audit = AuditLogger(tmp_path / "audit.jsonl")
    rel = ReliabilityManager(audit, heartbeat_timeout_sec=10.0)

    attempts = {"count": 0}

    async def flaky_once() -> str:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise ConnectionError("transient drop")
        return "done"

    res1 = await rel.run_with_retry("op-123", flaky_once, max_attempts=3, base_delay_sec=0.01)
    assert res1 == "done"
    assert attempts["count"] == 2

    # Second call with same idempotency_key MUST NOT re-execute
    res2 = await rel.run_with_retry("op-123", flaky_once, max_attempts=3, base_delay_sec=0.01)
    assert res2 == "done"
    assert attempts["count"] == 2


def test_task_progress_and_redacted_diagnostics(tmp_path: Path):
    audit = AuditLogger(tmp_path / "audit.jsonl")
    rel = ReliabilityManager(audit)
    rel.emit_progress("t1", TaskLifecycleState.UNDERSTANDING, "Parsing request", 1, 2)
    rel.emit_progress("t1", TaskLifecycleState.COMPLETE, "Finished", 2, 2)

    diag = rel.export_redacted_diagnostics(
        {"host_name": "HP-840", "api_key": "sk-secret-value", "token": "tok-123"}
    )
    assert "sk-secret-value" not in diag
    assert "tok-123" not in diag
    assert "[REDACTED]" in diag
    assert "complete" in diag
