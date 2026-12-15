from __future__ import annotations

from pathlib import Path
import pytest

from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import LocalActionEngine
from mh_agent.multi_agent import MainAgentCoordinator
from mh_agent.office_pdf import verify_office_pdf
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode, ActionRequest, ActionStatus


def _make_coord(desk: Path, audit_dir: Path, monkeypatch: pytest.MonkeyPatch) -> MainAgentCoordinator:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))
    cfg = AgentConfig(approved_directories=[str(desk)])
    audit = AuditLogger(audit_dir / "audit.log")
    router = CommandRouter(cfg, audit)
    router.access_mode = AccessMode.FULL_OWNER
    return MainAgentCoordinator(LocalActionEngine(router), task_manager=TaskManager())


@pytest.mark.anyio
async def test_multiformat_coord_1797318326333_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    coord = _make_coord(desk, tmp_path, monkeypatch)

    goal = (
        "Ek folder `MH_Multiformat_Test` Desktop par banao. "
        "Iske andar exactly 3 subfolders banao: `Data`, `Documents`, `Reports`.\n\n"
        "**1. Excel — Data folder**\n"
        "`Sales_Data.xlsx` create karo.\n"
        "Sheet name: `Sales`\n"
        "Columns: Customer | Product | Quantity | Rate | Amount\n"
        "| Customer | Product | Qty | Rate |\n"
        "|---|---|---:|---:|\n"
        "| Rahul | Video Editing | 2 | 500 |\n"
        "| Priya | Photography | 3 | 750 |\n"
        "| Amit | Reel Production | 1 | 1200 |\n"
        "| Neha | Product Shoot | 4 | 300 |\n"
        "| Karan | Brand Video | 2 | 900 |\n\n"
        "**2. Word — Documents folder**\n"
        "`Sales_Report.docx` banao.\n"
        "- Title: Mediazz Hub — Sales Performance Report\n"
        "- Total Sales: ₹7,450\n"
        "- Average Sale: ₹1,490\n"
        "- Highest Sale: ₹2,250\n"
        "- Lowest Sale: ₹1,000\n\n"
        "**3. PDF — Reports folder**\n"
        "`Sales_Report.pdf` banao.\n\n"
        "**4. Independent QA Verification**\n"
        "Verify formulas, DOCX, PDF, folder structure. Koi extra folder/file create mat karo."
    )

    subtasks = coord.decompose_goal(goal)
    folders = [s.params["path"] for s in subtasks if s.action == "create_folder"]
    assert folders == [
        "Desktop/MH_Multiformat_Test",
        "Desktop/MH_Multiformat_Test/Data",
        "Desktop/MH_Multiformat_Test/Documents",
        "Desktop/MH_Multiformat_Test/Reports",
    ]
    assert not any("MH_Folder_1" in str(s.params) for s in subtasks)

    xlsx_sub = next(s for s in subtasks if s.action == "run_skill" and s.params.get("skill") == "create_xlsx")
    assert xlsx_sub.specialist == "DataExcelAgent"
    assert xlsx_sub.params["path"] == "Desktop/MH_Multiformat_Test/Data/Sales_Data.xlsx"

    docx_sub = next(s for s in subtasks if s.action == "run_skill" and s.params.get("skill") == "create_docx")
    assert docx_sub.specialist == "FilesDocumentsAgent"
    assert docx_sub.params["path"] == "Desktop/MH_Multiformat_Test/Documents/Sales_Report.docx"

    pdf_sub = next(s for s in subtasks if s.action == "run_skill" and s.params.get("skill") == "create_pdf")
    assert pdf_sub.specialist == "FilesDocumentsAgent"
    assert pdf_sub.params["path"] == "Desktop/MH_Multiformat_Test/Reports/Sales_Report.pdf"

    qa_subs = [s for s in subtasks if s.action == "run_skill" and s.params.get("skill") == "verify_office_pdf"]
    assert len(qa_subs) == 3
    assert all(s.specialist == "QAAgent" for s in qa_subs)

    deliv = await coord.execute_objective(goal, subtasks=subtasks)
    assert deliv.verified is True, deliv.summary
    assert deliv.status == "completed"
    assert not (desk / "MH_Folder_1").exists()

    xlsx_path = desk / "MH_Multiformat_Test" / "Data" / "Sales_Data.xlsx"
    docx_path = desk / "MH_Multiformat_Test" / "Documents" / "Sales_Report.docx"
    pdf_path = desk / "MH_Multiformat_Test" / "Reports" / "Sales_Report.pdf"

    qa_x = verify_office_pdf(xlsx_path, expected_sheet="Sales", expected_min_rows=10, require_formulas=True)
    assert qa_x["verified"] is True
    assert qa_x["calculated_summary"] == {"total": 7450.0, "average": 1490.0, "max": 2250.0, "min": 1000.0}

    qa_d = verify_office_pdf(docx_path, expected_terms=["Mediazz Hub"])
    assert qa_d["verified"] is True
    assert qa_d["table_count"] >= 1

    qa_p = verify_office_pdf(pdf_path, expected_terms=["Mediazz Hub", "Rahul"])
    assert qa_p["verified"] is True


@pytest.mark.anyio
async def test_plain_text_file_write_blocked_on_binary_office_pdf(tmp_path: Path) -> None:
    cfg = AgentConfig(approved_directories=[str(tmp_path)])
    router = CommandRouter(cfg, AuditLogger(tmp_path / "audit.log"))
    router.access_mode = AccessMode.FULL_OWNER

    for fn in ("fake.xlsx", "fake.docx", "fake.pdf"):
        res = await router.execute(
            ActionRequest(request_id=f"r-{fn}", action="file_write", params={"path": str(tmp_path / fn), "content": "plain"}, approved=True)
        )
        assert res.status == ActionStatus.FAILED
        assert "run_skill" in (res.error or "")


def test_verify_office_pdf_rejects_fake_plain_text_files(tmp_path: Path) -> None:
    for fn in ("bad.xlsx", "bad.docx", "bad.pdf"):
        p = tmp_path / fn
        p.write_text("Plain text masquerading as binary", encoding="utf-8")
        res = verify_office_pdf(p)
        assert res["verified"] is False


def test_decompose_never_invents_mh_folder_1(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    coord = _make_coord(desk, tmp_path, monkeypatch)
    # Folder creation intent with no identifiable folder name must return [] (clarify), never MH_Folder_1
    assert coord.decompose_goal("Ek folder banao aur usme Report.txt create karo") == []
