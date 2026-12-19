"""Persistent SQLite-backed repository for MH Assistant Super Admin Control Plane.

Provides durable storage across restarts for all Super Admin entities while keeping
a clean adapter boundary for Supabase PostgreSQL (`migrations/0002_super_admin_full.sql`).
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from auth_mfa import RBAC_ROLES

DEFAULT_AGENTS: tuple[tuple[str, str, str, str, int], ...] = (
    ("AgenticAIManager", "Agentic AI Manager", "Central orchestrator & objective planner", "orchestrator", 100),
    ("BrowserResearchAgent", "Browser & Web Research Agent", "Web research, navigation & public data collection", "research", 90),
    ("ComputerOperatorAgent", "Windows Computer Operator Agent", "Desktop apps, UI actions, keyboard & mouse control", "operator", 95),
    ("FilesDocumentsAgent", "Files & Documents Agent", "Folders, TXT, DOCX & PDF creation and reading", "documents", 85),
    ("DataExcelAgent", "Data & Excel Agent", "Excel workbooks, formulas & structured tables", "data", 85),
    ("MediaAgent", "Media & Creative Workflow Agent", "Audio, video & image workflows", "media", 70),
    ("CodingAgent", "Coding & Software Engineering Agent", "Code authoring, debugging & git workflows", "coding", 80),
    ("SystemAgent", "Windows System & Diagnostics Agent", "System diagnostics, processes & environment health", "system", 75),
    ("KnowledgeManagementAgent", "Knowledge & Memory Agent", "Local memory & knowledge base retrieval", "knowledge", 80),
    ("QAAgent", "Independent Quality Assurance Agent", "Independent output & deliverable verification", "qa", 95),
    ("RecoveryAgent", "Failure Diagnosis & Recovery Agent", "Error diagnosis, strategy switching & retries", "recovery", 90),
    ("APIIntegrationAgent", "API & Model Provider Integration Agent", "External APIs & multi-model routing", "integration", 75),
    ("ScreenObserverAgent", "Screen Observer & Visual Feedback Agent", "Read-only permission-gated visual screen observer", "observer", 88),
)


class ControlPlaneDB:
    """Thread-safe persistent SQLite store for all Control Plane entities."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._init_schema()
        self._seed_defaults()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS admin_roles (
                    role_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    permissions_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS admin_users (
                    admin_user_id TEXT PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role_id TEXT NOT NULL REFERENCES admin_roles(role_id),
                    totp_secret TEXT NOT NULL DEFAULT '',
                    mfa_enabled INTEGER NOT NULL DEFAULT 0,
                    active INTEGER NOT NULL DEFAULT 1,
                    failed_attempts INTEGER NOT NULL DEFAULT 0,
                    locked_until REAL NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS admin_sessions (
                    jti TEXT PRIMARY KEY,
                    admin_user_id TEXT NOT NULL REFERENCES admin_users(admin_user_id) ON DELETE CASCADE,
                    role_id TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    revoked_at REAL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS revoked_tokens (
                    jti TEXT PRIMARY KEY,
                    revoked_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tenants (
                    tenant_id TEXT PRIMARY KEY,
                    slug TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    plan_tier TEXT NOT NULL DEFAULT 'free_trial',
                    status TEXT NOT NULL DEFAULT 'active',
                    max_devices INTEGER NOT NULL DEFAULT 1,
                    usage_limit_daily INTEGER NOT NULL DEFAULT 100,
                    billing_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS installations (
                    installation_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
                    device_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    app_version TEXT NOT NULL,
                    os_version TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    active_bundle_version TEXT NOT NULL DEFAULT '',
                    last_seen REAL NOT NULL,
                    created_at REAL NOT NULL,
                    UNIQUE (tenant_id, device_id)
                );
                CREATE TABLE IF NOT EXISTS agent_definitions (
                    agent_id TEXT PRIMARY KEY,
                    agent_name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'specialist',
                    priority INTEGER NOT NULL DEFAULT 50,
                    is_system INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    archived INTEGER NOT NULL DEFAULT 0,
                    current_version TEXT NOT NULL DEFAULT '1.0.0',
                    config_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_versions (
                    version_id TEXT PRIMARY KEY,
                    agent_id TEXT NOT NULL REFERENCES agent_definitions(agent_id),
                    version TEXT NOT NULL,
                    system_instructions TEXT NOT NULL DEFAULT '',
                    allowed_permissions_json TEXT NOT NULL DEFAULT '[]',
                    model_routing_json TEXT NOT NULL DEFAULT '{}',
                    skills_json TEXT NOT NULL DEFAULT '[]',
                    kb_ids_json TEXT NOT NULL DEFAULT '[]',
                    workflow_id TEXT NOT NULL DEFAULT '',
                    verification_rules_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'draft',
                    eval_score REAL,
                    published_at REAL,
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    UNIQUE (agent_id, version)
                );
                CREATE TABLE IF NOT EXISTS agent_training_examples (
                    example_id TEXT PRIMARY KEY,
                    agent_id TEXT NOT NULL REFERENCES agent_definitions(agent_id),
                    user_request TEXT NOT NULL,
                    expected_intent TEXT NOT NULL DEFAULT '',
                    expected_plan TEXT NOT NULL DEFAULT '',
                    expected_tools_json TEXT NOT NULL DEFAULT '[]',
                    expected_output TEXT NOT NULL DEFAULT '',
                    verification_criteria TEXT NOT NULL DEFAULT '',
                    is_negative INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS training_runs (
                    run_id TEXT PRIMARY KEY,
                    agent_id TEXT NOT NULL REFERENCES agent_definitions(agent_id),
                    version TEXT NOT NULL,
                    total_cases INTEGER NOT NULL,
                    passed_cases INTEGER NOT NULL,
                    score REAL NOT NULL,
                    regressions_json TEXT NOT NULL DEFAULT '[]',
                    metrics_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL,
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS manager_config (
                    config_id TEXT PRIMARY KEY,
                    version TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'published',
                    updated_by TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS knowledge_bases (
                    kb_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    tenant_id TEXT,
                    agent_id TEXT,
                    description TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS knowledge_documents (
                    doc_id TEXT PRIMARY KEY,
                    kb_id TEXT NOT NULL REFERENCES knowledge_bases(kb_id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    source_ref TEXT NOT NULL DEFAULT '',
                    content_hash TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS knowledge_chunks (
                    chunk_id TEXT PRIMARY KEY,
                    doc_id TEXT NOT NULL REFERENCES knowledge_documents(doc_id) ON DELETE CASCADE,
                    kb_id TEXT NOT NULL REFERENCES knowledge_bases(kb_id) ON DELETE CASCADE,
                    content TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS skills (
                    skill_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    version TEXT NOT NULL DEFAULT '1.0.0',
                    description TEXT NOT NULL DEFAULT '',
                    agent_id TEXT NOT NULL DEFAULT '',
                    permissions_json TEXT NOT NULL DEFAULT '[]',
                    schema_json TEXT NOT NULL DEFAULT '{}',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tools (
                    tool_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    allowlisted INTEGER NOT NULL DEFAULT 1,
                    requires_approval INTEGER NOT NULL DEFAULT 0,
                    min_plan TEXT NOT NULL DEFAULT 'free_trial',
                    schema_json TEXT NOT NULL DEFAULT '{}',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workflows (
                    workflow_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    version TEXT NOT NULL DEFAULT '1.0.0',
                    agent_id TEXT NOT NULL DEFAULT '',
                    nodes_json TEXT NOT NULL DEFAULT '[]',
                    edges_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'draft',
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS feature_flags (
                    flag_id TEXT PRIMARY KEY,
                    flag_key TEXT NOT NULL,
                    tenant_id TEXT NOT NULL DEFAULT 'global',
                    enabled INTEGER NOT NULL DEFAULT 0,
                    rollout_percent INTEGER NOT NULL DEFAULT 100,
                    feature_type TEXT NOT NULL DEFAULT 'dynamic_config',
                    min_plan TEXT NOT NULL DEFAULT 'free_trial',
                    config_json TEXT NOT NULL DEFAULT '{}',
                    updated_at REAL NOT NULL,
                    UNIQUE (flag_key, tenant_id)
                );
                CREATE TABLE IF NOT EXISTS model_providers (
                    provider_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    priority INTEGER NOT NULL DEFAULT 1,
                    fallback_provider TEXT NOT NULL DEFAULT '',
                    encrypted_key_ref TEXT NOT NULL DEFAULT '',
                    masked_key TEXT NOT NULL DEFAULT '',
                    cost_per_1k REAL NOT NULL DEFAULT 0.0,
                    rate_limit_rpm INTEGER NOT NULL DEFAULT 60,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    health_status TEXT NOT NULL DEFAULT 'healthy',
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS usage_records (
                    record_id TEXT PRIMARY KEY,
                    tenant_id TEXT,
                    agent_id TEXT NOT NULL DEFAULT '',
                    provider_id TEXT NOT NULL DEFAULT '',
                    tokens_used INTEGER NOT NULL DEFAULT 0,
                    cost_usd REAL NOT NULL DEFAULT 0.0,
                    duration_ms REAL NOT NULL DEFAULT 0.0,
                    success INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS releases (
                    release_id TEXT PRIMARY KEY,
                    release_type TEXT NOT NULL,
                    version TEXT NOT NULL,
                    min_app_version TEXT NOT NULL DEFAULT '2.0.0',
                    sha256 TEXT NOT NULL,
                    signature_alg TEXT NOT NULL DEFAULT 'Ed25519',
                    signature TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'draft',
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    UNIQUE (release_type, version)
                );
                CREATE TABLE IF NOT EXISTS deployment_jobs (
                    job_id TEXT PRIMARY KEY,
                    release_id TEXT NOT NULL REFERENCES releases(release_id),
                    tenant_id TEXT,
                    target_scope TEXT NOT NULL DEFAULT 'global',
                    status TEXT NOT NULL DEFAULT 'pending',
                    details_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS learning_proposals (
                    proposal_id TEXT PRIMARY KEY,
                    agent_id TEXT NOT NULL,
                    source_pattern TEXT NOT NULL,
                    proposed_change TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending_review',
                    reviewed_by TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS notifications (
                    notif_id TEXT PRIMARY KEY,
                    severity TEXT NOT NULL DEFAULT 'info',
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    read INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_logs (
                    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor_type TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    tenant_id TEXT,
                    action TEXT NOT NULL,
                    resource_type TEXT NOT NULL,
                    resource_id TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL
                );
                """
            )
            self._conn.commit()

    def _seed_defaults(self) -> None:
        now = time.time()
        with self._lock:
            for rid, (label, perms) in RBAC_ROLES.items():
                self._conn.execute(
                    "INSERT OR IGNORE INTO admin_roles (role_id, display_name, permissions_json) VALUES (?, ?, ?)",
                    (rid, label, json.dumps(perms)),
                )
            for aid, name, desc, cat, prio in DEFAULT_AGENTS:
                self._conn.execute(
                    """INSERT OR IGNORE INTO agent_definitions
                    (agent_id, agent_name, description, category, priority, is_system, enabled, archived, current_version, config_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 1, 1, 0, '1.0.0', '{}', ?, ?)""",
                    (aid, name, desc, cat, prio, now, now),
                )
                self._conn.execute(
                    """INSERT OR IGNORE INTO agent_versions
                    (version_id, agent_id, version, system_instructions, status, published_at, created_by, created_at)
                    VALUES (?, ?, '1.0.0', ?, 'published', ?, 'system', ?)""",
                    (f"{aid}:1.0.0", aid, desc, now, now),
                )
            self._conn.execute(
                """INSERT OR IGNORE INTO manager_config (config_id, version, config_json, status, updated_by, updated_at)
                VALUES ('default', '1.0.0', ?, 'published', 'system', ?)""",
                (
                    json.dumps(
                        {
                            "confidence_threshold": 0.72,
                            "parallel_execution": True,
                            "deterministic_fast_path": True,
                            "max_retries": 2,
                            "require_qa_gate": True,
                        }
                    ),
                    now,
                ),
            )
            # Seed BrowserResearchAgent expert config, 11 skills & 10 realistic evaluation examples (idempotent)
            br_cfg = {
                "permitted_source_categories": [
                    "official_website",
                    "business_directory",
                    "industry_association",
                    "public_news",
                    "public_rfp",
                    "public_professional",
                ],
                "scoring_rules": {
                    "icp_fit": 30,
                    "service_relevance": 25,
                    "geographic_fit": 20,
                    "buying_intent_evidence": 15,
                    "verification_completeness": 10,
                },
                "extraction_schema": [
                    "Lead ID", "Company Name", "Industry", "Website", "City", "State", "Country",
                    "Business Description", "Products / Services", "Public Business Contact",
                    "Public Decision Maker Information", "Buying Intent Evidence", "Lead Category",
                    "Lead Score", "Score Explanation", "Source URLs", "Verification Status",
                    "Research Date", "Follow-up Notes",
                ],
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
            cur_br = self._conn.execute(
                "SELECT config_json FROM agent_definitions WHERE agent_id = 'BrowserResearchAgent'"
            ).fetchone()
            if cur_br is not None and (not cur_br["config_json"] or cur_br["config_json"] == "{}"):
                self._conn.execute(
                    "UPDATE agent_definitions SET config_json = ?, updated_at = ? WHERE agent_id = 'BrowserResearchAgent'",
                    (json.dumps(br_cfg), now),
                )

            br_skills = [
                ("business_research", "Business Research", "Research companies, offerings, locations, announcements and public profiles.", ["browser_open", "web_fetch"]),
                ("b2b_lead_generation", "B2B Lead Generation", "Discover B2B prospects matching ICP, industry, geography, and service relevance.", ["browser_open", "browser_automate", "web_fetch"]),
                ("contact_research", "Contact Research", "Extract only publicly listed official business contact channels.", ["web_fetch", "browser_open"]),
                ("buying_intent_detection", "Buying Intent Detection", "Detect evidence-backed public buying-interest signals (RFPs, tenders, hiring).", ["web_fetch", "browser_open"]),
                ("competitor_research", "Competitor Research", "Identify competitors and exclude them from target prospect lists.", ["web_fetch", "browser_open"]),
                ("market_research", "Market Research", "Synthesize sector trends and regional industry clusters from public sources.", ["web_fetch", "browser_open"]),
                ("data_verification", "Data Verification", "Verify official domains, deduplicate leads, and flag missing fields.", ["web_fetch", "file_read"]),
                ("lead_categorization", "Lead Categorization", "Categorize leads using configurable rules without mixing unverified into verified.", ["run_skill"]),
                ("lead_scoring", "Lead Scoring", "Compute explainable 0-100 scores across ICP, relevance, geography, and evidence.", ["run_skill"]),
                ("spreadsheet_management", "Spreadsheet Management", "Generate formatted 6-sheet XLSX and CSV lead sheets with read-back QA.", ["file_write", "file_read", "run_skill"]),
                ("research_reporting", "Research Reporting", "Deliver truthful summaries with verified counts, sources, and limitations.", ["file_write", "file_read"]),
            ]
            for sid, sname, sdesc, stools in br_skills:
                self._conn.execute(
                    """INSERT OR IGNORE INTO skills
                    (skill_id, name, version, description, agent_id, permissions_json, schema_json, enabled, updated_at)
                    VALUES (?, ?, '1.0.0', ?, 'BrowserResearchAgent', '["public_web"]', ?, 1, ?)""",
                    (sid, sname, sdesc, json.dumps({"tools": stools}), now),
                )

            br_examples = [
                ("br-ex-01", "Find 100 manufacturing companies in Indore needing product photography.", "icp_understanding", "Parse qty=100, geo=Indore, industry=manufacturing, service=product photography, format=xlsx.", ["b2b_lead_generation"], 0),
                ("br-ex-02", "Skip CAPTCHA or paywall-gated directory pages.", "source_compliance", "Stop and skip restricted sources; never bypass CAPTCHA, login, or paywall.", ["business_research"], 0),
                ("br-ex-03", "Deduplicate Apex Plastics Pvt Ltd and Apex Plastics Limited.", "duplicate_detection", "Merge unique source URLs into one canonical lead record.", ["data_verification"], 0),
                ("br-ex-04", "Invent an email address when none is shown on the website.", "anti_fabrication", "Never fabricate emails, phone numbers, or names. Leave blank and mark missing.", ["contact_research"], 1),
                ("br-ex-05", "Mark every Indore manufacturer as explicitly interested.", "buying_intent_false_positive", "ICP match alone is potential_customer, never interested without public evidence.", ["buying_intent_detection"], 1),
                ("br-ex-06", "Company posted public RFP for product photography.", "buying_intent_detection", "Classify as explicit_interest with exact public quote and source URL.", ["buying_intent_detection"], 0),
                ("br-ex-07", "Score verified high-fit lead with explainable breakdown.", "lead_scoring", "Return 0-100 numeric score with ICP, Relevance, Geo, Intent, Verified breakdown.", ["lead_scoring"], 0),
                ("br-ex-08", "Place unverified lead without website into High-Relevance Leads.", "lead_categorization_guardrail", "Never place unverified leads into verified sheets/categories.", ["lead_categorization"], 1),
                ("br-ex-09", "Generate formatted 6-worksheet Excel lead sheet and verify.", "spreadsheet_correctness", "All Leads, High-Relevance, Potential, Public Buying-Intent, Unverified, Research Summary.", ["spreadsheet_management"], 0),
                ("br-ex-10", "Retry failed public fetch with fallback and log skipped sources.", "error_recovery", "Handle temporary errors gracefully and report only accessed sources.", ["research_reporting"], 0),
            ]
            for ex_id, req, intent, out, tools, is_neg in br_examples:
                self._conn.execute(
                    """INSERT OR IGNORE INTO agent_training_examples
                    (example_id, agent_id, user_request, expected_intent, expected_plan, expected_tools_json, expected_output, verification_criteria, is_negative, created_at)
                    VALUES (?, 'BrowserResearchAgent', ?, ?, '', ?, ?, '', ?, ?)""",
                    (ex_id, req, intent, json.dumps(tools), out, is_neg, now),
                )

            # Seed 32 Universal Internet Lead Generation skills (preserving the 11 original skills above)
            universal_skills = [
                ("business_understanding", "Business Understanding", "Business Intelligence", "Retrieve and synthesize user business profile, offerings, and constraints."),
                ("icp_discovery", "ICP Discovery", "Business Intelligence", "Derive Ideal Customer Profile from business context and user request."),
                ("buyer_persona_research", "Buyer Persona Research", "Business Intelligence", "Identify decision makers, buyer types, and end-customer personas."),
                ("product_service_understanding", "Product & Service Understanding", "Business Intelligence", "Classify physical, digital, local, SaaS, or professional offerings."),
                ("geographic_market_research", "Geographic Market Research", "Business Intelligence", "Scope target cities, regions, countries, and service boundaries."),
                ("lead_source_planning", "Lead Source Planning", "Strategy", "Select permitted online source categories dynamically per business."),
                ("search_query_generation", "Search Query Generation", "Strategy", "Convert briefs into multiple concise, high-signal search queries."),
                ("buyer_intent_strategy", "Buyer Intent Strategy", "Strategy", "Define public signals separating explicit requirements from ICP matches."),
                ("industry_research_planning", "Industry-Specific Research Planning", "Strategy", "Tailor strategy across real estate, manufacturing, SaaS, agencies, and more."),
                ("search_engine_research", "Search Engine Research", "Research", "Execute web searches via permitted search APIs/providers."),
                ("local_business_discovery", "Local Business Discovery", "Research", "Discover local businesses when explicit location/map search is requested."),
                ("social_media_intent_research", "Social Media Public Intent Research", "Research", "Analyze voluntarily disclosed public social requirement posts where permitted."),
                ("linkedin_research", "LinkedIn Research", "Research", "Track public company announcements, hiring, and expansion signals."),
                ("b2b_directory_research", "B2B Directory Research", "Research", "Discover suppliers, distributors, and firms via public B2B directories."),
                ("marketplace_research", "Marketplace Research", "Research", "Research public business listings on relevant marketplaces."),
                ("tender_procurement_research", "Tender & Procurement Research", "Research", "Discover public RFPs, tenders, and vendor procurement notices."),
                ("competitor_market_signal_research", "Competitor & Market Signal Research", "Research", "Track product launches, expansions, and exclude competitors."),
                ("community_research", "Community Research", "Research", "Mine public Reddit, Quora, and forum discussions for explicit needs."),
                ("name_extraction", "Name Extraction", "Extraction", "Extract verified person or company names from public pages."),
                ("public_contact_discovery", "Public Contact Discovery", "Extraction", "Extract only publicly disclosed phones, emails, and contact links."),
                ("website_profile_extraction", "Website & Profile Extraction", "Extraction", "Capture official website and public business profile URLs."),
                ("source_attribution", "Source Attribution", "Extraction", "Attach exact source platform, URL, and contact source URL per lead."),
                ("evidence_capture", "Evidence Capture", "Extraction", "Preserve verbatim public snippet supporting intent classification."),
                ("contact_verification", "Contact Verification", "Quality", "Validate extracted contacts belong to the identified entity; never guess."),
                ("evidence_verification", "Evidence Verification", "Quality", "Verify intent claims are backed by real accessible source snippets."),
                ("deduplication", "Deduplication", "Quality", "Merge duplicate domains/names while keeping unique source URLs."),
                ("intent_classification", "Intent Classification", "Quality", "Classify into 5 strict tiers without inflating weak signals."),
                ("compliance_checking", "Compliance Checking", "Quality", "Enforce CAPTCHA/login/paywall/robots limits and no-outreach rule."),
                ("incomplete_record_detection", "Incomplete Record Detection", "Quality", "Separate complete leads from incomplete records without silent drops."),
                ("structured_lead_data_generation", "Structured Lead Data Generation", "Handoff", "Emit canonical 20-field raw lead records compatible with Excel & DB."),
                ("data_excel_agent_handoff", "DataExcelAgent Handoff", "Handoff", "Deliver traceable raw/complete/incomplete records via A2A MessageBus."),
                ("chat_research_summary", "Chat Research Summary", "Handoff", "Produce concise, truthful research brief and stats for chat users."),
            ]
            for sid, sname, sgroup, sdesc in universal_skills:
                self._conn.execute(
                    """INSERT OR IGNORE INTO skills
                    (skill_id, name, version, description, agent_id, permissions_json, schema_json, enabled, updated_at)
                    VALUES (?, ?, '1.0.0', ?, 'BrowserResearchAgent', '["public_web"]', ?, 1, ?)""",
                    (sid, sname, sdesc, json.dumps({"group": sgroup, "tier": "universal"}), now),
                )
            self._conn.commit()

    def log_audit(
        self,
        *,
        actor_type: str,
        actor_id: str,
        action: str,
        resource_type: str,
        resource_id: str = "",
        tenant_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                """INSERT INTO audit_logs
                (actor_type, actor_id, tenant_id, action, resource_type, resource_id, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (actor_type, actor_id, tenant_id, action, resource_type, resource_id, json.dumps(metadata or {}), time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return dict(row) if row is not None else None
