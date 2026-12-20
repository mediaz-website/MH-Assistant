"""Integration tests for AgentCabinStore & Manager global knowledge aggregation."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "windows-agent"))

from mh_agent.agent_cabin import AgentCabinStore, MANAGER_AGENT_ID


def test_agent_cabin_isolation_and_manager_global_knowledge_sync(tmp_path: Path) -> None:
    store = AgentCabinStore(db_path=tmp_path / "cabins.db")

    # 1. Agent-specific chat isolation
    store.add_message("BrowserResearchAgent", "user", "Find Indore manufacturing leads")
    store.add_message("BrowserResearchAgent", "assistant", "Found 10 leads.")
    store.add_message("DataExcelAgent", "user", "Create summary sheet")

    assert len(store.list_messages("BrowserResearchAgent")) == 2
    assert len(store.list_messages("DataExcelAgent")) == 1
    assert store.list_messages("MediaAgent") == []

    # 2. Knowledge & training saved in specialist cabins auto-sync to AgenticAIManager
    k1 = store.add_knowledge("BrowserResearchAgent", "ICP Rules", "Target B2B firms in Indore", kind="knowledge")
    store.add_knowledge("DataExcelAgent", "Sheet SOP", "Always include Source URL column", kind="training")
    assert k1 > 0

    browser_kb = store.list_knowledge("BrowserResearchAgent")
    assert len(browser_kb) == 1
    mgr_kb = store.list_knowledge(MANAGER_AGENT_ID)
    assert len(mgr_kb) == 2
    titles = {x["title"] for x in mgr_kb}
    assert titles == {"ICP Rules", "Sheet SOP"}

    # 3. Permissions, connected apps & preferred provider persistence
    store.save_settings(
        "BrowserResearchAgent",
        permissions={"web_access": True, "read_files": True, "write_files": False, "run_commands": False},
        connected_apps=["Google Chrome", "Microsoft Excel"],
        preferred_provider="gemini",
        system_notes="Verify every URL before saving.",
    )
    st = store.get_settings("BrowserResearchAgent")
    assert st["permissions"]["web_access"] is True
    assert st["permissions"]["write_files"] is False
    assert st["connected_apps"] == ["Google Chrome", "Microsoft Excel"]
    assert st["preferred_provider"] == "gemini"
    assert "Verify every URL" in st["system_notes"]

    # 4. System context builder injects knowledge, permissions & connected apps
    b_ctx = store.build_system_context("BrowserResearchAgent", "Browser Agent", "Web research specialist")
    assert "Google Chrome" in b_ctx
    assert "ICP Rules" in b_ctx
    assert "Verify every URL" in b_ctx

    m_ctx = store.build_system_context(MANAGER_AGENT_ID, "Agentic AI Manager", "Master orchestrator")
    assert "ICP Rules" in m_ctx
    assert "Sheet SOP" in m_ctx
    assert "Gemini / OpenAI ChatGPT / Groq" in m_ctx

    # 5. Work history per-agent and manager-wide aggregation
    store.record_work("BrowserResearchAgent", "Research task", "completed", "Done 10 leads")
    store.record_work("DataExcelAgent", "Build workbook", "completed", "Saved Sales.xlsx")
    assert len(store.list_work_history("BrowserResearchAgent")) == 1
    assert len(store.list_work_history(MANAGER_AGENT_ID)) == 2
