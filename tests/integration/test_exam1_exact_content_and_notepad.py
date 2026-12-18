from __future__ import annotations

import os
import subprocess
from pathlib import Path
import pytest

from mh_agent.agentic_controller import CentralAgenticController
from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import build_default_hybrid_engine
from mh_agent.memory_engine import LocalMemoryEngine
from mh_agent.multi_agent import MainAgentCoordinator, SubtaskSpec
from mh_agent.persistence import OperatorDatabase
from mh_agent.task_lifecycle import extract_goal_requirements, verify_task_completion
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode


EXACT_EXAM1_GOAL = (
    "Desktop par `MH_Exam_1` naam ka folder banao.\n\n"
    "Uske andar `Documents` naam ka subfolder banao.\n\n"
    "`Documents` ke andar `Test.txt` naam ki file banao.\n\n"
    "File mein exactly ye text likho:\n\n"
    "MH Assistant Practical Exam 1 Successful\n"
    "Folder creation, nested path handling and file content verification completed.\n\n"
    "Ab:\n"
    "1. Notepad mein `Test.txt` open karo.\n"
    "2. File ka actual content read karke verify karo.\n"
    "3. Confirm karo ki folder aur file correct location par hain.\n"
    "4. Koi extra folder ya file mat banana.\n"
    "5. Task complete hone par mujhe result batao."
)

EXPECTED_TWO_LINES = (
    "MH Assistant Practical Exam 1 Successful\n"
    "Folder creation, nested path handling and file content verification completed."
)


def _build_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))
    db = OperatorDatabase(tmp_path / "exam1.db")
    import mh_agent.persistence as pers

    monkeypatch.setattr(pers, "_SHARED_DB", db)
    monkeypatch.setattr(pers, "get_operator_db", lambda: db)
    mem = LocalMemoryEngine(db_path=tmp_path / "mem.db", start_background_worker=False)
    cfg = AgentConfig(approved_directories=[str(desk)])
    audit = AuditLogger(tmp_path / "audit.log")
    router = CommandRouter(cfg, audit)
    router.access_mode = AccessMode.FULL_OWNER
    tm = TaskManager(db=db)
    hybrid = build_default_hybrid_engine(router, audit, task_manager=tm, memory_engine=mem)
    coord = MainAgentCoordinator(hybrid.local_engine, task_manager=tm, memory_engine=mem)
    ctrl = CentralAgenticController(coordinator=coord, hybrid_engine=hybrid, db=db)
    return ctrl, coord, router, db, desk


def test_multiline_exact_content_and_notepad_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _ctrl, coord, _router, _db, _desk = _build_env(tmp_path, monkeypatch)

    req = extract_goal_requirements(EXACT_EXAM1_GOAL)
    assert req["folders"] == ["Desktop/MH_Exam_1", "Desktop/MH_Exam_1/Documents"]
    assert req["files"] == ["Desktop/MH_Exam_1/Documents/Test.txt"]
    assert req["contents"]["Desktop/MH_Exam_1/Documents/Test.txt"] == EXPECTED_TWO_LINES
    assert req["open_apps"] == [{"app": "notepad", "file": "Desktop/MH_Exam_1/Documents/Test.txt"}]
    assert req["strict_no_extras"] is True

    subs = coord.decompose_goal(EXACT_EXAM1_GOAL)
    write_sub = next(s for s in subs if s.action == "file_write")
    assert write_sub.params["content"] == EXPECTED_TWO_LINES
    assert "MH Assistant Live Execution" not in write_sub.params["content"]

    open_sub = next(s for s in subs if s.action == "launch_app")
    assert open_sub.params["app"] == "notepad"
    assert open_sub.params["file_path"] == "Desktop/MH_Exam_1/Documents/Test.txt"
    assert coord.validate_plan(EXACT_EXAM1_GOAL, subs) == []

    # Plan Validation Gate rejects plans that drop Notepad launch
    subs_no_open = [s for s in subs if s.action != "launch_app"]
    errs = coord.validate_plan(EXACT_EXAM1_GOAL, subs_no_open)
    assert any("notepad" in e.lower() for e in errs)


def test_qa_catches_wrong_content_and_missing_notepad(tmp_path: Path) -> None:
    root = tmp_path / "Desktop" / "MH_Exam_1"
    docs = root / "Documents"
    docs.mkdir(parents=True)
    tfile = docs / "Test.txt"
    tfile.write_text("Test — MH Assistant Live Execution\n", encoding="utf-8")

    # 1. Wrong content + missing Notepad launch -> FAIL / PARTIAL, verified=False
    ver_bad = verify_task_completion(
        expected_folders=[str(root), str(docs)],
        expected_files=[str(tfile)],
        original_goal=EXACT_EXAM1_GOAL,
        app_launch_evidence=[],
    )
    assert ver_bad["verified"] is False
    assert str(tfile) in ver_bad["content_mismatches"]
    assert any("notepad" in m for m in ver_bad["missing_app_launches"])
    assert any(r["result"] == "FAIL" for r in ver_bad["requirement_evidence"])

    # 2. Exact content present, but Notepad launch missing -> still verified=False
    tfile.write_text(EXPECTED_TWO_LINES, encoding="utf-8")
    ver_no_app = verify_task_completion(
        expected_folders=[str(root), str(docs)],
        expected_files=[str(tfile)],
        original_goal=EXACT_EXAM1_GOAL,
        app_launch_evidence=[],
    )
    assert ver_no_app["verified"] is False
    assert any("notepad" in m for m in ver_no_app["missing_app_launches"])


@pytest.mark.anyio
async def test_exact_exam1_end_to_end_with_real_windows_notepad(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    import json

    ctrl, _coord, _router, db, desk = _build_env(tmp_path, monkeypatch)

    launched_pids: list[int] = []
    orig_popen = subprocess.Popen
    orig_run = subprocess.run

    def _track_popen(*args, **kwargs):
        # Detach stdio pipes so Windows 11 child Notepad.exe never holds pytest stdout/stderr pipes open
        kwargs.setdefault("stdin", subprocess.DEVNULL)
        kwargs.setdefault("stdout", subprocess.DEVNULL)
        kwargs.setdefault("stderr", subprocess.DEVNULL)
        if os.name == "nt":
            kwargs.setdefault("creationflags", getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        p = orig_popen(*args, **kwargs)
        launched_pids.append(p.pid)
        return p

    def _find_test_owned_notepad_pids(target_marker: str, parent_pids: set[int]) -> list[int]:
        if os.name != "nt":
            return []
        ps_cmd = (
            "Get-CimInstance Win32_Process -Filter \"Name like '%Notepad%'\" | "
            "Select-Object ProcessId, ParentProcessId, CommandLine | ConvertTo-Json -Compress"
        )
        try:
            cp = orig_run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            raw = (cp.stdout or "").strip()
            if not raw:
                return []
            data = json.loads(raw)
            rows = data if isinstance(data, list) else [data]
            owned: list[int] = []
            for r in rows:
                pid = int(r.get("ProcessId") or 0)
                ppid = int(r.get("ParentProcessId") or 0)
                cmdline = str(r.get("CommandLine") or "")
                if pid and (pid in parent_pids or ppid in parent_pids or target_marker.lower() in cmdline.lower()):
                    owned.append(pid)
            return owned
        except Exception:
            return []

    monkeypatch.setattr(subprocess, "Popen", _track_popen)
    try:
        res = await asyncio.wait_for(
            ctrl.handle_objective(EXACT_EXAM1_GOAL, allow_web_research=False),
            timeout=30.0,
        )
        assert res.verified is True
        tfile = desk / "MH_Exam_1" / "Documents" / "Test.txt"
        assert tfile.exists()
        assert tfile.read_text(encoding="utf-8") == EXPECTED_TWO_LINES
        assert len(launched_pids) >= 1
        # Verify no extra files or folders inside MH_Exam_1
        children = sorted(p.relative_to(desk / "MH_Exam_1").as_posix() for p in (desk / "MH_Exam_1").rglob("*"))
        assert children == ["Documents", "Documents/Test.txt"]
        decisions = db.list_agentic_decisions(limit=5)
        assert decisions and decisions[0]["verification_status"] == "verified"
    finally:
        owned_pids = set(launched_pids)
        owned_pids.update(_find_test_owned_notepad_pids(str(tmp_path), set(launched_pids)))
        for pid in sorted(owned_pids):
            if os.name == "nt":
                orig_run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )


def test_ag_1797581939596_sourcemode_retest_prompt_and_desktop_raw_handoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Verify desktop_ui.py passes raw `q` (not translated `q_exec`) into CentralAgenticController
    ui_src = Path("apps/windows-agent/mh_agent/desktop_ui.py").read_text(encoding="utf-8")
    assert "self._agentic_controller.handle_objective(\n                                q," in ui_src

    # 2. Verify exact ag-1797581939596 prompt extracts 2 lines (excluding **Important:**) & contextual Notepad
    _ctrl, coord, _router, _db, _desk = _build_env(tmp_path, monkeypatch)
    retest_goal = (
        "Desktop par `MH_Exam_1_SourceMode_Retest` naam ka folder banao.\n\n"
        "Iske andar `Documents` naam ka subfolder banao.\n\n"
        "`Documents` ke andar `Test.txt` file create karo.\n\n"
        "File mein exactly ye 2 lines likho:\n\n"
        "MH Assistant Practical Exam 1 Successful\n"
        "Folder creation, nested path handling and file content verification completed.\n\n"
        "**Important:**\n"
        "1. Content bilkul same hona chahiye. Koi extra heading, summary ya additional text nahi.\n"
        "2. File ko Windows Notepad mein open karo.\n"
        "3. File ko dobara read karke dono lines verify karo.\n"
        "4. Folder aur file ka exact location verify karo.\n"
        "5. Koi extra file ya folder create mat karna.\n"
    )
    req = extract_goal_requirements(retest_goal)
    assert req["contents"]["Desktop/MH_Exam_1_SourceMode_Retest/Documents/Test.txt"] == EXPECTED_TWO_LINES
    assert req["open_apps"] == [{"app": "notepad", "file": "Desktop/MH_Exam_1_SourceMode_Retest/Documents/Test.txt"}]
    assert req["expects_exact_content"] is True

    subs = coord.decompose_goal(retest_goal)
    assert next(s for s in subs if s.action == "file_write").params["content"] == EXPECTED_TWO_LINES
    open_sub = next(s for s in subs if s.action == "launch_app")
    assert open_sub.params["app"] == "notepad"
    assert open_sub.params["file_path"] == "Desktop/MH_Exam_1_SourceMode_Retest/Documents/Test.txt"
    assert coord.validate_plan(retest_goal, subs) == []

    # 3. Plan Validation Gate rejects placeholder content when exact content is expected
    bad_subs = [
        SubtaskSpec(
            subtask_id="sub-write-1",
            specialist="FilesDocumentsAgent",
            action="file_write",
            params={"path": "Desktop/MH_Exam_1_SourceMode_Retest/Documents/Test.txt", "content": "Test — MH Assistant Live Execution"},
        ),
        open_sub,
    ]
    assert any("placeholder" in e.lower() for e in coord.validate_plan(retest_goal, bad_subs))
