"""Phase 10 Quality Testing, Beta & Launch Readiness Auditor."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class LaunchCheckItem:
    category: str  # product | security | billing | support | privacy | monitoring | rollback
    name: str
    passed: bool
    evidence: str = ""


class LaunchReadinessAuditor:
    """Evaluates Phase 10 launch criteria, real-world task library, and rollback readiness."""

    REAL_WORLD_TASK_LIBRARY: tuple[dict[str, str], ...] = (
        {"id": "rw-1", "kind": "simple_local", "goal": "pc status"},
        {"id": "rw-2", "kind": "file_op", "goal": "archive folder to zip"},
        {"id": "rw-3", "kind": "office", "goal": "analyze csv totals"},
        {"id": "rw-4", "kind": "media", "goal": "organize media by type"},
        {"id": "rw-5", "kind": "multi_agent", "goal": "inspect pc and create workspace"},
        {"id": "rw-6", "kind": "recovery", "goal": "retry transient network error and verify file"},
    )

    def __init__(self) -> None:
        self.checks: list[LaunchCheckItem] = []

    def add_check(self, category: str, name: str, passed: bool, evidence: str = "") -> None:
        self.checks.append(LaunchCheckItem(category=category, name=name, passed=passed, evidence=evidence))

    def summary(self) -> dict[str, Any]:
        total = len(self.checks)
        passed = sum(1 for c in self.checks if c.passed)
        failed = [c.name for c in self.checks if not c.passed]
        return {
            "timestamp": time.time(),
            "total_checks": total,
            "passed_checks": passed,
            "failed_checks": failed,
            "ready_for_launch": total > 0 and passed == total,
            "task_library_count": len(self.REAL_WORLD_TASK_LIBRARY),
        }

    def export_diagnostics(self) -> str:
        return json.dumps(
            {
                "summary": self.summary(),
                "checks": [
                    {"category": c.category, "name": c.name, "passed": c.passed, "evidence": c.evidence}
                    for c in self.checks
                ],
            },
            indent=2,
        )
