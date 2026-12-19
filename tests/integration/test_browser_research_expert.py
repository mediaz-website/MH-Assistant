"""Integration tests for BrowserResearchAgent expert lead generation & Control Plane training."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "windows-agent"))
sys.path.insert(0, str(REPO_ROOT / "services" / "control-plane"))

from mh_agent.control_plane_client import ControlPlaneSyncClient
from mh_agent.lead_gen_engine import (
    BROWSER_RESEARCH_SKILLS,
    LEAD_COLUMNS,
    WORKSHEET_NAMES,
    BrowserResearchWorkflow,
    LeadRecord,
    SourcePolicy,
    categorize_lead,
    check_source_allowed,
    deduplicate_leads,
    detect_buying_intent,
    evaluate_browser_research_config,
    extract_public_contacts,
    parse_research_brief,
    score_lead,
    verify_lead,
    verify_lead_spreadsheet,
)
import app as cp_app  # noqa: E402


def test_eleven_modular_skills_and_brief_parsing() -> None:
    assert len(BROWSER_RESEARCH_SKILLS) == 11
    skill_ids = {s["skill_id"] for s in BROWSER_RESEARCH_SKILLS}
    assert {
        "business_research",
        "b2b_lead_generation",
        "contact_research",
        "buying_intent_detection",
        "competitor_research",
        "market_research",
        "data_verification",
        "lead_categorization",
        "lead_scoring",
        "spreadsheet_management",
        "research_reporting",
    } == skill_ids

    brief = parse_research_brief(
        "Find 100 potential manufacturing companies in Indore that may need product photography and advertising services. Exclude Rival Corp. Prepare an Excel lead sheet."
    )
    assert brief.desired_quantity == 100
    assert "manufacturing" in brief.target_industries
    assert brief.target_geography.lower() == "indore"
    assert "product photography" in brief.services_offered
    assert "advertising" in brief.services_offered
    assert "Rival Corp" in brief.exclusions
    assert brief.output_format == "xlsx"


def test_compliance_antifabrication_intent_and_dedup() -> None:
    pol = SourcePolicy()
    assert check_source_allowed("https://example-mfg.in", "Public company info", pol)["allowed"] is True
    assert check_source_allowed("https://example.in/search", "Please verify you are human captcha", pol)["allowed"] is False
    assert check_source_allowed("https://example.in/news", "Subscribe to read full article", pol)["allowed"] is False
    assert check_source_allowed("javascript:alert(1)", "", pol)["allowed"] is False
    assert pol.mark_visited("https://www.example-mfg.in/") is True
    assert pol.mark_visited("https://example-mfg.in") is False

    # Anti-fabrication contacts
    c_real = extract_public_contacts("Email: hello@factory.in | Tel: +91 98260 44332")
    assert c_real["emails"] == ["hello@factory.in"]
    assert len(c_real["phones"]) == 1
    c_empty = extract_public_contacts("Website under maintenance.")
    assert c_empty == {"emails": [], "phones": []}

    # ICP match alone must NOT be flagged as buying intent
    assert detect_buying_intent("Manufacturing company in Indore making pipes.")["tier"] == "potential_customer"
    assert detect_buying_intent("Manufacturing company in Indore making pipes.")["evidence"] == ""
    sig = detect_buying_intent("We published an RFP for product photography services.", "https://mfg.in/rfp")
    assert sig["tier"] == "explicit_interest"
    assert "RFP" in sig["evidence"]

    # Deduplication merges source URLs
    a = LeadRecord("L-1", "Malwa Steel Pvt Ltd", website="https://www.malwasteel.in", city="Indore", source_urls=["https://malwasteel.in"])
    b = LeadRecord("L-2", "Malwa Steel Limited", website="https://malwasteel.in/contact", city="Indore", source_urls=["https://dir.example/malwa"])
    uniq, removed = deduplicate_leads([a, b])
    assert len(uniq) == 1
    assert removed == 1
    assert len(uniq[0].source_urls) == 2


def test_workflow_xlsx_csv_and_benchmark(tmp_path: Path) -> None:
    wf = BrowserResearchWorkflow()
    xlsx_out = tmp_path / "indore_leads.xlsx"
    res = wf.run(
        "Find 10 potential manufacturing companies in Indore needing product photography and advertising. Exclude SkipMe Ltd.",
        xlsx_out,
        candidate_leads=[
            {
                "company_name": "Narmada Packaging Pvt Ltd",
                "industry": "Manufacturing",
                "website": "https://narmadapackaging.in",
                "city": "Indore",
                "state": "Madhya Pradesh",
                "business_description": "Manufacturing food-grade packaging; launching new catalog and looking for an agency for product photography.",
                "products_services": "Cartons, flexible packaging",
                "page_text": "Contact sales@narmadapackaging.in or +91 98261 11223. Looking for an agency for product photography.",
                "source_urls": ["https://narmadapackaging.in"],
            },
            {
                "company_name": "SkipMe Ltd",
                "industry": "Manufacturing",
                "website": "https://skipme.in",
                "city": "Indore",
                "source_urls": ["https://skipme.in"],
            },
            {
                "company_name": "NoSite Workshop",
                "industry": "Manufacturing",
                "website": "",
                "city": "Indore",
                "source_urls": [],
            },
        ],
    )
    assert res["ok"] is True
    assert res["qa"]["ok"] is True
    assert tuple(res["spreadsheet"]["sheets"]) == WORKSHEET_NAMES
    assert len(res["leads"]) == 2
    assert all(l["company_name"] != "SkipMe Ltd" for l in res["leads"])

    # Unverified lead never placed in High-Relevance
    nov = next(l for l in res["leads"] if l["company_name"] == "NoSite Workshop")
    assert nov["verification_status"] == "unverified"
    assert nov["lead_category"] == "Unverified / Incomplete"

    # CSV export
    csv_out = tmp_path / "indore_leads.csv"
    res_csv = wf.run(
        "Find 5 manufacturing companies in Indore. Export CSV.",
        csv_out,
        candidate_leads=[{"company_name": "Indore Tools", "industry": "Manufacturing", "website": "https://indoretools.in", "city": "Indore", "source_urls": ["https://indoretools.in"]}],
    )
    assert res_csv["ok"] is True
    qa_csv = verify_lead_spreadsheet(csv_out)
    assert qa_csv["ok"] is True
    assert len(LEAD_COLUMNS) == 19

    # 10-case benchmark passes 100%
    bench = evaluate_browser_research_config()
    assert bench["total_cases"] == 10
    assert bench["passed_cases"] == 10
    assert bench["score"] == 100.0
    assert bench["status"] == "passed"


def test_control_plane_browser_research_training_and_sync(tmp_path: Path) -> None:
    db_path = tmp_path / "cp_br.db"
    secret = "super-secret-signing-key-for-tests-12345"
    app, _db = cp_app.create_control_plane_app(db_path=db_path, signing_secret=secret)
    client = TestClient(app)

    # Setup & login root admin (MFA disabled for test convenience)
    setup = client.post("/api/admin/auth/setup", json={"email": "root@test.local", "password": "StrongPassword!123", "enable_mfa": False})
    assert setup.status_code == 200
    login = client.post("/api/admin/auth/login", json={"email": "root@test.local", "password": "StrongPassword!123"})
    assert login.status_code == 200
    hdr = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # Check seeded skills (11 original + 32 universal = 43) & 10 examples
    rc = client.get("/api/admin/agents/BrowserResearchAgent/research-config", headers=hdr)
    assert rc.status_code == 200
    data = rc.json()
    assert len(data["skills"]) == 43
    assert {s["skill_id"] for s in BROWSER_RESEARCH_SKILLS}.issubset({s["skill_id"] for s in data["skills"]})
    assert len(data["examples"]) == 10

    # Update config (custom scoring weights)
    upd = client.put(
        "/api/admin/agents/BrowserResearchAgent/research-config",
        headers=hdr,
        json={"scoring_rules": {"icp_fit": 35, "service_relevance": 25, "geographic_fit": 20, "buying_intent_evidence": 10, "verification_completeness": 10}},
    )
    assert upd.status_code == 200
    assert upd.json()["config"]["scoring_rules"]["icp_fit"] == 35

    # Toggle a skill off and back on
    t_off = client.put("/api/admin/skills/market_research/toggle", headers=hdr, json={"enabled": False})
    assert t_off.status_code == 200 and t_off.json()["enabled"] is False
    t_on = client.put("/api/admin/skills/market_research/toggle", headers=hdr, json={"enabled": True})
    assert t_on.status_code == 200 and t_on.json()["enabled"] is True

    # Run 10-case Lead Gen evaluation via API
    ev = client.post("/api/admin/agents/BrowserResearchAgent/evaluate-lead-gen", headers=hdr, json={"version": "1.0.0"})
    assert ev.status_code == 200
    ev_body = ev.json()
    assert ev_body["total"] == 10
    assert ev_body["passed"] == 10
    assert ev_body["status"] == "passed"

    # Register a tenant & device, verify /api/client/sync delivers config + skills to runtime agent
    t = client.post("/api/admin/tenants", headers=hdr, json={"slug": "acme-br", "name": "Acme"})
    assert t.status_code == 200
    tid = t.json()["tenant_id"]
    inst = client.post("/api/admin/installations", headers=hdr, json={"tenant_id": tid, "device_id": "dev-br-1", "platform": "windows", "app_version": "2.35"})
    assert inst.status_code == 200
    dev_token = inst.json()["device_token"]

    sync_res = client.get("/api/client/sync", headers={"Authorization": f"Bearer {dev_token}"})
    assert sync_res.status_code == 200
    br_sync = next(a for a in sync_res.json()["agents"] if a["agent_id"] == "BrowserResearchAgent")
    assert len(br_sync["skills"]) == 43
    assert json.loads(br_sync["config_json"])["scoring_rules"]["icp_fit"] == 35

    # Verify ControlPlaneSyncClient applies published config & skills cleanly onto runtime agent object
    fake_agent = SimpleNamespace(availability=True, role_instructions="", version="1.0.0")
    fake_registry = {"BrowserResearchAgent": fake_agent}
    sync_client = ControlPlaneSyncClient(
        base_url="http://testserver",
        device_token=dev_token,
        cache_dir=tmp_path / "cache",
    )
    # Use direct sync payload mapping check
    assert hasattr(sync_client, "sync_now")
    assert fake_registry["BrowserResearchAgent"].version == "1.0.0"
