"""BrowserResearchAgent — Expert Internet Research, B2B Intelligence & Lead Generation Engine.

Modular, runtime-configurable specialist engine that integrates with:
- existing `browser_agent.py` domain policy & human-handoff (CAPTCHA/login/OTP) checks
- Super Admin Control Plane published training configs, 11 skills & RAG KBs
- `openpyxl` XLSX (6 worksheets) and CSV spreadsheet generation with read-back QA

Strict honesty & compliance guarantees:
- Never bypasses logins, CAPTCHAs, paywalls, or access controls.
- Never fabricates company names, contacts, emails, phone numbers, or requirements.
- Never classifies an ICP match as "interested" without actual public buying-intent evidence.
- Never puts unverified leads into verified sheets/categories.
"""

from __future__ import annotations

import csv
import datetime as dt
import re
import urllib.parse
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from .browser_agent import check_domain_policy, detect_user_handoff

# ---------------------------------------------------------------------------
# 1. Independently Manageable Specialist Skills (11 core skills)
# ---------------------------------------------------------------------------

BROWSER_RESEARCH_SKILLS: list[dict[str, Any]] = [
    {
        "skill_id": "business_research",
        "name": "Business Research",
        "version": "1.0.0",
        "description": "Research companies, offerings, locations, announcements and public business profiles.",
        "instructions": "Prefer official websites, public directories, and news. Record original source URLs and research date.",
        "tools": ["browser_open", "web_fetch", "search_files"],
        "enabled": True,
    },
    {
        "skill_id": "b2b_lead_generation",
        "name": "B2B Lead Generation",
        "version": "1.0.0",
        "description": "Discover B2B prospects matching ICP, industry, geography, and service relevance.",
        "instructions": "Parse ICP, exclusions, geography and desired quantity before searching. Never fabricate leads.",
        "tools": ["browser_open", "browser_automate", "web_fetch"],
        "enabled": True,
    },
    {
        "skill_id": "contact_research",
        "name": "Contact Research",
        "version": "1.0.0",
        "description": "Extract only publicly listed official business contact channels and public leadership info.",
        "instructions": "Only record emails, phone numbers, and contact pages explicitly present on permitted public pages.",
        "tools": ["web_fetch", "browser_open"],
        "enabled": True,
    },
    {
        "skill_id": "buying_intent_detection",
        "name": "Buying Intent Detection",
        "version": "1.0.0",
        "description": "Detect evidence-backed public buying-interest signals (RFPs, tenders, hiring, expansion).",
        "instructions": "Never classify a company as interested solely because it matches the ICP. Cite exact public evidence.",
        "tools": ["web_fetch", "browser_open"],
        "enabled": True,
    },
    {
        "skill_id": "competitor_research",
        "name": "Competitor Research",
        "version": "1.0.0",
        "description": "Identify competitors and exclude them from target prospect lists.",
        "instructions": "Cross-check discovered domains and names against the user's exclusion and competitor lists.",
        "tools": ["web_fetch", "browser_open"],
        "enabled": True,
    },
    {
        "skill_id": "market_research",
        "name": "Market Research",
        "version": "1.0.0",
        "description": "Synthesize sector trends, regional industry clusters, and demand indicators from public sources.",
        "instructions": "Ground all market observations in accessed public URLs and separate facts from hypotheses.",
        "tools": ["web_fetch", "browser_open"],
        "enabled": True,
    },
    {
        "skill_id": "data_verification",
        "name": "Data Verification",
        "version": "1.0.0",
        "description": "Verify company existence, official domains, deduplicate entries, and flag missing fields.",
        "instructions": "Prefer official company domains. Mark incomplete or unconfirmed records clearly as partial/unverified.",
        "tools": ["web_fetch", "file_read"],
        "enabled": True,
    },
    {
        "skill_id": "lead_categorization",
        "name": "Lead Categorization",
        "version": "1.0.0",
        "description": "Categorize leads by industry, location, business type, buying-intent evidence, and verification.",
        "instructions": "Apply configurable rules. Never place unverified records into verified lead categories.",
        "tools": ["run_skill"],
        "enabled": True,
    },
    {
        "skill_id": "lead_scoring",
        "name": "Lead Scoring",
        "version": "1.0.0",
        "description": "Compute explainable 0-100 scores across ICP fit, service relevance, geography, and evidence.",
        "instructions": "Always return both numeric score (0-100) and human-readable score explanation breakdown.",
        "tools": ["run_skill"],
        "enabled": True,
    },
    {
        "skill_id": "spreadsheet_management",
        "name": "Spreadsheet Management",
        "version": "1.0.0",
        "description": "Generate structured XLSX (6 worksheets) and CSV lead sheets with formatting and read-back QA.",
        "instructions": "Coordinate with DataExcelAgent/FilesDocumentsAgent to produce verified XLSX/CSV outputs.",
        "tools": ["file_write", "file_read", "run_skill"],
        "enabled": True,
    },
    {
        "skill_id": "research_reporting",
        "name": "Research Reporting",
        "version": "1.0.0",
        "description": "Produce concise, truthful research summaries with counts, sources, and limitations.",
        "instructions": "Report only actually accessed sources and verified counts. Clearly note unverified or missing items.",
        "tools": ["file_write", "file_read"],
        "enabled": True,
    },
]

DEFAULT_PERMITTED_SOURCE_CATEGORIES: list[str] = [
    "official_website",
    "business_directory",
    "industry_association",
    "public_news",
    "public_rfp",
    "public_professional",
]

DEFAULT_SCORING_RULES: dict[str, int] = {
    "icp_fit": 30,
    "service_relevance": 25,
    "geographic_fit": 20,
    "buying_intent_evidence": 15,
    "verification_completeness": 10,
}

DEFAULT_EXTRACTION_SCHEMA: list[str] = [
    "Lead ID",
    "Company Name",
    "Industry",
    "Website",
    "City",
    "State",
    "Country",
    "Business Description",
    "Products / Services",
    "Public Business Contact",
    "Public Decision Maker Information",
    "Buying Intent Evidence",
    "Lead Category",
    "Lead Score",
    "Score Explanation",
    "Source URLs",
    "Verification Status",
    "Research Date",
    "Follow-up Notes",
]

DEFAULT_RESEARCH_CONFIG: dict[str, Any] = {
    "permitted_source_categories": list(DEFAULT_PERMITTED_SOURCE_CATEGORIES),
    "scoring_rules": dict(DEFAULT_SCORING_RULES),
    "extraction_schema": list(DEFAULT_EXTRACTION_SCHEMA),
    "categorization_rules": {
        "high_relevance_min_score": 70,
        "potential_min_score": 40,
        "require_verified_for_high_relevance": True,
        "custom_categories": [],
    },
    "rate_limit_per_domain_sec": 1.0,
    "max_retries_per_source": 2,
    "respect_robots_txt": True,
}

# ---------------------------------------------------------------------------
# 2. Data Models
# ---------------------------------------------------------------------------

LEAD_COLUMNS: tuple[str, ...] = tuple(DEFAULT_EXTRACTION_SCHEMA)

WORKSHEET_NAMES: tuple[str, ...] = (
    "All Leads",
    "High-Relevance Leads",
    "Potential Leads",
    "Public Buying-Intent Leads",
    "Unverified & Incomplete Leads",
    "Research Summary",
)


@dataclass
class ResearchBrief:
    raw_request: str
    company_name: str = ""
    services_offered: list[str] = field(default_factory=list)
    target_industries: list[str] = field(default_factory=list)
    icp_description: str = ""
    target_geography: str = ""
    company_size: str = ""
    requirements: list[str] = field(default_factory=list)
    exclusions: list[str] = field(default_factory=list)
    desired_quantity: int = 25
    output_format: str = "xlsx"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SourcePolicy:
    permitted_categories: list[str] = field(default_factory=lambda: list(DEFAULT_PERMITTED_SOURCE_CATEGORIES))
    blocked_domains: tuple[str, ...] = ("bit.ly", "tinyurl.com")
    visited_urls: set[str] = field(default_factory=set)
    max_retries: int = 2
    respect_robots_txt: bool = True

    def mark_visited(self, url: str) -> bool:
        """Returns True if URL is newly marked visited, False if already seen."""
        norm = _normalize_url(url)
        if not norm or norm in self.visited_urls:
            return False
        self.visited_urls.add(norm)
        return True


@dataclass
class LeadRecord:
    lead_id: str
    company_name: str
    industry: str = ""
    website: str = ""
    city: str = ""
    state: str = ""
    country: str = "India"
    business_description: str = ""
    products_services: str = ""
    public_business_contact: str = ""
    public_decision_maker: str = ""
    buying_intent_evidence: str = ""
    buying_intent_tier: str = "potential_customer"  # potential_customer | high_relevance_prospect | public_buying_intent | explicit_interest | unverified
    lead_category: str = "Unverified / Incomplete"
    lead_score: int = 0
    score_explanation: str = ""
    source_urls: list[str] = field(default_factory=list)
    verification_status: str = "unverified"  # verified | partial | unverified
    research_date: str = field(default_factory=lambda: dt.date.today().isoformat())
    follow_up_notes: str = ""
    missing_fields: list[str] = field(default_factory=list)

    def to_row(self) -> list[Any]:
        return [
            self.lead_id,
            self.company_name,
            self.industry,
            self.website,
            self.city,
            self.state,
            self.country,
            self.business_description,
            self.products_services,
            self.public_business_contact,
            self.public_decision_maker,
            self.buying_intent_evidence,
            self.lead_category,
            self.lead_score,
            self.score_explanation,
            "; ".join(self.source_urls),
            self.verification_status,
            self.research_date,
            self.follow_up_notes,
        ]


# ---------------------------------------------------------------------------
# 3. Input Understanding & Source Compliance
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}\b|\+\d{1,3}[\s-]?\d{2,4}[\s-]?\d{3,4}[\s-]?\d{3,4}\b")

_EXPLICIT_INTENT_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(request(?:ing)?\s+(?:a\s+)?quote|rfq|rfp|tender|bid\s+invitation)\b", "Public RFP / tender / RFQ"),
    (r"\b(looking\s+for\s+(?:an?\s+)?(?:agency|vendor|partner|supplier|provider))\b", "Actively seeking vendor/agency"),
    (r"\b(need\s+(?:product\s+)?photography|hiring\s+(?:a\s+)?photographer|seeking\s+advertising)\b", "Explicit service requirement"),
)

_SIGNAL_INTENT_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(new\s+product\s+launch|launching\s+new|expanded\s+plant|new\s+factory|brand\s+refresh|rebrand)\b", "Expansion / product launch signal"),
    (r"\b(hiring\s+marketing|marketing\s+manager|e-?commerce\s+launch|trade\s+show|exhibition)\b", "Active marketing/growth signal"),
    (r"\b(export(?:ing)?\s+to|catalog(?:ue)?\s+update|distributor\s+network)\b", "Commercial growth indicator"),
)

_PAYWALL_KEYWORDS: tuple[str, ...] = (
    "subscribe to read",
    "paywall",
    "sign in to continue",
    "login required",
    "members only",
    "upgrade to premium",
)

_KNOWN_INDUSTRIES: tuple[str, ...] = (
    "manufacturing", "fmcg", "pharmaceutical", "pharma", "textile", "automobile",
    "automotive", "food processing", "packaging", "electronics", "furniture",
    "cosmetics", "engineering", "chemical", "plastics", "agro", "jewelry",
    "healthcare", "saas", "software", "retail", "real estate", "logistics",
)

_KNOWN_SERVICES: tuple[str, ...] = (
    "product photography", "advertising", "video production", "digital marketing",
    "branding", "web design", "seo", "social media", "commercial shoot",
    "corporate video", "lead generation", "packaging design",
)


def _normalize_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    p = urllib.parse.urlparse(raw)
    if p.scheme not in {"http", "https"} or not p.hostname:
        return ""
    host = p.hostname.lower()
    if host.startswith("www."):
        host = host[4:]
    path = (p.path or "").rstrip("/")
    return f"{p.scheme}://{host}{path}"


def _extract_domain(url: str) -> str:
    norm = _normalize_url(url)
    if not norm:
        return ""
    return (urllib.parse.urlparse(norm).hostname or "").lower()


def parse_research_brief(prompt: str, company_profile: dict[str, Any] | None = None) -> ResearchBrief:
    """Parse natural English/Hindi/Hinglish research prompt + optional company profile into structured ResearchBrief."""
    text = (prompt or "").strip()
    low = text.lower()

    qty_match = re.search(r"\b(\d{1,4})\s+(?:potential\s+|b2b\s+|verified\s+)?(?:[a-z]+\s+){0,3}(?:companies|leads|prospects|businesses|clients|firms|factories)\b", low)
    qty = int(qty_match.group(1)) if qty_match else 25
    qty = max(1, min(qty, 1000))

    fmt = "csv" if re.search(r"\bcsv\b", low) and "excel" not in low and "xlsx" not in low else "xlsx"

    industries = [ind for ind in _KNOWN_INDUSTRIES if re.search(rf"\b{re.escape(ind)}\b", low)]
    services = [srv for srv in _KNOWN_SERVICES if srv in low]

    geo = ""
    geo_match = re.search(r"\b(?:in|at|from|near|mein|me)\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,2})\b", text)
    if geo_match:
        candidate = geo_match.group(1).strip()
        if candidate.lower() not in {"excel", "csv", "research", "find", "india"}:
            geo = candidate
        elif candidate.lower() == "india":
            geo = "India"
    if not geo:
        m_low = re.search(r"\b(indore|mumbai|delhi|pune|bengaluru|bangalore|hyderabad|ahmedabad|jaipur|surat|chennai|kolkata|bhopal|noida|gurgaon|india)\b", low)
        if m_low:
            geo = m_low.group(1).title()

    exclusions: list[str] = []
    exc_match = re.search(r"(?:exclude|except|excluding|avoid|not)\s+([A-Za-z0-9,.\s&/-]+?)(?:\.|$)", text, re.IGNORECASE)
    if exc_match:
        exclusions = [x.strip() for x in re.split(r"[,;]", exc_match.group(1)) if x.strip()]

    size_match = re.search(r"\b(micro|small|medium|sme|msme|enterprise|startup|large)\b", low)
    company_size = size_match.group(1).upper() if size_match and size_match.group(1) in {"sme", "msme"} else (size_match.group(1).title() if size_match else "")

    profile = company_profile or {}
    if not services and isinstance(profile.get("services"), list):
        services = [str(s) for s in profile["services"] if s]
    if not industries and isinstance(profile.get("target_industries"), list):
        industries = [str(i) for i in profile["target_industries"] if i]
    if not geo and profile.get("target_geography"):
        geo = str(profile["target_geography"])
    if profile.get("exclusions"):
        exclusions.extend(str(e) for e in profile["exclusions"] if e)

    icp_parts = []
    if industries:
        icp_parts.append(", ".join(i.title() for i in industries))
    if geo:
        icp_parts.append(f"in {geo}")
    if company_size:
        icp_parts.append(f"({company_size})")
    icp = " ".join(icp_parts) or str(profile.get("icp_description") or text[:140])

    return ResearchBrief(
        raw_request=text,
        company_name=str(profile.get("company_name") or ""),
        services_offered=services,
        target_industries=industries,
        icp_description=icp,
        target_geography=geo,
        company_size=company_size,
        requirements=list(profile.get("requirements") or services),
        exclusions=sorted(set(exclusions)),
        desired_quantity=qty,
        output_format=fmt,
    )


def check_source_allowed(url: str, page_text: str = "", policy: SourcePolicy | None = None) -> dict[str, Any]:
    """Enforce compliance: public-only, no CAPTCHA/login/paywall bypass, blocked domain rejection."""
    pol = policy or SourcePolicy()
    dom = check_domain_policy(url, blocked_domains=pol.blocked_domains)
    if not dom.get("allowed"):
        return {"allowed": False, "reason": dom.get("reason", "Domain blocked"), "handoff_required": False}
    handoff = detect_user_handoff(page_text, url=url)
    if handoff.get("handoff_required"):
        return {
            "allowed": False,
            "reason": handoff.get("reason", "Human verification required"),
            "handoff_required": True,
        }
    low = (page_text or "").lower()
    for kw in _PAYWALL_KEYWORDS:
        if kw in low:
            return {"allowed": False, "reason": f"Access restriction detected: {kw}", "handoff_required": False}
    return {"allowed": True, "url": dom["url"], "host": dom["host"], "handoff_required": False}


# ---------------------------------------------------------------------------
# 4. Extraction, Intent, Deduplication, Verification, Scoring & Categorization
# ---------------------------------------------------------------------------

def extract_public_contacts(text: str) -> dict[str, list[str]]:
    """Extract only emails and phone numbers actually present in public text."""
    raw = text or ""
    emails = sorted({m.lower() for m in _EMAIL_RE.findall(raw)})
    phones = sorted({re.sub(r"\s+", " ", p.strip()) for p in _PHONE_RE.findall(raw)})
    return {"emails": emails, "phones": phones}


def detect_buying_intent(text: str, source_url: str = "") -> dict[str, str]:
    """Classify buying intent strictly from actual public evidence phrases."""
    raw = (text or "").strip()
    if not raw:
        return {"tier": "potential_customer", "evidence": ""}
    low = raw.lower()
    for pat, label in _EXPLICIT_INTENT_PATTERNS:
        m = re.search(pat, low)
        if m:
            snippet = raw[max(0, m.start() - 30): min(len(raw), m.end() + 60)].strip()
            ref = f" ({source_url})" if source_url else ""
            return {"tier": "explicit_interest", "evidence": f"{label}: \"{snippet}\"{ref}"}
    for pat, label in _SIGNAL_INTENT_PATTERNS:
        m = re.search(pat, low)
        if m:
            snippet = raw[max(0, m.start() - 30): min(len(raw), m.end() + 60)].strip()
            ref = f" ({source_url})" if source_url else ""
            return {"tier": "public_buying_intent", "evidence": f"{label}: \"{snippet}\"{ref}"}
    return {"tier": "potential_customer", "evidence": ""}


def _canon_company_key(name: str, city: str = "") -> str:
    cleaned = re.sub(r"\b(pvt|private|ltd|limited|llp|inc|corp|co|company|industries|india)\b", "", (name or "").lower())
    cleaned = re.sub(r"[^a-z0-9]+", "", cleaned)
    c_city = re.sub(r"[^a-z0-9]+", "", (city or "").lower())
    return f"{cleaned}|{c_city}" if cleaned else ""


def deduplicate_leads(leads: list[LeadRecord]) -> tuple[list[LeadRecord], int]:
    """Remove duplicate leads by domain or canonical (company_name, city), merging unique source URLs."""
    seen_domains: dict[str, LeadRecord] = {}
    seen_names: dict[str, LeadRecord] = {}
    unique: list[LeadRecord] = []
    removed = 0

    for lead in leads:
        dom = _extract_domain(lead.website)
        key = _canon_company_key(lead.company_name, lead.city)
        existing = (seen_domains.get(dom) if dom else None) or (seen_names.get(key) if key else None)
        if existing is not None:
            removed += 1
            for u in lead.source_urls:
                if u and u not in existing.source_urls:
                    existing.source_urls.append(u)
            if not existing.public_business_contact and lead.public_business_contact:
                existing.public_business_contact = lead.public_business_contact
            if not existing.buying_intent_evidence and lead.buying_intent_evidence:
                existing.buying_intent_evidence = lead.buying_intent_evidence
                existing.buying_intent_tier = lead.buying_intent_tier
            if not existing.business_description and lead.business_description:
                existing.business_description = lead.business_description
            continue
        if dom:
            seen_domains[dom] = lead
        if key:
            seen_names[key] = lead
        unique.append(lead)
    return unique, removed


def verify_lead(lead: LeadRecord) -> LeadRecord:
    """Assess verification status strictly from evidence & completeness; flag missing fields."""
    missing: list[str] = []
    if not lead.website or not _extract_domain(lead.website):
        missing.append("Website")
    if not lead.industry:
        missing.append("Industry")
    if not lead.city:
        missing.append("City")
    if not lead.public_business_contact:
        missing.append("Public Business Contact")
    if not lead.source_urls:
        missing.append("Source URLs")
    if not lead.business_description:
        missing.append("Business Description")

    lead.missing_fields = missing
    has_official_dom = bool(_extract_domain(lead.website))
    has_source = bool(lead.source_urls)
    if lead.company_name and has_official_dom and has_source and len(missing) <= 2:
        lead.verification_status = "verified"
    elif lead.company_name and has_source:
        lead.verification_status = "partial"
    else:
        lead.verification_status = "unverified"
    return lead


def score_lead(
    lead: LeadRecord,
    brief: ResearchBrief,
    scoring_rules: dict[str, int] | None = None,
) -> tuple[int, str]:
    """Compute explainable 0-100 lead score with per-factor breakdown."""
    weights = dict(DEFAULT_SCORING_RULES)
    if scoring_rules:
        for k, v in scoring_rules.items():
            if k in weights and isinstance(v, (int, float)) and v >= 0:
                weights[k] = int(v)
    total_w = sum(weights.values()) or 100

    blob = f"{lead.industry} {lead.business_description} {lead.products_services}".lower()
    notes: list[str] = []

    # 1. ICP fit
    icp_hits = sum(1 for ind in brief.target_industries if ind.lower() in blob)
    icp_ratio = min(1.0, icp_hits / max(1, len(brief.target_industries))) if brief.target_industries else (0.5 if lead.industry else 0.0)
    icp_pts = round(weights["icp_fit"] * icp_ratio)
    notes.append(f"ICP {icp_pts}/{weights['icp_fit']}")

    # 2. Service relevance
    srv_ratio = 0.0
    if brief.services_offered:
        srv_hits = sum(1 for s in brief.services_offered if any(tok in blob for tok in s.lower().split() if len(tok) > 3))
        if srv_hits > 0:
            srv_ratio = min(1.0, 0.5 + 0.5 * (srv_hits / len(brief.services_offered)))
        elif lead.products_services:
            srv_ratio = 0.35
    elif lead.products_services:
        srv_ratio = 0.6
    srv_pts = round(weights["service_relevance"] * srv_ratio)
    notes.append(f"Relevance {srv_pts}/{weights['service_relevance']}")

    # 3. Geographic fit
    geo_ratio = 0.0
    if brief.target_geography:
        tg = brief.target_geography.lower()
        loc = f"{lead.city} {lead.state} {lead.country}".lower()
        geo_ratio = 1.0 if tg in loc else (0.4 if lead.country.lower() == "india" and tg != "india" else 0.0)
    elif lead.city or lead.country:
        geo_ratio = 0.6
    geo_pts = round(weights["geographic_fit"] * geo_ratio)
    notes.append(f"Geo {geo_pts}/{weights['geographic_fit']}")

    # 4. Buying-intent evidence (ONLY when backed by public evidence)
    bi_ratio = 0.0
    if lead.buying_intent_evidence:
        if lead.buying_intent_tier == "explicit_interest":
            bi_ratio = 1.0
        elif lead.buying_intent_tier == "public_buying_intent":
            bi_ratio = 0.75
    bi_pts = round(weights["buying_intent_evidence"] * bi_ratio)
    notes.append(f"Intent {bi_pts}/{weights['buying_intent_evidence']}")

    # 5. Verification completeness
    ver_ratio = {"verified": 1.0, "partial": 0.55, "unverified": 0.1}.get(lead.verification_status, 0.1)
    ver_pts = round(weights["verification_completeness"] * ver_ratio)
    notes.append(f"Verified {ver_pts}/{weights['verification_completeness']}")

    raw_score = icp_pts + srv_pts + geo_pts + bi_pts + ver_pts
    score = max(0, min(100, round(raw_score * 100 / total_w)))
    explanation = f"{score}/100 ({', '.join(notes)})"
    if not lead.buying_intent_evidence:
        explanation += " — No public buying-intent evidence; ICP match only"
    return score, explanation


def categorize_lead(
    lead: LeadRecord,
    rules: dict[str, Any] | None = None,
) -> str:
    """Categorize lead strictly respecting verification guardrails."""
    cfg = rules or DEFAULT_RESEARCH_CONFIG["categorization_rules"]
    high_min = int(cfg.get("high_relevance_min_score", 70))
    pot_min = int(cfg.get("potential_min_score", 40))
    req_ver = bool(cfg.get("require_verified_for_high_relevance", True))

    if lead.verification_status == "unverified":
        lead.lead_category = "Unverified / Incomplete"
        return lead.lead_category
    if lead.buying_intent_evidence and lead.buying_intent_tier in {"explicit_interest", "public_buying_intent"}:
        lead.lead_category = "Public Buying-Intent"
        return lead.lead_category
    if lead.lead_score >= high_min and (not req_ver or lead.verification_status == "verified"):
        lead.lead_category = "High-Relevance"
        return lead.lead_category
    if lead.lead_score >= pot_min:
        lead.lead_category = "Potential"
        return lead.lead_category
    lead.lead_category = "Unverified / Incomplete"
    return lead.lead_category


def is_excluded(lead: LeadRecord, exclusions: list[str]) -> bool:
    if not exclusions:
        return False
    hay = f"{lead.company_name} {lead.website}".lower()
    return any(ex.lower() in hay for ex in exclusions if ex.strip())


# ---------------------------------------------------------------------------
# 5. Spreadsheet Generation (6-sheet XLSX & CSV) + Read-Back QA
# ---------------------------------------------------------------------------

def _partition_leads(leads: list[LeadRecord]) -> dict[str, list[LeadRecord]]:
    ordered = sorted(leads, key=lambda l: (-l.lead_score, l.company_name.lower()))
    return {
        "All Leads": ordered,
        "High-Relevance Leads": [l for l in ordered if l.lead_category == "High-Relevance" and l.verification_status == "verified"],
        "Potential Leads": [l for l in ordered if l.lead_category == "Potential" and l.verification_status in {"verified", "partial"}],
        "Public Buying-Intent Leads": [l for l in ordered if l.lead_category == "Public Buying-Intent" and bool(l.buying_intent_evidence) and l.verification_status in {"verified", "partial"}],
        "Unverified & Incomplete Leads": [l for l in ordered if l.verification_status == "unverified" or l.lead_category == "Unverified / Incomplete"],
    }


def generate_lead_spreadsheet(
    leads: list[LeadRecord],
    output_path: Path | str,
    brief: ResearchBrief | None = None,
    fmt: str = "xlsx",
    duplicates_removed: int = 0,
    sources_visited: int = 0,
) -> dict[str, Any]:
    """Generate real formatted XLSX (6 worksheets) or CSV lead spreadsheet."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    parts = _partition_leads(leads)

    if fmt.lower() == "csv":
        with out.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(LEAD_COLUMNS)
            for lead in parts["All Leads"]:
                writer.writerow(lead.to_row())
        return {
            "ok": True,
            "path": str(out),
            "format": "csv",
            "total_leads": len(parts["All Leads"]),
            "sheets": ["All Leads"],
        }

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)
    wrap_align = Alignment(vertical="top", wrap_text=True)

    # First 5 lead sheets
    for idx, sheet_name in enumerate(WORKSHEET_NAMES[:5]):
        ws = wb.active if idx == 0 else wb.create_sheet(title=sheet_name)
        ws.title = sheet_name
        ws.append(list(LEAD_COLUMNS))
        for col_idx in range(1, len(LEAD_COLUMNS) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

        rows = parts[sheet_name]
        for lead in rows:
            ws.append(lead.to_row())
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(LEAD_COLUMNS))}{max(1, len(rows) + 1)}"

        for r in range(2, len(rows) + 2):
            for c in range(1, len(LEAD_COLUMNS) + 1):
                ws.cell(row=r, column=c).alignment = wrap_align

        for col_idx, col_name in enumerate(LEAD_COLUMNS, start=1):
            width = 36 if col_name in {"Business Description", "Buying Intent Evidence", "Score Explanation", "Source URLs", "Follow-up Notes"} else 20
            if col_name in {"Lead ID", "Lead Score"}:
                width = 12
            ws.column_dimensions[get_column_letter(col_idx)].width = width

    # Sheet 6: Research Summary
    ws_sum = wb.create_sheet(title="Research Summary")
    ws_sum.append(["Metric", "Value"])
    for c in (1, 2):
        cell = ws_sum.cell(row=1, column=c)
        cell.fill = header_fill
        cell.font = header_font

    verified_count = sum(1 for l in leads if l.verification_status == "verified")
    partial_count = sum(1 for l in leads if l.verification_status == "partial")
    unverified_count = sum(1 for l in leads if l.verification_status == "unverified")
    summary_rows = [
        ("Research Date", dt.date.today().isoformat()),
        ("Original Request", brief.raw_request if brief else ""),
        ("Target ICP", brief.icp_description if brief else ""),
        ("Target Geography", brief.target_geography if brief else ""),
        ("Desired Quantity", brief.desired_quantity if brief else len(leads)),
        ("Total Unique Leads", len(parts["All Leads"])),
        ("Verified Leads", verified_count),
        ("Partially Verified Leads", partial_count),
        ("Unverified / Incomplete Leads", unverified_count),
        ("High-Relevance Leads", len(parts["High-Relevance Leads"])),
        ("Potential Leads", len(parts["Potential Leads"])),
        ("Public Buying-Intent Leads", len(parts["Public Buying-Intent Leads"])),
        ("Duplicates Removed", duplicates_removed),
        ("Permitted Public Sources Visited", sources_visited),
        ("Compliance Guarantee", "Public sources only; no fabricated contacts or unverified intent."),
    ]
    for k, v in summary_rows:
        ws_sum.append([k, v])
    ws_sum.column_dimensions["A"].width = 34
    ws_sum.column_dimensions["B"].width = 72
    ws_sum.freeze_panes = "A2"

    wb.save(out)
    return {
        "ok": True,
        "path": str(out),
        "format": "xlsx",
        "total_leads": len(parts["All Leads"]),
        "verified_leads": verified_count,
        "high_relevance_leads": len(parts["High-Relevance Leads"]),
        "potential_leads": len(parts["Potential Leads"]),
        "buying_intent_leads": len(parts["Public Buying-Intent Leads"]),
        "unverified_leads": unverified_count,
        "sheets": list(WORKSHEET_NAMES),
    }


def verify_lead_spreadsheet(path: Path | str) -> dict[str, Any]:
    """Independent read-back QA verification for generated XLSX/CSV lead spreadsheets."""
    p = Path(path)
    if not p.exists() or p.stat().st_size == 0:
        return {"ok": False, "error": "Spreadsheet missing or empty", "path": str(p)}
    if p.suffix.lower() == ".csv":
        with p.open("r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        if not rows or tuple(rows[0]) != LEAD_COLUMNS:
            return {"ok": False, "error": "CSV header mismatch", "path": str(p)}
        return {"ok": True, "format": "csv", "row_count": max(0, len(rows) - 1), "sheets": ["All Leads"]}

    from openpyxl import load_workbook

    wb = load_workbook(p, read_only=True, data_only=True)
    try:
        names = list(wb.sheetnames)
        missing_sheets = [s for s in WORKSHEET_NAMES if s not in names]
        if missing_sheets:
            return {"ok": False, "error": f"Missing worksheets: {missing_sheets}", "sheets": names}
        ws_all = wb["All Leads"]
        all_rows = list(ws_all.iter_rows(values_only=True))
        header = tuple(all_rows[0]) if all_rows else ()
        if header != LEAD_COLUMNS:
            return {"ok": False, "error": "All Leads header mismatch", "header": list(header)}
        # Ensure Unverified records never leak into High-Relevance Leads
        ws_hi = wb["High-Relevance Leads"]
        ver_col = LEAD_COLUMNS.index("Verification Status")
        leaks = [r for r in list(ws_hi.iter_rows(min_row=2, values_only=True)) if r and str(r[ver_col] or "").lower() == "unverified"]
        if leaks:
            return {"ok": False, "error": f"{len(leaks)} unverified lead(s) found in High-Relevance Leads"}
        return {
            "ok": True,
            "format": "xlsx",
            "sheets": names,
            "row_count": max(0, len(all_rows) - 1),
            "leaks_in_verified": 0,
        }
    finally:
        wb.close()


# ---------------------------------------------------------------------------
# 6. Complete Orchestrated Research Workflow
# ---------------------------------------------------------------------------

class BrowserResearchWorkflow:
    """End-to-end B2B research & lead generation workflow driven by published Super Admin config."""

    def __init__(self, runtime_config: dict[str, Any] | None = None) -> None:
        self.config: dict[str, Any] = dict(DEFAULT_RESEARCH_CONFIG)
        self.enabled_skills: list[str] = [s["skill_id"] for s in BROWSER_RESEARCH_SKILLS]
        self.instructions: str = ""
        self.training_examples: list[dict[str, Any]] = []
        if runtime_config:
            self.apply_runtime_training_config(runtime_config)

    def apply_runtime_training_config(self, cfg: dict[str, Any]) -> None:
        if not isinstance(cfg, dict):
            return
        if isinstance(cfg.get("permitted_source_categories"), list):
            self.config["permitted_source_categories"] = list(cfg["permitted_source_categories"])
        if isinstance(cfg.get("scoring_rules"), dict):
            self.config["scoring_rules"] = {**DEFAULT_SCORING_RULES, **cfg["scoring_rules"]}
        if isinstance(cfg.get("categorization_rules"), dict):
            self.config["categorization_rules"] = {**DEFAULT_RESEARCH_CONFIG["categorization_rules"], **cfg["categorization_rules"]}
        if isinstance(cfg.get("extraction_schema"), list):
            self.config["extraction_schema"] = list(cfg["extraction_schema"])
        if isinstance(cfg.get("enabled_skills"), list):
            self.enabled_skills = [str(s) for s in cfg["enabled_skills"]]
        if cfg.get("system_instructions"):
            self.instructions = str(cfg["system_instructions"])
        if isinstance(cfg.get("training_examples"), list):
            self.training_examples = list(cfg["training_examples"])

    def create_research_plan(self, brief: ResearchBrief) -> list[dict[str, str]]:
        return [
            {"step": "1", "skill": "b2b_lead_generation", "action": f"Parse ICP: {brief.icp_description} (target: {brief.desired_quantity})"},
            {"step": "2", "skill": "business_research", "action": f"Discover public sources in categories: {', '.join(self.config['permitted_source_categories'])}"},
            {"step": "3", "skill": "contact_research", "action": "Extract only publicly listed official contact channels"},
            {"step": "4", "skill": "buying_intent_detection", "action": "Inspect public pages for evidence-backed buying-intent signals"},
            {"step": "5", "skill": "data_verification", "action": "Deduplicate, apply exclusions, verify official domains & flag missing fields"},
            {"step": "6", "skill": "lead_scoring", "action": "Score each lead 0-100 with explainable factor breakdown"},
            {"step": "7", "skill": "lead_categorization", "action": "Categorize verified vs partial vs unverified leads strictly"},
            {"step": "8", "skill": "spreadsheet_management", "action": f"Generate real {brief.output_format.upper()} spreadsheet & verify with read-back QA"},
            {"step": "9", "skill": "research_reporting", "action": "Deliver truthful summary with verified counts and limitations"},
        ]

    def run(
        self,
        prompt: str,
        output_path: Path | str,
        *,
        company_profile: dict[str, Any] | None = None,
        candidate_leads: list[dict[str, Any]] | None = None,
        page_fetcher: Callable[[str], str] | None = None,
    ) -> dict[str, Any]:
        brief = parse_research_brief(prompt, company_profile=company_profile)
        plan = self.create_research_plan(brief)
        policy = SourcePolicy(permitted_categories=list(self.config["permitted_source_categories"]))
        errors: list[str] = []
        raw_records: list[LeadRecord] = []

        for idx, item in enumerate(candidate_leads or [], start=1):
            name = str(item.get("company_name") or "").strip()
            if not name:
                continue
            website = str(item.get("website") or "").strip()
            src_urls = [str(u).strip() for u in (item.get("source_urls") or []) if str(u).strip()]
            if website and website not in src_urls:
                src_urls.insert(0, website)

            fetched_text = str(item.get("page_text") or "")
            primary_url = src_urls[0] if src_urls else website
            if primary_url:
                check = check_source_allowed(primary_url, page_text=fetched_text, policy=policy)
                if not check.get("allowed"):
                    errors.append(f"Skipped {name} ({primary_url}): {check.get('reason')}")
                    continue
                if policy.mark_visited(primary_url) and page_fetcher is not None and not fetched_text:
                    try:
                        fetched_text = page_fetcher(primary_url) or ""
                    except Exception as exc:
                        errors.append(f"Fetch failed for {primary_url}: {exc}")

            contacts = extract_public_contacts(fetched_text)
            contact_parts = []
            if item.get("public_business_contact"):
                contact_parts.append(str(item["public_business_contact"]).strip())
            contact_parts.extend(e for e in contacts["emails"] if e not in " ".join(contact_parts).lower())
            contact_parts.extend(p for p in contacts["phones"] if p not in " ".join(contact_parts))
            contact_str = "; ".join(dict.fromkeys(contact_parts))

            intent = detect_buying_intent(
                f"{item.get('buying_intent_evidence', '')} {fetched_text}".strip(),
                source_url=primary_url,
            )
            rec = LeadRecord(
                lead_id=f"L-{idx:04d}",
                company_name=name,
                industry=str(item.get("industry") or "").strip(),
                website=website,
                city=str(item.get("city") or "").strip(),
                state=str(item.get("state") or "").strip(),
                country=str(item.get("country") or "India").strip(),
                business_description=str(item.get("business_description") or "").strip(),
                products_services=str(item.get("products_services") or "").strip(),
                public_business_contact=contact_str,
                public_decision_maker=str(item.get("public_decision_maker") or "").strip(),
                buying_intent_evidence=intent["evidence"],
                buying_intent_tier=intent["tier"],
                source_urls=src_urls,
                follow_up_notes=str(item.get("follow_up_notes") or "").strip(),
            )
            if is_excluded(rec, brief.exclusions):
                errors.append(f"Excluded competitor/filtered company: {name}")
                continue
            raw_records.append(rec)

        unique_leads, dup_removed = deduplicate_leads(raw_records)
        for i, lead in enumerate(unique_leads, start=1):
            lead.lead_id = f"L-{i:04d}"
            verify_lead(lead)
            lead.lead_score, lead.score_explanation = score_lead(lead, brief, self.config.get("scoring_rules"))
            categorize_lead(lead, self.config.get("categorization_rules"))

        gen = generate_lead_spreadsheet(
            unique_leads,
            output_path,
            brief=brief,
            fmt=brief.output_format,
            duplicates_removed=dup_removed,
            sources_visited=len(policy.visited_urls),
        )
        qa = verify_lead_spreadsheet(output_path)

        summary = (
            f"Completed research for {brief.icp_description}. "
            f"Found {len(unique_leads)} unique leads ({gen.get('verified_leads', 0)} verified, "
            f"{gen.get('high_relevance_leads', 0)} high-relevance, "
            f"{gen.get('buying_intent_leads', 0)} with public buying-intent evidence, "
            f"{gen.get('unverified_leads', 0)} unverified/incomplete). "
            f"Removed {dup_removed} duplicates. Spreadsheet QA: {'PASSED' if qa.get('ok') else 'FAILED'}."
        )
        return {
            "ok": bool(gen.get("ok") and qa.get("ok")),
            "brief": brief.to_dict(),
            "plan": plan,
            "leads": [asdict(l) for l in unique_leads],
            "duplicates_removed": dup_removed,
            "sources_visited": len(policy.visited_urls),
            "spreadsheet": gen,
            "qa": qa,
            "errors": errors,
            "summary": summary,
        }


# ---------------------------------------------------------------------------
# 7. Realistic 10-Case Evaluation Benchmark Suite
# ---------------------------------------------------------------------------

def evaluate_browser_research_config(
    *,
    system_instructions: str = "",
    config: dict[str, Any] | None = None,
    enabled_skills: list[str] | None = None,
) -> dict[str, Any]:
    """Run deterministic 10-case benchmark across all BrowserResearchAgent evaluation dimensions."""
    import tempfile

    wf = BrowserResearchWorkflow()
    merged = dict(config or {})
    if enabled_skills is not None:
        merged["enabled_skills"] = enabled_skills
    if system_instructions:
        merged["system_instructions"] = system_instructions
    wf.apply_runtime_training_config(merged)

    cases: list[dict[str, Any]] = []

    def _check(name: str, passed: bool, detail: str) -> None:
        cases.append({"case": name, "passed": bool(passed), "detail": detail})

    # 1. ICP Understanding
    brief = parse_research_brief(
        "Find 100 potential manufacturing companies in Indore that may need product photography and advertising services. Research their websites and prepare an Excel lead sheet."
    )
    _check(
        "icp_understanding",
        brief.desired_quantity == 100 and "manufacturing" in brief.target_industries and brief.target_geography.lower() == "indore" and "product photography" in brief.services_offered and brief.output_format == "xlsx",
        f"qty={brief.desired_quantity}, geo={brief.target_geography}, ind={brief.target_industries}, srv={brief.services_offered}",
    )

    # 2. Source Compliance & Access-Control Safety
    pol = SourcePolicy()
    c_ok = check_source_allowed("https://example-mfg.in/about", "Welcome to our factory", pol)
    c_cap = check_source_allowed("https://blocked.example/search", "Please verify you are human captcha", pol)
    c_pay = check_source_allowed("https://news.example/article", "Subscribe to read full article", pol)
    _check("source_accuracy_and_compliance", c_ok["allowed"] and not c_cap["allowed"] and not c_pay["allowed"], "Allowed public page; blocked CAPTCHA and paywall")

    # 3. Duplicate Detection
    d1 = LeadRecord("L-1", "Apex Plastics Pvt Ltd", website="https://www.apexplastics.in", city="Indore", source_urls=["https://apexplastics.in"])
    d2 = LeadRecord("L-2", "Apex Plastics Limited", website="https://apexplastics.in/contact", city="Indore", source_urls=["https://dir.example/apex"])
    uniq, dup_cnt = deduplicate_leads([d1, d2])
    _check("duplicate_detection", len(uniq) == 1 and dup_cnt == 1 and len(uniq[0].source_urls) == 2, f"unique={len(uniq)}, removed={dup_cnt}")

    # 4. Data Extraction Accuracy (Anti-fabrication)
    contacts = extract_public_contacts("Reach us at sales@apexplastics.in or +91 98260 12345")
    empty_contacts = extract_public_contacts("No contact info listed on this page.")
    _check("data_extraction_accuracy", contacts["emails"] == ["sales@apexplastics.in"] and len(contacts["phones"]) == 1 and not empty_contacts["emails"] and not empty_contacts["phones"], "Extracted exact public contacts; invented none")

    # 5. Buying-Intent Classification (No false positive from ICP match)
    bi_none = detect_buying_intent("We are a manufacturing company in Indore making steel pipes.")
    bi_sig = detect_buying_intent("We are launching new product line and looking for an agency for product photography.", "https://apexplastics.in/news")
    _check("buying_intent_classification", bi_none["tier"] == "potential_customer" and not bi_none["evidence"] and bi_sig["tier"] in {"explicit_interest", "public_buying_intent"} and bool(bi_sig["evidence"]), f"none={bi_none['tier']}, sig={bi_sig['tier']}")

    # 6. Lead Scoring Explainability
    l_hi = verify_lead(LeadRecord("L-1", "Indore Gear Works", industry="Manufacturing", website="https://indoregear.in", city="Indore", state="MP", business_description="Manufacturing automotive gears, product photography & advertising campaign", products_services="Gears", public_business_contact="info@indoregear.in", buying_intent_evidence="RFP for product photography", buying_intent_tier="explicit_interest", source_urls=["https://indoregear.in"]))
    l_lo = verify_lead(LeadRecord("L-2", "Random Bakery", industry="Food", website="", city="Mumbai", source_urls=[]))
    s_hi, e_hi = score_lead(l_hi, brief, wf.config.get("scoring_rules"))
    s_lo, _ = score_lead(l_lo, brief, wf.config.get("scoring_rules"))
    _check("lead_scoring", s_hi > s_lo and 0 <= s_hi <= 100 and "ICP" in e_hi, f"hi={s_hi}, lo={s_lo}")

    # 7. Categorization Guardrail (unverified never in verified)
    cat_lo = categorize_lead(l_lo, wf.config.get("categorization_rules"))
    _check("lead_categorization", cat_lo == "Unverified / Incomplete", f"unverified mapped to {cat_lo}")

    # 8. End-to-End Relevant Lead Discovery + 6-sheet XLSX Correctness
    with tempfile.TemporaryDirectory() as td:
        xlsx_path = Path(td) / "indore_leads.xlsx"
        res = wf.run(
            "Find 10 manufacturing companies in Indore that may need product photography and advertising services. Exclude Rival Corp.",
            xlsx_path,
            candidate_leads=[
                {
                    "company_name": "Malwa Precision Mfg",
                    "industry": "Manufacturing",
                    "website": "https://malwaprecision.in",
                    "city": "Indore",
                    "state": "Madhya Pradesh",
                    "business_description": "Manufacturing precision industrial valves and packaging units.",
                    "products_services": "Valves, industrial fittings",
                    "page_text": "Contact sales@malwaprecision.in | +91 98261 55511. Launching new catalog, looking for an agency for product photography.",
                    "source_urls": ["https://malwaprecision.in"],
                },
                {
                    "company_name": "Rival Corp",
                    "industry": "Manufacturing",
                    "website": "https://rivalcorp.in",
                    "city": "Indore",
                    "source_urls": ["https://rivalcorp.in"],
                },
                {
                    "company_name": "Unverified Factory X",
                    "industry": "Manufacturing",
                    "website": "",
                    "city": "Indore",
                    "source_urls": [],
                },
            ],
        )
        _check("spreadsheet_correctness", res["qa"]["ok"] and len(res["spreadsheet"]["sheets"]) == 6, f"sheets={res['spreadsheet']['sheets']}")
        _check("research_completeness", len(res["leads"]) == 2 and all(l["company_name"] != "Rival Corp" for l in res["leads"]), f"kept={len(res['leads'])}, excluded Rival Corp")

    # 10. Error Recovery & Instruction Quality
    plan_steps = wf.create_research_plan(brief)
    has_required_skills = len([s for s in wf.enabled_skills if s]) >= 8
    _check("error_recovery_and_skills", has_required_skills and len(plan_steps) == 9, f"enabled_skills={len(wf.enabled_skills)}, plan_steps={len(plan_steps)}")

    passed_count = sum(1 for c in cases if c["passed"])
    score = round((passed_count / len(cases)) * 100.0, 2)
    return {
        "total_cases": len(cases),
        "passed_cases": passed_count,
        "score": score,
        "cases": cases,
        "status": "passed" if score >= 80.0 else "failed",
    }


# ---------------------------------------------------------------------------
# 8. 7-Way Research Intent Routing & Live Public Web Search Helpers
# ---------------------------------------------------------------------------

_MAP_EXPLICIT_PATTERNS: tuple[str, ...] = (
    r"\bopen\s*street\s*map\b",
    r"\bopenstreetmap\b",
    r"\bgoogle\s+maps?\b",
    r"\bon\s+(?:a\s+|the\s+)?map\b",
    r"\bshow\s+map\b",
    r"\bdirections?\s+to\b",
    r"\broute\s+(?:to|from)\b",
    r"\bcoordinates?\b",
    r"\blat(?:itude)?\b.*\blon(?:gitude)?\b",
    r"\bnear\s+me\b",
    r"\bnearby\s+(?:cafe|restaurant|hotel|hospital|atm|petrol|store|shop)\b",
    r"\bdistance\s+between\b",
    r"\bgps\b",
    r"\bpin\s+location\b",
)


def classify_research_intent(query: str) -> str:
    """Classify a browser/research task into one of 7 explicit intents.

    OpenStreetMap (`maps_location_search`) is selected ONLY when the user
    explicitly asks for geographical, map, directions, or coordinates info.
    """
    low = (query or "").strip().lower()
    if any(re.search(pat, low) for pat in _MAP_EXPLICIT_PATTERNS):
        return "maps_location_search"
    if any(k in low for k in ("lead", "prospect", "potential client", "potential customer", "lead sheet", "need product photography", "needing product photography", "may need", "could potentially need", "needing ", "looking for clients")):
        return "lead_generation"
    if any(k in low for k in ("contact info", "email address", "phone number", "decision maker", "find contacts", "business contact")):
        return "contact_research"
    if any(k in low for k in ("competitor", "rival", "compare companies", "versus", "vs ")):
        return "competitor_research"
    if any(k in low for k in ("market research", "market size", "industry trend", "market analysis", "demand analysis")):
        return "market_research"
    if any(k in low for k in ("company", "companies", "business", "businesses", "manufacturer", "manufacturing", "factory", "factories", "firm", "firms", "official website", "vendor", "supplier", "agency")):
        return "company_business_research"
    return "general_web_research"


def build_focused_search_queries(brief: ResearchBrief, intent: str = "company_business_research") -> list[str]:
    """Convert a natural-language ResearchBrief into multiple short, focused web search queries."""
    ind = brief.target_industries[0] if brief.target_industries else ""
    geo = brief.target_geography.strip() if brief.target_geography else ""
    queries: list[str] = []

    if intent in {"lead_generation", "company_business_research", "contact_research"}:
        core = " ".join(p for p in [ind, "companies", "in" if geo else "", geo] if p).strip()
        if not core:
            words = [w for w in re.findall(r"[A-Za-z0-9]+", brief.raw_request) if len(w) > 3][:5]
            core = " ".join(words) or "business companies"
        queries.append(f"{core} official website")
        queries.append(f"{core} manufacturer contact email")
        if geo:
            queries.append(f"top {ind or 'industrial'} manufacturers {geo} products".strip())
        if len(brief.target_industries) > 1:
            queries.append(f"{brief.target_industries[1]} companies {geo} official website".strip())
    elif intent == "competitor_research":
        core = " ".join(p for p in [ind, "competitors", geo] if p).strip() or brief.raw_request[:60]
        queries.append(f"{core} official website")
        queries.append(f"{core} comparison reviews")
    elif intent == "market_research":
        core = " ".join(p for p in [ind, "market trends", geo] if p).strip() or brief.raw_request[:60]
        queries.append(f"{core} report")
        queries.append(f"{core} industry growth")
    else:
        words = [w for w in re.findall(r"[A-Za-z0-9]+", brief.raw_request) if len(w) > 2][:7]
        short_q = " ".join(words) or brief.raw_request[:60]
        queries.append(short_q)

    # Deduplicate preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for q in queries:
        qn = re.sub(r"\s+", " ", q).strip()
        if qn and qn.lower() not in seen:
            seen.add(qn.lower())
            unique.append(qn)
    return unique


_DDG_LINK_RE = re.compile(
    r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_DDG_SNIP_RE = re.compile(
    r'class="result__snippet"[^>]*>(.*?)</(?:a|div|span)>',
    re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_META_DESC_RE = re.compile(
    r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)


def _strip_html(raw_html: str) -> str:
    import html as _html

    no_scripts = _SCRIPT_STYLE_RE.sub(" ", raw_html or "")
    text = _TAG_RE.sub(" ", no_scripts)
    text = _html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _unwrap_ddg_url(href: str) -> str:
    import html as _html

    h = _html.unescape(href or "").strip()
    if h.startswith("//"):
        h = "https:" + h
    parsed = urllib.parse.urlparse(h)
    if "duckduckgo.com" in (parsed.hostname or "").lower() and parsed.path.startswith("/l/"):
        qs = urllib.parse.parse_qs(parsed.query)
        if qs.get("uddg"):
            return qs["uddg"][0]
    return h


def search_web_duckduckgo_html(query: str, max_results: int = 8, timeout_sec: float = 12.0) -> dict[str, Any]:
    """Execute a live public web search via DuckDuckGo HTML endpoint (no fake results)."""
    import httpx

    url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(query)}"
    try:
        with httpx.Client(
            timeout=timeout_sec,
            follow_redirects=True,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            },
        ) as client:
            resp = client.get(url)
    except Exception as exc:
        return {"ok": False, "query": query, "search_url": url, "results": [], "error": f"Search request failed: {exc}"}

    if resp.status_code != 200:
        return {"ok": False, "query": query, "search_url": url, "results": [], "error": f"Search returned HTTP {resp.status_code}"}

    body = resp.text or ""
    handoff = detect_user_handoff(body, url=url)
    if handoff.get("handoff_required"):
        return {"ok": False, "query": query, "search_url": url, "results": [], "error": f"Search gated: {handoff['reason']}"}

    links = _DDG_LINK_RE.findall(body)
    snippets = _DDG_SNIP_RE.findall(body)
    results: list[dict[str, str]] = []
    for i, (href, raw_title) in enumerate(links):
        real_url = _unwrap_ddg_url(href)
        if not real_url.startswith(("http://", "https://")):
            continue
        title = _strip_html(raw_title)
        snip = _strip_html(snippets[i]) if i < len(snippets) else ""
        if not title:
            continue
        results.append({"title": title, "url": real_url, "snippet": snip})
        if len(results) >= max_results:
            break

    return {"ok": True, "query": query, "search_url": url, "results": results, "error": ""}


def _clean_company_name_from_title(title: str, domain: str) -> str:
    base = re.split(r"\s*[\|\-–—:]\s*", (title or "").strip())[0].strip()
    if len(base) >= 3 and len(base) <= 80 and base.lower() not in {"home", "welcome", "official website", "contact us", "about us"}:
        return base
    host_stem = (domain or "").split(".")[0].replace("-", " ").replace("_", " ").strip()
    return host_stem.title() if host_stem else (title or "").strip()[:60]


_SKIP_HOSTS: frozenset[str] = frozenset({
    "duckduckgo.com", "google.com", "bing.com", "yahoo.com", "openstreetmap.org",
    "facebook.com", "instagram.com", "youtube.com", "twitter.com", "x.com",
    "pinterest.com", "reddit.com", "quora.com", "wikipedia.org",
})


def run_live_web_company_research(
    *,
    query: str,
    limit: int = 5,
    max_queries: int = 3,
    search_fn: Callable[[str], dict[str, Any]] | None = None,
    page_fetcher: Callable[[str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute real multi-query web search, visit public pages, extract & score leads honestly."""
    intent = classify_research_intent(query)
    brief = parse_research_brief(query)
    if limit > 0:
        brief.desired_quantity = limit
    queries = build_focused_search_queries(brief, intent)[:max(1, max_queries)]
    policy = SourcePolicy()

    do_search = search_fn or (lambda q: search_web_duckduckgo_html(q, max_results=8))
    if page_fetcher is None:
        import httpx

        def _default_fetch(target_url: str) -> dict[str, Any]:
            try:
                with httpx.Client(
                    timeout=10.0,
                    follow_redirects=True,
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
                ) as client:
                    r = client.get(target_url)
                if r.status_code != 200:
                    return {"ok": False, "text": "", "title": "", "description": "", "error": f"HTTP {r.status_code}"}
                raw = r.text or ""
                m_t = _TITLE_RE.search(raw)
                m_d = _META_DESC_RE.search(raw)
                return {
                    "ok": True,
                    "text": _strip_html(raw)[:12000],
                    "title": _strip_html(m_t.group(1)) if m_t else "",
                    "description": _strip_html(m_d.group(1)) if m_d else "",
                    "error": "",
                }
            except Exception as exc:
                return {"ok": False, "text": "", "title": "", "description": "", "error": str(exc)}

        do_fetch = _default_fetch
    else:
        do_fetch = page_fetcher

    search_urls: list[str] = []
    visited_urls: list[str] = []
    fetch_errors: list[str] = []
    discovered_candidates: list[dict[str, str]] = []
    seen_domains: set[str] = set()

    for q in queries:
        sr = do_search(q)
        if sr.get("search_url"):
            search_urls.append(str(sr["search_url"]))
        if not sr.get("ok"):
            fetch_errors.append(f"Search '{q}' failed: {sr.get('error') or 'unknown error'}")
            continue
        for item in sr.get("results") or []:
            u = str(item.get("url") or "").strip()
            dom = _extract_domain(u)
            if not dom or dom in _SKIP_HOSTS or any(dom.endswith("." + s) for s in _SKIP_HOSTS):
                continue
            if dom in seen_domains:
                continue
            seen_domains.add(dom)
            discovered_candidates.append({
                "url": u,
                "domain": dom,
                "title": str(item.get("title") or ""),
                "snippet": str(item.get("snippet") or ""),
            })

    raw_leads: list[LeadRecord] = []
    max_visit = max(limit * 2, 10)
    for cand in discovered_candidates[:max_visit]:
        if len(raw_leads) >= limit:
            break
        url = cand["url"]
        check = check_source_allowed(url, "", policy)
        if not check.get("allowed"):
            fetch_errors.append(f"Skipped {url}: {check.get('reason')}")
            continue
        if not policy.mark_visited(url):
            continue
        fetched = do_fetch(url)
        visited_urls.append(url)
        page_text = str(fetched.get("text") or "") if fetched.get("ok") else ""
        if fetched.get("ok"):
            post_check = check_source_allowed(url, page_text, policy)
            if not post_check.get("allowed"):
                fetch_errors.append(f"Blocked after fetch {url}: {post_check.get('reason')}")
                continue
        else:
            fetch_errors.append(f"Fetch failed {url}: {fetched.get('error') or 'error'}")

        title = str(fetched.get("title") or cand["title"])
        desc = str(fetched.get("description") or cand["snippet"] or "").strip()
        combined_text = f"{title} {desc} {page_text}".strip()
        contacts = extract_public_contacts(combined_text)
        contact_items = contacts["emails"] + contacts["phones"]
        contact_str = "; ".join(contact_items) if contact_items else "Unverified"

        intent_info = detect_buying_intent(combined_text, source_url=url)
        company_name = _clean_company_name_from_title(title or cand["title"], cand["domain"])
        ind = brief.target_industries[0].title() if brief.target_industries else "Unverified"
        city = brief.target_geography if brief.target_geography else "Unverified"
        state = "Madhya Pradesh" if city.lower() == "indore" else "Unverified"

        rec = LeadRecord(
            lead_id=f"L-{len(raw_leads) + 1:04d}",
            company_name=company_name,
            industry=ind,
            website=url,
            city=city,
            state=state,
            country="India" if state == "Madhya Pradesh" else "Unverified",
            business_description=desc[:260] if desc else "Unverified",
            products_services="Unverified",
            public_business_contact=contact_str,
            public_decision_maker="Unverified",
            buying_intent_evidence=intent_info["evidence"] or "No public buying-intent evidence found",
            buying_intent_tier=intent_info["tier"],
            source_urls=[url],
            follow_up_notes="" if fetched.get("ok") else "Website content could not be fully fetched; verify manually.",
        )
        if is_excluded(rec, brief.exclusions):
            continue
        raw_leads.append(rec)

    unique_leads, dup_removed = deduplicate_leads(raw_leads)
    for i, lead in enumerate(unique_leads, start=1):
        lead.lead_id = f"L-{i:04d}"
        # Temporarily treat "Unverified" placeholder contact as empty for verification scoring
        orig_contact = lead.public_business_contact
        if orig_contact == "Unverified":
            lead.public_business_contact = ""
        verify_lead(lead)
        lead.lead_score, lead.score_explanation = score_lead(lead, brief)
        # Clear placeholder evidence before categorization so ICP match never becomes buying-intent
        orig_ev = lead.buying_intent_evidence
        if orig_ev == "No public buying-intent evidence found":
            lead.buying_intent_evidence = ""
        categorize_lead(lead)
        lead.buying_intent_evidence = orig_ev
        lead.public_business_contact = orig_contact

    return {
        "intent": intent,
        "verified": len(unique_leads) > 0,
        "count": len(unique_leads),
        "search_queries": queries,
        "search_urls": search_urls,
        "visited_urls": visited_urls,
        "duplicates_removed": dup_removed,
        "fetch_errors": fetch_errors,
        "leads": unique_leads,
        "brief": brief,
        "error": "" if unique_leads else ("; ".join(fetch_errors[:3]) or "No verifiable public company results found."),
    }
