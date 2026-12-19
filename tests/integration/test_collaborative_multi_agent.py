"""Integration tests for the Collaborative Multi-Agent Intelligence Framework."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "windows-agent"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "action-protocol"))
sys.path.insert(0, str(REPO_ROOT / "services" / "control-plane"))

from mh_agent.agents.collaboration import (
    DEFAULT_COLLABORATION_MATRIX,
    CollaborationOrchestrator,
    classify_ocr_confidence,
)
from mh_agent.agents.message_bus import AgentMessageBus, AssistanceRequest
import app as cp_app  # noqa: E402


def test_matrix_covers_all_13_agents_and_ocr_honesty() -> None:
    assert len(DEFAULT_COLLABORATION_MATRIX) == 13
    assert "ScreenObserverAgent" in DEFAULT_COLLABORATION_MATRIX
    assert "ComputerOperatorAgent" in DEFAULT_COLLABORATION_MATRIX
    assert "BrowserResearchAgent" in DEFAULT_COLLABORATION_MATRIX

    assert classify_ocr_confidence("")["clarity"] == "unavailable"
    assert classify_ocr_confidence("Enter OTP: 482913")["clarity"] == "blocked_sensitive"
    assert classify_ocr_confidence("sales@acme.in", confidence=0.92)["clarity"] == "clear"
    assert classify_ocr_confidence("sa~es@a~me.in", confidence=0.62)["clarity"] == "partial"
    assert classify_ocr_confidence("x~~y", confidence=0.30)["clarity"] == "uncertain"
    # OCR never auto-marks verified
    assert classify_ocr_confidence("sales@acme.in", confidence=0.99)["verified"] is False


def test_collaboration_permissions_depth_dedup_cancel_and_locks() -> None:
    bus = AgentMessageBus()
    orch = CollaborationOrchestrator(bus, max_delegation_depth=2)
    orch.register_handler("ScreenObserverAgent", lambda r: {"action_performed": "ocr_extract", "status": "completed", "result": {"clarity": "clear", "text": "info@mfg.example"}, "verification_status": "partial"})
    orch.register_handler("ComputerOperatorAgent", lambda r: {"action_performed": "scroll", "status": "completed", "result": {"scrolled": True}, "verification_status": "verified"})

    tid = "collab-t1"
    bus.update_shared_context(tid, "objective", "Find 20 Indore manufacturers")
    assert bus.get_shared_context(tid)["objective"] == "Find 20 Indore manufacturers"

    # 1. ScreenObserver permission OFF -> blocked
    r_blk = orch.request_assistance(
        AssistanceRequest(task_id=tid, requesting_agent="BrowserResearchAgent", target_capability="ocr_text_extraction", required_information="visible email"),
        screen_permission_granted=False,
    )
    assert r_blk.status == "blocked"

    # 2. ScreenObserver permission ON -> succeeds with fresh request
    r_ok = orch.request_assistance(
        AssistanceRequest(task_id=tid, requesting_agent="BrowserResearchAgent", target_capability="ocr_text_extraction", required_information="visible contact phone and email", current_url="https://mfg.example"),
        screen_permission_granted=True,
    )
    assert r_ok.status == "completed"
    assert r_ok.result["text"] == "info@mfg.example"

    # 3. Duplicate request suppressed
    r_dup = orch.request_assistance(
        AssistanceRequest(task_id=tid, requesting_agent="BrowserResearchAgent", target_capability="ocr_text_extraction", required_information="visible contact phone and email"),
        screen_permission_granted=True,
    )
    assert r_dup.status == "duplicate"

    # 4. Infinite delegation depth prevented
    r_dep = orch.request_assistance(
        AssistanceRequest(task_id=tid, requesting_agent="BrowserResearchAgent", target_capability="scroll", required_information="scroll down", depth=2),
    )
    assert r_dep.status == "depth_exceeded"

    # 5. Unauthorized pair rejected (MediaAgent cannot request from BrowserResearchAgent)
    r_unauth = orch.request_assistance(
        AssistanceRequest(task_id=tid, requesting_agent="MediaAgent", target_agent="BrowserResearchAgent", target_capability="internet_research", required_information="search web"),
    )
    assert r_unauth.status == "rejected"

    # 6. Observation cache invalidation on ComputerOperator action
    bus.cache_observation(tid, "page_1", {"title": "Before Scroll"})
    assert bus.get_cached_observation(tid, "page_1") is not None
    r_op = orch.request_assistance(
        AssistanceRequest(task_id=tid, requesting_agent="BrowserResearchAgent", target_capability="scroll", required_information="scroll page down"),
        computer_app_name="chrome",
    )
    assert r_op.status == "completed"
    assert bus.get_cached_observation(tid, "page_1") is None  # Invalidated after scroll!

    # 7. App-level concurrency lock blocks competing agent
    assert bus.acquire_app_lock("excel", "DataExcelAgent") is True
    assert bus.acquire_app_lock("excel", "CodingAgent") is False
    assert bus.release_app_lock("excel", "DataExcelAgent") is True
    assert bus.acquire_app_lock("excel", "CodingAgent") is True

    # 8. Cancellation blocks subsequent requests
    bus.cancel_task(tid)
    r_can = orch.request_assistance(
        AssistanceRequest(task_id=tid, requesting_agent="BrowserResearchAgent", target_capability="scroll", required_information="scroll again"),
    )
    assert r_can.status == "cancelled"

    # 9. Truthful live agent statuses derived from MessageBus
    statuses = orch.get_live_agent_statuses(tid)
    assert any(s["agent_id"] == "ScreenObserverAgent" for s in statuses)
    assert any(s["agent_id"] == "ComputerOperatorAgent" for s in statuses)


def test_control_plane_collaboration_apis(tmp_path: Path) -> None:
    app, db = cp_app.create_control_plane_app(db_path=tmp_path / "cp_collab.db", signing_secret="collab-secret-key-123456")
    try:
        client = TestClient(app)
        client.post("/api/admin/auth/setup", json={"email": "c@test.local", "password": "StrongPassword!123", "enable_mfa": False})
        tok = client.post("/api/admin/auth/login", json={"email": "c@test.local", "password": "StrongPassword!123"}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        m = client.get("/api/admin/collaboration/matrix", headers=hdr)
        assert m.status_code == 200
        assert m.json()["total_agents"] == 13

        c_get = client.get("/api/admin/collaboration/config", headers=hdr)
        assert c_get.status_code == 200
        assert c_get.json()["collaboration"]["enabled"] is True

        c_put = client.put("/api/admin/collaboration/config", headers=hdr, json={"enabled": True, "max_delegation_depth": 4, "timeout_sec": 45})
        assert c_put.status_code == 200
        assert c_put.json()["collaboration"]["max_delegation_depth"] == 4
    finally:
        db.close()
