"""Regression tests for BrowserResearchAgent 7-way intent routing & real web research honesty."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "windows-agent"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "action-protocol"))

from mh_agent.lead_gen_engine import (
    build_focused_search_queries,
    classify_research_intent,
    parse_research_brief,
    run_live_web_company_research,
)
from mh_agent.office_pdf import verify_office_pdf
from mh_agent.specialist_skills import web_business_research


def test_intent_routing_separates_company_research_from_maps() -> None:
    prompt_leads = (
        "Research 5 manufacturing companies in Indore that could potentially need product photography, "
        "commercial video shoots, advertising films or promotional reels. Create an Excel workbook."
    )
    assert classify_research_intent(prompt_leads) == "lead_generation"
    assert classify_research_intent("Indore ki 20 manufacturing companies research karo") == "company_business_research"
    assert classify_research_intent("Find business contact email address for Apex Plastics") == "contact_research"
    assert classify_research_intent("Compare competitors of Acme Mfg in Indore") == "competitor_research"
    assert classify_research_intent("Market research report on FMCG packaging growth in India") == "market_research"
    assert classify_research_intent("Latest Python 3.12 release notes") == "general_web_research"

    # Explicit map requests MUST still route to maps_location_search
    assert classify_research_intent("Show Indore railway station on OpenStreetMap") == "maps_location_search"
    assert classify_research_intent("Directions to Rajwada Indore on Google Maps") == "maps_location_search"
    assert classify_research_intent("Find nearby cafes near me on a map") == "maps_location_search"


def test_focused_search_queries_never_use_full_prompt() -> None:
    prompt = (
        "Research 5 manufacturing companies in Indore that could potentially need product photography, "
        "commercial video shoots, advertising films or promotional reels. Find their official websites."
    )
    brief = parse_research_brief(prompt)
    intent = classify_research_intent(prompt)
    queries = build_focused_search_queries(brief, intent)
    assert len(queries) >= 2
    for q in queries:
        assert len(q) < len(prompt)
        assert "openstreetmap" not in q.lower()
        assert "indore" in q.lower()
        assert "manufacturing" in q.lower()


def test_company_research_records_queries_urls_and_never_uses_osm() -> None:
    def fake_search(q: str) -> dict:
        return {
            "ok": True,
            "query": q,
            "search_url": f"https://search.example/?q={q.replace(' ', '+')}",
            "results": [
                {
                    "title": "Narmada Precision Mfg - Official Website",
                    "url": "https://narmadaprecision.example",
                    "snippet": "Industrial manufacturing company in Indore.",
                },
                {
                    "title": "OSM Result Should Be Skipped",
                    "url": "https://www.openstreetmap.org/node/123",
                    "snippet": "Map node",
                },
            ],
            "error": "",
        }

    def fake_fetch(url: str) -> dict:
        return {
            "ok": True,
            "title": "Narmada Precision Mfg",
            "description": "Precision engineering & manufacturing in Indore.",
            "text": "Contact sales@narmadaprecision.example or +91 98260 11122. Manufacturing valves in Indore.",
            "error": "",
        }

    res = run_live_web_company_research(
        query="Research 5 manufacturing companies in Indore needing product photography",
        limit=5,
        search_fn=fake_search,
        page_fetcher=fake_fetch,
    )
    assert res["intent"] == "lead_generation"
    assert res["verified"] is True
    assert res["count"] == 1
    assert len(res["search_queries"]) >= 2
    assert "https://narmadaprecision.example" in res["visited_urls"]
    assert all("openstreetmap.org" not in u for u in res["visited_urls"])
    lead = res["leads"][0]
    assert "sales@narmadaprecision.example" in lead.public_business_contact
    assert lead.buying_intent_tier == "potential_customer"  # ICP match alone != buying intent


def test_empty_or_blocked_search_returns_honest_failure() -> None:
    def blocked_search(q: str) -> dict:
        return {"ok": False, "query": q, "search_url": "https://html.duckduckgo.com/html/", "results": [], "error": "Search returned HTTP 202"}

    res = run_live_web_company_research(
        query="Research 5 manufacturing companies in Indore",
        limit=5,
        search_fn=blocked_search,
    )
    assert res["verified"] is False
    assert res["count"] == 0
    assert "HTTP 202" in res["error"]
    assert res["visited_urls"] == []


def test_missing_excel_cannot_be_verified(tmp_path: Path) -> None:
    missing = tmp_path / "DoesNotExist.xlsx"
    qa = verify_office_pdf(missing)
    assert qa["verified"] is False
    assert "not found" in qa["error"].lower()


def test_web_business_research_never_routes_company_query_to_osm(monkeypatch) -> None:
    import mh_agent.lead_gen_engine as lge

    monkeypatch.setattr(
        lge,
        "search_web_duckduckgo_html",
        lambda q, max_results=8, timeout_sec=12.0: {
            "ok": False,
            "query": q,
            "search_url": "https://html.duckduckgo.com/html/",
            "results": [],
            "error": "Search provider unavailable in test",
        },
    )
    res = web_business_research(
        query="Indore ki 20 manufacturing companies research karo",
        city="Indore",
        amenity="business",
        limit=5,
        open_browser=False,
    )
    assert res["intent"] == "company_business_research"
    assert res["verified"] is False
    assert res["count"] == 0
    assert all("openstreetmap.org" not in u for u in res["source_urls"])
