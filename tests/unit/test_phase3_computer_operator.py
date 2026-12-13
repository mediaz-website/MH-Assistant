"""Automated tests for Phase 03 Full Computer Operation."""

from __future__ import annotations

import asyncio
import zipfile
from pathlib import Path

import pytest

from mh_agent.apps_discovery import InstalledApp
from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.computer_operator import (
    AppCapabilityMapper,
    ComputerOperator,
    DialogGuard,
    LongOperationRunner,
    register_phase3_skills,
)
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import LocalActionEngine


def _make_operator(tmp_path: Path) -> tuple[ComputerOperator, LocalActionEngine]:
    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    audit = AuditLogger(tmp_path / "audit.jsonl")
    router = CommandRouter(cfg, audit)
    op = ComputerOperator(router)
    eng = LocalActionEngine(router)
    register_phase3_skills(eng.skills, op)
    return op, eng


def test_file_copy_archive_inspect_and_path_safety(tmp_path: Path) -> None:
    op, _ = _make_operator(tmp_path)
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    f1 = src_dir / "notes.txt"
    f1.write_text("hello phase 3", encoding="utf-8")

    copied = op.copy_file(str(f1), str(tmp_path / "copy" / "notes.txt"))
    assert Path(copied["destination"]).read_text(encoding="utf-8") == "hello phase 3"

    zipped = op.archive_folder_zip(str(src_dir), str(tmp_path / "archive.zip"))
    assert zipped["files_archived"] == 1
    assert Path(zipped["zip_path"]).exists()

    info = op.inspect_path(str(tmp_path / "copy"))
    assert info["type"] == "directory" and info["file_count"] == 1

    with pytest.raises(PermissionError):
        op.inspect_path(r"C:\Windows\System32\drivers\etc\hosts")


def test_office_csv_and_docx_workflows(tmp_path: Path) -> None:
    op, _ = _make_operator(tmp_path)
    csv_file = tmp_path / "sales.csv"
    csv_file.write_text("item,amount\nA,10.5\nB,20.5\n", encoding="utf-8")
    csv_res = op.analyze_csv(str(csv_file))
    assert csv_res["row_count"] == 2
    assert csv_res["numeric_totals"]["amount"] == 31.0

    docx_file = tmp_path / "sample.docx"
    with zipfile.ZipFile(docx_file, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Hello MH Office</w:t></w:r></w:p></w:body></w:document>",
        )
    doc_res = op.inspect_docx_text(str(docx_file))
    assert doc_res["word_count"] == 3
    assert "Hello MH Office" in doc_res["preview"]


def test_media_and_developer_workflows(tmp_path: Path) -> None:
    op, _ = _make_operator(tmp_path)
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    (media_dir / "photo.png").write_bytes(b"png")
    (media_dir / "song.mp3").write_bytes(b"mp3")
    (media_dir / "clip.mp4").write_bytes(b"mp4")

    res = op.inspect_and_organize_media(str(media_dir), organize=True)
    assert res["counts"] == {"images": 1, "audio": 1, "video": 1, "other": 0}
    assert (media_dir / "images" / "photo.png").exists()
    assert (media_dir / "audio" / "song.mp3").exists()
    assert (media_dir / "video" / "clip.mp4").exists()

    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (proj / "app.log").write_text("INFO start\nERROR boom\n", encoding="utf-8")

    summary = op.summarize_project(str(proj))
    assert summary["total_files"] == 2
    tail = op.tail_log(str(proj / "app.log"), lines=10)
    assert len(tail["error_lines"]) == 1


def test_app_capability_mapping_and_dialog_guard() -> None:
    apps = [
        InstalledApp(app_id="chrome", name="Google Chrome"),
        InstalledApp(app_id="vscode", name="Visual Studio Code"),
        InstalledApp(app_id="custom", name="RandomProprietaryTool"),
    ]
    mapper = AppCapabilityMapper(apps=apps)
    assert mapper.check_app("Chrome").supported is True
    assert mapper.check_app("Chrome").category == "browser"

    unsupported = mapper.check_app("RandomProprietaryTool")
    assert unsupported.supported is False
    assert "no dedicated connector" in unsupported.limitation

    missing = mapper.check_app("NonExistentApp")
    assert missing.supported is False
    assert "not installed" in missing.limitation

    guard = DialogGuard()
    assert guard.inspect_text("Notepad", "Do you want to save changes?").action == "ask_user"
    assert guard.inspect_text("User Account Control", "Allow access").action == "ask_user"
    assert guard.inspect_text("Update available", "Install now").action == "safe_dismiss"
    assert guard.inspect_text("Document.txt - Notepad").detected is False


@pytest.mark.anyio
async def test_long_operation_progress_cancel_timeout_resume_and_skills(tmp_path: Path) -> None:
    op, eng = _make_operator(tmp_path)
    runner = LongOperationRunner()
    seen_progress: list[int] = []

    async def _fast_worker(item: str) -> None:
        await asyncio.sleep(0.005)

    state = await runner.run_batch(
        "op-1",
        "batch",
        ["a", "b", "c"],
        _fast_worker,
        timeout_sec=5.0,
        on_progress=lambda pct, _item: seen_progress.append(pct),
    )
    assert state.status == "completed"
    assert state.progress == 100
    assert seen_progress[-1] == 100

    # Timeout then resume skips already completed items
    processed: list[str] = []

    async def _slow_once(item: str) -> None:
        processed.append(item)
        if item == "2" and len(processed) == 2:
            await asyncio.sleep(0.2)

    timed_out = await runner.run_batch("op-2", "slow", ["1", "2", "3"], _slow_once, timeout_sec=0.05)
    assert timed_out.status == "timed_out"
    assert timed_out.processed_items == ["1"]

    resumed = await runner.run_batch("op-2", "slow", ["1", "2", "3"], _slow_once, timeout_sec=2.0)
    assert resumed.status == "completed"
    assert resumed.processed_items == ["1", "2", "3"]

    # Reusable Phase 03 skill via Phase 02 LocalActionEngine
    csv_file = tmp_path / "mini.csv"
    csv_file.write_text("k,v\nx,5\n", encoding="utf-8")
    skill_res = await eng.execute_action("run_skill", {"skill": "analyze_csv", "path": str(csv_file)})
    assert skill_res.status.value == "completed"
    assert skill_res.data["numeric_totals"]["v"] == 5.0
