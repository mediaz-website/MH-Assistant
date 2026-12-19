"""Integration tests for 13-class intent understanding, autonomy/risk policy,
expiring chat approvals, clarifications, live PC state & Control Plane APIs."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "windows-agent"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "action-protocol"))
sys.path.insert(0, str(REPO_ROOT / "services" / "control-plane"))

from mh_agent.autonomy_policy import (
    INTENT_CLASSES,
    SessionConversationManager,
    apply_sensible_defaults,
    assess_action_risk,
    classify_user_intent_13,
    get_live_pc_state_summary,
)
import app as cp_app  # noqa: E402


def test_13_intent_classes_and_context_routing() -> None:
    assert len(INTENT_CLASSES) == 13
    assert classify_user_intent_13("Hello, kaise ho?") == "normal_conversation"
    assert classify_user_intent_13("Agentic AI kya hota hai?") == "knowledge_question"
    assert classify_user_intent_13("Mere laptop par kya chal raha hai?") == "pc_state_question"
    assert classify_user_intent_13("Notepad open karo") == "simple_computer_task"
    assert classify_user_intent_13("Excel report banao") == "complex_computer_task"
    assert classify_user_intent_13("Research latest AI news") == "web_research"
    assert classify_user_intent_13("Find 20 potential customers in Indore") == "business_research_lead_gen"
    assert classify_user_intent_13("Desktop par folder banao, file banao, Excel aur PDF report verify karo") == "multi_agent_task"
    assert classify_user_intent_13("Ismein ek aur sheet add kar do", has_recent_context=True) == "follow_up_instruction"
    assert classify_user_intent_13("Jo problem aayi thi use fix karo") == "correction_or_recovery"
    assert classify_user_intent_13("Approve", has_pending_approval=True) == "approval_response"
    assert classify_user_intent_13("Indore", has_pending_clarification=True) == "missing_info_response"
    assert classify_user_intent_13("What is EBITDA and save Excel report") == "mixed_conversation_and_execution"


def test_autonomy_risk_policy_and_sensible_defaults() -> None:
    # Low-risk local/research work executes autonomously
    assert assess_action_risk("Desktop par folder banao aur report save karo")["requires_approval"] is False
    assert assess_action_risk("Find 20 Indore manufacturers")["requires_approval"] is False
    assert assess_action_risk("Create multi-sheet Excel workbook")["requires_approval"] is False

    # Consequential actions require explicit chat approval
    assert assess_action_risk("Delete all files permanently from D drive")["requires_approval"] is True
    assert assess_action_risk("Is report ko client ko email bhej do")["requires_approval"] is True
    assert assess_action_risk("Send WhatsApp message to Rahul")["requires_approval"] is True
    assert assess_action_risk("Pay 5000 rupees via UPI")["requires_approval"] is True
    assert assess_action_risk("Merge into master branch now")["requires_approval"] is True
    assert assess_action_risk("Change password for admin account")["requires_approval"] is True
    assert assess_action_risk("Restart PC right now")["requires_approval"] is True

    # Sensible defaults avoid unnecessary interruptions
    params, assumptions = apply_sensible_defaults({}, objective="Create Excel lead sheet")
    assert params["format"] == "xlsx"
    assert params["filename"].endswith(".xlsx")
    assert params["folder"] == "Desktop/MH_Assistant_Outputs"
    assert len(assumptions) == 3


def test_chat_approval_approve_reject_expiry_and_clarification() -> None:
    mgr = SessionConversationManager()
    sid = "chat-1"

    # 1. Approve flow
    pa1 = mgr.request_approval(session_id=sid, task_id="t1", action_description="Email report", category="send_external_message", target="client@example.com", consequence="External email")
    assert pa1.status == "pending"
    r_ok = mgr.resolve_approval(sid, "Approve")
    assert r_ok["ok"] is True and r_ok["status"] == "approved" and r_ok["execute"] is True

    # 2. Reject flow
    mgr.request_approval(session_id=sid, task_id="t2", action_description="Delete folder", category="permanent_delete", target="Desktop/Old", consequence="Irreversible")
    r_rej = mgr.resolve_approval(sid, "nahi mat karo")
    assert r_rej["ok"] is True and r_rej["status"] == "rejected" and r_rej["execute"] is False

    # 3. Expired approval MUST NOT execute
    pa3 = mgr.request_approval(session_id=sid, task_id="t3", action_description="Publish post", category="public_publish", target="LinkedIn", consequence="Public", expiry_seconds=1)
    r_exp = mgr.resolve_approval(sid, "Approve", now=pa3.expires_at + 5)
    assert r_exp["ok"] is False and r_exp["status"] == "expired" and r_exp["execute"] is False

    # 4. Clarification answer resumes original pending goal
    mgr.set_pending_clarification(sid, "t4", "Client ki report ready karo", "Kaunse client ki?")
    clar = mgr.pop_pending_clarification(sid)
    assert clar is not None and clar["original_goal"] == "Client ki report ready karo"
    assert mgr.pop_pending_clarification(sid) is None


def test_live_pc_state_summary() -> None:
    summary = get_live_pc_state_summary(style="hinglish")
    assert "CPU" in summary and "RAM" in summary
    assert len(summary) > 25


def test_control_plane_autonomy_config_api(tmp_path: Path) -> None:
    app, db = cp_app.create_control_plane_app(db_path=tmp_path / "cp_auto.db", signing_secret="autonomy-secret-key-123456")
    try:
        client = TestClient(app)
        client.post("/api/admin/auth/setup", json={"email": "a@test.local", "password": "StrongPassword!123", "enable_mfa": False})
        tok = client.post("/api/admin/auth/login", json={"email": "a@test.local", "password": "StrongPassword!123"}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        g = client.get("/api/admin/autonomy/config", headers=hdr)
        assert g.status_code == 200
        assert g.json()["autonomy"]["mode"] == "balanced_autonomous"

        p = client.put("/api/admin/autonomy/config", headers=hdr, json={"mode": "high_autonomy", "approval_expiry_seconds": 180, "max_retries": 3})
        assert p.status_code == 200
        assert p.json()["autonomy"]["approval_expiry_seconds"] == 180
        assert p.json()["autonomy"]["max_retries"] == 3
    finally:
        db.close()


def test_approval_gate_strictly_precedes_execution_and_llm_honesty(monkeypatch) -> None:
    from mh_agent.autonomy_policy import generate_conversational_reply

    # 1. Verify no-key LLM call returns honest failure (never fabricates reply)
    for k in ("GROQ_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    out = generate_conversational_reply("Explain quantum computing")
    assert out["ok"] is False
    assert out["provider"] == "none"
    assert out["reply"] == ""

    # 2. Verify centralized approval gate appears strictly BEFORE Step 1 (hybrid_engine) and Step 2 (coordinator)
    ctrl_src = (REPO_ROOT / "apps" / "windows-agent" / "mh_agent" / "agentic_controller.py").read_text(encoding="utf-8")
    idx_risk = ctrl_src.index("risk = assess_action_risk(user_text)")
    idx_step1 = ctrl_src.index("await self.hybrid_engine.submit_and_run(")
    idx_step2 = ctrl_src.index("await self.coordinator.execute_objective(")
    assert idx_risk < idx_step1, "Approval gate MUST run before Step 1 hybrid_engine.submit_and_run!"
    assert idx_risk < idx_step2, "Approval gate MUST run before Step 2 coordinator.execute_objective!"
