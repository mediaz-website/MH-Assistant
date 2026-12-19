"""Integration tests for 9-sheet DataExcelAgent bulk lead workbook, 5-category quality, 10-factor scoring & Google Sheets gate."""

from __future__ import annotations

import sys
from pathlib import Path

from openpyxl import load_workbook

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "windows-agent"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "action-protocol"))

from mh_agent.data_excel_lead_workbook import (
    BULK_LEAD_COLUMNS,
    NINE_SHEET_NAMES,
    build_9sheet_lead_workbook,
    clean_and_classify_bulk_leads,
    export_leads_to_google_sheets,
    extract_target_cities,
    normalize_email,
    normalize_phone,
    verify_9sheet_lead_workbook,
)
from mh_agent.lead_gen_engine import classify_research_intent


def test_normalization_and_multi_city() -> None:
    assert normalize_phone("98260 12345") == "+91-9826012345"
    assert normalize_phone("+91 98260 12345") == "+91-9826012345"
    assert normalize_phone("Not Found") == ""
    assert normalize_email("Sales@Acme.IN ") == "sales@acme.in"
    assert normalize_email("invalid-email") == ""
    assert set(extract_target_cities("Find distributors in Indore, Bhopal and Pune")) == {"Indore", "Bhopal", "Pune"}


def test_clothing_b2b_d2c_dedup_quality_and_9sheet_xlsx(tmp_path: Path) -> None:
    raw = [
        # Ordinary boutique matching ICP -> HIGH POTENTIAL (NOT Buying Intent!)
        {
            "person_or_company_name": "Royal Boutique Indore",
            "business_name": "Royal Boutique",
            "lead_type": "retailer",
            "industry": "fashion",
            "sub_industry": "boutique",
            "location": "Indore",
            "public_phone": "98260 11111",
            "public_email": "info@royalboutique.example",
            "website": "https://www.royalboutique.example",
            "product_or_service_interest": "designer dresses wholesale",
            "buyer_intent_type": "potential_customer",
            "source_platform": "b2b_directories",
            "source_url": "https://dir.example/royal",
            "contact_source_url": "https://royalboutique.example/contact",
            "contact_verification_status": "verified",
        },
        # Duplicate of Royal Boutique -> merged & audited in Rejected & Duplicates
        {
            "person_or_company_name": "Royal Boutique Pvt Ltd",
            "business_name": "Royal Boutique",
            "lead_type": "retailer",
            "industry": "fashion",
            "location": "Indore",
            "website": "https://royalboutique.example/about",
            "source_platform": "search_engines",
            "source_url": "https://search.example/royal-2",
        },
        # Public D2C/wholesale post asking for designer dresses -> BUYING INTENT
        {
            "person_or_company_name": "Meera Fashion House",
            "business_name": "Meera Fashion House",
            "lead_type": "wholesaler",
            "industry": "fashion",
            "location": "Mumbai",
            "public_phone": "+91 98200 22222",
            "buyer_intent_type": "explicit_requirement",
            "buyer_intent_evidence": "Public post: Looking for wholesale designer dresses supplier in Mumbai",
            "source_platform": "community_discussions",
            "source_url": "https://forum.example/post/42",
            "contact_source_url": "https://forum.example/post/42",
        },
        # Missing usable contact -> INCOMPLETE
        {
            "person_or_company_name": "NoContact Apparel",
            "business_name": "NoContact Apparel",
            "lead_type": "business",
            "industry": "fashion",
            "location": "Pune",
            "source_platform": "search_engines",
            "source_url": "https://nocontact.example",
        },
        # Invalid identity -> REJECTED
        {
            "person_or_company_name": "",
            "industry": "fashion",
            "location": "Indore",
            "source_url": "https://bad.example",
        },
    ]

    cleaned = clean_and_classify_bulk_leads(
        raw,
        target_industries=["fashion", "apparel"],
        target_locations=["Indore", "Mumbai", "Pune"],
    )
    assert len(cleaned["all_raw"]) == 5
    assert len(cleaned["unique_cleaned"]) == 3
    assert len(cleaned["buying_intent"]) == 1
    assert cleaned["buying_intent"][0]["person_or_company_name"] == "Meera Fashion House"
    assert len(cleaned["high_potential"]) == 1
    assert cleaned["high_potential"][0]["person_or_company_name"] == "Royal Boutique Indore"
    # Duplicate merged alternate source URL
    assert "search.example/royal-2" in cleaned["high_potential"][0]["source_url"]
    assert len(cleaned["incomplete"]) == 1
    assert len(cleaned["rejected_and_duplicates"]) == 2

    out_xlsx = tmp_path / "Universal_Bulk_Leads.xlsx"
    gen = build_9sheet_lead_workbook(
        cleaned,
        out_xlsx,
        research_objective="Clothing manufacturer B2B & D2C lead discovery",
        fetch_errors=["1 source skipped due to HTTP 202"],
    )
    assert gen["ok"] is True
    assert tuple(gen["sheets"]) == NINE_SHEET_NAMES

    qa = verify_9sheet_lead_workbook(out_xlsx)
    assert qa["verified"] is True
    assert qa["raw_rows"] == 5
    assert qa["verified_rows"] == 2
    assert qa["buying_intent_rows"] == 1
    assert qa["incomplete_rows"] == 1
    assert qa["rejected_rows"] == 2
    assert qa["filters_enabled"] is True

    # Confirm actual hyperlink present on Verified Leads website cell
    wb = load_workbook(out_xlsx)
    try:
        web_col = BULK_LEAD_COLUMNS.index("website") + 1
        cell = wb["Verified Leads"].cell(row=2, column=web_col)
        assert cell.hyperlink is not None
        assert "royalboutique.example" in cell.hyperlink.target
    finally:
        wb.close()


def test_google_sheets_honest_unauth_and_osm_guard(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GOOGLE_SHEETS_ACCESS_TOKEN", raising=False)
    gs = export_leads_to_google_sheets({"all_raw": []})
    assert gs["ok"] is False
    assert gs["status"] == "not_configured"
    assert gs["tested"] is False

    assert verify_9sheet_lead_workbook(tmp_path / "missing.xlsx")["verified"] is False
    assert classify_research_intent("Research clothing distributors in Indore and Surat") != "maps_location_search"
