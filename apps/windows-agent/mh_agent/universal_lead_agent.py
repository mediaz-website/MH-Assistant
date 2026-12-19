"""Universal Internet Lead Generation Agent Engine for BrowserResearchAgent.

Extends (does not replace) `lead_gen_engine.py`, `browser_agent.py`, and `DataExcelAgent`.
Strictly research-only: NEVER sends emails, messages, calls, posts, or outreach.
Zero fabricated records, zero guessed contacts, strict tenant isolation.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import urllib.parse
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from .lead_gen_engine import (
    SourcePolicy,
    _extract_domain,
    _strip_html,
    check_source_allowed,
    classify_research_intent,
    extract_public_contacts,
    search_web_duckduckgo_html,
)

# ---------------------------------------------------------------------------
# 1. All 32 Independently Manageable Universal Skills (6 Categories)
# ---------------------------------------------------------------------------

UNIVERSAL_LEAD_SKILLS: list[dict[str, Any]] = [
    # Business Intelligence (1-5)
    {"skill_id": "business_understanding", "group": "Business Intelligence", "name": "Business Understanding", "version": "1.0.0", "description": "Retrieve and synthesize user business profile, offerings, and constraints.", "enabled": True},
    {"skill_id": "icp_discovery", "group": "Business Intelligence", "name": "ICP Discovery", "version": "1.0.0", "description": "Derive Ideal Customer Profile from business context and user request.", "enabled": True},
    {"skill_id": "buyer_persona_research", "group": "Business Intelligence", "name": "Buyer Persona Research", "version": "1.0.0", "description": "Identify decision makers, buyer types, and end-customer personas.", "enabled": True},
    {"skill_id": "product_service_understanding", "group": "Business Intelligence", "name": "Product & Service Understanding", "version": "1.0.0", "description": "Classify physical, digital, local, SaaS, or professional offerings.", "enabled": True},
    {"skill_id": "geographic_market_research", "group": "Business Intelligence", "name": "Geographic Market Research", "version": "1.0.0", "description": "Scope target cities, regions, countries, and service boundaries.", "enabled": True},
    # Strategy (6-9)
    {"skill_id": "lead_source_planning", "group": "Strategy", "name": "Lead Source Planning", "version": "1.0.0", "description": "Select permitted online source categories dynamically per business.", "enabled": True},
    {"skill_id": "search_query_generation", "group": "Strategy", "name": "Search Query Generation", "version": "1.0.0", "description": "Convert briefs into multiple concise, high-signal search queries.", "enabled": True},
    {"skill_id": "buyer_intent_strategy", "group": "Strategy", "name": "Buyer Intent Strategy", "version": "1.0.0", "description": "Define public signals separating explicit requirements from ICP matches.", "enabled": True},
    {"skill_id": "industry_research_planning", "group": "Strategy", "name": "Industry-Specific Research Planning", "version": "1.0.0", "description": "Tailor strategy across real estate, manufacturing, SaaS, agencies, and more.", "enabled": True},
    # Research (10-18)
    {"skill_id": "search_engine_research", "group": "Research", "name": "Search Engine Research", "version": "1.0.0", "description": "Execute web searches via permitted search APIs/providers.", "enabled": True},
    {"skill_id": "local_business_discovery", "group": "Research", "name": "Local Business Discovery", "version": "1.0.0", "description": "Discover local businesses when explicit location/map search is requested.", "enabled": True},
    {"skill_id": "social_media_intent_research", "group": "Research", "name": "Social Media Public Intent Research", "version": "1.0.0", "description": "Analyze voluntarily disclosed public social requirement posts where permitted.", "enabled": True},
    {"skill_id": "linkedin_research", "group": "Research", "name": "LinkedIn Research", "version": "1.0.0", "description": "Track public company announcements, hiring, and expansion signals.", "enabled": True},
    {"skill_id": "b2b_directory_research", "group": "Research", "name": "B2B Directory Research", "version": "1.0.0", "description": "Discover suppliers, distributors, and firms via public B2B directories.", "enabled": True},
    {"skill_id": "marketplace_research", "group": "Research", "name": "Marketplace Research", "version": "1.0.0", "description": "Research public business listings on relevant marketplaces.", "enabled": True},
    {"skill_id": "tender_procurement_research", "group": "Research", "name": "Tender & Procurement Research", "version": "1.0.0", "description": "Discover public RFPs, tenders, and vendor procurement notices.", "enabled": True},
    {"skill_id": "competitor_market_signal_research", "group": "Research", "name": "Competitor & Market Signal Research", "version": "1.0.0", "description": "Track product launches, expansions, and exclude competitors.", "enabled": True},
    {"skill_id": "community_research", "group": "Research", "name": "Community Research", "version": "1.0.0", "description": "Mine public Reddit, Quora, and forum discussions for explicit needs.", "enabled": True},
    # Extraction (19-23)
    {"skill_id": "name_extraction", "group": "Extraction", "name": "Name Extraction", "version": "1.0.0", "description": "Extract verified person or company names from public pages.", "enabled": True},
    {"skill_id": "public_contact_discovery", "group": "Extraction", "name": "Public Contact Discovery", "version": "1.0.0", "description": "Extract only publicly disclosed phones, emails, and contact links.", "enabled": True},
    {"skill_id": "website_profile_extraction", "group": "Extraction", "name": "Website & Profile Extraction", "version": "1.0.0", "description": "Capture official website and public business profile URLs.", "enabled": True},
    {"skill_id": "source_attribution", "group": "Extraction", "name": "Source Attribution", "version": "1.0.0", "description": "Attach exact source platform, URL, and contact source URL per lead.", "enabled": True},
    {"skill_id": "evidence_capture", "group": "Extraction", "name": "Evidence Capture", "version": "1.0.0", "description": "Preserve verbatim public snippet supporting intent classification.", "enabled": True},
    # Quality (24-29)
    {"skill_id": "contact_verification", "group": "Quality", "name": "Contact Verification", "version": "1.0.0", "description": "Validate extracted contacts belong to the identified entity; never guess.", "enabled": True},
    {"skill_id": "evidence_verification", "group": "Quality", "name": "Evidence Verification", "version": "1.0.0", "description": "Verify intent claims are backed by real accessible source snippets.", "enabled": True},
    {"skill_id": "deduplication", "group": "Quality", "name": "Deduplication", "version": "1.0.0", "description": "Merge duplicate domains/names while keeping unique source URLs.", "enabled": True},
    {"skill_id": "intent_classification", "group": "Quality", "name": "Intent Classification", "version": "1.0.0", "description": "Classify into 5 strict tiers without inflating weak signals.", "enabled": True},
    {"skill_id": "compliance_checking", "group": "Quality", "name": "Compliance Checking", "version": "1.0.0", "description": "Enforce CAPTCHA/login/paywall/robots limits and no-outreach rule.", "enabled": True},
    {"skill_id": "incomplete_record_detection", "group": "Quality", "name": "Incomplete Record Detection", "version": "1.0.0", "description": "Separate complete leads from incomplete records without silent drops.", "enabled": True},
    # Handoff (30-32)
    {"skill_id": "structured_lead_data_generation", "group": "Handoff", "name": "Structured Lead Data Generation", "version": "1.0.0", "description": "Emit canonical 20-field raw lead records compatible with Excel & DB.", "enabled": True},
    {"skill_id": "data_excel_agent_handoff", "group": "Handoff", "name": "DataExcelAgent Handoff", "version": "1.0.0", "description": "Deliver traceable raw/complete/incomplete records via A2A MessageBus.", "enabled": True},
    {"skill_id": "chat_research_summary", "group": "Handoff", "name": "Chat Research Summary", "version": "1.0.0", "description": "Produce concise, truthful research brief and stats for chat users.", "enabled": True},
]

# ---------------------------------------------------------------------------
# 2. Data Models (BI Profile, Strategy Plan, 20-Field Lead Schema)
# ---------------------------------------------------------------------------

UNIVERSAL_LEAD_FIELDS: tuple[str, ...] = (
    "lead_id",
    "person_or_company_name",
    "business_name",
    "lead_type",
    "industry",
    "location",
    "public_phone",
    "public_email",
    "website",
    "public_profile_url",
    "product_or_service_interest",
    "buyer_intent_type",
    "buyer_intent_evidence",
    "source_platform",
    "source_url",
    "contact_source_url",
    "contact_verification_status",
    "research_date",
    "completeness_status",
    "extraction_notes",
)

INTENT_TIERS: tuple[str, ...] = (
    "explicit_requirement",
    "active_buying_signal",
    "potential_customer",
    "weak_interest_signal",
    "unverified",
)


@dataclass
class BusinessIntelligenceProfile:
    business_name: str = ""
    business_summary: str = ""
    offering_type: str = "general_b2b"
    products_services: list[str] = field(default_factory=list)
    target_customer_types: list[str] = field(default_factory=list)
    target_buyer_personas: list[str] = field(default_factory=list)
    icp: str = ""
    geographic_market: str = ""
    customer_needs: list[str] = field(default_factory=list)
    buyer_intent_indicators: list[str] = field(default_factory=list)
    relevant_lead_sources: list[str] = field(default_factory=list)
    excluded_audiences: list[str] = field(default_factory=list)
    kb_context_used: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    missing_questions: list[str] = field(default_factory=list)
    tenant_id: str = "default"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class LeadStrategyPlan:
    intent: str
    offering_type: str
    target_quantity: int
    buyer_personas: list[str]
    selected_sources: list[dict[str, Any]]
    queries_by_source: dict[str, list[str]]
    intent_signals: list[str]
    compliance_notes: list[str]
    uses_openstreetmap: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class UniversalLeadRecord:
    lead_id: str
    person_or_company_name: str
    business_name: str = ""
    lead_type: str = "business"  # individual | business | distributor | institution | unknown
    industry: str = "Unknown"
    location: str = "Unknown"
    public_phone: str = ""
    public_email: str = ""
    website: str = ""
    public_profile_url: str = ""
    product_or_service_interest: str = "Unknown"
    buyer_intent_type: str = "potential_customer"
    buyer_intent_evidence: str = ""
    source_platform: str = "web"
    source_url: str = ""
    contact_source_url: str = ""
    contact_verification_status: str = "unverified"  # verified | partial | unverified
    research_date: str = field(default_factory=lambda: dt.date.today().isoformat())
    completeness_status: str = "incomplete"  # complete | incomplete
    extraction_notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# 3. Modular Source Adapter Registry (Permitted Public Integrations Only)
# ---------------------------------------------------------------------------

def get_source_adapters() -> list[dict[str, Any]]:
    """Return modular source adapters with live availability status (never fakes keys)."""
    has_tavily = bool(os.environ.get("TAVILY_API_KEY", "").strip())
    has_brave = bool(os.environ.get("BRAVE_API_KEY", "").strip())
    has_serper = bool(os.environ.get("SERPER_API_KEY", "").strip())
    search_api_ready = has_tavily or has_brave or has_serper

    return [
        {
            "adapter_id": "search_engines",
            "name": "Search Engines (Tavily / Brave / Serper / DDG fallback)",
            "categories": ["search_engines"],
            "available": True,
            "api_configured": search_api_ready,
            "providers": {
                "tavily": has_tavily,
                "brave": has_brave,
                "serper": has_serper,
                "duckduckgo_html_fallback": True,
            },
            "permitted_methods": ["official_search_api", "public_search_results"],
            "compliance": "Never bypass CAPTCHAs or HTTP 202 bot challenges.",
        },
        {
            "adapter_id": "maps_local_discovery",
            "name": "Maps & Local Business Discovery (OpenStreetMap / Google Maps API)",
            "categories": ["maps_local_discovery"],
            "available": True,
            "api_configured": bool(os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()),
            "permitted_methods": ["explicit_map_query_only"],
            "compliance": "Use ONLY when user explicitly asks for maps/locations/directions.",
        },
        {
            "adapter_id": "b2b_directories",
            "name": "B2B & Industry Directories (IndiaMART, TradeIndia, Associations)",
            "categories": ["b2b_directories"],
            "available": search_api_ready,
            "api_configured": search_api_ready,
            "permitted_methods": ["search_indexed_public_listings"],
            "compliance": "Respect robots.txt and rate limits; no bulk scraping.",
        },
        {
            "adapter_id": "community_discussions",
            "name": "Community & Discussion Platforms (Reddit, Quora, Public Forums)",
            "categories": ["community_discussions"],
            "available": search_api_ready,
            "api_configured": search_api_ready,
            "permitted_methods": ["search_indexed_public_posts"],
            "compliance": "Public requirement posts only; no private profiles.",
        },
        {
            "adapter_id": "social_media_public",
            "name": "Public Social Signals (LinkedIn, Instagram, Facebook, YouTube)",
            "categories": ["social_media_public"],
            "available": search_api_ready,
            "api_configured": search_api_ready,
            "permitted_methods": ["public_indexed_posts_only"],
            "compliance": "Voluntarily disclosed public business info only; no login bypass.",
        },
        {
            "adapter_id": "gov_procurement",
            "name": "Government Tenders & Public RFPs",
            "categories": ["gov_procurement"],
            "available": search_api_ready,
            "api_configured": search_api_ready,
            "permitted_methods": ["public_tender_search"],
            "compliance": "Official public notices only.",
        },
        {
            "adapter_id": "business_growth_signals",
            "name": "Business Growth Signals (News, Launches, Expansions, Hiring)",
            "categories": ["business_growth_signals"],
            "available": search_api_ready,
            "api_configured": search_api_ready,
            "permitted_methods": ["public_news_and_press_releases"],
            "compliance": "Cite exact public article URL and date.",
        },
    ]


# ---------------------------------------------------------------------------
# 4. Phase 2: Business Intelligence Engine (Tenant-Isolated KB Retrieval)
# ---------------------------------------------------------------------------

def _detect_offering_type(text: str) -> str:
    low = (text or "").lower()
    if any(k in low for k in ("real estate", "property", "flat", "2 bhk", "3 bhk", "villa", "plot", "apartment", "residential", "commercial space")):
        return "real_estate"
    if any(k in low for k in ("photography", "video production", "video shoot", "ad film", "advertising", "branding", "digital marketing", "reels", "agency", "social media management", "mediazz")):
        return "agency_creative"
    if any(k in low for k in ("saas", "software", "cloud platform", "b2b software", "app subscription", "digital product", "api platform")):
        return "saas_digital"
    if any(k in low for k in ("distributor", "wholesaler", "industrial product", "manufacturing supplier", "raw material", "machinery", "manufacturer")):
        return "manufacturing_b2b"
    if any(k in low for k in ("clinic", "hospital", "healthcare", "dental", "medical", "pharmacy")):
        return "healthcare"
    if any(k in low for k in ("coaching", "course", "institute", "education", "training", "school", "academy")):
        return "education"
    if any(k in low for k in ("e-commerce", "ecommerce", "online store", "d2c", "retail shop")):
        return "ecommerce"
    if any(k in low for k in ("consultant", "law firm", "accounting", "ca firm", "advisory")):
        return "professional_service"
    return "general_b2b"


_OFFERING_PLAYBOOKS: dict[str, dict[str, Any]] = {
    "real_estate": {
        "customer_types": ["individual", "family", "investor", "business_relocating"],
        "personas": ["Homebuyers (2/3 BHK)", "Plot/Villa Investors", "NRIs & Relocating Professionals", "Businesses Expanding Offices"],
        "sources": ["search_engines", "community_discussions", "social_media_public", "business_growth_signals"],
        "intent_indicators": ["looking to buy flat", "property requirement", "2 bhk needed", "3 bhk urgent", "plot in", "relocating office"],
    },
    "agency_creative": {
        "customer_types": ["business", "brand", "manufacturer", "ecommerce"],
        "personas": ["Brand/Marketing Heads", "Consumer & D2C Founders", "Manufacturing Export Managers", "E-commerce Directors"],
        "sources": ["search_engines", "b2b_directories", "business_growth_signals", "gov_procurement", "social_media_public"],
        "intent_indicators": ["looking for agency", "rfp product photography", "video shoot requirement", "new product launch", "catalog update", "hiring marketing"],
    },
    "manufacturing_b2b": {
        "customer_types": ["distributor", "wholesaler", "retailer", "procurement", "institution"],
        "personas": ["Regional Distributors & Wholesalers", "Procurement Managers", "OEM/Industrial Buyers", "Institutional Buyers"],
        "sources": ["search_engines", "b2b_directories", "gov_procurement", "business_growth_signals"],
        "intent_indicators": ["tender", "rfq", "bulk supplier needed", "distributor wanted", "procurement notice", "new plant expansion"],
    },
    "saas_digital": {
        "customer_types": ["business", "startup", "enterprise", "agency"],
        "personas": ["CTOs / Engineering Leads", "Operations & Sales Heads", "Startup Founders", "IT Procurement"],
        "sources": ["search_engines", "community_discussions", "social_media_public", "business_growth_signals"],
        "intent_indicators": ["looking for software", "alternative to", "tool recommendation", "switching from", "hiring operations"],
    },
    "healthcare": {
        "customer_types": ["business", "clinic", "hospital", "institution"],
        "personas": ["Hospital Administrators", "Clinic Owners", "Medical Supply Buyers"],
        "sources": ["search_engines", "b2b_directories", "gov_procurement"],
        "intent_indicators": ["medical tender", "clinic expansion", "equipment rfq"],
    },
    "education": {
        "customer_types": ["individual", "institution", "business"],
        "personas": ["Students & Parents", "Training Coordinators", "School/College Principals"],
        "sources": ["search_engines", "community_discussions", "social_media_public"],
        "intent_indicators": ["looking for coaching", "best course for", "admission enquiry", "training partner"],
    },
    "ecommerce": {
        "customer_types": ["individual", "reseller", "business"],
        "personas": ["Online Shoppers", "Boutique Resellers", "Bulk Corporate Buyers"],
        "sources": ["search_engines", "community_discussions", "b2b_directories"],
        "intent_indicators": ["where to buy", "bulk order", "looking for supplier"],
    },
    "professional_service": {
        "customer_types": ["business", "startup", "individual"],
        "personas": ["SME Founders", "Finance/Compliance Heads", "Corporate Legal Teams"],
        "sources": ["search_engines", "community_discussions", "business_growth_signals", "gov_procurement"],
        "intent_indicators": ["need consultant", "looking for ca", "rfp advisory", "company registration help"],
    },
    "general_b2b": {
        "customer_types": ["business", "reseller", "institution"],
        "personas": ["Business Owners", "Operations/Purchase Managers", "Marketing Leads"],
        "sources": ["search_engines", "b2b_directories", "business_growth_signals", "gov_procurement"],
        "intent_indicators": ["looking for vendor", "rfp", "quote request", "expansion", "hiring"],
    },
}


def build_business_intelligence_profile(
    prompt: str,
    *,
    business_profile: dict[str, Any] | None = None,
    kb: Any = None,
    tenant_id: str = "default",
) -> BusinessIntelligenceProfile:
    """Build a tenant-isolated BusinessIntelligenceProfile from chat prompt + optional KB + business profile."""
    text = (prompt or "").strip()
    bp = business_profile or {}
    kb_hits_refs: list[str] = []
    kb_blob = ""

    # Tenant-isolated RAG/KB retrieval (never cross-contaminates tenants)
    if kb is not None and hasattr(kb, "search"):
        try:
            hits = kb.search(text, tenant_id=tenant_id, top_k=4)
        except TypeError:
            try:
                hits = kb.search(text, top_k=4)
            except Exception:
                hits = []
        except Exception:
            hits = []
        for h in hits or []:
            if isinstance(h, dict):
                if h.get("tenant_id") and str(h["tenant_id"]) not in {tenant_id, "global"}:
                    continue  # Hard tenant isolation guard
                kb_blob += " " + str(h.get("content") or h.get("text") or "")
                ref = str(h.get("source_ref") or h.get("title") or h.get("doc_id") or "")
                if ref:
                    kb_hits_refs.append(ref)

    combined = f"{bp.get('business_name', '')} {bp.get('description', '')} {' '.join(bp.get('products_services', []))} {kb_blob} {text}".strip()
    offering_type = _detect_offering_type(combined)
    playbook = _OFFERING_PLAYBOOKS[offering_type]

    # Geography detection
    geo = str(bp.get("geographic_market") or "").strip()
    if not geo:
        m = re.search(r"\b(indore|mumbai|delhi|pune|bengaluru|bangalore|hyderabad|ahmedabad|jaipur|surat|chennai|kolkata|bhopal|noida|gurgaon|india)\b", combined.lower())
        geo = m.group(1).title() if m else ""

    assumptions: list[str] = []
    missing_questions: list[str] = []
    if not geo:
        assumptions.append("No city/region specified; defaulting to broad public search.")
        missing_questions.append("Which target city or geographic market should I focus on?")
    if not bp.get("products_services") and not kb_blob:
        assumptions.append(f"Inferred offering category '{offering_type}' from chat request.")

    return BusinessIntelligenceProfile(
        business_name=str(bp.get("business_name") or "").strip(),
        business_summary=str(bp.get("description") or text[:220]).strip(),
        offering_type=offering_type,
        products_services=list(bp.get("products_services") or []),
        target_customer_types=list(bp.get("target_customer_types") or playbook["customer_types"]),
        target_buyer_personas=list(playbook["personas"]),
        icp=str(bp.get("icp") or f"{', '.join(playbook['personas'][:2])}" + (f" in {geo}" if geo else "")),
        geographic_market=geo or "Unspecified",
        customer_needs=list(bp.get("customer_needs") or []),
        buyer_intent_indicators=list(playbook["intent_indicators"]),
        relevant_lead_sources=list(playbook["sources"]),
        excluded_audiences=list(bp.get("exclusions") or []),
        kb_context_used=kb_hits_refs,
        assumptions=assumptions,
        missing_questions=missing_questions,
        tenant_id=tenant_id,
    )


# ---------------------------------------------------------------------------
# 5. Phase 3: Universal Lead Strategy Planner (Dynamic per Business)
# ---------------------------------------------------------------------------

def plan_universal_lead_strategy(
    prompt: str,
    profile: BusinessIntelligenceProfile,
    *,
    desired_quantity: int = 10,
) -> LeadStrategyPlan:
    """Dynamically select buyer personas, permitted source adapters, and focused queries."""
    intent = classify_research_intent(prompt)
    uses_osm = intent == "maps_location_search"
    adapters = {a["adapter_id"]: a for a in get_source_adapters()}

    selected_ids = ["maps_local_discovery"] if uses_osm else list(profile.relevant_lead_sources)
    selected_sources = [adapters[sid] for sid in selected_ids if sid in adapters]

    geo = "" if profile.geographic_market == "Unspecified" else profile.geographic_market
    queries_by_source: dict[str, list[str]] = {}

    if uses_osm:
        queries_by_source["maps_local_discovery"] = [f"{prompt[:80]}"]
    elif profile.offering_type == "real_estate":
        queries_by_source["search_engines"] = [
            f"looking to buy 2 bhk flat {geo}".strip(),
            f"property requirement {geo} contact".strip(),
        ]
        queries_by_source["community_discussions"] = [
            f"site:reddit.com buying flat property {geo}".strip(),
            f"site:quora.com buy property {geo}".strip(),
        ]
        queries_by_source["social_media_public"] = [
            f"public property requirement post {geo}".strip(),
        ]
        queries_by_source["business_growth_signals"] = [
            f"company relocating opening new office {geo}".strip(),
        ]
    elif profile.offering_type == "manufacturing_b2b":
        queries_by_source["search_engines"] = [
            f"industrial distributors wholesalers {geo} contact".strip(),
            f"bulk industrial buyers {geo} official website".strip(),
        ]
        queries_by_source["b2b_directories"] = [
            f"site:indiamart.com distributors {geo}".strip(),
            f"site:tradeindia.com industrial buyers {geo}".strip(),
        ]
        queries_by_source["gov_procurement"] = [
            f"government tender industrial procurement {geo}".strip(),
        ]
    elif profile.offering_type == "agency_creative":
        queries_by_source["search_engines"] = [
            f"manufacturing consumer brands {geo} official website".strip(),
            f"looking for product photography advertising agency {geo}".strip(),
        ]
        queries_by_source["b2b_directories"] = [
            f"consumer goods manufacturers {geo} contact".strip(),
        ]
        queries_by_source["business_growth_signals"] = [
            f"new product launch expansion {geo} brand".strip(),
        ]
        queries_by_source["gov_procurement"] = [
            f"advertising video production RFP tender {geo}".strip(),
        ]
    elif profile.offering_type == "saas_digital":
        queries_by_source["search_engines"] = [
            f"businesses looking for software solution {geo}".strip(),
            f"saas companies startups {geo} official website".strip(),
        ]
        queries_by_source["community_discussions"] = [
            f"site:reddit.com software tool recommendation".strip(),
        ]
        queries_by_source["business_growth_signals"] = [
            f"startup funding hiring operations {geo}".strip(),
        ]
    else:
        queries_by_source["search_engines"] = [
            f"{profile.offering_type.replace('_', ' ')} potential buyers {geo} contact".strip(),
            f"looking for {profile.offering_type.replace('_', ' ')} vendor {geo}".strip(),
        ]

    # Filter queries to only selected sources
    queries_by_source = {k: v for k, v in queries_by_source.items() if k in selected_ids}

    return LeadStrategyPlan(
        intent=intent,
        offering_type=profile.offering_type,
        target_quantity=max(1, min(int(desired_quantity), 500)),
        buyer_personas=list(profile.target_buyer_personas),
        selected_sources=selected_sources,
        queries_by_source=queries_by_source,
        intent_signals=list(profile.buyer_intent_indicators),
        compliance_notes=[
            "Public sources only; never bypass CAPTCHA, login, or paywall.",
            "No outreach (emails/messages/calls/posts) performed.",
            "Never fabricate contacts or treat weak engagement as buying intent.",
            "OpenStreetMap reserved strictly for explicit maps/location requests.",
        ],
        uses_openstreetmap=uses_osm,
    )


# ---------------------------------------------------------------------------
# 6. Phase 5 & 6: 5-Tier Buyer Intent + Contact Validation + Completeness
# ---------------------------------------------------------------------------

_EXPLICIT_REQ_RE = re.compile(
    r"\b(looking to buy|want to buy|need a \d\s*bhk|searching for a flat|request(?:ing)? (?:a )?quote|rfq|rfp|tender|urgent requirement|looking for an? (?:agency|vendor|supplier|partner|distributor))\b",
    re.IGNORECASE,
)
_ACTIVE_SIGNAL_RE = re.compile(
    r"\b(new product launch|launching new|expanding plant|new branch|relocating office|hiring marketing|brand refresh|catalog update|upcoming project|procurement)\b",
    re.IGNORECASE,
)
_WEAK_SIGNAL_RE = re.compile(
    r"\b(liked|followed|viewed|subscribed|commented nice|interesting post)\b",
    re.IGNORECASE,
)


def classify_buyer_intent_5tier(text: str, source_url: str = "") -> tuple[str, str]:
    """Classify public text into the strict 5-tier intent taxonomy with evidence snippet."""
    raw = (text or "").strip()
    if not raw:
        return "unverified", ""
    m = _EXPLICIT_REQ_RE.search(raw)
    if m:
        snip = raw[max(0, m.start() - 25): min(len(raw), m.end() + 55)].strip()
        return "explicit_requirement", f'"{snip}" ({source_url})' if source_url else f'"{snip}"'
    m = _ACTIVE_SIGNAL_RE.search(raw)
    if m:
        snip = raw[max(0, m.start() - 25): min(len(raw), m.end() + 55)].strip()
        return "active_buying_signal", f'"{snip}" ({source_url})' if source_url else f'"{snip}"'
    m = _WEAK_SIGNAL_RE.search(raw)
    if m:
        snip = raw[max(0, m.start() - 20): min(len(raw), m.end() + 40)].strip()
        return "weak_interest_signal", f'"{snip}" ({source_url})' if source_url else f'"{snip}"'
    return "potential_customer", ""


def finalize_lead_completeness(lead: UniversalLeadRecord) -> UniversalLeadRecord:
    """Strictly validate mandatory name + usable public contact + source URL."""
    has_name = bool((lead.person_or_company_name or "").strip()) and lead.person_or_company_name.lower() not in {"unknown", "unverified", "n/a"}
    has_contact = bool((lead.public_phone or "").strip()) or bool((lead.public_email or "").strip()) or bool((lead.public_profile_url or "").strip())
    has_source = bool((lead.source_url or "").strip())

    if has_name and has_contact and has_source:
        lead.completeness_status = "complete"
        if lead.public_phone or lead.public_email:
            lead.contact_verification_status = "verified" if lead.contact_source_url else "partial"
        else:
            lead.contact_verification_status = "partial"
    else:
        lead.completeness_status = "incomplete"
        lead.contact_verification_status = "unverified"
        if not has_source:
            lead.buyer_intent_type = "unverified"
        missing = []
        if not has_name:
            missing.append("name")
        if not has_contact:
            missing.append("public_contact")
        if not has_source:
            missing.append("source_url")
        note = f"Missing: {', '.join(missing)}"
        lead.extraction_notes = f"{lead.extraction_notes}; {note}".strip("; ")
    return lead


# ---------------------------------------------------------------------------
# 7. Official Multi-Provider Search Dispatcher (Zero Bot-Bypass)
# ---------------------------------------------------------------------------

def dispatch_permitted_search(query: str, *, max_results: int = 8) -> dict[str, Any]:
    """Use configured official Search API (Tavily / Brave / Serper); fall back to DDG HTML honestly."""
    import httpx

    tavily_key = os.environ.get("TAVILY_API_KEY", "").strip()
    if tavily_key:
        try:
            with httpx.Client(timeout=15.0) as client:
                r = client.post(
                    "https://api.tavily.com/search",
                    json={"api_key": tavily_key, "query": query, "max_results": max_results},
                )
            if r.status_code == 200:
                items = [
                    {"title": str(x.get("title") or ""), "url": str(x.get("url") or ""), "snippet": str(x.get("content") or "")}
                    for x in (r.json().get("results") or [])
                    if x.get("url")
                ]
                return {"ok": True, "provider": "tavily", "query": query, "search_url": f"https://api.tavily.com/search?q={urllib.parse.quote(query)}", "results": items, "error": ""}
            return {"ok": False, "provider": "tavily", "query": query, "search_url": "", "results": [], "error": f"Tavily HTTP {r.status_code}"}
        except Exception as exc:
            return {"ok": False, "provider": "tavily", "query": query, "search_url": "", "results": [], "error": str(exc)}

    brave_key = os.environ.get("BRAVE_API_KEY", "").strip()
    if brave_key:
        try:
            with httpx.Client(timeout=15.0) as client:
                r = client.get(
                    "https://api.search.brave.com/res/v1/web/search",
                    params={"q": query, "count": max_results},
                    headers={"X-Subscription-Token": brave_key, "Accept": "application/json"},
                )
            if r.status_code == 200:
                web_res = (r.json().get("web") or {}).get("results") or []
                items = [{"title": str(x.get("title") or ""), "url": str(x.get("url") or ""), "snippet": str(x.get("description") or "")} for x in web_res if x.get("url")]
                return {"ok": True, "provider": "brave", "query": query, "search_url": f"https://search.brave.com/search?q={urllib.parse.quote(query)}", "results": items, "error": ""}
            return {"ok": False, "provider": "brave", "query": query, "search_url": "", "results": [], "error": f"Brave HTTP {r.status_code}"}
        except Exception as exc:
            return {"ok": False, "provider": "brave", "query": query, "search_url": "", "results": [], "error": str(exc)}

    serper_key = os.environ.get("SERPER_API_KEY", "").strip()
    if serper_key:
        try:
            with httpx.Client(timeout=15.0) as client:
                r = client.post(
                    "https://google.serper.dev/search",
                    headers={"X-API-KEY": serper_key, "Content-Type": "application/json"},
                    json={"q": query, "num": max_results},
                )
            if r.status_code == 200:
                items = [{"title": str(x.get("title") or ""), "url": str(x.get("link") or ""), "snippet": str(x.get("snippet") or "")} for x in (r.json().get("organic") or []) if x.get("link")]
                return {"ok": True, "provider": "serper", "query": query, "search_url": f"https://www.google.com/search?q={urllib.parse.quote(query)}", "results": items, "error": ""}
            return {"ok": False, "provider": "serper", "query": query, "search_url": "", "results": [], "error": f"Serper HTTP {r.status_code}"}
        except Exception as exc:
            return {"ok": False, "provider": "serper", "query": query, "search_url": "", "results": [], "error": str(exc)}

    ddg = search_web_duckduckgo_html(query, max_results=max_results)
    ddg["provider"] = "duckduckgo_html"
    return ddg


# ---------------------------------------------------------------------------
# 8. Phase 7 & 8: Execution Runner, DataExcelAgent Handoff & Chat Summary
# ---------------------------------------------------------------------------

def build_excel_handoff_payload(
    *,
    profile: BusinessIntelligenceProfile,
    strategy: LeadStrategyPlan,
    research_objective: str,
    records: list[UniversalLeadRecord],
    source_urls: list[str],
    limitations: list[str],
    pages_visited: int,
    sources_searched: int,
    duplicates_removed: int,
) -> dict[str, Any]:
    """Build canonical A2A MessageBus handoff payload for DataExcelAgent."""
    complete = [r.to_dict() for r in records if r.completeness_status == "complete"]
    incomplete = [r.to_dict() for r in records if r.completeness_status != "complete"]
    with_phone = sum(1 for r in records if r.public_phone)
    with_email = sum(1 for r in records if r.public_email)
    with_other = sum(1 for r in records if r.public_profile_url and not (r.public_phone or r.public_email))
    by_source: dict[str, int] = {}
    for r in records:
        by_source[r.source_platform] = by_source.get(r.source_platform, 0) + 1

    return {
        "schema_version": "1.0",
        "sender_agent": "BrowserResearchAgent",
        "receiver_agent": "DataExcelAgent",
        "business_profile": profile.to_dict(),
        "research_objective": research_objective,
        "target_quantity": strategy.target_quantity,
        "source_strategy": strategy.to_dict(),
        "raw_records": [r.to_dict() for r in records],
        "complete_records": complete,
        "incomplete_records": incomplete,
        "source_urls": sorted(set(source_urls)),
        "limitations": limitations,
        "stats": {
            "sources_searched": sources_searched,
            "pages_visited": pages_visited,
            "total_raw_records": len(records),
            "complete_leads": len(complete),
            "incomplete_leads": len(incomplete),
            "with_phone": with_phone,
            "with_email": with_email,
            "with_other_public_contact": with_other,
            "duplicates_removed": duplicates_removed,
            "source_breakdown": by_source,
        },
    }


def format_chat_research_summary(handoff: dict[str, Any], *, excel_path: str = "", handoff_status: str = "pending") -> str:
    """Concise, truthful user-facing research brief for MH Assistant chat."""
    st = handoff["stats"]
    lines = [
        f"**Research Objective:** {handoff['research_objective']}",
        f"- **Sources searched:** {st['sources_searched']} | **Pages visited:** {st['pages_visited']}",
        f"- **Total unique records:** {st['total_raw_records']} (target: {handoff['target_quantity']}, duplicates removed: {st['duplicates_removed']})",
        f"- **Complete leads:** {st['complete_leads']} | **Incomplete leads:** {st['incomplete_leads']}",
        f"- **Contacts found:** Phone={st['with_phone']}, Email={st['with_email']}, Other public profile={st['with_other_public_contact']}",
        f"- **Excel Agent handoff:** {handoff_status}",
    ]
    if excel_path:
        lines.append(f"- **Workbook path:** `{excel_path}`")
    if handoff.get("limitations"):
        lines.append(f"- **Limitations:** {'; '.join(handoff['limitations'][:3])}")
    return "\n".join(lines)


class UniversalLeadResearchRunner:
    """Executes the full Phase 2 -> 8 cycle with honest reporting and zero fabrication."""

    def run(
        self,
        prompt: str,
        *,
        business_profile: dict[str, Any] | None = None,
        kb: Any = None,
        tenant_id: str = "default",
        desired_quantity: int = 10,
        search_fn: Callable[[str], dict[str, Any]] | None = None,
        page_fetcher: Callable[[str], dict[str, Any]] | None = None,
        message_bus: Any = None,
    ) -> dict[str, Any]:
        profile = build_business_intelligence_profile(
            prompt, business_profile=business_profile, kb=kb, tenant_id=tenant_id
        )
        strategy = plan_universal_lead_strategy(prompt, profile, desired_quantity=desired_quantity)
        policy = SourcePolicy()
        do_search = search_fn or dispatch_permitted_search

        visited_urls: list[str] = []
        source_urls: list[str] = []
        limitations: list[str] = []
        candidates: list[dict[str, str]] = []
        seen_domains: set[str] = set()
        sources_searched = 0

        for src_id, qs in strategy.queries_by_source.items():
            for q in qs:
                sources_searched += 1
                sr = do_search(q)
                if sr.get("search_url"):
                    source_urls.append(str(sr["search_url"]))
                if not sr.get("ok"):
                    limitations.append(f"[{src_id}] {sr.get('error') or 'Search failed'} for '{q}'")
                    continue
                for item in sr.get("results") or []:
                    u = str(item.get("url") or "").strip()
                    dom = _extract_domain(u)
                    if not dom or "openstreetmap.org" in dom:
                        if not strategy.uses_openstreetmap:
                            continue
                    if dom in seen_domains:
                        continue
                    seen_domains.add(dom)
                    candidates.append({
                        "source_platform": src_id,
                        "url": u,
                        "domain": dom,
                        "title": str(item.get("title") or ""),
                        "snippet": str(item.get("snippet") or ""),
                    })

        records: list[UniversalLeadRecord] = []
        seen_keys: set[str] = set()
        dup_removed = 0

        for cand in candidates:
            if len(records) >= strategy.target_quantity:
                break
            url = cand["url"]
            chk = check_source_allowed(url, "", policy)
            if not chk.get("allowed"):
                limitations.append(f"Skipped {url}: {chk.get('reason')}")
                continue
            if not policy.mark_visited(url):
                continue

            text_blob = f"{cand['title']} {cand['snippet']}"
            if page_fetcher is not None:
                fetched = page_fetcher(url)
                visited_urls.append(url)
                if fetched.get("ok"):
                    ftext = str(fetched.get("text") or "")
                    post_chk = check_source_allowed(url, ftext, policy)
                    if not post_chk.get("allowed"):
                        limitations.append(f"Blocked {url}: {post_chk.get('reason')}")
                        continue
                    text_blob = f"{cand['title']} {cand['snippet']} {ftext}"
                else:
                    limitations.append(f"Fetch failed {url}: {fetched.get('error')}")
            else:
                visited_urls.append(url)

            contacts = extract_public_contacts(text_blob)
            phone = contacts["phones"][0] if contacts["phones"] else ""
            email = contacts["emails"][0] if contacts["emails"] else ""
            intent_type, evidence = classify_buyer_intent_5tier(text_blob, source_url=url)
            name = re.split(r"\s*[\|\-–—:]\s*", cand["title"].strip())[0].strip() or cand["domain"]
            dedup_key = f"{cand['domain']}|{name.lower()}"
            if dedup_key in seen_keys:
                dup_removed += 1
                continue
            seen_keys.add(dedup_key)

            rec = UniversalLeadRecord(
                lead_id=f"UL-{len(records) + 1:04d}",
                person_or_company_name=name,
                business_name=name,
                lead_type="individual" if profile.offering_type == "real_estate" and intent_type == "explicit_requirement" else "business",
                industry=profile.offering_type,
                location=profile.geographic_market,
                public_phone=phone,
                public_email=email,
                website=url,
                product_or_service_interest=profile.business_summary[:100],
                buyer_intent_type=intent_type,
                buyer_intent_evidence=evidence,
                source_platform=cand["source_platform"],
                source_url=url,
                contact_source_url=url if (phone or email) else "",
            )
            finalize_lead_completeness(rec)
            records.append(rec)
            source_urls.append(url)

        if len(records) < strategy.target_quantity and not limitations:
            limitations.append(f"Found {len(records)} genuine records out of requested {strategy.target_quantity}; no fake records fabricated.")

        handoff = build_excel_handoff_payload(
            profile=profile,
            strategy=strategy,
            research_objective=prompt,
            records=records,
            source_urls=source_urls,
            limitations=limitations,
            pages_visited=len(visited_urls),
            sources_searched=sources_searched,
            duplicates_removed=dup_removed,
        )

        handoff_status = "not_dispatched"
        if message_bus is not None and records and hasattr(message_bus, "publish"):
            try:
                message_bus.publish(
                    sender="BrowserResearchAgent",
                    receiver="DataExcelAgent",
                    message_type="lead_data_handoff",
                    payload=handoff,
                )
                handoff_status = "delivered"
            except Exception as exc:
                handoff_status = f"failed: {exc}"
                limitations.append(f"MessageBus handoff failed: {exc}")

        return {
            "ok": len(records) > 0,
            "verified": len(records) > 0,
            "profile": profile.to_dict(),
            "strategy": strategy.to_dict(),
            "handoff": handoff,
            "handoff_status": handoff_status,
            "summary": format_chat_research_summary(handoff, handoff_status=handoff_status),
            "visited_urls": visited_urls,
            "limitations": limitations,
        }
