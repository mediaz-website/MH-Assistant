from __future__ import annotations

from pathlib import Path
import httpx
import openpyxl
import docx
import pypdf
import pytest

from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import build_default_hybrid_engine
from mh_agent.multi_agent import MainAgentCoordinator
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode


@pytest.mark.anyio
async def test_extreme_exam_project_research_decompose_handoff_and_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))

    # Mock Nominatim/Overpass HTTP calls cleanly for deterministic offline regression test
    sample_overpass = {
        "elements": [
            {
                "type": "node",
                "id": 1000 + i,
                "lat": 22.7196 + i * 0.001,
                "lon": 75.8577 + i * 0.001,
                "tags": {
                    "name": f"Indore Test Cafe {i}",
                    "amenity": "cafe",
                    "addr:street": f"MG Road {i}",
                    "addr:city": "Indore",
                    "phone": f"+91 731 00000{i:02d}" if i % 2 == 0 else "",
                    "website": f"https://cafe{i}.example.com" if i % 3 == 0 else "",
                    "opening_hours": "10:00-22:00",
                },
            }
            for i in range(1, 16)
        ]
    }

    class _FakeResp:
        def __init__(self, code: int, payload: object) -> None:
            self.status_code = code
            self._payload = payload

        def json(self) -> object:
            return self._payload

    class _FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def get(self, url: str, **kwargs):
            return _FakeResp(200, [{"lat": "22.7196", "lon": "75.8577"}])

        def post(self, url: str, **kwargs):
            return _FakeResp(200, sample_overpass)

    monkeypatch.setattr(httpx, "Client", _FakeClient)
    import webbrowser
    monkeypatch.setattr(webbrowser, "open", lambda *a, **kw: True)

    cfg = AgentConfig(approved_directories=[str(desk)])
    audit = AuditLogger(tmp_path / "audit.log")
    router = CommandRouter(cfg, audit)
    router.access_mode = AccessMode.FULL_OWNER
    hybrid = build_default_hybrid_engine(router, audit, task_manager=TaskManager())
    coord = MainAgentCoordinator(hybrid.local_engine, task_manager=hybrid.task_manager)

    goal = (
        "Research the top 15 cafes in Indore using the browser.\n"
        "Create a professional research project on my Desktop inside `MH_Extreme_Test` containing:\n"
        "- `Data/Indore_Cafe_Database.xlsx`: Excel database.\n"
        "- `Documents/Indore_Cafe_Research_Report.docx`: Word research report.\n"
        "- `Reports/Indore_Cafe_Research_Report.pdf`: PDF report.\n"
        "- `Research/Source_References.txt`: Source URLs.\n"
        "Verify all saved files."
    )
    subs = coord.decompose_goal(goal)
    assert any(s.specialist == "BrowserAgent" and s.params.get("skill") == "web_business_research" for s in subs)
    deliv = await coord.execute_objective(goal, subtasks=subs)
    assert deliv.verified is True, deliv.summary

    root = desk / "MH_Extreme_Test"
    wb = openpyxl.load_workbook(root / "Data" / "Indore_Cafe_Database.xlsx")
    assert wb.active.max_row == 17
    d = docx.Document(root / "Documents" / "Indore_Cafe_Research_Report.docx")
    assert len(d.tables) == 1 and len(d.tables[0].rows) == 16
    p = pypdf.PdfReader(root / "Reports" / "Indore_Cafe_Research_Report.pdf")
    assert len(p.pages) >= 1 and "Indore Test Cafe 1" in (p.pages[0].extract_text() or "")
    refs = (root / "Research" / "Source_References.txt").read_text(encoding="utf-8")
    assert "https://www.openstreetmap.org/node/1001" in refs
