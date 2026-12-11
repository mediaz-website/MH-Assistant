"""Repeat-run benchmark harness for PC Operator MVP workflows (PDF Section 8 & 9)."""

from __future__ import annotations

import time
from typing import Any, Callable

from .persistence import OperatorDatabase


class BenchmarkRunner:
    """Runs repeat trials of workflows and computes success, recovery, latency, and API cost metrics."""

    def __init__(self, db: OperatorDatabase | None = None) -> None:
        self.db = db

    def run_workflow_trials(
        self,
        workflow_name: str,
        fn: Callable[[int], dict[str, Any]],
        trials: int = 3,
    ) -> dict[str, Any]:
        total = max(1, int(trials))
        successes = 0
        recoveries = 0
        api_calls = 0
        durations: list[float] = []

        for idx in range(total):
            t0 = time.perf_counter()
            try:
                res = fn(idx)
            except Exception:
                res = {"verified": False, "recovered": False}
            dt = time.perf_counter() - t0
            durations.append(dt)
            if res.get("verified"):
                successes += 1
            if res.get("recovered"):
                recoveries += 1
            api_calls += int(res.get("api_calls") or 0)

        success_rate = round(successes / total, 4)
        recovery_rate = round(recoveries / total, 4)
        avg_duration_sec = round(sum(durations) / total, 4)
        summary = {
            "workflow_name": workflow_name,
            "trials": total,
            "successes": successes,
            "success_rate": success_rate,
            "recovery_rate": recovery_rate,
            "avg_duration_sec": avg_duration_sec,
            "api_calls": api_calls,
        }
        if self.db is not None:
            self.db.record_benchmark(
                workflow_name=workflow_name,
                trials=total,
                success_rate=success_rate,
                recovery_rate=recovery_rate,
                avg_duration_sec=avg_duration_sec,
                api_calls=api_calls,
            )
        return summary
