from __future__ import annotations

from pathlib import Path
import docx
import openpyxl
import pypdf
import pytest

from mh_agent.agentic_controller import CentralAgenticController
from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import build_default_hybrid_engine
from mh_agent.memory_engine import LocalMemoryEngine
from mh_agent.multi_agent import EntitlementPolicy, EntitlementTier, MainAgentCoordinator, SubtaskSpec
from mh_agent.persistence import OperatorDatabase
from mh_agent.task_lifecycle import extract_goal_requirements
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode


def _setup_exam_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))
    db = OperatorDatabase(tmp_path / "exam_reg.db")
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
    coord = MainAgentCoordinator(
        hybrid.local_engine,
        task_manager=tm,
        memory_engine=mem,
    )
    ctrl = CentralAgenticController(coordinator=coord, hybrid_engine=hybrid, db=db)
    return ctrl, coord, desk


def test_exam1_hinglish_pronoun_and_exact_unquoted_content(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Pronoun alone without prior folder must NEVER invent Desktop/Us
    req_only_pronoun = extract_goal_requirements(
        "Us folder mein Test.txt banao aur exact text likho: MH Assistant Phase 1 and 2 verification successful."
    )
    assert not any("Desktop/Us" in f for f in req_only_pronoun["folders"])
    assert not any("/Us/" in f for f in req_only_pronoun["files"])

    # 2. Compound Exam 1 with folder + pronoun + unquoted exact text
    ctrl, coord, desk = _setup_exam_env(tmp_path, monkeypatch)
    goal = (
        "Desktop par MH_Phase12_Practical_Exam naam ka folder banao. "
        "Us folder mein Test.txt banao aur exact text likho: MH Assistant Phase 1 and 2 verification successful."
    )
    req = extract_goal_requirements(goal)
    assert "Desktop/MH_Phase12_Practical_Exam" in req["folders"]
    assert "Desktop/MH_Phase12_Practical_Exam/Test.txt" in req["files"]
    assert req["contents"]["Desktop/MH_Phase12_Practical_Exam/Test.txt"] == "MH Assistant Phase 1 and 2 verification successful"


@pytest.mark.anyio
async def test_exam2_nested_folders_customer_formulas_docx_pdf_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctrl, coord, desk = _setup_exam_env(tmp_path, monkeypatch)
    goal = (
        "Desktop ke MH_Phase12_Practical_Exam folder ke andar Data, Documents aur Reports naam ke 3 folders banao.\n"
        "Data folder mein Sales.xlsx banao.\n"
        "Documents folder mein Sales_Report.docx banao.\n"
        "Reports folder mein Sales_Report.pdf banao.\n"
        "Excel mein ye data add karo:\n"
        "Rahul - 1000\n"
        "Priya - 1250\n"
        "Amit - 1500\n"
        "Neha - 2250\n"
        "Karan - 1450\n"
        "Total, Average, Highest aur Lowest ke formulas lagao.\n"
        "Word aur PDF mein actual table, customer names, amounts, total, average aur short analysis add karo.\n"
        "Sabhi files ko open karke verify karo."
    )
    res = await ctrl.handle_objective(goal, allow_web_research=False)
    assert res.verified is True

    root = desk / "MH_Phase12_Practical_Exam"
    xlsx_p = root / "Data" / "Sales.xlsx"
    docx_p = root / "Documents" / "Sales_Report.docx"
    pdf_p = root / "Reports" / "Sales_Report.pdf"
    assert xlsx_p.exists() and docx_p.exists() and pdf_p.exists()
    assert not (desk / "Data" / "Sales.xlsx").exists()

    wb = openpyxl.load_workbook(xlsx_p, data_only=False)
    ws = wb.active
    vals = [[ws.cell(r, c).value for c in range(1, ws.max_column + 1)] for r in range(1, ws.max_row + 1)]
    flat_f = " ".join(str(x) for row in vals for x in row)
    for name in ("Rahul", "Priya", "Amit", "Neha", "Karan"):
        assert name in flat_f
    assert "=SUM(" in flat_f and "=AVERAGE(" in flat_f and "=MAX(" in flat_f and "=MIN(" in flat_f

    d = docx.Document(docx_p)
    assert len(d.tables) >= 1
    tbl_txt = " ".join(c.text for row in d.tables[0].rows for c in row.cells)
    for name in ("Rahul", "Priya", "Amit", "Neha", "Karan"):
        assert name in tbl_txt
    full_docx = tbl_txt + " " + " ".join(p.text for p in d.paragraphs)
    assert "7,450" in full_docx and "1,490" in full_docx

    reader = pypdf.PdfReader(str(pdf_p))
    pdf_txt = "\n".join((pg.extract_text() or "") for pg in reader.pages)
    for name in ("Rahul", "Priya", "Amit", "Neha", "Karan"):
        assert name in pdf_txt
    assert "7,450" in pdf_txt and "1,490" in pdf_txt


def test_exam3_research_decomposition_and_plan_validation_gate() -> None:
    from mh_agent.hybrid_engine import LocalActionEngine
    from mh_agent.audit_log import AuditLogger
    from mh_agent.command_router import CommandRouter
    from mh_agent.config import AgentConfig
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        cfg = AgentConfig(approved_directories=[td])
        router = CommandRouter(cfg, AuditLogger(Path(td) / "a.log"))
        coord = MainAgentCoordinator(
            LocalActionEngine(router),
        )
        exam3_goal = (
            "Mere liye ek professional business research report banao.\n"
            "Topic: Indore ke small businesses ke liye digital marketing aur video production opportunities.\n"
            "Browser se research karo.\n"
            "Excel mein research data ka summary banao.\n"
            "Word mein detailed report banao.\n"
            "PDF mein final report export karo."
        )
        subs = coord.decompose_goal(exam3_goal)
        assert any(s.specialist in {"BrowserAgent", "BrowserResearchAgent"} for s in subs)
        assert any((s.params or {}).get("skill") == "create_xlsx" for s in subs)
        assert any((s.params or {}).get("skill") == "create_docx" for s in subs)
        assert any((s.params or {}).get("skill") == "create_pdf" for s in subs)
        assert any(s.specialist == "QAAgent" for s in subs)
        assert coord.validate_plan(exam3_goal, subs) == []

        # Plan Validation Gate must reject plans missing BrowserAgent or PDF or containing Sample rows
        bad_subs = [
            SubtaskSpec(subtask_id="sub-1", specialist="DataExcelAgent", action="run_skill", params={"skill": "create_xlsx", "rows": [["Sample", 100]]})
        ]
        errs = coord.validate_plan(
            "Rahul - 1000\nPriya - 1250\nBrowser se research karo. Excel aur PDF banao.",
            bad_subs,
        )
        assert len(errs) >= 2
