from __future__ import annotations

from pathlib import Path
import pytest

from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import LocalActionEngine
from mh_agent.multi_agent import MainAgentCoordinator
from mh_agent.office_pdf import create_docx, create_pdf_from_text, verify_cross_format_report, verify_office_pdf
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
    assert any(s.action == "run_skill" and s.params.get("skill") == "verify_cross_format" for s in subtasks)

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

    customers = ["Rahul", "Priya", "Amit", "Neha", "Karan"]
    metrics = {"Total Sales": "7,450", "Average Sales": "1,490", "Highest Sale": "2,250", "Lowest Sale": "1,000"}
    qa_d = verify_office_pdf(
        docx_path,
        expected_table_rows=5,
        expected_customers=customers,
        expected_metrics=metrics,
        expected_terms=["Mediazz Hub", "Business Analysis", "Conclusion"],
    )
    assert qa_d["verified"] is True, qa_d.get("error")
    assert qa_d["table_count"] >= 1
    assert qa_d["data_rows"] == 5

    qa_p = verify_office_pdf(
        pdf_path,
        expected_customers=customers,
        expected_metrics=metrics,
        expected_terms=["Mediazz Hub", "Business Analysis", "Conclusion"],
    )
    assert qa_p["verified"] is True, qa_p.get("error")

    cross = verify_cross_format_report(
        docx_path,
        pdf_path,
        expected_customers=customers,
        expected_metrics=metrics,
        expected_terms=["Mediazz Hub", "Business Analysis", "Conclusion"],
    )
    assert cross["verified"] is True, cross.get("error")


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


def test_qa_rejects_docx_zero_tables_missing_metrics_and_cross_format_mismatch(tmp_path: Path) -> None:
    customers = ["Rahul", "Priya", "Amit", "Neha", "Karan"]
    metrics = {"Total Sales": "7,450", "Average Sales": "1,490", "Highest Sale": "2,250", "Lowest Sale": "1,000"}

    # 1. DOCX with zero tables must fail even if title is present
    bad_docx = tmp_path / "zero_tables.docx"
    create_docx(bad_docx, title="Mediazz Hub — Sales Performance Report", paragraphs=["Average Sales", "Business Analysis", "Conclusion"])
    res_d = verify_office_pdf(bad_docx, expected_table_rows=5, expected_customers=customers, expected_metrics=metrics)
    assert res_d["verified"] is False
    assert "table" in (res_d.get("error") or "").lower()

    # 2. PDF with table but missing metric values must fail
    bad_pdf = tmp_path / "missing_metrics.pdf"
    create_pdf_from_text(
        bad_pdf,
        title="Mediazz Hub — Sales Performance Report",
        lines=["Average Sales", "Highest Sale", "Lowest Sale", "Business Analysis", "Conclusion"],
        table_rows=[["Customer", "Amount"], ["Rahul", "1000"], ["Priya", "2250"], ["Amit", "1200"], ["Neha", "1200"], ["Karan", "1800"]],
    )
    res_p = verify_office_pdf(bad_pdf, expected_customers=customers, expected_metrics=metrics)
    assert res_p["verified"] is False
    assert "7,450" in (res_p.get("error") or "") or "1,490" in (res_p.get("error") or "")

    # 3. Cross-format mismatch (good PDF vs bad DOCX) must fail
    good_pdf = tmp_path / "good.pdf"
    create_pdf_from_text(
        good_pdf,
        title="Mediazz Hub — Sales Performance Report",
        lines=["Total Sales: ₹7,450", "Average Sales: ₹1,490", "Highest Sale: ₹2,250", "Lowest Sale: ₹1,000", "Business Analysis", "Conclusion"],
        table_rows=[["Customer", "Amount"], ["Rahul", "1000"], ["Priya", "2250"], ["Amit", "1200"], ["Neha", "1200"], ["Karan", "1800"]],
    )
    cross_bad = verify_cross_format_report(bad_docx, good_pdf, expected_customers=customers, expected_metrics=metrics)
    assert cross_bad["verified"] is False
    assert cross_bad["docx_verified"] is False
    assert cross_bad["pdf_verified"] is True
