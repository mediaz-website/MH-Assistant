from __future__ import annotations

import json
from pathlib import Path
from fastapi.testclient import TestClient
import httpx
import pytest

from mh_agent.agentic_controller import CentralAgenticController
from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import build_default_hybrid_engine
from mh_agent.knowledge_base import PersonalKnowledgeBase
from mh_agent.live_host import build_live_host_app
from mh_agent.memory_engine import LocalMemoryEngine
from mh_agent.model_router import MultiModelRouter
from mh_agent.multi_agent import SPECIALIST_PROFILES, MainAgentCoordinator, SubtaskSpec
from mh_agent.persistence import OperatorDatabase
from mh_agent.task_lifecycle import CorrectionEngine, StructuredTaskResult
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode, ActionResult, ActionStatus


def _build_controller(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, allowed_providers=None):
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))
    db = OperatorDatabase(tmp_path / "agentic.db")
    import mh_agent.persistence as pers
    monkeypatch.setattr(pers, "_SHARED_DB", db)
    monkeypatch.setattr(pers, "get_operator_db", lambda: db)
    mem = LocalMemoryEngine(db_path=tmp_path / "mem.db", start_background_worker=False)
    cfg = AgentConfig(approved_directories=[str(desk)])
    audit = AuditLogger(tmp_path / "audit.log")
    router = CommandRouter(cfg, audit)
    router.access_mode = AccessMode.FULL_OWNER
    hybrid = build_default_hybrid_engine(router, audit, task_manager=TaskManager(), memory_engine=mem)
    coord = MainAgentCoordinator(hybrid.local_engine, task_manager=hybrid.task_manager, memory_engine=mem)
    ctrl = CentralAgenticController(
        coordinator=coord,
        hybrid_engine=hybrid,
        db=db,
        allowed_providers=allowed_providers,
    )
    return ctrl, db, mem, desk, router


@pytest.mark.anyio
async def test_1_to_6_and_15_to_18_controller_intents_research_kb_memory_and_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctrl, db, mem, desk, router = _build_controller(tmp_path, monkeypatch)

    # 1. Simple command without unnecessary AI research
    r1 = await ctrl.handle_objective("check system status", allow_web_research=False)
    assert r1.intent_type == "direct_local"
    assert r1.research_used is False
    assert r1.verified is True

    # 2 & 3 & 17 & 18. Hinglish multi-step planning + verification + human reply
    r2 = await ctrl.handle_objective(
        'Desktop par `Ag_Hinglish` naam ka folder banao. Iske andar `Sub` subfolder banao. '
        'Sub ke andar `Note.txt` banao aur usmein "Agentic Hinglish ok" likho. Verify karo.'
    )
    assert r2.style == "hinglish"
    assert r2.verified is True
    assert "Ho gaya" in r2.human_reply
    assert (desk / "Ag_Hinglish" / "Sub" / "Note.txt").read_text(encoding="utf-8") == "Agentic Hinglish ok"

    # 4 & 5. Unknown task resolved via Personal Knowledge Base first
    kb = PersonalKnowledgeBase(db=db)
    guide = tmp_path / "ffmpeg_sop.txt"
    guide.write_text("Convert MKV to MP4 using ffmpeg -i input.mkv -c copy output.mp4", encoding="utf-8")
    kb.ingest_file("kb-sops", guide)
    r5 = await ctrl.handle_objective("How do we convert MKV to MP4 in our SOP?", allow_web_research=False)
    assert r5.intent_type == "research_resolved"
    assert r5.verified is True
    assert "ffmpeg" in r5.summary

    # 6. Unknown task requiring external public source (mocked DuckDuckGo)
    class _FakeResp:
        status_code = 200
        def json(self):
            return {"AbstractText": "Docker is an OS-level virtualization container platform.", "AbstractURL": "https://docker.com"}

    class _FakeClient:
        def __init__(self, *a, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return None
        def get(self, *a, **kw): return _FakeResp()

    monkeypatch.setattr(httpx, "Client", _FakeClient)
    r6 = await ctrl.handle_objective("What is Docker containerization?", allow_web_research=True)
    assert r6.intent_type == "research_resolved"
    assert "https://docker.com" in r6.research_sources

    # 14. User correction & replanning via CorrectionEngine
    ce = CorrectionEngine(router, memory_engine=mem)
    ce.register_task(
        StructuredTaskResult(
            task_id=r2.task_id,
            command="create note",
            status="verified",
            summary="ok",
            files_created=[str(desk / "Ag_Hinglish" / "Sub" / "Note.txt")],
        )
    )
    corr = ce.apply_correction(
        task_id=r2.task_id,
        correction_request="Rename Note.txt",
        new_name="Note_Updated.txt",
        new_content="Corrected content",
    )
    assert corr.status == "verified"
    assert (desk / "Ag_Hinglish" / "Sub" / "Note_Updated.txt").read_text(encoding="utf-8") == "Corrected content"

    # 15. Memory retrieval
    mem.set_preference("preferred_video_codec", "H264")
    assert mem.get_entry("user_preferences", "preferred_video_codec") == "H264"

    # 16. Approval-required operation (unapproved destructive action blocked by CommandRouter)
    from mh_protocol import ActionRequest
    res_block = await router.execute(ActionRequest(request_id="req-del", action="file_delete", params={"path": str(desk / "x.txt")}, approved=False))
    assert res_block.status != ActionStatus.COMPLETED

    # Verify SQLite observability decisions persisted
    decisions = db.list_agentic_decisions(limit=10)
    assert len(decisions) >= 4


@pytest.mark.anyio
async def test_7_to_13_model_router_fallback_privacy_capabilities_specialists_and_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctrl, db, _, desk, _ = _build_controller(tmp_path, monkeypatch, allowed_providers={"groq"})

    # 7 & 8. Model tiering + privacy allowlist + provider failure fallback
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    assert ctrl.model_router.select_model("check time").tier == "lightweight"
    assert ctrl.model_router.select_model("debug and architect security recovery").tier == "reasoning"
    health = ctrl.model_router.provider_health()
    assert health["openai"] == "blocked_by_privacy"
    assert health["groq"] == "healthy"

    # Fallback when provider raises 429
    from mh_agent import ai_planner
    class _Fail429:
        def __init__(self, **kw): pass
        async def complete_text(self, prompt: str) -> str:
            raise RuntimeError("429 rate limit exceeded")
    monkeypatch.setattr(ai_planner, "CloudLLMPlannerProvider", _Fail429)
    fb = await ctrl.model_router.generate_with_fallback("test prompt", task_id="t-fb")
    assert fb["ok"] is False
    assert ctrl.model_router.provider_health()["groq"] == "rate_limited"

    # 9 & 10. Capability discovery & specialist profiles
    cap = ctrl.capability_registry.discover()
    cap_names = {c["name"] for c in cap["capabilities"]}
    assert {"windows_shell", "installed_apps", "office_xlsx", "office_docx", "office_pdf"}.issubset(cap_names)
    assert "APIIntegrationAgent" in SPECIALIST_PROFILES
    assert "KnowledgeManagementAgent" in SPECIALIST_PROFILES

    # 11 & 12 & 13. Parallel coordination, shared context & RecoveryAgent
    orig_exec = ctrl.coordinator.local_engine.execute_action
    calls = {"n": 0}
    async def _flaky(action: str, params: dict, *, source: str = "agent", confirmed: bool = False):
        if action == "file_write" and calls["n"] == 0:
            calls["n"] += 1
            return ActionResult(request_id="r1", action=action, status=ActionStatus.FAILED, error="No such file or directory: parent missing")
        return await orig_exec(action, params, source=source, confirmed=confirmed)

    monkeypatch.setattr(ctrl.coordinator.local_engine, "execute_action", _flaky)
    deliv = await ctrl.coordinator.execute_objective(
        'Desktop par `Ag_Rec` folder banao. Iske andar `Sub` subfolder banao. Sub ke andar `ok.txt` banao.',
        subtasks=[
            SubtaskSpec(
                subtask_id="w1",
                specialist="FilesDocumentsAgent",
                action="file_write",
                params={"path": "Desktop/Ag_Rec/Sub/ok.txt", "content": "recovered"},
            )
        ],
    )
    assert deliv.verified is True
    assert "RecoveryAgent" in deliv.specialists_used
    assert len(db.list_recovery_history(task_id=deliv.task_id)) == 1


def test_live_host_agentic_decisions_endpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    db = OperatorDatabase(tmp_path / "lh_agentic.db")
    import mh_agent.persistence as pers
    monkeypatch.setattr(pers, "_SHARED_DB", db)
    monkeypatch.setattr(pers, "get_operator_db", lambda: db)

    app, _, _, qr_json = build_live_host_app(port=0)
    tok = f"paired-{json.loads(qr_json)['pairing_code']}"
    headers = {"x-device-id": "ag-tester", "x-device-token": tok}
    with TestClient(app) as client:
        r = client.get("/api/agentic/decisions", headers=headers)
        assert r.status_code == 200
        assert "decisions" in r.json() and "provider_health" in r.json()
