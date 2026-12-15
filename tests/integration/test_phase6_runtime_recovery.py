from __future__ import annotations

from pathlib import Path
import pytest

from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import build_default_hybrid_engine
from mh_agent.multi_agent import MainAgentCoordinator, SubtaskSpec
from mh_agent.persistence import OperatorDatabase
from mh_agent.recovery_engine import ErrorCategory
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode


def _make_coord(desk: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[MainAgentCoordinator, OperatorDatabase]:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))
    db = OperatorDatabase(tmp_path / "op_phase6.db")
    import mh_agent.persistence as pers
    monkeypatch.setattr(pers, "_SHARED_DB", db)
    monkeypatch.setattr(pers, "get_operator_db", lambda: db)
    cfg = AgentConfig(approved_directories=[str(desk)])
    audit = AuditLogger(tmp_path / "audit.log")
    router = CommandRouter(cfg, audit)
    router.access_mode = AccessMode.FULL_OWNER
    hybrid = build_default_hybrid_engine(router, audit, task_manager=TaskManager())
    coord = MainAgentCoordinator(hybrid.local_engine, task_manager=hybrid.task_manager)
    return coord, db


@pytest.mark.anyio
async def test_phase6_successful_task_and_independent_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    coord, _ = _make_coord(desk, tmp_path, monkeypatch)

    goal = 'Desktop par `P6_Ok` naam ka folder banao. Iske andar `Report.txt` file banao aur usmein "Phase 6 verified" likho.'
    subs = coord.decompose_goal(goal)
    deliv = await coord.execute_objective(goal, subtasks=subs)
    assert deliv.verified is True
    assert deliv.status == "completed"
    out = desk / "P6_Ok" / "Report.txt"
    assert out.is_file() and out.read_text(encoding="utf-8") == "Phase 6 verified"


@pytest.mark.anyio
async def test_phase6_missing_parent_dir_recovers_with_changed_strategy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    coord, db = _make_coord(desk, tmp_path, monkeypatch)

    # Force first file_write to fail with missing parent directory error, then succeed after RecoveryAgent creates parent
    orig_exec = coord.local_engine.execute_action
    calls: list[str] = []

    async def _flaky_write(action: str, params: dict, *, source: str = "agent", confirmed: bool = False):
        calls.append(action)
        if action == "file_write" and len([c for c in calls if c == "file_write"]) == 1:
            from mh_protocol import ActionResult, ActionStatus
            return ActionResult(
                request_id="r1",
                action=action,
                status=ActionStatus.FAILED,
                error="No such file or directory: parent folder missing",
            )
        return await orig_exec(action, params, source=source, confirmed=confirmed)

    monkeypatch.setattr(coord.local_engine, "execute_action", _flaky_write)

    sub = SubtaskSpec(
        subtask_id="write_nested",
        specialist="FilesDocumentsAgent",
        action="file_write",
        params={"path": "Desktop/P6_AutoRecovered/Sub/notes.txt", "content": "recovered content"},
    )
    deliv = await coord.execute_objective(
        'Desktop par `P6_AutoRecovered` naam ka folder banao. Iske andar `Sub` subfolder banao. Sub ke andar `notes.txt` banao.',
        subtasks=[sub],
    )
    assert deliv.status == "completed"
    assert deliv.verified is True
    assert "RecoveryAgent" in deliv.specialists_used
    assert (desk / "P6_AutoRecovered" / "Sub" / "notes.txt").read_text(encoding="utf-8") == "recovered content"

    hist = db.list_recovery_history(task_id=deliv.task_id)
    assert len(hist) == 1
    assert hist[0]["strategy"] == "ensure_parent_dir_and_retry"
    assert hist[0]["recovered"] is True

    # Verify persistence across DB re-open
    db2 = OperatorDatabase(tmp_path / "op_phase6.db")
    assert len(db2.list_recovery_history(task_id=deliv.task_id)) == 1


@pytest.mark.anyio
async def test_phase6_permission_error_safe_stops_without_blind_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    coord, db = _make_coord(desk, tmp_path, monkeypatch)

    dispatch_count = 0
    orig_exec = coord.local_engine.execute_action

    async def _perm_denied(action: str, params: dict, *, source: str = "agent", confirmed: bool = False):
        nonlocal dispatch_count
        dispatch_count += 1
        from mh_protocol import ActionResult, ActionStatus
        return ActionResult(
            request_id="r_perm",
            action=action,
            status=ActionStatus.FAILED,
            error="Access is denied: outside approved directory",
        )

    monkeypatch.setattr(coord.local_engine, "execute_action", _perm_denied)
    sub = SubtaskSpec(
        subtask_id="perm_fail",
        specialist="FilesDocumentsAgent",
        action="file_write",
        params={"path": "C:/Windows/System32/bad.txt", "content": "x"},
    )
    deliv = await coord.execute_objective("Write system file", subtasks=[sub])
    assert deliv.status == "failed"
    assert deliv.verified is False
    assert dispatch_count == 1  # Must NOT blindly repeat non-reversible permission error
    assert "Safe stop:" in deliv.summary

    hist = db.list_recovery_history(task_id=deliv.task_id)
    assert len(hist) == 1
    assert hist[0]["error_category"] == ErrorCategory.PERMISSION.value
    assert hist[0]["strategy"] == "safe_stop"
    assert hist[0]["recovered"] is False


@pytest.mark.anyio
async def test_phase6_runtime_exception_caught_and_classified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    coord, db = _make_coord(desk, tmp_path, monkeypatch)

    async def _boom(sub, ctx):
        raise RuntimeError("unknown action crash")

    monkeypatch.setattr(coord, "_dispatch_one", _boom)
    sub = SubtaskSpec(
        subtask_id="boom_step",
        specialist="WindowsAgent",
        action="system_status",
        params={},
    )
    deliv = await coord.execute_objective("Run status", subtasks=[sub])
    assert deliv.status == "failed"
    assert "RuntimeException" in deliv.summary
    assert len(db.list_recovery_history(task_id=deliv.task_id)) == 1
