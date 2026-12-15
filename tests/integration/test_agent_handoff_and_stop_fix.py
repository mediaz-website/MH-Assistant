from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from mh_agent.ai_agent import AutonomousAIAgent
from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import LocalActionEngine
from mh_agent.multi_agent import MainAgentCoordinator, SubtaskSpec
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode, ExecutionPlan, PlannedStep


def _make_router(tmp_path: Path, extra_dirs: list[Path] | None = None, audit_dir: Path | None = None) -> tuple[CommandRouter, AuditLogger]:
    dirs = [str(tmp_path), *(str(d) for d in (extra_dirs or []))]
    cfg = AgentConfig(approved_directories=dirs)
    audit = AuditLogger((audit_dir or tmp_path) / "audit.log")
    router = CommandRouter(cfg, audit)
    router.access_mode = AccessMode.FULL_OWNER
    return router, audit


@pytest.mark.anyio
async def test_coordinator_handoff_resolves_search_files_path_for_coding_agent(tmp_path: Path) -> None:
    sub = tmp_path / "src_module" / "nested"
    sub.mkdir(parents=True)
    target = sub / "path_handling.py"
    target.write_text("DEF_MARKER = 'ok'\n", encoding="utf-8")

    router, audit = _make_router(tmp_path)
    tm = TaskManager()
    coord = MainAgentCoordinator(LocalActionEngine(router), task_manager=tm)

    subtasks = [
        SubtaskSpec(
            subtask_id="sub-search",
            specialist="FilesDocumentsAgent",
            action="search_files",
            params={"query": "path_handling.py"},
        ),
        SubtaskSpec(
            subtask_id="sub-read",
            specialist="CodingAgent",
            action="file_read",
            params={"path": "path_handling.py"},
            dependencies=["sub-search"],
        ),
    ]
    deliv = await coord.execute_objective("Find and read path_handling.py", subtasks=subtasks)
    assert deliv.status == "completed"
    read_handoff = next(h for h in deliv.handoffs if h.subtask_id == "sub-read")
    assert read_handoff.status == "completed"
    assert Path(read_handoff.data["path"]).resolve() == target.resolve()
    assert "DEF_MARKER" in read_handoff.data["content"]


@pytest.mark.anyio
async def test_siya_sequential_search_then_read_handoff_and_nonzero_counts(tmp_path: Path) -> None:
    sub = tmp_path / "deep"
    sub.mkdir(parents=True)
    target = sub / "approval_handling.py"
    target.write_text("APPROVAL_OK = True\n", encoding="utf-8")

    router, audit = _make_router(tmp_path)
    tm = TaskManager()
    events: list[dict] = []
    tm.subscribe(events.append)

    class _FakeProvider:
        async def generate_plan(self, goal: str, safe_context: str, **_kw):
            return ExecutionPlan(
                plan_id="plan-handoff-1",
                goal=goal,
                spoken_reply="Reading file.",
                reply_lang="en-IN",
                steps=[
                    PlannedStep(step_id="1", action="search_files", params={"query": "approval_handling.py"}, rationale="find"),
                    PlannedStep(step_id="2", action="file_read", params={"path": "approval_handling.py"}, rationale="read"),
                ],
            )

        async def summarize_tool_results(self, goal, results, fallback, **_kw):
            return fallback

    agent = AutonomousAIAgent(router, audit, provider=_FakeProvider(), task_manager=tm)
    res = await agent.run("Search and read approval_handling.py")
    assert res.status == "complete"
    assert any(r.action == "file_read" and "APPROVAL_OK" in str(r.data.get("content", "")) for r in res.results)
    final_ev = events[-1]
    assert final_ev["total_count"] == 2
    assert final_ev["completed_count"] == 2


@pytest.mark.anyio
async def test_siya_denied_outside_approved_dirs_does_not_claim_waiting_approval(tmp_path: Path) -> None:
    router, audit = _make_router(tmp_path)
    tm = TaskManager()

    class _DeniedProvider:
        async def generate_plan(self, goal: str, safe_context: str, **_kw):
            return ExecutionPlan(
                plan_id="plan-denied-1",
                goal=goal,
                spoken_reply="Trying.",
                reply_lang="en-IN",
                steps=[
                    PlannedStep(step_id="1", action="file_read", params={"path": "C:\\Windows\\System32\\drivers\\etc\\hosts"}, rationale="read"),
                ],
            )

        async def summarize_tool_results(self, goal, results, fallback, **_kw):
            return fallback

    agent = AutonomousAIAgent(router, audit, provider=_DeniedProvider(), task_manager=tm)
    res = await agent.run("Read system hosts file")
    assert res.status == "failed"
    assert "denied" in res.spoken_reply.lower() or "outside approved" in res.spoken_reply.lower()


def test_robot_stop_button_cancels_active_agent_and_coordinator(monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from mh_agent.desktop_ui import MHDesktopWindow

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(MHDesktopWindow, "start_bridge", lambda self: None)
    win = MHDesktopWindow()

    cancelled = {"agent": False, "coord_tid": ""}

    class _DummyAgent:
        def cancel(self) -> None:
            cancelled["agent"] = True

    class _DummyCoord:
        def cancel(self, tid: str) -> None:
            cancelled["coord_tid"] = tid

    win._active_desktop_agent = _DummyAgent()
    win._main_coordinator = _DummyCoord()
    win._active_coord_task_id = "coord-test-99"
    win.user_stop_btn.click()
    app.processEvents()

    assert cancelled["agent"] is True
    assert cancelled["coord_tid"] == "coord-test-99"
    win.close()


@pytest.mark.anyio
async def test_nested_subfolder_decomposition_and_exact_parent_verification(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "home"
    (fake_home / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    router, audit = _make_router(fake_home / "Desktop")
    tm = TaskManager()
    coord = MainAgentCoordinator(LocalActionEngine(router), task_manager=tm)

    goal = (
        "Mere Desktop par MH_Fix_Verification folder banao. "
        "Iske andar Documents naam ka subfolder banao. "
        'Documents ke andar Test.txt file create karo aur usmein "MH Assistant execution verification successful" likho. '
        "Us file ko read karke content verify karo. "
        "Actual steps live tracker mein dikhao aur completion par View File aur Open Folder actions do."
    )
    subtasks = coord.decompose_goal(goal)
    folder_paths = [s.params["path"] for s in subtasks if s.action == "create_folder"]
    write_paths = [s.params["path"] for s in subtasks if s.action == "file_write"]
    assert folder_paths == ["Desktop/MH_Fix_Verification", "Desktop/MH_Fix_Verification/Documents"]
    assert write_paths == ["Desktop/MH_Fix_Verification/Documents/Test.txt"]

    deliv = await coord.execute_objective(goal, subtasks=subtasks)
    assert deliv.status == "completed", deliv.summary
    assert deliv.verified is True

    expected_file = fake_home / "Desktop" / "MH_Fix_Verification" / "Documents" / "Test.txt"
    wrong_file = fake_home / "Desktop" / "MH_Fix_Verification" / "Test.txt"
    assert expected_file.is_file()
    assert not wrong_file.exists()
    assert "MH Assistant execution verification successful" in expected_file.read_text(encoding="utf-8")


@pytest.mark.anyio
async def test_verify_rejects_wrong_parent_even_when_subtasks_succeed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "home"
    (fake_home / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    router, audit = _make_router(fake_home / "Desktop")
    tm = TaskManager()
    coord = MainAgentCoordinator(LocalActionEngine(router), task_manager=tm)

    goal = (
        "Mere Desktop par MH_Fix_Verification folder banao. "
        "Iske andar Documents naam ka subfolder banao. "
        'Documents ke andar Test.txt file create karo aur usmein "MH Assistant execution verification successful" likho.'
    )
    # Simulate a broken plan that omitted Documents and wrote directly to MH_Fix_Verification/Test.txt
    broken_subtasks = [
        SubtaskSpec(subtask_id="sub-1", specialist="FilesDocumentsAgent", action="create_folder", params={"path": "Desktop/MH_Fix_Verification"}),
        SubtaskSpec(
            subtask_id="sub-write-1",
            specialist="FilesDocumentsAgent",
            action="file_write",
            params={"path": "Desktop/MH_Fix_Verification/Test.txt", "content": "MH Assistant execution verification successful"},
            dependencies=["sub-1"],
        ),
    ]
    deliv = await coord.execute_objective(goal, subtasks=broken_subtasks)
    assert deliv.verified is False
    assert deliv.status in {"partial", "failed"}
    assert "Documents" in deliv.summary


@pytest.mark.anyio
async def test_quoted_folder_words_do_not_create_extra_nested_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "home"
    (fake_home / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    router, _audit = _make_router(fake_home / "Desktop")
    coord = MainAgentCoordinator(LocalActionEngine(router), task_manager=TaskManager())

    goal = (
        "Mere Desktop par MH_Nested_Test folder banao. "
        "Iske andar Documents naam ka subfolder banao. "
        'Documents ke andar Test.txt file create karo aur ismein exactly "Nested folder verification successful" likho. '
        "File ko read karke exact content verify karo. "
        "Final mein folder structure aur file ka actual path verify karke View File aur Open Folder actions do."
    )
    subtasks = coord.decompose_goal(goal)
    folder_paths = [s.params["path"] for s in subtasks if s.action == "create_folder"]
    assert folder_paths == ["Desktop/MH_Nested_Test", "Desktop/MH_Nested_Test/Documents"]

    deliv = await coord.execute_objective(goal, subtasks=subtasks)
    assert deliv.status == "completed", deliv.summary
    assert deliv.verified is True

    docs_dir = fake_home / "Desktop" / "MH_Nested_Test" / "Documents"
    assert not (docs_dir / "Nested").exists()
    assert sorted(p.name for p in docs_dir.iterdir()) == ["Test.txt"]
    assert (docs_dir / "Test.txt").read_text(encoding="utf-8") == "Nested folder verification successful"


@pytest.mark.anyio
async def test_quoted_arbitrary_folder_words_remain_content_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "home"
    (fake_home / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    router, _audit = _make_router(fake_home / "Desktop")
    coord = MainAgentCoordinator(LocalActionEngine(router), task_manager=TaskManager())

    goal = (
        "Mere Desktop par Clean_Project folder banao. "
        'Iske andar Notes.txt file create karo aur usmein "Alpha folder and Beta subfolder created" likho.'
    )
    subtasks = coord.decompose_goal(goal)
    assert [s.params["path"] for s in subtasks if s.action == "create_folder"] == ["Desktop/Clean_Project"]
    deliv = await coord.execute_objective(goal, subtasks=subtasks)
    assert deliv.verified is True
    proj = fake_home / "Desktop" / "Clean_Project"
    assert not (proj / "Alpha").exists()
    assert not (proj / "Beta").exists()
    assert (proj / "Notes.txt").read_text(encoding="utf-8") == "Alpha folder and Beta subfolder created"


@pytest.mark.anyio
async def test_strict_no_extras_rejects_unrequested_folder_even_if_6_of_6_succeed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "home"
    (fake_home / "Desktop").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    router, _audit = _make_router(fake_home / "Desktop")
    coord = MainAgentCoordinator(LocalActionEngine(router), task_manager=TaskManager())

    goal = (
        "Mere Desktop par Strict_Test folder banao. "
        "Iske andar Documents naam ka subfolder banao. "
        'Documents ke andar Test.txt file create karo aur usmein "Exact only" likho. '
        "No extra folders or files."
    )
    subtasks = [
        SubtaskSpec(subtask_id="sub-1", specialist="FilesDocumentsAgent", action="create_folder", params={"path": "Desktop/Strict_Test"}),
        SubtaskSpec(subtask_id="sub-2", specialist="FilesDocumentsAgent", action="create_folder", params={"path": "Desktop/Strict_Test/Documents"}, dependencies=["sub-1"]),
        SubtaskSpec(subtask_id="sub-3", specialist="FilesDocumentsAgent", action="create_folder", params={"path": "Desktop/Strict_Test/Documents/Nested"}, dependencies=["sub-2"]),
        SubtaskSpec(subtask_id="sub-write-1", specialist="FilesDocumentsAgent", action="file_write", params={"path": "Desktop/Strict_Test/Documents/Test.txt", "content": "Exact only"}, dependencies=["sub-2"]),
    ]
    deliv = await coord.execute_objective(goal, subtasks=subtasks)
    assert deliv.verified is False
    assert deliv.status == "partial"
    assert "Nested" in deliv.summary


@pytest.mark.anyio
async def test_descriptive_phrases_never_create_requested_or_existing_folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "home"
    desk = fake_home / "Desktop"
    desk.mkdir(parents=True)
    # Pre-existing Desktop folder must NOT trigger a false failure
    (desk / "PreExisting_Folder").mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    router, _audit = _make_router(desk, audit_dir=tmp_path)
    coord = MainAgentCoordinator(LocalActionEngine(router), task_manager=TaskManager())

    goal = (
        "Desktop par MH_Quote_Test naam ka folder banao. "
        "Iske andar Documents naam ka subfolder banao. "
        'Documents ke andar Test.txt create karo aur ismein exactly "Nested folder verification successful" likho. '
        "File ko read karke exact content verify karo. "
        "Sirf requested folder aur file create karna. "
        "Koi extra folder ya file nahi banana. "
        "Correct folder structure verify karo."
    )
    subtasks = coord.decompose_goal(goal)
    folder_paths = [s.params["path"] for s in subtasks if s.action == "create_folder"]
    assert folder_paths == ["Desktop/MH_Quote_Test", "Desktop/MH_Quote_Test/Documents"]

    deliv = await coord.execute_objective(goal, subtasks=subtasks)
    assert deliv.status == "completed", deliv.summary
    assert deliv.verified is True
    assert not (desk / "requested").exists()
    assert not (desk / "correct").exists()
    assert not (desk / "MH_Quote_Test" / "Documents" / "Nested").exists()
    assert (desk / "PreExisting_Folder").is_dir()


def test_folder_intent_parser_rejects_descriptive_phrases_and_accepts_explicit_names() -> None:
    from mh_agent.task_lifecycle import extract_goal_requirements

    for non_creation in (
        "Sirf requested folder aur file create karna.",
        "Koi extra folder ya file nahi banana.",
        "Existing folder ke andar Notes.txt file banao.",
        "Correct folder structure verify karo.",
    ):
        req = extract_goal_requirements(non_creation)
        assert req["folders"] == [], f"Unexpected folder extracted for {non_creation!r}: {req['folders']}"

    for prompt, expected in (
        ("Desktop par Alpha_Proj naam ka folder banao.", ["Desktop/Alpha_Proj"]),
        ("Create a folder named Beta_Proj on Desktop.", ["Desktop/Beta_Proj"]),
        ("Gamma_Proj folder create karo.", ["Desktop/Gamma_Proj"]),
    ):
        req = extract_goal_requirements(prompt)
        assert req["folders"] == expected


@pytest.mark.anyio
async def test_unrequested_desktop_folder_created_by_task_is_caught_even_with_preexisting_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    desk = fake_home / "Desktop"
    desk.mkdir(parents=True)
    (desk / "PreExisting_Work").mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    router, _audit = _make_router(desk, audit_dir=tmp_path)
    coord = MainAgentCoordinator(LocalActionEngine(router), task_manager=TaskManager())

    goal = (
        "Desktop par MH_Quote_Test naam ka folder banao. "
        "Iske andar Documents naam ka subfolder banao. "
        'Documents ke andar Test.txt create karo aur ismein exactly "Nested folder verification successful" likho. '
        "Sirf requested folder aur file create karna. Koi extra folder ya file nahi banana."
    )
    # Simulate a buggy plan that also created Desktop/requested
    bad_subtasks = [
        SubtaskSpec(subtask_id="sub-1", specialist="FilesDocumentsAgent", action="create_folder", params={"path": "Desktop/MH_Quote_Test"}),
        SubtaskSpec(subtask_id="sub-2", specialist="FilesDocumentsAgent", action="create_folder", params={"path": "Desktop/MH_Quote_Test/Documents"}, dependencies=["sub-1"]),
        SubtaskSpec(subtask_id="sub-3", specialist="FilesDocumentsAgent", action="create_folder", params={"path": "Desktop/requested"}),
        SubtaskSpec(subtask_id="sub-write-1", specialist="FilesDocumentsAgent", action="file_write", params={"path": "Desktop/MH_Quote_Test/Documents/Test.txt", "content": "Nested folder verification successful"}, dependencies=["sub-2"]),
    ]
    deliv = await coord.execute_objective(goal, subtasks=bad_subtasks)
    assert deliv.verified is False
    assert deliv.status == "partial"
    assert "requested" in deliv.summary
    assert "PreExisting_Work" not in deliv.summary



