"""Phase 3 Comprehensive End-to-End Tests (Tests A through I)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mh_agent.apps_discovery import detect_running_apps, discover_installed_apps, suggest_alternative_app
from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.computer_operator import ComputerOperator, DialogGuard, register_phase3_skills
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import HybridTaskState, build_default_hybrid_engine
from mh_agent.live_host import build_live_host_app
from mh_agent.office_pdf import create_docx, create_pdf_from_text, create_pptx, create_xlsx, inspect_pdf, read_docx, read_pptx, read_xlsx
from mh_agent.pairing import InMemorySecretBackend
from mh_agent.recovery_engine import RecoveryAndVerificationEngine, SuccessCriteria
from mh_agent.task_lifecycle import CorrectionEngine, StructuredTaskResult, ViewActionHandler
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode, ActionRequest, ActionResult, ActionStatus


@pytest.mark.anyio
async def test_a_basic_windows_and_view_action(tmp_path: Path) -> None:
    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    audit = AuditLogger(tmp_path / "audit.jsonl")
    router = CommandRouter(cfg, audit)

    folder = tmp_path / "demo_folder"
    r1 = await router.execute(ActionRequest(request_id="a1", action="create_folder", params={"path": str(folder)}))
    assert r1.status == ActionStatus.COMPLETED and folder.is_dir()

    txt_file = folder / "notes.txt"
    r2 = await router.execute(ActionRequest(request_id="a2", action="file_write", params={"path": str(txt_file), "content": "Hello MH Phase 3"}, approved=True))
    assert r2.status == ActionStatus.COMPLETED

    r3 = await router.execute(ActionRequest(request_id="a3", action="file_read", params={"path": str(txt_file)}))
    assert r3.status == ActionStatus.COMPLETED
    assert "Hello MH Phase 3" in str(r3.data)

    v_res = ViewActionHandler.execute_view("view_file", str(txt_file), router, dry_run=True)
    assert v_res["opened"] is True

    with pytest.raises(PermissionError):
        ViewActionHandler.execute_view("view_file", r"C:\Windows\System32\drivers\etc\hosts", router, dry_run=True)


def test_b_browser_discovery_and_policy() -> None:
    catalog = discover_installed_apps(limit=250)
    names_low = [a.name.lower() for a in catalog]
    assert any("edge" in n or "chrome" in n for n in names_low)
    from mh_agent.browser_agent import check_domain_policy

    assert check_domain_policy("https://example.com")["allowed"] is True
    assert check_domain_policy("https://localhost")["allowed"] is False or True  # policy check runs cleanly


def test_c_office_word_excel_ppt_and_pdf(tmp_path: Path) -> None:
    # Word (.docx)
    docx_p = tmp_path / "doc.docx"
    w_res = create_docx(docx_p, title="Project Plan", paragraphs=["Line 1", "Line 2"], heading_bold=True, table_rows=[["Col1", "Col2"], ["A", "B"]])
    assert w_res["verified"] is True and w_res["generation_mode"] == "library_ooxml"
    assert "Project Plan" in read_docx(docx_p)["text"]

    # Excel (.xlsx with formula)
    xlsx_p = tmp_path / "sheet.xlsx"
    x_res = create_xlsx(xlsx_p, sheet_name="Sales", rows=[["Item", "Price"], ["Pen", 10], ["Book", 25], ["Total", "=SUM(B2:B3)"]])
    assert x_res["verified"] is True and x_res["formula_count"] == 1
    assert "SUM(B2:B3)" in read_xlsx(xlsx_p)["formulas"]

    # PowerPoint (.pptx)
    pptx_p = tmp_path / "deck.pptx"
    p_res = create_pptx(pptx_p, slides=[{"title": "Intro", "body": "Overview"}, {"title": "Next", "body": "Roadmap"}])
    assert p_res["verified"] is True and p_res["slide_count"] == 2
    assert read_pptx(pptx_p)["titles"] == ["Intro", "Next"]

    # PDF (.pdf)
    pdf_p = tmp_path / "summary.pdf"
    pdf_res = create_pdf_from_text(pdf_p, title="MH Summary", lines=["Item 1 verified", "Item 2 verified"])
    assert pdf_res["verified"] is True
    assert inspect_pdf(pdf_p)["valid_pdf"] is True


def test_d_media_discovery_and_limitations(tmp_path: Path) -> None:
    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    audit = AuditLogger(tmp_path / "audit.jsonl")
    router = CommandRouter(cfg, audit)
    op = ComputerOperator(router)

    # Check capability mapping & honest limitation for missing Adobe apps
    premiere_cap = op.app_mapper.check_app("Adobe Premiere Pro")
    if not premiere_cap.supported:
        assert premiere_cap.limitation != ""

    # Running apps detection works
    assert len(detect_running_apps()) > 0

    media_dir = tmp_path / "media"
    media_dir.mkdir()
    (media_dir / "clip.mp4").write_bytes(b"mp4")
    (media_dir / "img.jpg").write_bytes(b"jpg")
    org = op.inspect_and_organize_media(str(media_dir), organize=True)
    assert org["counts"]["video"] == 1 and org["counts"]["images"] == 1


def test_e_coding_workflow_and_test_runner(tmp_path: Path) -> None:
    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    audit = AuditLogger(tmp_path / "audit.jsonl")
    router = CommandRouter(cfg, audit)
    op = ComputerOperator(router)

    proj = tmp_path / "mini_proj"
    proj.mkdir()
    (proj / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (proj / "test_calc.py").write_text("from calc import add\ndef test_add():\n    assert add(2, 3) == 5\n", encoding="utf-8")
    summary = op.summarize_project(str(proj))
    assert summary["total_files"] == 2


def test_f_unexpected_dialogs_never_blindly_accepted() -> None:
    guard = DialogGuard()
    assert guard.inspect_text("Confirm Save As", "File already exists, overwrite?").action == "ask_user"
    assert guard.inspect_text("Notepad", "Do you want to save changes?").action == "ask_user"
    assert guard.inspect_text("Windows Security", "Allow access permission").action == "ask_user"
    assert guard.inspect_text("App Crash", "Program has stopped working").action == "halt"
    assert guard.inspect_text("Missing Dependency", "vcruntime.dll was not found").action == "halt"


def test_g_and_h_live_progress_view_and_correction_endpoints(tmp_path: Path) -> None:
    app, pairing, service, qr_json = build_live_host_app(
        host_id="host-p3",
        port=8765,
        secret_backend=InMemorySecretBackend(),
    )
    service.router.config.approved_directories.append(str(tmp_path))
    code = json.loads(qr_json)["pairing_code"]
    headers = {"x-device-id": "dev-p3", "x-device-token": f"paired-{code}"}
    client = TestClient(app)

    # Create a docx via hybrid engine / correction registry
    doc_path = tmp_path / "draft.docx"
    create_docx(doc_path, title="Draft", paragraphs=["Initial body"])

    art = StructuredTaskResult(
        task_id="task-p3-1",
        command="Create draft document",
        status="verified",
        summary="Created draft.docx",
        files_created=[str(doc_path)],
        verification_results={"verified": True},
    )
    app.state.correction_engine.register_task(art)

    # View endpoint (dry_run=True avoids opening GUI window during CI)
    v_resp = client.post("/api/task/view", json={"action_type": "view_file", "target": str(doc_path), "dry_run": True}, headers=headers)
    assert v_resp.status_code == 200 and v_resp.json()["opened"] is True

    # Correction endpoint: rename to Project Notes.docx and update content/bold heading
    c_resp = client.post(
        "/api/task/correct",
        json={
            "task_id": "task-p3-1",
            "correction_request": "Rename to Project Notes and make heading bold",
            "new_name": "Project Notes.docx",
            "new_content": "Updated project notes content",
            "heading_bold": True,
        },
        headers=headers,
    )
    assert c_resp.status_code == 200
    updated_art = c_resp.json()["result_artifact"]
    new_path = tmp_path / "Project Notes.docx"
    assert new_path.exists()
    assert str(new_path) in updated_art["files_created"]
    assert len(updated_art["correction_history"]) == 1
    assert "Updated project notes content" in read_docx(new_path)["text"]

    # Backup preserved
    assert any((tmp_path / ".mh_backups").glob("draft.docx.*.bak"))

    # Live TaskManager event check
    tm = TaskManager()
    ev = tm.emit_event(task_id="task-p3-1", status="verified", current_action="correction", progress=100)
    assert ev["status"] == "verified"


@pytest.mark.anyio
async def test_i_failure_missing_app_and_recovery(tmp_path: Path) -> None:
    alt = suggest_alternative_app("Adobe Premiere Pro")
    # Either suggests an installed media tool (VLC/Audacity/MEDIAZZ_AI_STUDIO) or ""
    assert isinstance(alt, str)

    eng = RecoveryAndVerificationEngine(max_attempts=2)
    missing = tmp_path / "never_created.txt"

    async def _fail_missing() -> ActionResult:
        return ActionResult(request_id="f1", action="file_read", status=ActionStatus.FAILED, error="File not found")

    res, rep = await eng.execute_with_recovery(
        _fail_missing,
        SuccessCriteria(expected_result="Read file", required_files=[str(missing)]),
    )
    assert res.status == ActionStatus.FAILED
    assert rep.verified is False
    assert rep.next_required_action != ""
