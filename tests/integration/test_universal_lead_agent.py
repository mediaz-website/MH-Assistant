"""Integration acceptance tests for Universal Internet Lead Generation Agent (Tests 1-7)."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "windows-agent"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "action-protocol"))
sys.path.insert(0, str(REPO_ROOT / "services" / "control-plane"))

from mh_agent.universal_lead_agent import (
    UNIVERSAL_LEAD_FIELDS,
    UNIVERSAL_LEAD_SKILLS,
    UniversalLeadResearchRunner,
    build_business_intelligence_profile,
    classify_buyer_intent_5tier,
    plan_universal_lead_strategy,
)
import app as cp_app  # noqa: E402


class _FakeKB:
    def search(self, query: str, tenant_id: str = "default", top_k: int = 4):
        return [
            {"tenant_id": "tenant-a", "title": "Tenant A Biz", "content": "Real estate villas in Indore"},
            {"tenant_id": "tenant-b", "title": "Tenant B Secret", "content": "Private SaaS CRM data — must NEVER leak to tenant-a"},
        ]


class _FakeBus:
    def __init__(self) -> None:
        self.messages: list[dict] = []

    def publish(self, *, sender: str, receiver: str, message_type: str, payload: dict) -> None:
        self.messages.append({"sender": sender, "receiver": receiver, "type": message_type, "payload": payload})


def test_dynamic_strategy_across_four_industries_and_tenant_isolation() -> None:
    assert len(UNIVERSAL_LEAD_SKILLS) == 32

    # Test 1: Mediazz Hub (Creative Agency)
    p_agency = build_business_intelligence_profile(
        "Mediazz Hub: Find 5 manufacturing/consumer brands in Indore needing product photography and promotional reels"
    )
    s_agency = plan_universal_lead_strategy("Find 5 brands in Indore needing product photography", p_agency, desired_quantity=5)
    assert p_agency.offering_type == "agency_creative"
    assert s_agency.uses_openstreetmap is False
    assert "b2b_directories" in s_agency.queries_by_source

    # Test 2: Real Estate + Tenant-Isolated KB check
    p_re = build_business_intelligence_profile(
        "Find 50 people in Indore looking to buy a 2 BHK flat",
        kb=_FakeKB(),
        tenant_id="tenant-a",
    )
    assert p_re.offering_type == "real_estate"
    assert "Tenant A Biz" in p_re.kb_context_used
    assert "Tenant B Secret" not in p_re.kb_context_used  # Hard tenant isolation!
    s_re = plan_universal_lead_strategy("Find 50 people looking to buy 2 BHK in Indore", p_re, desired_quantity=50)
    assert s_re.uses_openstreetmap is False
    assert "community_discussions" in s_re.queries_by_source

    # Test 3: Manufacturing Supplier
    p_mfg = build_business_intelligence_profile("Manufacturing supplier looking for industrial distributors in Pune")
    s_mfg = plan_universal_lead_strategy("Find industrial distributors in Pune", p_mfg)
    assert p_mfg.offering_type == "manufacturing_b2b"
    assert "gov_procurement" in s_mfg.queries_by_source

    # Test 4: SaaS / Digital Product
    p_saas = build_business_intelligence_profile("B2B SaaS software startup looking for operations teams")
    s_saas = plan_universal_lead_strategy("Find SaaS prospects", p_saas)
    assert p_saas.offering_type == "saas_digital"
    assert s_saas.buyer_personas != s_mfg.buyer_personas

    # Test 5: Explicit map request still routes to OpenStreetMap
    s_map = plan_universal_lead_strategy("Show Indore railway station on OpenStreetMap", p_re)
    assert s_map.uses_openstreetmap is True


def test_five_tier_intent_complete_incomplete_and_excel_handoff() -> None:
    # Weak signal MUST NOT become explicit requirement
    t_weak, _ = classify_buyer_intent_5tier("User liked a property post on Instagram")
    assert t_weak == "weak_interest_signal"
    t_exp, ev_exp = classify_buyer_intent_5tier("Looking to buy a 2 BHK flat in Indore", "https://forum.example/p1")
    assert t_exp == "explicit_requirement" and "forum.example" in ev_exp
    t_act, _ = classify_buyer_intent_5tier("Company announced a new product launch in Indore", "https://news.example/n1")
    assert t_act == "active_buying_signal"

    bus = _FakeBus()

    def _mock_search(q: str) -> dict:
        return {
            "ok": True,
            "query": q,
            "search_url": "https://search.example/?q=test",
            "results": [
                {"title": "Malwa Foods Pvt Ltd - Official", "url": "https://malwafoods.example", "snippet": "Manufacturing packaged snacks in Indore."},
                {"title": "NoContact Factory", "url": "https://nocontact.example", "snippet": "Factory website without email or phone."},
                {"title": "OSM Skip", "url": "https://www.openstreetmap.org/node/99", "snippet": "Map node"},
            ],
            "error": "",
        }

    def _mock_fetch(url: str) -> dict:
        if "malwafoods" in url:
            return {"ok": True, "text": "Reach sales@malwafoods.example or +91 98260 33445. New product launch next month.", "error": ""}
        return {"ok": True, "text": "Coming soon.", "error": ""}

    runner = UniversalLeadResearchRunner()
    out = runner.run(
        "Mediazz Hub: Find 5 manufacturing brands in Indore needing product photography and promotional reels",
        desired_quantity=5,
        search_fn=_mock_search,
        page_fetcher=_mock_fetch,
        message_bus=bus,
    )
    assert out["ok"] is True
    assert out["handoff_status"] == "delivered"
    assert len(bus.messages) == 1
    assert bus.messages[0]["receiver"] == "DataExcelAgent"

    ho = out["handoff"]
    assert ho["stats"]["total_raw_records"] == 2
    assert ho["stats"]["complete_leads"] == 1
    assert ho["stats"]["incomplete_leads"] == 1
    assert ho["stats"]["with_phone"] == 1
    assert ho["stats"]["with_email"] == 1
    assert all("openstreetmap.org" not in u for u in out["visited_urls"])

    # Every raw record has all 20 canonical fields
    for rec in ho["raw_records"]:
        for f in UNIVERSAL_LEAD_FIELDS:
            assert f in rec

    # Summary includes required metrics
    assert "Complete leads:** 1" in out["summary"]
    assert "Incomplete leads:** 1" in out["summary"]
    assert "Excel Agent handoff:** delivered" in out["summary"]


def test_control_plane_43_skills_and_strategy_preview_api(tmp_path: Path) -> None:
    db_path = tmp_path / "cp_univ.db"
    app, db = cp_app.create_control_plane_app(db_path=db_path, signing_secret="universal-secret-key-123456")
    try:
        client = TestClient(app)
        client.post("/api/admin/auth/setup", json={"email": "u@test.local", "password": "StrongPassword!123", "enable_mfa": False})
        tok = client.post("/api/admin/auth/login", json={"email": "u@test.local", "password": "StrongPassword!123"}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        cfg = client.get("/api/admin/agents/BrowserResearchAgent/universal-lead-config", headers=hdr)
        assert cfg.status_code == 200
        body = cfg.json()
        assert body["total_skills"] == 43  # 11 original + 32 universal
        assert len(body["source_adapters"]) == 7

        plan = client.post(
            "/api/admin/agents/BrowserResearchAgent/plan-lead-strategy",
            headers=hdr,
            json={"prompt": "Find 50 people in Indore looking to buy a 2 BHK residential property", "desired_quantity": 50},
        )
        assert plan.status_code == 200
        pb = plan.json()
        assert pb["profile"]["offering_type"] == "real_estate"
        assert pb["strategy"]["uses_openstreetmap"] is False
        assert "community_discussions" in pb["strategy"]["queries_by_source"]
    finally:
        db.close()
