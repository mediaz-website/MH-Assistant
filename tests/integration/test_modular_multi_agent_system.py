from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from mh_agent.agentic_controller import CentralAgenticController
from mh_agent.agents import AgentRegistry, AgentTaskRequest, BaseAgent, ModularSkillRegistry
from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import build_default_hybrid_engine
from mh_agent.live_host import build_live_host_app
from mh_agent.memory_engine import LocalMemoryEngine
from mh_agent.multi_agent import MainAgentCoordinator, SubtaskSpec
from mh_agent.pairing import InMemorySecretBackend
from mh_agent.persistence import OperatorDatabase
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode, PairingRequest


def _setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))
    db = OperatorDatabase(tmp_path / "mod_ma.db")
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


def test_agent_registry_all_11_specialists_and_routing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctrl, coord, _db, _desk = _setup(tmp_path, monkeypatch)
    agents = coord.agent_registry.list_agents()
    ids = {a["agent_id"] for a in agents}
    expected = {
        "BrowserResearchAgent",
        "ComputerOperatorAgent",
        "FilesDocumentsAgent",
        "DataExcelAgent",
        "MediaAgent",
        "CodingAgent",
        "SystemAgent",
        "KnowledgeManagementAgent",
        "QAAgent",
        "RecoveryAgent",
        "APIIntegrationAgent",
        "ScreenObserverAgent",
    }
    assert expected == ids

    # Duplicate registration blocked
    with pytest.raises(ValueError, match="Duplicate"):
        coord.agent_registry.register(coord.agent_registry.get("SystemAgent"))  # type: ignore[arg-type]

    # Capability routing
    best_excel = coord.agent_registry.select_best_agent({"action": "run_skill", "objective": "create excel spreadsheet with formulas"})
    assert best_excel is not None and best_excel.agent_id == "DataExcelAgent"

    best_files = coord.agent_registry.select_best_agent({"action": "create_folder", "objective": "create nested folder and pdf"})
    assert best_files is not None and best_files.agent_id == "FilesDocumentsAgent"

    # Common interface check
    sys_ag = coord.agent_registry.get("SystemAgent")
    assert isinstance(sys_ag, BaseAgent)
    sys_ag.initialize()
    assert sys_ag.get_status()["initialized"] is True
    sys_ag.shutdown()
    assert sys_ag.get_status()["initialized"] is False


def test_skill_registry_and_evaluation_blocking(tmp_path: Path) -> None:
    db = OperatorDatabase(tmp_path / "sk.db")
    reg = ModularSkillRegistry(db=db)
    assert len(reg.list_skills()) >= 6
    reg.record_evaluation("create_xlsx", success=True, duration_ms=12.5)
    reg.record_evaluation("create_pdf", success=False, duration_ms=5.0, failure_type="missing_font")
    pdf_sk = reg.get("create_pdf")
    assert pdf_sk is not None and pdf_sk.production_ready is False
    rows = db.list_skill_evaluations()
    assert len(rows) == 2


@pytest.mark.anyio
async def test_parallel_execution_message_bus_and_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctrl, coord, db, desk = _setup(tmp_path, monkeypatch)

    # Parallel 3 independent files + dependent QA
    subs = [
        SubtaskSpec(subtask_id="f0", specialist="FilesDocumentsAgent", action="create_folder", params={"path": "Desktop/ParExam"}),
        SubtaskSpec(subtask_id="w1", specialist="FilesDocumentsAgent", action="file_write", params={"path": "Desktop/ParExam/A.txt", "content": "A ok"}, dependencies=["f0"]),
        SubtaskSpec(subtask_id="w2", specialist="FilesDocumentsAgent", action="file_write", params={"path": "Desktop/ParExam/B.txt", "content": "B ok"}, dependencies=["f0"]),
        SubtaskSpec(subtask_id="w3", specialist="FilesDocumentsAgent", action="file_write", params={"path": "Desktop/ParExam/C.txt", "content": "C ok"}, dependencies=["f0"]),
        SubtaskSpec(subtask_id="qa1", specialist="QAAgent", action="file_list", params={"path": "Desktop/ParExam"}, dependencies=["w1", "w2", "w3"]),
    ]
    deliv = await coord.execute_objective(
        "Create ParExam folder on Desktop with A.txt, B.txt, C.txt",
        task_id="par-task-1",
        subtasks=subs,
    )
    assert deliv.verified is True
    assert (desk / "ParExam" / "A.txt").read_text(encoding="utf-8") == "A ok"
    assert (desk / "ParExam" / "C.txt").read_text(encoding="utf-8") == "C ok"

    msgs = coord.message_bus.list_for_task("par-task-1")
    assert len(msgs) >= 5
    assert any(m["message_type"] == "result_delivery" for m in msgs)
    perf = db.list_agent_performance()
    assert any(p["agent_id"] == "FilesDocumentsAgent" and p["successes"] >= 4 for p in perf)


def test_live_host_modular_agent_apis(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("webbrowser.open", lambda _url: True)
    app, pairing, _svc, _qr = build_live_host_app(
        host_id="host-mod",
        port=8765,
        secret_backend=InMemorySecretBackend(),
    )
    client = TestClient(app)
    code = pairing._active_code.pairing_code  # type: ignore[union-attr]
    headers = {"x-device-id": "mob-1", "x-device-token": f"paired-{code}"}

    assert client.get("/api/agents").status_code == 401
    r_ag = client.get("/api/agents", headers=headers)
    assert r_ag.status_code == 200
    assert len(r_ag.json()["agents"]) == 12

    r_st = client.get("/api/agents/BrowserResearchAgent/status", headers=headers)
    assert r_st.status_code == 200 and r_st.json()["agent_id"] == "BrowserResearchAgent"

    r_sk = client.get("/api/skills", headers=headers)
    assert r_sk.status_code == 200 and len(r_sk.json()["skills"]) >= 6

    r_msg = client.get("/api/tasks/nonexistent/messages", headers=headers)
    assert r_msg.status_code == 200 and r_msg.json()["messages"] == []

    r_ver = client.get("/api/tasks/nonexistent/verification", headers=headers)
    assert r_ver.status_code == 200 and r_ver.json()["found"] is False
