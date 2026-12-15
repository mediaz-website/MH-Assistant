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


@pytest.mark.anyio
async def test_coord_1797344255778_exact_paths_table_and_sqlite_persistence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import docx as _docx
    import pypdf
    from mh_agent.persistence import OperatorDatabase

    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))

    db = OperatorDatabase(tmp_path / "test_op.db")
    cfg = AgentConfig(approved_directories=[str(desk)])
    audit = AuditLogger(tmp_path / "audit.log")
    router = CommandRouter(cfg, audit)
    router.access_mode = AccessMode.FULL_OWNER
    coord = MainAgentCoordinator(LocalActionEngine(router), task_manager=TaskManager(db=db))

    goal = (
        "Desktop par `MH_Multiformat_Test_2` naam ka folder banao. "
        "Iske andar exactly 3 subfolders banao: `Data`, `Documents`, `Reports`.\n\n"
        "### 1. Excel\n`Data/Sales_Data.xlsx` banao.\nSheet: Sales\n"
        "Columns: Customer, Product, Quantity, Rate, Amount.\n"
        "| Customer | Product | Quantity | Rate |\n|---|---|---:|---:|\n"
        "| Rahul | Video Editing | 2 | 500 |\n"
        "| Priya | Photography | 3 | 750 |\n"
        "| Amit | Reel Production | 1 | 1200 |\n"
        "| Neha | Product Shoot | 4 | 300 |\n"
        "| Karan | Brand Video | 2 | 900 |\n\n"
        "### 2. Word\n`Documents/Sales_Report.docx` banao.\n"
        "Include:\n- Mediazz Hub — Sales Performance Report\n"
        "- All 5 customer records in an actual Word table.\n\n"
        "### 3. PDF\n`Reports/Sales_Report.pdf` banao.\n\n"
        "### 4. Strict Independent QA\n"
        "Verify XLSX formulas, DOCX table, PDF records. Extra items nahi hone chahiye."
    )
    subtasks = coord.decompose_goal(goal)
    write_paths = {s.params["path"] for s in subtasks if s.action == "run_skill" and str(s.params.get("skill", "")).startswith("create_")}
    assert write_paths == {
        "Desktop/MH_Multiformat_Test_2/Data/Sales_Data.xlsx",
        "Desktop/MH_Multiformat_Test_2/Documents/Sales_Report.docx",
        "Desktop/MH_Multiformat_Test_2/Reports/Sales_Report.pdf",
    }

    deliv = await coord.execute_objective(goal, task_id="coord-repro-2", subtasks=subtasks)
    assert deliv.verified is True, deliv.summary
    assert deliv.status == "completed"

    root = desk / "MH_Multiformat_Test_2"
    xlsx_p = root / "Data" / "Sales_Data.xlsx"
    docx_p = root / "Documents" / "Sales_Report.docx"
    pdf_p = root / "Reports" / "Sales_Report.pdf"
    assert xlsx_p.is_file() and docx_p.is_file() and pdf_p.is_file()
    assert not (root / "Reports" / "Sales_Data.xlsx").exists()
    assert not (root / "Reports" / "Sales_Report.docx").exists()

    # Actual 6-row table in DOCX
    d = _docx.Document(str(docx_p))
    assert len(d.tables) == 1
    assert len(d.tables[0].rows) == 6
    # Actual customer records + metrics in PDF
    pdf_txt = "\n".join(pg.extract_text() or "" for pg in pypdf.PdfReader(str(pdf_p)).pages)
    for name in ("Rahul", "Priya", "Amit", "Neha", "Karan", "7,450", "1,490", "2,250", "1,000"):
        assert name in pdf_txt

    # SQLite recorded verified event
    with db._connect() as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM action_logs WHERE task_id = ?", ("coord-repro-2",)).fetchone()[0]
        assert cnt >= 3


def test_empty_table_payload_fails_generation(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        create_docx(tmp_path / "empty.docx", title="Empty", table_rows=[], require_table=True)
    with pytest.raises(ValueError):
        create_pdf_from_text(tmp_path / "empty.pdf", title="Empty", lines=["hi"], table_rows=[], require_table=True)


@pytest.mark.anyio
async def test_qa_failure_triggers_recovery_regeneration_and_passes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    coord = _make_coord(desk, tmp_path, monkeypatch)

    goal = (
        "Desktop par `MH_Recovery_Test` naam ka folder banao. "
        "Iske andar `Documents` subfolder banao.\n"
        "`Documents/Sales_Report.docx` banao.\n"
        "| Customer | Product | Quantity | Rate |\n|---|---|---:|---:|\n"
        "| Rahul | Video Editing | 2 | 500 |\n"
        "| Priya | Photography | 3 | 750 |\n"
        "Verify DOCX table."
    )
    subtasks = coord.decompose_goal(goal)
    # Inject a corrupted/0-table DOCX on first write, then allow real write on RecoveryAgent regeneration
    orig_dispatch = coord._dispatch_one
    write_calls = {"n": 0}

    async def _flaky_dispatch(sub, shared_ctx=None):
        if sub.subtask_id == "sub-write-1" and write_calls["n"] == 0:
            write_calls["n"] += 1
            p = desk / "MH_Recovery_Test" / "Documents" / "Sales_Report.docx"
            create_docx(p, title="Broken", paragraphs=["no table"])
            from mh_agent.multi_agent import HandoffResult
            return HandoffResult(subtask_id=sub.subtask_id, specialist="FilesDocumentsAgent", status="completed", data={"path": str(p)})
        return await orig_dispatch(sub, shared_ctx)

    monkeypatch.setattr(coord, "_dispatch_one", _flaky_dispatch)
    deliv = await coord.execute_objective(goal, subtasks=subtasks)
    assert deliv.verified is True, deliv.summary
    assert "RecoveryAgent" in deliv.specialists_used


@pytest.mark.anyio
async def test_tree_style_multiformat_test_3_prompt_decomposes_and_verifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    coord = _make_coord(desk, tmp_path, monkeypatch)

    goal = (
        "# MH Assistant — Practical Test 2 (Post-Repair Validation)\n\n"
        "**Test ID:** `MH-MULTIFORMAT-TEST-3`\n"
        "**New Desktop Folder:** `MH_Multiformat_Test_3`\n\n"
        "## 2. User task\n\n"
        "Create this exact folder structure on Desktop:\n\n"
        "`MH_Multiformat_Test_3/`\n"
        "- `Data/`\n"
        "- `Documents/`\n"
        "- `Reports/`\n\n"
        "Create exactly three files in their specified folders.\n\n"
        "### A. Excel — `Data/Sales_Data.xlsx`\n"
        "Create a worksheet named `Sales` with these columns:\n"
        "Customer | Service | Quantity | Rate | Amount\n"
        "| Customer | Service | Quantity | Rate |\n|---|---|---:|---:|\n"
        "| Rahul | Video Editing | 2 | 500 |\n"
        "| Priya | Photography | 3 | 750 |\n"
        "| Amit | Reel Production | 1 | 1200 |\n"
        "| Neha | Product Shoot | 4 | 300 |\n"
        "| Karan | Brand Video | 2 | 900 |\n\n"
        "### B. Word — `Documents/Sales_Report.docx`\n"
        "- Title: Mediazz Hub — Sales Performance Report\n\n"
        "### C. PDF — `Reports/Sales_Report.pdf`\n"
        "Verify all 3 files and folder structure."
    )
    subtasks = coord.decompose_goal(goal)
    folders = [s.params["path"] for s in subtasks if s.action == "create_folder"]
    assert folders == [
        "Desktop/MH_Multiformat_Test_3",
        "Desktop/MH_Multiformat_Test_3/Data",
        "Desktop/MH_Multiformat_Test_3/Documents",
        "Desktop/MH_Multiformat_Test_3/Reports",
    ]
    deliv = await coord.execute_objective(goal, subtasks=subtasks)
    assert deliv.verified is True, deliv.summary
    root = desk / "MH_Multiformat_Test_3"
    assert (root / "Data" / "Sales_Data.xlsx").is_file()
    assert (root / "Documents" / "Sales_Report.docx").is_file()
    assert (root / "Reports" / "Sales_Report.pdf").is_file()


@pytest.mark.anyio
async def test_build_default_hybrid_engine_preserves_docx_and_pdf_tables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import docx as _docx
    import pypdf
    from mh_agent.hybrid_engine import build_default_hybrid_engine

    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))

    cfg = AgentConfig(approved_directories=[str(desk)])
    audit = AuditLogger(tmp_path / "audit.log")
    router = CommandRouter(cfg, audit)
    router.access_mode = AccessMode.FULL_OWNER
    hybrid = build_default_hybrid_engine(router, audit, task_manager=TaskManager())
    coord = MainAgentCoordinator(hybrid.local_engine, task_manager=hybrid.task_manager)

    goal = (
        "Desktop par `MH_Runtime_Hybrid` folder banao.\n"
        "- `Data/`\n- `Documents/`\n- `Reports/`\n"
        "`Data/Sales_Data.xlsx`, `Documents/Sales_Report.docx`, `Reports/Sales_Report.pdf` banao.\n"
        "| Customer | Service | Quantity | Rate |\n|---|---|---:|---:|\n"
        "| Rahul | Video Editing | 2 | 500 |\n"
        "| Priya | Photography | 3 | 750 |\n"
        "| Amit | Reel Production | 1 | 1200 |\n"
        "| Neha | Product Shoot | 4 | 300 |\n"
        "| Karan | Brand Video | 2 | 900 |\n"
        "Verify all 3 files."
    )
    subs = coord.decompose_goal(goal)
    deliv = await coord.execute_objective(goal, subtasks=subs)
    assert deliv.verified is True, deliv.summary

    d = _docx.Document(str(desk / "MH_Runtime_Hybrid" / "Documents" / "Sales_Report.docx"))
    assert len(d.tables) == 1
    assert len(d.tables[0].rows) == 6
    pdf_txt = "\n".join(pg.extract_text() or "" for pg in pypdf.PdfReader(str(desk / "MH_Runtime_Hybrid" / "Reports" / "Sales_Report.pdf")).pages)
    for name in ("Rahul", "Priya", "Amit", "Neha", "Karan", "7,450"):
        assert name in pdf_txt



