from __future__ import annotations

from pathlib import Path
import openpyxl
import docx
import pypdf
import pytest

from mh_agent.agentic_controller import CentralAgenticController
from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.figma_theme import FIGMA_COLORS, FIGMA_DARK_QSS
from mh_agent.hybrid_engine import build_default_hybrid_engine
from mh_agent.live_host import build_live_host_app
from mh_agent.memory_engine import LocalMemoryEngine
from mh_agent.multi_agent import MainAgentCoordinator, ObjectiveBrief
from mh_agent.pairing import InMemorySecretBackend
from mh_agent.persistence import OperatorDatabase
from mh_agent.research_engine import AutonomousResearchEngine
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode


def _setup_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))
    db = OperatorDatabase(tmp_path / "p12.db")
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
    return ctrl, coord, db, desk


@pytest.mark.anyio
async def test_empty_and_ambiguous_tasks_never_falsely_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctrl, coord, _db, _desk = _setup_env(tmp_path, monkeypatch)

    for bad_goal in ("", "   ", "do work", "kaam karo", "help"):
        res = await ctrl.handle_objective(bad_goal, allow_web_research=False)
        assert res.verified is False
        assert res.status == "waiting_for_user"
        assert res.intent_type == "clarification_needed"
        assert res.clarification_question

    # ResearchEngine must keep capability_summary separate from known_facts
    dossier = AutonomousResearchEngine(capability_registry=coord.capability_registry).investigate(
        "do work", allow_web=False
    )
    assert dossier.capability_summary.startswith("Local capabilities available:")
    assert dossier.known_facts == []

    deliv = await coord.coordinate(ObjectiveBrief(goal="do work"), [])
    assert deliv.status == "waiting_clarification"
    assert deliv.verified is False


def test_desktop_ui_wires_central_agentic_controller() -> None:
    ui_path = Path("apps/windows-agent/mh_agent/desktop_ui.py")
    src = ui_path.read_text(encoding="utf-8")
    assert "self._agentic_controller.handle_objective(" in src


def test_dark_3d_theme_tokens_and_button_styles() -> None:
    assert FIGMA_COLORS["canvas"] == "#0B0D11"
    assert "QPushButton#PrimaryBtn" in FIGMA_DARK_QSS
    assert "QPushButton#Mh3DBtn" in FIGMA_DARK_QSS
    assert "border-bottom: 3px solid" in FIGMA_DARK_QSS


def test_live_host_enroll_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("webbrowser.open", lambda _url: True)
    from fastapi.testclient import TestClient

    app, _pairing, _svc, _qr = build_live_host_app(
        host_id="host-sec",
        port=8765,
        secret_backend=InMemorySecretBackend(),
    )
    client = TestClient(app)
    for i in range(6):
        resp = client.get(
            "/api/system-health",
            headers={"x-device-id": "attacker-phone", "x-device-token": f"paired-00000{i}"},
        )
        assert resp.status_code == 401


@pytest.mark.anyio
async def test_real_multiformat_execution_and_independent_readback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctrl, _coord, _db, desk = _setup_env(tmp_path, monkeypatch)
    r_simple = await ctrl.handle_objective("check system status", allow_web_research=False)
    assert r_simple.intent_type == "direct_local"
    assert r_simple.verified is True

    # Real multi-step folder + file creation + readback
    r_files = await ctrl.handle_objective(
        'Desktop par `P12_Exam` naam ka folder banao. '
        'P12_Exam ke andar `summary.txt` banao aur usmein "Phase 1 and 2 verified" likho. Verify karo.',
        allow_web_research=False,
    )
    assert r_files.verified is True
    txt_file = desk / "P12_Exam" / "summary.txt"
    assert txt_file.exists()
    assert txt_file.read_text(encoding="utf-8") == "Phase 1 and 2 verified"

    # Real Office/PDF generation & independent library verification
    from mh_agent.office_pdf import create_docx, create_pdf_from_text, create_xlsx

    xlsx_p = desk / "P12_Exam" / "metrics.xlsx"
    docx_p = desk / "P12_Exam" / "report.docx"
    pdf_p = desk / "P12_Exam" / "report.pdf"

    create_xlsx(xlsx_p, rows=[["Item", "Amount"], ["A", 100], ["B", 200], ["Total", "=SUM(B2:B3)"]], sheet_name="Metrics")
    create_docx(docx_p, title="P12 Report", paragraphs=["Verified summary"], table_rows=[["Item", "Amount"], ["A", "100"], ["B", "200"]])
    create_pdf_from_text(pdf_p, title="P12 Report", lines=["Verified summary"], table_rows=[["Item", "Amount"], ["A", "100"], ["B", "200"]])

    wb = openpyxl.load_workbook(xlsx_p, data_only=False)
    assert wb["Metrics"]["B4"].value == "=SUM(B2:B3)"
    d = docx.Document(docx_p)
    assert len(d.tables) == 1 and len(d.tables[0].rows) == 3
    reader = pypdf.PdfReader(str(pdf_p))
    assert len(reader.pages) >= 1 and "P12 Report" in (reader.pages[0].extract_text() or "")
