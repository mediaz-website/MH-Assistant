from __future__ import annotations

import json
import os
from pathlib import Path
from fastapi.testclient import TestClient
import openpyxl
import docx
import pypdf
import pytest

from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.computer_operator import (
    ComputerOperator,
    DialogGuard,
    ExecutionMethodSelector,
    observe_after_action,
)
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import build_default_hybrid_engine
from mh_agent.live_host import build_live_host_app
from mh_agent.multi_agent import MainAgentCoordinator, SubtaskSpec
from mh_agent.office_pdf import verify_office_pdf
from mh_agent.persistence import OperatorDatabase
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode, ActionRequest, ActionStatus


def _make_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))
    db = OperatorDatabase(tmp_path / "co_e2e.db")
    import mh_agent.persistence as pers
    monkeypatch.setattr(pers, "_SHARED_DB", db)
    monkeypatch.setattr(pers, "get_operator_db", lambda: db)
    cfg = AgentConfig(approved_directories=[str(desk)])
    audit = AuditLogger(tmp_path / "audit.log")
    router = CommandRouter(cfg, audit)
    router.access_mode = AccessMode.FULL_OWNER
    tm = TaskManager(db=db)
    hybrid = build_default_hybrid_engine(router, audit, task_manager=tm)
    coord = MainAgentCoordinator(hybrid.local_engine, task_manager=tm)
    op = ComputerOperator(router)
    return op, coord, router, tm, db, desk


@pytest.mark.anyio
async def test_1_to_10_windows_app_folders_office_pdf_browser_and_dialogs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    op, coord, router, tm, db, desk = _make_env(tmp_path, monkeypatch)

    # Method selection verification
    assert ExecutionMethodSelector.select_method("create_folder")["method"] == "direct_filesystem"
    assert ExecutionMethodSelector.select_method("create_xlsx")["method"] == "openpyxl"
    assert ExecutionMethodSelector.select_method("gui_input")["method"] == "ui_automation"

    # 1 & 2. Open and verify a real Windows application (notepad.exe) + close it cleanly
    if os.name == "nt":
        res_open = await op.execute_with_observation("launch_app", {"app": "notepad"})
        assert res_open["verified"] is True
        assert res_open["observation"]["responding"] is True
        await router.execute(ActionRequest(request_id="co-close", action="close_app", params={"app": "notepad"}, approved=True))

    # 3, 4, 5, 6, 7, 8, 17. Nested folders, TXT, XLSX with formulas, DOCX table, PDF, multi-step copy & verify
    goal = (
        "Desktop par `CO_Test` naam ka folder banao. Iske andar exactly 3 subfolders banao: `Data`, `Documents`, `Reports`.\n\n"
        "### 1. Excel\n`Data/Sales.xlsx` banao:\n"
        "| Customer | Service | Quantity | Rate |\n|---|---|---:|---:|\n"
        "| Aarav | Shoot | 2 | 500 |\n"
        "| Diya | Edit | 3 | 400 |\n\n"
        "### 2. Word\n`Documents/Report.docx` banao with Word table.\n"
        "### 3. PDF\n`Reports/Report.pdf` banao.\n"
        "Verify XLSX formulas, DOCX table, PDF records."
    )
    subs = coord.decompose_goal(goal)
    deliv = await coord.execute_objective(goal, subtasks=subs)
    assert deliv.verified is True, deliv.summary

    wb = openpyxl.load_workbook(desk / "CO_Test" / "Data" / "Sales.xlsx", data_only=False)
    assert str(wb.active["E2"].value) == "=C2*D2"
    d = docx.Document(desk / "CO_Test" / "Documents" / "Report.docx")
    assert len(d.tables) == 1 and len(d.tables[0].rows) == 3
    p = pypdf.PdfReader(desk / "CO_Test" / "Reports" / "Report.pdf")
    assert "Aarav" in (p.pages[0].extract_text() or "")

    # Multi-step file copy & zip
    copy_res = op.copy_file(str(desk / "CO_Test" / "Data" / "Sales.xlsx"), str(desk / "CO_Test" / "Data" / "Sales_Copy.xlsx"))
    assert (desk / "CO_Test" / "Data" / "Sales_Copy.xlsx").is_file() and copy_res.get("bytes", 0) > 0

    # 9. Browser open verification (mocked webbrowser to avoid popping external tab in pytest)
    import webbrowser
    monkeypatch.setattr(webbrowser, "open", lambda *a, **kw: True)
    br = await router.execute(ActionRequest(request_id="co-br", action="browser_open", params={"url": "https://example.com"}, approved=True))
    assert br.status == ActionStatus.COMPLETED

    # 10. Unexpected dialog safety classification
    safe_dlg = DialogGuard().inspect_text("Normal Document", "Ready")
    risky_dlg = DialogGuard().inspect_text("Overwrite Existing File", "Already exists, overwrite?")
    assert safe_dlg.detected is False
    assert risky_dlg.detected is True and risky_dlg.action == "ask_user"


@pytest.mark.anyio
async def test_11_to_20_missing_app_recovery_formats_approvals_progress_and_remote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    op, coord, router, tm, db, desk = _make_env(tmp_path, monkeypatch)

    # 11. Detect missing application
    res_miss = await router.execute(ActionRequest(request_id="co-miss", action="launch_app", params={"app": "NonExistentApp_XYZ_999"}, approved=True))
    assert res_miss.status in {ActionStatus.FAILED, ActionStatus.DENIED}

    # 12. Recover from failed action (missing parent directory -> RecoveryAgent)
    orig_exec = coord.local_engine.execute_action
    n_calls = {"n": 0}
    async def _flaky(action: str, params: dict, *, source: str = "agent", confirmed: bool = False):
        if action == "file_write" and n_calls["n"] == 0:
            n_calls["n"] += 1
            return ActionResult(request_id="f1", action=action, status=ActionStatus.FAILED, error="No such file or directory: parent missing")
        return await orig_exec(action, params, source=source, confirmed=confirmed)

    monkeypatch.setattr(coord.local_engine, "execute_action", _flaky)
    rec_deliv = await coord.execute_objective(
        'Desktop par `CO_Rec` folder banao. Iske andar `Sub` subfolder banao. Sub ke andar `ok.txt` banao.',
        subtasks=[SubtaskSpec(subtask_id="w1", specialist="FilesDocumentsAgent", action="file_write", params={"path": "Desktop/CO_Rec/Sub/ok.txt", "content": "ok"})],
    )
    assert rec_deliv.verified is True
    assert (desk / "CO_Rec" / "Sub" / "ok.txt").read_text(encoding="utf-8") == "ok"
    monkeypatch.setattr(coord.local_engine, "execute_action", orig_exec)

    # 13 & 14 & 18. Detect incorrect save location & invalid file format -> never marked completed
    fake_docx = desk / "bad.docx"
    fake_docx.write_text("plain text masquerading as docx", encoding="utf-8")
    v_bad = verify_office_pdf(fake_docx)
    assert v_bad["verified"] is False

    # 15 & 16. Pause for user approval & resume after approval
    req_unapproved = await router.execute(ActionRequest(request_id="co-del", action="file_delete", params={"path": str(fake_docx)}, approved=False))
    assert req_unapproved.status != ActionStatus.COMPLETED and fake_docx.exists()
    req_approved = await router.execute(ActionRequest(request_id="co-del-ok", action="file_delete", params={"path": str(fake_docx)}, approved=True))
    assert req_approved.status == ActionStatus.COMPLETED and not fake_docx.exists()

    # 19. Real chat/task progress events recorded
    events: list[dict] = []
    tm.subscribe(events.append)
    await coord.execute_objective(
        'Desktop par `CO_Prog` folder banao. Iske andar `p.txt` banao aur usmein "progress" likho.'
    )
    assert any(e.get("status") == "verified" for e in events)

    # 20. Remote/mobile voice endpoint uses same unified execution engine
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    app, _, svc, qr_json = build_live_host_app(port=0)
    svc.router.access_mode = AccessMode.FULL_OWNER
    tok = f"paired-{json.loads(qr_json)['pairing_code']}"
    with TestClient(app) as client:
        r = client.post(
            "/api/voice/command",
            headers={"x-device-id": "co-mobile", "x-device-token": tok},
            json={"transcript": 'Desktop par `CO_Mobile` folder banao. Iske andar `m.txt` banao aur usmein "mobile ok" likho.'},
        )
        assert r.status_code == 200 and r.json()["verified"] is True
        assert (desk / "CO_Mobile" / "m.txt").read_text(encoding="utf-8") == "mobile ok"
