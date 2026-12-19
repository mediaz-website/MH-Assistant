"""DataExcelAgent — 9-Sheet Universal Bulk Lead Workbook Builder & Read-Back QA.

Reuses openpyxl (no duplicate Excel engine). Preserves raw research records separately
from cleaned, deduplicated, categorized, and scored records.
Supports Google Sheets API export when an authorized OAuth/service token is present
(zero mandatory Gemini dependency; honest unauthenticated status when not configured).
"""

from __future__ import annotations

import datetime as dt
import os
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

# ---------------------------------------------------------------------------
# 1. Canonical 24-Field Bulk Lead Schema & 9 Sheet Names
# ---------------------------------------------------------------------------

BULK_LEAD_COLUMNS: tuple[str, ...] = (
    "lead_id",
    "person_or_company_name",
    "business_name",
    "lead_type",
    "industry",
    "sub_industry",
    "location",
    "country",
    "public_phone",
    "public_email",
    "website",
    "public_profile_url",
    "product_or_service_interest",
    "buyer_persona",
    "buyer_intent_type",
    "buyer_intent_evidence",
    "lead_category",
    "lead_score",
    "score_reason",
    "source_platform",
    "source_url",
    "contact_source_url",
    "contact_verification_status",
    "research_date",
    "completeness_status",
    "extraction_notes",
)

NINE_SHEET_NAMES: tuple[str, ...] = (
    "All Raw Leads",
    "Verified Leads",
    "High Potential",
    "Buying Intent",
    "Potential Leads",
    "Incomplete Leads",
    "Rejected & Duplicates",
    "Research Summary",
    "Source Summary",
)

DEFAULT_10FACTOR_WEIGHTS: dict[str, int] = {
    "icp_relevance": 15,
    "product_service_match": 15,
    "geographic_relevance": 10,
    "buyer_type_match": 10,
    "contact_availability": 10,
    "contact_verification": 10,
    "evidence_quality": 10,
    "buying_intent_strength": 10,
    "source_reliability": 5,
    "data_completeness": 5,
}

# ---------------------------------------------------------------------------
# 2. Normalization, Deduplication, 5-Category Quality & 10-Factor Scoring
# ---------------------------------------------------------------------------

def normalize_phone(phone: str) -> str:
    raw = (phone or "").strip()
    if not raw or raw.lower() in {"unknown", "unverified", "not found", "n/a"}:
        return ""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91-{digits}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+91-{digits[2:]}"
    return raw if len(digits) >= 7 else ""


def normalize_email(email: str) -> str:
    raw = (email or "").strip().lower()
    if re.match(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$", raw):
        return raw
    return ""


def normalize_company_name(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip())


def _dedup_key(rec: dict[str, Any]) -> str:
    web = str(rec.get("website") or "").lower().strip()
    web = re.sub(r"^https?://(www\.)?", "", web).split("/")[0]
    name = re.sub(r"\b(pvt|private|ltd|limited|llp|inc|corp|co|india)\b", "", str(rec.get("business_name") or rec.get("person_or_company_name") or "").lower())
    name = re.sub(r"[^a-z0-9]+", "", name)
    loc = re.sub(r"[^a-z0-9]+", "", str(rec.get("location") or "").lower())
    return web if web else f"{name}|{loc}"


def score_lead_10factor(
    rec: dict[str, Any],
    *,
    target_industries: list[str] | None = None,
    target_locations: list[str] | None = None,
    weights: dict[str, int] | None = None,
) -> tuple[int, str, dict[str, int]]:
    """Compute explainable 0-100 score across 10 configurable factors."""
    w = {**DEFAULT_10FACTOR_WEIGHTS, **(weights or {})}
    total_w = sum(max(0, int(v)) for v in w.values()) or 100
    blob = f"{rec.get('industry', '')} {rec.get('sub_industry', '')} {rec.get('product_or_service_interest', '')} {rec.get('buyer_persona', '')} {rec.get('extraction_notes', '')}".lower()

    bd: dict[str, int] = {}
    t_inds = [i.lower() for i in (target_industries or []) if i]
    bd["icp_relevance"] = w["icp_relevance"] if (t_inds and any(i in blob for i in t_inds)) else round(w["icp_relevance"] * (0.5 if rec.get("industry") and rec.get("industry") != "Unknown" else 0.1))
    bd["product_service_match"] = w["product_service_match"] if rec.get("product_or_service_interest") and rec.get("product_or_service_interest") != "Unknown" else round(w["product_service_match"] * 0.2)

    t_locs = [l.lower() for l in (target_locations or []) if l]
    loc_str = f"{rec.get('location', '')} {rec.get('country', '')}".lower()
    bd["geographic_relevance"] = w["geographic_relevance"] if (t_locs and any(l in loc_str for l in t_locs)) else round(w["geographic_relevance"] * (0.4 if loc_str.strip() else 0.0))
    bd["buyer_type_match"] = w["buyer_type_match"] if rec.get("lead_type") in {"business", "individual", "distributor", "wholesaler", "retailer", "institution", "brand"} else 0

    has_phone = bool(rec.get("public_phone"))
    has_email = bool(rec.get("public_email"))
    has_prof = bool(rec.get("public_profile_url"))
    bd["contact_availability"] = w["contact_availability"] if (has_phone and has_email) else (round(w["contact_availability"] * 0.7) if (has_phone or has_email) else (round(w["contact_availability"] * 0.4) if has_prof else 0))

    cv = str(rec.get("contact_verification_status") or "").lower()
    bd["contact_verification"] = w["contact_verification"] if cv == "verified" else (round(w["contact_verification"] * 0.5) if cv == "partial" else 0)

    has_ev = bool(rec.get("buyer_intent_evidence"))
    has_src = bool(rec.get("source_url"))
    bd["evidence_quality"] = w["evidence_quality"] if (has_ev and has_src) else (round(w["evidence_quality"] * 0.5) if has_src else 0)

    bi = str(rec.get("buyer_intent_type") or "").lower()
    bd["buying_intent_strength"] = w["buying_intent_strength"] if bi == "explicit_requirement" else (round(w["buying_intent_strength"] * 0.75) if bi == "active_buying_signal" else (round(w["buying_intent_strength"] * 0.25) if bi == "potential_customer" else 0))
    bd["source_reliability"] = w["source_reliability"] if has_src else 0

    filled = sum(1 for k in ("person_or_company_name", "industry", "location", "public_phone", "public_email", "website", "source_url") if rec.get(k) and str(rec.get(k)).lower() not in {"unknown", "unverified"})
    bd["data_completeness"] = round(w["data_completeness"] * (filled / 7.0))

    score = max(0, min(100, round(sum(bd.values()) * 100 / total_w)))
    reason = f"{score}/100 (" + ", ".join(f"{k[:4]}:{v}" for k, v in bd.items()) + ")"
    if bi not in {"explicit_requirement", "active_buying_signal"}:
        reason += " | ICP match only (no confirmed buying intent)"
    return score, reason, bd


def clean_and_classify_bulk_leads(
    raw_records: list[dict[str, Any]],
    *,
    target_industries: list[str] | None = None,
    target_locations: list[str] | None = None,
    scoring_weights: dict[str, int] | None = None,
    high_potential_min_score: int = 65,
) -> dict[str, Any]:
    """Clean, normalize, deduplicate (merging sources), classify into 5 categories, and score."""
    all_raw: list[dict[str, Any]] = []
    seen: dict[str, dict[str, Any]] = {}
    unique_cleaned: list[dict[str, Any]] = []
    rejected_and_dups: list[dict[str, Any]] = []

    for idx, orig in enumerate(raw_records, start=1):
        raw_copy = {c: orig.get(c, "") for c in BULK_LEAD_COLUMNS}
        raw_copy["lead_id"] = str(orig.get("lead_id") or f"RL-{idx:04d}")
        raw_copy["research_date"] = str(orig.get("research_date") or dt.date.today().isoformat())
        all_raw.append(raw_copy)

        rec = dict(raw_copy)
        rec["person_or_company_name"] = normalize_company_name(str(rec.get("person_or_company_name") or ""))
        rec["business_name"] = normalize_company_name(str(rec.get("business_name") or rec["person_or_company_name"]))
        rec["public_phone"] = normalize_phone(str(rec.get("public_phone") or ""))
        rec["public_email"] = normalize_email(str(rec.get("public_email") or ""))
        rec["country"] = str(rec.get("country") or ("India" if "indore" in str(rec.get("location") or "").lower() else "Unknown"))
        rec["sub_industry"] = str(rec.get("sub_industry") or "")
        rec["buyer_persona"] = str(rec.get("buyer_persona") or "")

        # Reject records without any valid name/identity
        if not rec["person_or_company_name"] or rec["person_or_company_name"].lower() in {"unknown", "n/a", "test", "fake"}:
            rec["lead_category"] = "REJECTED"
            rec["extraction_notes"] = (str(rec.get("extraction_notes") or "") + "; Rejected: invalid/missing identity").strip("; ")
            rejected_and_dups.append(rec)
            continue

        # Deduplicate while preserving source evidence
        dk = _dedup_key(rec)
        if dk in seen:
            existing = seen[dk]
            # Merge missing contact fields & preserve alternate source URL
            for f in ("public_phone", "public_email", "website", "public_profile_url", "buyer_intent_evidence"):
                if not existing.get(f) and rec.get(f):
                    existing[f] = rec[f]
            alt_url = str(rec.get("source_url") or "")
            if alt_url and alt_url not in str(existing.get("source_url") or ""):
                existing["source_url"] = f"{existing.get('source_url', '')}; {alt_url}".strip("; ")
            rec["lead_category"] = "REJECTED"
            rec["extraction_notes"] = f"Duplicate merged into {existing['lead_id']}"
            rejected_and_dups.append(rec)
            continue

        has_contact = bool(rec["public_phone"] or rec["public_email"] or rec["public_profile_url"])
        has_source = bool(str(rec.get("source_url") or "").strip())
        if has_contact and has_source:
            rec["completeness_status"] = "complete"
            if not rec.get("contact_verification_status") or rec["contact_verification_status"] == "unverified":
                rec["contact_verification_status"] = "verified" if rec.get("contact_source_url") else "partial"
        else:
            rec["completeness_status"] = "incomplete"
            rec["contact_verification_status"] = "unverified"

        score, reason, _bd = score_lead_10factor(
            rec,
            target_industries=target_industries,
            target_locations=target_locations,
            weights=scoring_weights,
        )
        rec["lead_score"] = score
        rec["score_reason"] = reason

        bi = str(rec.get("buyer_intent_type") or "").lower()
        has_ev = bool(str(rec.get("buyer_intent_evidence") or "").strip())
        if bi in {"explicit_requirement", "active_buying_signal"} and has_ev and has_source:
            rec["lead_category"] = "BUYING INTENT"
        elif rec["completeness_status"] == "incomplete":
            rec["lead_category"] = "INCOMPLETE"
        elif score >= high_potential_min_score and rec["contact_verification_status"] in {"verified", "partial"}:
            rec["lead_category"] = "HIGH POTENTIAL"
        else:
            rec["lead_category"] = "POTENTIAL"

        seen[dk] = rec
        unique_cleaned.append(rec)

    verified = [r for r in unique_cleaned if r["completeness_status"] == "complete" and r["contact_verification_status"] in {"verified", "partial"}]
    high_pot = [r for r in unique_cleaned if r["lead_category"] == "HIGH POTENTIAL"]
    buying = [r for r in unique_cleaned if r["lead_category"] == "BUYING INTENT"]
    potential = [r for r in unique_cleaned if r["lead_category"] == "POTENTIAL"]
    incomplete = [r for r in unique_cleaned if r["lead_category"] == "INCOMPLETE"]

    return {
        "all_raw": all_raw,
        "unique_cleaned": unique_cleaned,
        "verified": verified,
        "high_potential": high_pot,
        "buying_intent": buying,
        "potential": potential,
        "incomplete": incomplete,
        "rejected_and_duplicates": rejected_and_dups,
    }


def extract_target_cities(text: str) -> list[str]:
    """Extract one or more target cities for multi-city research."""
    known = ("indore", "bhopal", "mumbai", "pune", "delhi", "noida", "gurgaon", "bengaluru", "bangalore", "hyderabad", "ahmedabad", "surat", "jaipur", "chennai", "kolkata", "nagpur", "lucknow", "ujjain")
    low = (text or "").lower()
    return [c.title() for c in known if re.search(rf"\b{c}\b", low)]


# ---------------------------------------------------------------------------
# 3. 9-Sheet Professional XLSX Workbook Builder + Read-Back QA Verifier
# ---------------------------------------------------------------------------

def build_9sheet_lead_workbook(
    cleaned_data: dict[str, Any],
    output_path: Path | str,
    *,
    research_objective: str = "",
    fetch_errors: list[str] | None = None,
) -> dict[str, Any]:
    """Build the 9-sheet formatted XLSX workbook with hyperlinks, filters & dropdown validations."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()

    hdr_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    hdr_font = Font(color="FFFFFF", bold=True, size=10)
    link_font = Font(color="2563EB", underline="single")
    wrap = Alignment(vertical="top", wrap_text=True)

    sheet_map: list[tuple[str, list[dict[str, Any]]]] = [
        ("All Raw Leads", cleaned_data.get("all_raw", [])),
        ("Verified Leads", cleaned_data.get("verified", [])),
        ("High Potential", cleaned_data.get("high_potential", [])),
        ("Buying Intent", cleaned_data.get("buying_intent", [])),
        ("Potential Leads", cleaned_data.get("potential", [])),
        ("Incomplete Leads", cleaned_data.get("incomplete", [])),
        ("Rejected & Duplicates", cleaned_data.get("rejected_and_duplicates", [])),
    ]

    link_cols = {BULK_LEAD_COLUMNS.index(c) + 1 for c in ("website", "public_profile_url", "source_url", "contact_source_url")}
    cat_col_letter = get_column_letter(BULK_LEAD_COLUMNS.index("lead_category") + 1)
    comp_col_letter = get_column_letter(BULK_LEAD_COLUMNS.index("completeness_status") + 1)

    for idx, (sname, rows) in enumerate(sheet_map):
        ws = wb.active if idx == 0 else wb.create_sheet(title=sname)
        ws.title = sname
        ws.append(list(BULK_LEAD_COLUMNS))
        for ci in range(1, len(BULK_LEAD_COLUMNS) + 1):
            c = ws.cell(row=1, column=ci)
            c.fill = hdr_fill
            c.font = hdr_font
            c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

        for r_idx, rec in enumerate(rows, start=2):
            ws.append([rec.get(col, "") for col in BULK_LEAD_COLUMNS])
            for ci in range(1, len(BULK_LEAD_COLUMNS) + 1):
                cell = ws.cell(row=r_idx, column=ci)
                cell.alignment = wrap
                if ci in link_cols:
                    val = str(cell.value or "").split(";")[0].strip()
                    if val.startswith(("http://", "https://")):
                        cell.hyperlink = val
                        cell.font = link_font

        ws.freeze_panes = "A2"
        last_col = get_column_letter(len(BULK_LEAD_COLUMNS))
        ws.auto_filter.ref = f"A1:{last_col}{max(1, len(rows) + 1)}"

        # Dropdown filter validations for easy Excel/Calc filtering
        if rows:
            dv_cat = DataValidation(type="list", formula1='"BUYING INTENT,HIGH POTENTIAL,POTENTIAL,INCOMPLETE,REJECTED"', allow_blank=True)
            dv_comp = DataValidation(type="list", formula1='"complete,incomplete"', allow_blank=True)
            ws.add_data_validation(dv_cat)
            ws.add_data_validation(dv_comp)
            dv_cat.add(f"{cat_col_letter}2:{cat_col_letter}{len(rows) + 1}")
            dv_comp.add(f"{comp_col_letter}2:{comp_col_letter}{len(rows) + 1}")

        for ci, col_name in enumerate(BULK_LEAD_COLUMNS, start=1):
            ws.column_dimensions[get_column_letter(ci)].width = 30 if col_name in {"buyer_intent_evidence", "score_reason", "source_url", "extraction_notes"} else 19

    # Sheet 8: Research Summary (strictly real computed counts)
    ws_sum = wb.create_sheet(title="Research Summary")
    ws_sum.append(["Metric", "Value"])
    for ci in (1, 2):
        ws_sum.cell(row=1, column=ci).fill = hdr_fill
        ws_sum.cell(row=1, column=ci).font = hdr_font
    sum_rows = [
        ("Research Date", dt.date.today().isoformat()),
        ("Research Objective", research_objective),
        ("Total Raw Leads Collected", len(cleaned_data.get("all_raw", []))),
        ("Total Unique Leads", len(cleaned_data.get("unique_cleaned", []))),
        ("Verified Leads", len(cleaned_data.get("verified", []))),
        ("High Potential Leads", len(cleaned_data.get("high_potential", []))),
        ("Buying Intent Leads", len(cleaned_data.get("buying_intent", []))),
        ("Potential Leads", len(cleaned_data.get("potential", []))),
        ("Incomplete Leads", len(cleaned_data.get("incomplete", []))),
        ("Rejected & Duplicates", len(cleaned_data.get("rejected_and_duplicates", []))),
        ("Research Failures Logged", len(fetch_errors or [])),
    ]
    for k, v in sum_rows:
        ws_sum.append([k, v])
    ws_sum.column_dimensions["A"].width = 32
    ws_sum.column_dimensions["B"].width = 64
    ws_sum.freeze_panes = "A2"

    # Sheet 9: Source Summary
    ws_src = wb.create_sheet(title="Source Summary")
    ws_src.append(["Source Platform", "Total Records", "Verified Records", "Verification Rate %"])
    for ci in range(1, 5):
        ws_src.cell(row=1, column=ci).fill = hdr_fill
        ws_src.cell(row=1, column=ci).font = hdr_font
    src_stats: dict[str, list[int]] = {}
    for rec in cleaned_data.get("unique_cleaned", []):
        sp = str(rec.get("source_platform") or "unknown")
        src_stats.setdefault(sp, [0, 0])
        src_stats[sp][0] += 1
        if rec.get("completeness_status") == "complete":
            src_stats[sp][1] += 1
    for sp, (tot, ver) in sorted(src_stats.items()):
        rate = round((ver / tot) * 100.0, 1) if tot else 0.0
        ws_src.append([sp, tot, ver, rate])
    ws_src.freeze_panes = "A2"
    ws_src.auto_filter.ref = f"A1:D{max(1, len(src_stats) + 1)}"
    for ci in range(1, 5):
        ws_src.column_dimensions[get_column_letter(ci)].width = 24

    wb.save(out)
    return {
        "ok": True,
        "path": str(out),
        "size_bytes": out.stat().st_size,
        "sheets": list(NINE_SHEET_NAMES),
        "counts": {k: v for k, v in sum_rows if isinstance(v, int)},
    }


def verify_9sheet_lead_workbook(path: Path | str) -> dict[str, Any]:
    """Independent QAAgent read-back verifier for the 9-sheet XLSX workbook."""
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        return {"verified": False, "error": f"Workbook missing or empty: {p}"}
    wb = load_workbook(p, read_only=False, data_only=True)
    try:
        missing = [s for s in NINE_SHEET_NAMES if s not in wb.sheetnames]
        if missing:
            return {"verified": False, "error": f"Missing sheets: {missing}", "sheets": wb.sheetnames}
        raw_rows = max(0, wb["All Raw Leads"].max_row - 1)
        sum_map = {
            str(wb["Research Summary"].cell(row=r, column=1).value or ""): wb["Research Summary"].cell(row=r, column=2).value
            for r in range(2, wb["Research Summary"].max_row + 1)
        }
        if int(sum_map.get("Total Raw Leads Collected") or 0) != raw_rows:
            return {"verified": False, "error": "Research Summary raw count does not match All Raw Leads rows."}
        header = tuple(wb["All Raw Leads"].cell(row=1, column=c).value for c in range(1, len(BULK_LEAD_COLUMNS) + 1))
        if header != BULK_LEAD_COLUMNS:
            return {"verified": False, "error": "All Raw Leads header mismatch."}
        filters_ok = all(bool(wb[s].auto_filter.ref) for s in NINE_SHEET_NAMES[:7])
        return {
            "verified": True,
            "path": str(p),
            "sheets": list(wb.sheetnames),
            "raw_rows": raw_rows,
            "verified_rows": max(0, wb["Verified Leads"].max_row - 1),
            "buying_intent_rows": max(0, wb["Buying Intent"].max_row - 1),
            "incomplete_rows": max(0, wb["Incomplete Leads"].max_row - 1),
            "rejected_rows": max(0, wb["Rejected & Duplicates"].max_row - 1),
            "filters_enabled": filters_ok,
        }
    finally:
        wb.close()


# ---------------------------------------------------------------------------
# 4. Google Sheets Integration Adapter (Optional, Honest Auth Gate)
# ---------------------------------------------------------------------------

def export_leads_to_google_sheets(
    cleaned_data: dict[str, Any],
    *,
    spreadsheet_title: str = "MH Assistant Leads",
    spreadsheet_id: str | None = None,
    access_token: str | None = None,
) -> dict[str, Any]:
    """Create/update a Google Sheet via official Sheets REST API v4 when authorized.

    Gemini is NOT required. Never fakes success when no authorized token is configured.
    """
    token = (access_token or os.environ.get("GOOGLE_SHEETS_ACCESS_TOKEN", "")).strip()
    if not token:
        return {
            "ok": False,
            "status": "not_configured",
            "tested": False,
            "error": "No authorized Google Sheets OAuth token configured (GOOGLE_SHEETS_ACCESS_TOKEN). Use XLSX export or authorize Google Sheets first.",
        }
    import httpx

    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    try:
        with httpx.Client(timeout=20.0, headers=headers) as client:
            sid = spreadsheet_id
            if not sid:
                create_body = {
                    "properties": {"title": spreadsheet_title},
                    "sheets": [{"properties": {"title": name}} for name in NINE_SHEET_NAMES],
                }
                r = client.post("https://sheets.googleapis.com/v4/spreadsheets", json=create_body)
                if r.status_code != 200:
                    return {"ok": False, "status": "api_error", "error": f"Sheets create HTTP {r.status_code}"}
                sid = str(r.json().get("spreadsheetId") or "")
            raw_values = [list(BULK_LEAD_COLUMNS)] + [
                [rec.get(c, "") for c in BULK_LEAD_COLUMNS]
                for rec in cleaned_data.get("all_raw", [])
            ]
            u = client.put(
                f"https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/'All Raw Leads'!A1",
                params={"valueInputOption": "USER_ENTERED"},
                json={"values": raw_values},
            )
            if u.status_code != 200:
                return {"ok": False, "status": "api_error", "spreadsheet_id": sid, "error": f"Sheets update HTTP {u.status_code}"}
            # Read-back verification
            rb = client.get(f"https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/'All Raw Leads'!A1:Z{len(raw_values)}")
            read_rows = len((rb.json().get("values") or [])) if rb.status_code == 200 else 0
            return {
                "ok": read_rows == len(raw_values),
                "status": "synced",
                "spreadsheet_id": sid,
                "url": f"https://docs.google.com/spreadsheets/d/{sid}",
                "inserted_rows": len(raw_values) - 1,
                "verified_rows": max(0, read_rows - 1),
            }
    except Exception as exc:
        return {"ok": False, "status": "error", "error": str(exc)}
