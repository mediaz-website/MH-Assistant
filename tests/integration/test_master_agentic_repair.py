"""End-to-end tests for Master Agentic AI Repair (Parts 2-12):
- Persistent SQLite conversation, approvals & task checkpoints (restart recovery)
- MultiModelRouter integration (zero direct key reads, honest failure)
- Action-level `authorize_action()` security gate
- Atomic one-time approval & real resume (owner/tenant/expiry/replay guards)
- Real clarification resume without repeating original task
- Real CollaborationOrchestrator handler binding
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "windows-agent"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "action-protocol"))

from mh_agent.agents.collaboration import CollaborationOrchestrator
from mh_agent.agents.message_bus import AgentMessageBus, AssistanceRequest
from mh_agent.conversation_engine import (
    ConversationEngine,
    authorize_action,
    bind_registry_collaboration_handlers,
)
from mh_agent.persistence import OperatorDatabase


class _FakeModelRouter:
    def __init__(self, reply: str = "Namaste! Main aapki help ke liye ready hoon.", ok: bool = True) -> None:
        self.reply = reply
        self.ok = ok
        self.prompts: list[str] = []

    async def generate_with_fallback(self, prompt: str, *, task_id: str = "adhoc", preferred_provider=None) -> dict:
        self.prompts.append(prompt)
        if not self.ok:
            return {"ok": False, "provider": "groq", "model": "llama-3.3-70b", "text": ""}
        return {"ok": True, "provider": "groq", "model": "llama-3.3-70b", "text": self.reply}


def test_persistent_conversation_and_model_router_integration(tmp_path: Path) -> None:
    db_file = tmp_path / "op_master.db"
    db1 = OperatorDatabase(db_file)
    router = _FakeModelRouter(reply="Agentic AI ek autonomous system hai jo plan aur execute karta hai.")
    eng1 = ConversationEngine(db=db1, model_router=router)

    r1 = asyncio.run(eng1.handle_message("Agentic AI kya hota hai?", session_id="s-1", user_id="u-1"))
    assert r1["ok"] is True
    assert r1["intent"] == "knowledge_question"
    assert r1["provider"] == "groq"
    assert r1["executed"] is False
    assert "autonomous" in r1["reply"]

    # Simulate app restart with brand-new OperatorDatabase instance
    db2 = OperatorDatabase(db_file)
    msgs_u1 = db2.list_conversation_messages("s-1", user_id="u-1")
    assert len(msgs_u1) == 2
    # Tenant / user isolation: u-2 MUST NOT see u-1's conversation
    assert db2.list_conversation_messages("s-1", user_id="u-2") == []


def test_action_level_gate_approval_security_restart_and_real_resume(tmp_path: Path) -> None:
    db_file = tmp_path / "op_apr.db"
    executed_payloads: list[dict] = []

    db1 = OperatorDatabase(db_file)
    # 1. Low-risk action auto-approved
    low = asyncio.run(authorize_action("create_xlsx", task_id="t-low", user_id="u-1", session_id="s-a", target="Desktop/Report.xlsx", db=db1))
    assert low["allowed"] is True and low["requires_approval"] is False

    # 2. Agent-generated destructive & external & unknown actions blocked BEFORE execution
    high = asyncio.run(authorize_action("send_email", task_id="t-em", user_id="u-1", session_id="s-a", target="client@example.com", payload={"attachment": "report.pdf"}, db=db1))
    assert high["allowed"] is False and high["requires_approval"] is True
    apr_id = high["approval_id"]
    assert executed_payloads == []  # NOTHING executed before approval!

    unk = asyncio.run(authorize_action("mystery_system_op", task_id="t-unk", user_id="u-1", session_id="s-a", target="kernel", db=db1))
    assert unk["allowed"] is False and unk["requires_approval"] is True

    # 3. Restart simulation: load pending approval from fresh OperatorDatabase handle
    db2 = OperatorDatabase(db_file)
    eng = ConversationEngine(db=db2, approval_executor=lambda apr: executed_payloads.append(apr["payload"]) or {"sent": True})

    # Wrong user MUST be rejected
    bad_user = asyncio.run(eng.resolve_and_resume_approved_task(apr_id, "s-a", "attacker"))
    assert bad_user["ok"] is False and bad_user["status"] == "unauthorized"
    assert executed_payloads == []

    # Correct user approves -> REAL execution of exact payload
    ok_res = asyncio.run(eng.resolve_and_resume_approved_task(apr_id, "s-a", "u-1"))
    assert ok_res["ok"] is True and ok_res["executed"] is True
    assert len(executed_payloads) == 1
    assert executed_payloads[0]["target"] == "client@example.com"
    assert executed_payloads[0]["attachment"] == "report.pdf"

    # Replay MUST be blocked
    replay = asyncio.run(eng.resolve_and_resume_approved_task(apr_id, "s-a", "u-1"))
    assert replay["ok"] is False and replay["status"] == "already_resolved"
    assert len(executed_payloads) == 1

    # Expired approval MUST NOT execute
    exp_auth = asyncio.run(authorize_action("file_delete", task_id="t-exp", user_id="u-1", session_id="s-a", target="Desktop/Old", db=db2, expiry_seconds=1))
    apr_exp = db2.get_approval_by_id_v3(exp_auth["approval_id"])
    res_exp = asyncio.run(eng.resolve_and_resume_approved_task(exp_auth["approval_id"], "s-a", "u-1", now=apr_exp["expires_at"] + 10))
    assert res_exp["ok"] is False and res_exp["status"] == "expired" and res_exp["executed"] is False


def test_clarification_persistence_and_real_resume(tmp_path: Path) -> None:
    db = OperatorDatabase(tmp_path / "op_clar.db")
    resumed_goals: list[str] = []

    def _exec(goal: str, **kwargs):
        resumed_goals.append(goal)
        return {"summary": f"Ran {goal}"}

    db.save_task_checkpoint_v3(
        task_id="t-clar-1",
        session_id="s-c",
        user_id="u-1",
        original_goal="Client ki monthly report ready karo",
        execution_state="waiting_clarification",
        checkpoint={"missing": "client_name"},
    )
    eng = ConversationEngine(db=db, task_executor=_exec)
    out = asyncio.run(eng.handle_message("Acme Corp", session_id="s-c", user_id="u-1"))
    assert out["intent"] == "missing_info_response"
    assert out["status"] == "resumed_and_executed"
    assert len(resumed_goals) == 1
    assert "Client ki monthly report ready karo" in resumed_goals[0]
    assert "Acme Corp" in resumed_goals[0]


def test_bind_real_collaboration_handlers_and_missing_honesty() -> None:
    bus = AgentMessageBus()
    orch = CollaborationOrchestrator(bus)

    # Missing handler MUST report blocked honestly
    blk = orch.request_assistance(
        AssistanceRequest(task_id="t-h1", requesting_agent="BrowserResearchAgent", target_capability="ocr_text_extraction", required_information="phone"),
        screen_permission_granted=True,
    )
    assert blk.status == "blocked"

    # Bind real agent handler via AgentRegistry-like dict
    class _FakeObserver:
        agent_id = "ScreenObserverAgent"
        def handle_assistance(self, req):
            return {"action_performed": "ocr_extract", "status": "completed", "result": {"text": "sales@mfg.in"}, "verification_status": "partial"}

    bound = bind_registry_collaboration_handlers(orch, {"ScreenObserverAgent": _FakeObserver()})
    assert "ScreenObserverAgent" in bound

    ok = orch.request_assistance(
        AssistanceRequest(task_id="t-h2", requesting_agent="BrowserResearchAgent", target_capability="ocr_text_extraction", required_information="email", current_url="https://mfg.example"),
        screen_permission_granted=True,
    )
    assert ok.status == "completed"
    assert ok.result["text"] == "sales@mfg.in"


def test_payload_tamper_missing_executor_no_fake_handler_and_health(tmp_path: Path) -> None:
    from mh_agent.conversation_engine import validate_runtime_health

    db = OperatorDatabase(tmp_path / "op_sec.db")
    # 1. Tampered payload MUST be rejected with payload_mismatch
    auth = asyncio.run(authorize_action("send_email", task_id="t-tamper", user_id="u-1", session_id="s-t", target="good@example.com", payload={"body": "safe"}, db=db))
    apr = db.get_approval_by_id_v3(auth["approval_id"])
    tampered = dict(apr["payload"])
    tampered["target"] = "evil@attacker.com"
    db.save_pending_approval_v3({**apr, "payload": tampered})
    ran: list[dict] = []
    eng = ConversationEngine(db=db, approval_executor=lambda a: ran.append(a) or {"ok": True})
    res_t = asyncio.run(eng.resolve_and_resume_approved_task(auth["approval_id"], "s-t", "u-1"))
    assert res_t["ok"] is False and res_t["status"] == "payload_mismatch" and res_t["executed"] is False
    assert ran == []

    # 2. Missing approval_executor MUST return blocked (never ok=True)
    auth2 = asyncio.run(authorize_action("file_delete", task_id="t-noexec", user_id="u-1", session_id="s-t", target="Desktop/X", db=db))
    eng_noexec = ConversationEngine(db=db, approval_executor=None)
    res_ne = asyncio.run(eng_noexec.resolve_and_resume_approved_task(auth2["approval_id"], "s-t", "u-1"))
    assert res_ne["ok"] is False and res_ne["status"] == "blocked" and res_ne["executed"] is False

    # 3. Interrupted task detection across restart
    db.save_task_checkpoint_v3(task_id="t-int", session_id="s-t", user_id="u-1", original_goal="Long job", execution_state="executing", checkpoint={"step": 2})
    db2 = OperatorDatabase(tmp_path / "op_sec.db")
    interrupted = db2.list_interrupted_tasks_v3(user_id="u-1")
    assert any(t["task_id"] == "t-int" for t in interrupted)

    # 4. Agent without handle_assistance MUST return blocked (never fake completed)
    bus = AgentMessageBus()
    orch = CollaborationOrchestrator(bus)
    class _BareAgent:
        agent_id = "ComputerOperatorAgent"
    bind_registry_collaboration_handlers(orch, {"ComputerOperatorAgent": _BareAgent()})
    resp = orch.request_assistance(AssistanceRequest(task_id="t-bare", requesting_agent="BrowserResearchAgent", target_capability="scroll", required_information="down"))
    assert resp.status == "blocked"

    # 5. Startup health check accurately reports missing components
    h = validate_runtime_health(conversation_engine=eng, db=db2)
    assert h["healthy"] is False
    assert "model_router" in h["missing"]
    assert "approval_executor" not in h["missing"]
