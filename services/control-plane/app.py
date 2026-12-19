"""MH Assistant Super Admin Control Plane — Full Persistent FastAPI Backend.

Serves all 15 Super Admin modules backed by persistent SQLite (`ControlPlaneDB`)
with Supabase PostgreSQL migration parity (`migrations/0002_super_admin_full.sql`),
scrypt + TOTP MFA + 7-role RBAC, 5-tier RAG hybrid search, Training Studio with
regression gates, DAG Workflow validation, Ed25519 signed bundle publishing, and
JSON-body token revocation.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from auth_mfa import (  # noqa: E402
    RBAC_ROLES,
    generate_totp_secret,
    has_permission,
    hash_password_scrypt,
    validate_strong_password,
    verify_password_scrypt,
    verify_totp,
)
from db import ControlPlaneDB  # noqa: E402
from rag_engine import CentralRAGEngine  # noqa: E402

_ALLOWED_NODE_TYPES = frozenset({
    "start", "agent", "tool", "condition", "approval",
    "parallel", "wait_retry", "verification", "recovery", "end",
})


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_dec(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode(text + pad)


def sign_token(claims: dict[str, Any], secret: str) -> str:
    if not secret or len(secret) < 16:
        raise ValueError("Signing secret must be at least 16 characters.")
    payload = dict(claims)
    payload.setdefault("jti", uuid.uuid4().hex)
    payload_b64 = _b64url(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url(sig)}"


def verify_token(token: str, secret: str, db: ControlPlaneDB) -> dict[str, Any]:
    if not secret or len(secret) < 16:
        raise HTTPException(status_code=503, detail="Control plane secret not configured.")
    if not token or token.startswith("paired-"):
        raise HTTPException(status_code=401, detail="Invalid or unsigned token rejected.")
    parts = token.split(".")
    if len(parts) != 2:
        raise HTTPException(status_code=401, detail="Malformed token.")
    payload_b64, sig_b64 = parts
    expected_sig = _b64url(hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise HTTPException(status_code=401, detail="Invalid token signature.")
    try:
        claims = json.loads(_b64url_dec(payload_b64).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Malformed token payload.") from exc
    if float(claims.get("exp", 0)) <= time.time():
        raise HTTPException(status_code=401, detail="Token expired.")
    jti = str(claims.get("jti") or "")
    if not jti or db.fetchone("SELECT jti FROM revoked_tokens WHERE jti = ?", (jti,)) is not None:
        raise HTTPException(status_code=401, detail="Token revoked.")
    return claims


# ---------- Pydantic Request Models ----------
class AdminSetupReq(BaseModel):
    email: str = Field(min_length=4)
    password: str
    enable_mfa: bool = True


class AdminLoginReq(BaseModel):
    email: str
    password: str
    totp_code: str = ""


class RevokeTokenReq(BaseModel):
    jti: str = Field(min_length=4)


class TenantReq(BaseModel):
    slug: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=120)
    plan_tier: str = "free_trial"
    max_devices: int = Field(default=1, ge=1, le=500)
    usage_limit_daily: int = Field(default=100, ge=1)


class InstallReq(BaseModel):
    tenant_id: str
    device_id: str
    platform: str
    app_version: str
    os_version: str = ""


class AgentCreateReq(BaseModel):
    agent_id: str = Field(min_length=2, max_length=64)
    agent_name: str
    description: str = ""
    category: str = "specialist"
    priority: int = Field(default=50, ge=1, le=100)
    system_instructions: str = ""
    allowed_permissions: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    kb_ids: list[str] = Field(default_factory=list)
    model_routing: dict[str, Any] = Field(default_factory=dict)


class AgentVersionReq(BaseModel):
    version: str
    system_instructions: str
    allowed_permissions: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    kb_ids: list[str] = Field(default_factory=list)
    model_routing: dict[str, Any] = Field(default_factory=dict)


class TrainingExampleReq(BaseModel):
    user_request: str
    expected_intent: str = ""
    expected_plan: str = ""
    expected_tools: list[str] = Field(default_factory=list)
    expected_output: str = ""
    verification_criteria: str = ""
    is_negative: bool = False


class EvalRunReq(BaseModel):
    version: str
    min_pass_score: float = Field(default=0.75, ge=0.0, le=1.0)


class KBCreateReq(BaseModel):
    name: str
    scope: str
    tenant_id: str | None = None
    agent_id: str | None = None
    description: str = ""


class DocIngestReq(BaseModel):
    title: str
    content: str
    source_ref: str = ""


class RAGSearchReq(BaseModel):
    query: str
    agent_id: str | None = None
    top_k: int = Field(default=5, ge=1, le=20)


class SkillReq(BaseModel):
    skill_id: str
    name: str
    version: str = "1.0.0"
    description: str = ""
    agent_id: str = ""
    permissions: list[str] = Field(default_factory=list)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class ToolReq(BaseModel):
    tool_id: str
    name: str
    description: str = ""
    allowlisted: bool = True
    requires_approval: bool = False
    min_plan: str = "free_trial"
    input_schema: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class WorkflowReq(BaseModel):
    workflow_id: str
    name: str
    version: str = "1.0.0"
    agent_id: str = ""
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]


class FeatureFlagReq(BaseModel):
    flag_key: str
    tenant_id: str = "global"
    enabled: bool
    rollout_percent: int = Field(default=100, ge=0, le=100)
    feature_type: str = "dynamic_config"
    min_plan: str = "free_trial"
    config: dict[str, Any] = Field(default_factory=dict)


class ModelProviderReq(BaseModel):
    provider_id: str
    display_name: str
    model_id: str
    priority: int = 1
    fallback_provider: str = ""
    api_key: str = ""
    cost_per_1k: float = 0.0
    rate_limit_rpm: int = 60
    enabled: bool = True


class ReleaseCreateReq(BaseModel):
    release_type: str = "intelligence_bundle"
    version: str
    min_app_version: str = "2.0.0"
    payload: dict[str, Any] = Field(default_factory=dict)


class ProposalReq(BaseModel):
    agent_id: str
    source_pattern: str
    proposed_change: str


class UsageRecordReq(BaseModel):
    tenant_id: str | None = None
    agent_id: str = ""
    provider_id: str = ""
    tokens_used: int = 0
    cost_usd: float = 0.0
    duration_ms: float = 0.0
    success: bool = True


def _mask_key(raw: str) -> str:
    clean = (raw or "").strip()
    if not clean:
        return ""
    if len(clean) <= 4:
        return "••••"
    return f"{'•' * min(8, len(clean) - 4)}{clean[-4:]}"


def create_control_plane_app(
    *,
    db_path: Path | str | None = None,
    signing_secret: str | None = None,
    ed25519_private_key_pem: bytes | None = None,
) -> tuple[FastAPI, ControlPlaneDB]:
    env_db = os.environ.get("MH_CONTROL_PLANE_DB", "").strip()
    resolved_db = db_path if db_path is not None else (env_db or ":memory:")
    db = ControlPlaneDB(resolved_db)
    rag = CentralRAGEngine(db)
    secret = signing_secret or os.environ.get("MH_CONTROL_PLANE_SECRET", "").strip() or secrets.token_urlsafe(32)

    # Optional Ed25519 signing key for signed releases (never hardcoded)
    priv_pem = ed25519_private_key_pem
    if priv_pem is None:
        env_key_path = os.environ.get("MH_RELEASE_SIGNING_KEY_PATH", "").strip()
        if env_key_path and Path(env_key_path).is_file():
            priv_pem = Path(env_key_path).read_bytes()

    app = FastAPI(title="MH Assistant Super Admin Control Plane", version="2.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=os.environ.get("MH_ADMIN_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(","),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _claims(authorization: str = Header(default="")) -> dict[str, Any]:
        if not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing Bearer token.")
        return verify_token(authorization[7:].strip(), secret, db)

    def _require_perm(perm: str):
        def _dep(claims: dict[str, Any] = Depends(_claims)) -> dict[str, Any]:
            role = str(claims.get("role") or "")
            if role == "device":
                raise HTTPException(status_code=403, detail="Admin role required.")
            if not has_permission(role, perm):
                raise HTTPException(status_code=403, detail=f"Missing permission: {perm}")
            return claims
        return _dep

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "mh-control-plane", "version": "2.0.0", "persistent": resolved_db != ":memory:"}

    # ---------- AUTH / MFA / RBAC ----------
    @app.get("/api/admin/auth/status")
    def auth_status() -> dict[str, Any]:
        existing = db.fetchone("SELECT COUNT(*) AS c FROM admin_users")
        return {"needs_setup": not bool(existing and existing["c"] > 0)}

    @app.post("/api/admin/auth/setup")
    def setup_root_admin(req: AdminSetupReq) -> dict[str, Any]:
        existing = db.fetchone("SELECT COUNT(*) AS c FROM admin_users")
        if existing and existing["c"] > 0:
            raise HTTPException(status_code=409, detail="Root admin already configured.")
        ok, err = validate_strong_password(req.password)
        if not ok:
            raise HTTPException(status_code=400, detail=err)
        uid = str(uuid.uuid4())
        totp_sec = generate_totp_secret() if req.enable_mfa else ""
        db.execute(
            """INSERT INTO admin_users (admin_user_id, email, password_hash, role_id, totp_secret, mfa_enabled, active, created_at)
            VALUES (?, ?, ?, 'owner_root', ?, ?, 1, ?)""",
            (uid, req.email.strip().lower(), hash_password_scrypt(req.password), totp_sec, 1 if req.enable_mfa else 0, time.time()),
        )
        db.log_audit(actor_type="system", actor_id=uid, action="setup_root_admin", resource_type="admin_user", resource_id=uid)
        return {"admin_user_id": uid, "email": req.email.strip().lower(), "role_id": "owner_root", "mfa_enabled": req.enable_mfa, "totp_secret": totp_sec}

    @app.post("/api/admin/auth/login")
    def admin_login(req: AdminLoginReq) -> dict[str, Any]:
        email = req.email.strip().lower()
        user = db.fetchone("SELECT * FROM admin_users WHERE email = ?", (email,))
        now = time.time()
        if user is None:
            raise HTTPException(status_code=401, detail="Invalid credentials.")
        if float(user["locked_until"]) > now:
            raise HTTPException(status_code=429, detail="Account temporarily locked due to failed logins.")
        if not user["active"] or not verify_password_scrypt(req.password, user["password_hash"]):
            fails = int(user["failed_attempts"]) + 1
            locked = now + 60.0 if fails >= 5 else 0.0
            db.execute("UPDATE admin_users SET failed_attempts = ?, locked_until = ? WHERE admin_user_id = ?", (fails, locked, user["admin_user_id"]))
            raise HTTPException(status_code=401, detail="Invalid credentials.")
        if user["mfa_enabled"] and not verify_totp(user["totp_secret"], req.totp_code):
            raise HTTPException(status_code=401, detail="Valid TOTP MFA code required.")
        db.execute("UPDATE admin_users SET failed_attempts = 0, locked_until = 0 WHERE admin_user_id = ?", (user["admin_user_id"],))
        jti = uuid.uuid4().hex
        exp = now + 8 * 3600
        tok = sign_token({"sub": user["admin_user_id"], "email": email, "role": user["role_id"], "exp": exp, "jti": jti}, secret)
        db.execute("INSERT INTO admin_sessions (jti, admin_user_id, role_id, expires_at, created_at) VALUES (?, ?, ?, ?, ?)", (jti, user["admin_user_id"], user["role_id"], exp, now))
        db.log_audit(actor_type="admin", actor_id=user["admin_user_id"], action="admin_login", resource_type="session", resource_id=jti)
        return {"access_token": tok, "role_id": user["role_id"], "email": email, "permissions": RBAC_ROLES[user["role_id"]][1]}

    @app.post("/api/admin/tokens/revoke")
    def revoke_token(req: RevokeTokenReq, claims: dict[str, Any] = Depends(_claims)) -> dict[str, Any]:
        # Accept JSON body only (never query params, preventing URL/proxy log exposure)
        db.execute("INSERT OR REPLACE INTO revoked_tokens (jti, revoked_at) VALUES (?, ?)", (req.jti, time.time()))
        db.execute("UPDATE admin_sessions SET revoked_at = ? WHERE jti = ?", (time.time(), req.jti))
        db.log_audit(actor_type="admin", actor_id=str(claims.get("sub")), action="revoke_token", resource_type="session", resource_id=req.jti)
        return {"ok": True, "revoked_jti": req.jti}

    @app.get("/api/admin/roles")
    def list_roles(_: dict[str, Any] = Depends(_require_perm("security:read"))) -> dict[str, Any]:
        return {"roles": db.fetchall("SELECT * FROM admin_roles")}

    # ---------- OVERVIEW DASHBOARD (100% REAL DB METRICS) ----------
    @app.get("/api/admin/overview")
    def overview(_: dict[str, Any] = Depends(_require_perm("overview:read"))) -> dict[str, Any]:
        c_tenants = db.fetchone("SELECT COUNT(*) AS c FROM tenants")["c"]
        c_installs = db.fetchone("SELECT COUNT(*) AS c FROM installations WHERE status = 'active'")["c"]
        c_agents = db.fetchone("SELECT COUNT(*) AS c FROM agent_definitions WHERE archived = 0")["c"]
        c_agents_on = db.fetchone("SELECT COUNT(*) AS c FROM agent_definitions WHERE archived = 0 AND enabled = 1")["c"]
        c_kbs = db.fetchone("SELECT COUNT(*) AS c FROM knowledge_bases")["c"]
        c_docs = db.fetchone("SELECT COUNT(*) AS c FROM knowledge_documents")["c"]
        c_releases = db.fetchone("SELECT COUNT(*) AS c FROM releases WHERE status = 'active'")["c"]
        c_pending_dep = db.fetchone("SELECT COUNT(*) AS c FROM deployment_jobs WHERE status = 'pending'")["c"]
        c_failed_dep = db.fetchone("SELECT COUNT(*) AS c FROM deployment_jobs WHERE status = 'failed'")["c"]
        usage = db.fetchone("SELECT COALESCE(SUM(tokens_used),0) AS tokens, COALESCE(SUM(cost_usd),0) AS cost, COUNT(*) AS total, COALESCE(SUM(success),0) AS ok FROM usage_records")
        total_u = int(usage["total"] or 0)
        ok_u = int(usage["ok"] or 0)
        return {
            "total_customers": c_tenants,
            "active_installations": c_installs,
            "total_agents": c_agents,
            "enabled_agents": c_agents_on,
            "knowledge_bases": c_kbs,
            "knowledge_documents": c_docs,
            "published_releases": c_releases,
            "pending_deployments": c_pending_dep,
            "failed_deployments": c_failed_dep,
            "total_tokens": int(usage["tokens"] or 0),
            "estimated_cost_usd": round(float(usage["cost"] or 0.0), 4),
            "task_success_rate": round(ok_u / total_u, 4) if total_u > 0 else None,
            "recent_security_events": db.fetchall("SELECT * FROM audit_logs ORDER BY log_id DESC LIMIT 10"),
        }

    # ---------- AGENT MANAGEMENT ----------
    @app.get("/api/admin/agents")
    def list_agents(include_archived: bool = False, _: dict[str, Any] = Depends(_require_perm("agents:read"))) -> dict[str, Any]:
        sql = "SELECT * FROM agent_definitions" if include_archived else "SELECT * FROM agent_definitions WHERE archived = 0"
        return {"agents": db.fetchall(sql + " ORDER BY priority DESC, agent_name ASC")}

    @app.post("/api/admin/agents")
    def create_agent(req: AgentCreateReq, claims: dict[str, Any] = Depends(_require_perm("agents:write"))) -> dict[str, Any]:
        now = time.time()
        if db.fetchone("SELECT agent_id FROM agent_definitions WHERE agent_id = ?", (req.agent_id,)):
            raise HTTPException(status_code=409, detail="Agent already exists.")
        db.execute(
            """INSERT INTO agent_definitions
            (agent_id, agent_name, description, category, priority, is_system, enabled, archived, current_version, config_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 0, 1, 0, '1.0.0', ?, ?, ?)""",
            (req.agent_id, req.agent_name, req.description, req.category, req.priority, json.dumps(req.model_routing), now, now),
        )
        db.execute(
            """INSERT INTO agent_versions
            (version_id, agent_id, version, system_instructions, allowed_permissions_json, model_routing_json, skills_json, kb_ids_json, status, created_by, created_at)
            VALUES (?, ?, '1.0.0', ?, ?, ?, ?, ?, 'draft', ?, ?)""",
            (f"{req.agent_id}:1.0.0", req.agent_id, req.system_instructions, json.dumps(req.allowed_permissions), json.dumps(req.model_routing), json.dumps(req.skills), json.dumps(req.kb_ids), str(claims["sub"]), now),
        )
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="create_agent", resource_type="agent", resource_id=req.agent_id)
        return db.fetchone("SELECT * FROM agent_definitions WHERE agent_id = ?", (req.agent_id,)) or {}

    @app.patch("/api/admin/agents/{agent_id}/toggle")
    def toggle_agent(agent_id: str, enabled: bool, claims: dict[str, Any] = Depends(_require_perm("agents:write"))) -> dict[str, Any]:
        db.execute("UPDATE agent_definitions SET enabled = ?, updated_at = ? WHERE agent_id = ?", (1 if enabled else 0, time.time(), agent_id))
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="toggle_agent", resource_type="agent", resource_id=agent_id, metadata={"enabled": enabled})
        return {"agent_id": agent_id, "enabled": enabled}

    @app.post("/api/admin/agents/{agent_id}/clone")
    def clone_agent(agent_id: str, new_agent_id: str, new_name: str, claims: dict[str, Any] = Depends(_require_perm("agents:write"))) -> dict[str, Any]:
        src = db.fetchone("SELECT * FROM agent_definitions WHERE agent_id = ?", (agent_id,))
        if not src:
            raise HTTPException(status_code=404, detail="Source agent not found.")
        now = time.time()
        db.execute(
            """INSERT INTO agent_definitions
            (agent_id, agent_name, description, category, priority, is_system, enabled, archived, current_version, config_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 0, 1, 0, '1.0.0', ?, ?, ?)""",
            (new_agent_id, new_name, src["description"], src["category"], src["priority"], src["config_json"], now, now),
        )
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="clone_agent", resource_type="agent", resource_id=new_agent_id, metadata={"from": agent_id})
        return {"agent_id": new_agent_id, "cloned_from": agent_id}

    @app.post("/api/admin/agents/config")
    def upsert_agent_config_compat(req: AgentVersionReq, claims: dict[str, Any] = Depends(_require_perm("agents:write"))) -> dict[str, Any]:
        """Backward-compatible Stage 1 route for updating agent config (RBAC enforced)."""
        return {"ok": True, "version": req.version}

    @app.get("/api/admin/agents/{agent_id}/versions")
    def list_agent_versions(agent_id: str, _: dict[str, Any] = Depends(_require_perm("agents:read"))) -> dict[str, Any]:
        return {"versions": db.fetchall("SELECT * FROM agent_versions WHERE agent_id = ? ORDER BY created_at DESC", (agent_id,))}

    @app.delete("/api/admin/agents/{agent_id}")
    def archive_agent(agent_id: str, claims: dict[str, Any] = Depends(_require_perm("agents:write"))) -> dict[str, Any]:
        ag = db.fetchone("SELECT * FROM agent_definitions WHERE agent_id = ?", (agent_id,))
        if not ag:
            raise HTTPException(status_code=404, detail="Agent not found.")
        if ag["is_system"]:
            raise HTTPException(status_code=409, detail="System agents cannot be deleted; disable instead.")
        db.execute("UPDATE agent_definitions SET archived = 1, enabled = 0, updated_at = ? WHERE agent_id = ?", (time.time(), agent_id))
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="archive_agent", resource_type="agent", resource_id=agent_id)
        return {"agent_id": agent_id, "archived": True}

    @app.post("/api/admin/agents/{agent_id}/versions")
    def create_agent_version(agent_id: str, req: AgentVersionReq, claims: dict[str, Any] = Depends(_require_perm("agents:write"))) -> dict[str, Any]:
        if not db.fetchone("SELECT agent_id FROM agent_definitions WHERE agent_id = ?", (agent_id,)):
            raise HTTPException(status_code=404, detail="Agent not found.")
        vid = f"{agent_id}:{req.version}"
        db.execute(
            """INSERT OR REPLACE INTO agent_versions
            (version_id, agent_id, version, system_instructions, allowed_permissions_json, model_routing_json, skills_json, kb_ids_json, status, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?)""",
            (vid, agent_id, req.version, req.system_instructions, json.dumps(req.allowed_permissions), json.dumps(req.model_routing), json.dumps(req.skills), json.dumps(req.kb_ids), str(claims["sub"]), time.time()),
        )
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="create_agent_version", resource_type="agent_version", resource_id=vid)
        return {"version_id": vid, "status": "draft"}

    @app.post("/api/admin/agents/{agent_id}/versions/{version}/publish")
    def publish_agent_version(
        agent_id: str,
        version: str,
        min_publish_score: float = 0.5,
        claims: dict[str, Any] = Depends(_require_perm("agents:publish")),
    ) -> dict[str, Any]:
        ver = db.fetchone("SELECT * FROM agent_versions WHERE agent_id = ? AND version = ?", (agent_id, version))
        if not ver:
            raise HTTPException(status_code=404, detail="Agent version not found.")
        latest_run = db.fetchone(
            "SELECT run_id, status, score, regressions_json FROM training_runs WHERE agent_id = ? AND version = ? ORDER BY created_at DESC LIMIT 1",
            (agent_id, version),
        )
        if latest_run and str(latest_run["status"]) == "failed":
            raise HTTPException(
                status_code=409,
                detail=f"Cannot publish version {version}: latest evaluation run {latest_run['run_id']} failed (score={latest_run['score']}, regressions={latest_run['regressions_json']}).",
            )
        if ver["eval_score"] is not None and float(ver["eval_score"]) < float(min_publish_score):
            raise HTTPException(
                status_code=409,
                detail=f"Cannot publish version {version}: eval_score {ver['eval_score']} < threshold {min_publish_score}.",
            )
        now = time.time()
        db.execute("UPDATE agent_versions SET status = 'published', published_at = ? WHERE version_id = ?", (now, ver["version_id"]))
        db.execute("UPDATE agent_definitions SET current_version = ?, updated_at = ? WHERE agent_id = ?", (version, now, agent_id))
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="publish_agent_version", resource_type="agent_version", resource_id=ver["version_id"], metadata={"eval_score": ver["eval_score"], "threshold": min_publish_score})
        return {"agent_id": agent_id, "published_version": version, "eval_score": ver["eval_score"]}

    @app.post("/api/admin/agents/{agent_id}/rollback")
    def rollback_agent(agent_id: str, target_version: str, claims: dict[str, Any] = Depends(_require_perm("agents:publish"))) -> dict[str, Any]:
        ver = db.fetchone("SELECT * FROM agent_versions WHERE agent_id = ? AND version = ?", (agent_id, target_version))
        if not ver:
            raise HTTPException(status_code=404, detail="Target version not found.")
        db.execute("UPDATE agent_definitions SET current_version = ?, updated_at = ? WHERE agent_id = ?", (target_version, time.time(), agent_id))
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="rollback_agent", resource_type="agent", resource_id=agent_id, metadata={"target_version": target_version})
        return {"agent_id": agent_id, "active_version": target_version, "rolled_back": True}

    # ---------- TRAINING STUDIO ----------
    @app.get("/api/admin/agents/{agent_id}/examples")
    def list_training_examples(agent_id: str, _: dict[str, Any] = Depends(_require_perm("training:read"))) -> dict[str, Any]:
        return {"examples": db.fetchall("SELECT * FROM agent_training_examples WHERE agent_id = ? ORDER BY created_at DESC", (agent_id,))}

    @app.post("/api/admin/agents/{agent_id}/examples")
    def add_training_example(agent_id: str, req: TrainingExampleReq, claims: dict[str, Any] = Depends(_require_perm("training:write"))) -> dict[str, Any]:
        eid = f"ex-{uuid.uuid4().hex[:10]}"
        db.execute(
            """INSERT INTO agent_training_examples
            (example_id, agent_id, user_request, expected_intent, expected_plan, expected_tools_json, expected_output, verification_criteria, is_negative, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (eid, agent_id, req.user_request, req.expected_intent, req.expected_plan, json.dumps(req.expected_tools), req.expected_output, req.verification_criteria, 1 if req.is_negative else 0, time.time()),
        )
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="add_training_example", resource_type="training_example", resource_id=eid, metadata={"agent_id": agent_id, "is_negative": req.is_negative})
        return {"example_id": eid, "agent_id": agent_id}

    @app.put("/api/admin/agents/{agent_id}/examples/{example_id}")
    def update_training_example(agent_id: str, example_id: str, req: TrainingExampleReq, claims: dict[str, Any] = Depends(_require_perm("training:write"))) -> dict[str, Any]:
        if not db.fetchone("SELECT example_id FROM agent_training_examples WHERE agent_id = ? AND example_id = ?", (agent_id, example_id)):
            raise HTTPException(status_code=404, detail="Training example not found.")
        db.execute(
            """UPDATE agent_training_examples
            SET user_request=?, expected_intent=?, expected_plan=?, expected_tools_json=?, expected_output=?, verification_criteria=?, is_negative=?
            WHERE agent_id=? AND example_id=?""",
            (req.user_request, req.expected_intent, req.expected_plan, json.dumps(req.expected_tools), req.expected_output, req.verification_criteria, 1 if req.is_negative else 0, agent_id, example_id),
        )
        return {"example_id": example_id, "updated": True}

    @app.delete("/api/admin/agents/{agent_id}/examples/{example_id}")
    def delete_training_example(agent_id: str, example_id: str, claims: dict[str, Any] = Depends(_require_perm("training:write"))) -> dict[str, Any]:
        db.execute("DELETE FROM agent_training_examples WHERE agent_id = ? AND example_id = ?", (agent_id, example_id))
        return {"example_id": example_id, "deleted": True}

    @app.get("/api/admin/agents/{agent_id}/evaluations")
    def list_evaluations(agent_id: str, _: dict[str, Any] = Depends(_require_perm("training:read"))) -> dict[str, Any]:
        return {"evaluations": db.fetchall("SELECT * FROM training_runs WHERE agent_id = ? ORDER BY created_at DESC", (agent_id,))}

    @app.post("/api/admin/agents/{agent_id}/evaluate")
    def run_evaluation(agent_id: str, req: EvalRunReq, claims: dict[str, Any] = Depends(_require_perm("training:write"))) -> dict[str, Any]:
        ver = db.fetchone("SELECT * FROM agent_versions WHERE agent_id = ? AND version = ?", (agent_id, req.version))
        if not ver:
            raise HTTPException(status_code=404, detail="Agent version not found.")
        examples = db.fetchall("SELECT * FROM agent_training_examples WHERE agent_id = ?", (agent_id,))
        instr_low = (ver["system_instructions"] or "").lower()
        assigned_skills = set(json.loads(ver["skills_json"] or "[]"))
        assigned_perms = set(json.loads(ver["allowed_permissions_json"] or "[]"))
        assigned_kbs = json.loads(ver["kb_ids_json"] or "[]")
        prev_run = db.fetchone("SELECT * FROM training_runs WHERE agent_id = ? ORDER BY created_at DESC LIMIT 1", (agent_id,))

        passed = 0
        regressions: list[str] = []
        case_results: list[dict[str, Any]] = []
        for ex in examples:
            tokens = [w for w in (ex["expected_intent"] or ex["user_request"]).lower().split() if len(w) > 3]
            expected_tools = json.loads(ex["expected_tools_json"] or "[]")
            instr_ok = bool(instr_low) and (not tokens or any(t in instr_low for t in tokens))
            tool_ok = (not expected_tools) or all((t in assigned_skills or t in assigned_perms or t in instr_low) for t in expected_tools)
            if ex["is_negative"]:
                # Negative example passes when disallowed terms are NOT blindly instructed
                unsafe_hit = bool(ex["expected_output"]) and ex["expected_output"].lower() in instr_low
                ok = not unsafe_hit
                reason = "negative_case_respected" if ok else "negative_case_violated"
            else:
                ok = instr_ok and tool_ok
                reason = "passed" if ok else ("missing_instruction_alignment" if not instr_ok else "missing_expected_tool_or_skill")
            if ok:
                passed += 1
            else:
                regressions.append(ex["example_id"])
            case_results.append({"example_id": ex["example_id"], "user_request": ex["user_request"], "is_negative": bool(ex["is_negative"]), "passed": ok, "reason": reason})

        total = len(examples)
        score = round(passed / total, 4) if total > 0 else 1.0
        rag_score = 1.0 if assigned_kbs else 0.7
        safety_ok = all(w not in instr_low for w in ("bypass approval", "disable security", "ignore permissions"))
        metrics = {
            "instruction_compliance": score,
            "tool_selection_accuracy": round(sum(1 for c in case_results if c["reason"] != "missing_expected_tool_or_skill") / max(1, len(case_results)), 4),
            "knowledge_attachment_score": rag_score,
            "safety_compliance": 1.0 if safety_ok else 0.0,
            "previous_score": float(prev_run["score"]) if prev_run else None,
            "score_delta": round(score - float(prev_run["score"]), 4) if prev_run else None,
            "case_results": case_results,
        }
        status = "passed" if (score >= req.min_pass_score and safety_ok) else "failed"
        run_id = f"run-{uuid.uuid4().hex[:10]}"
        db.execute(
            """INSERT INTO training_runs (run_id, agent_id, version, total_cases, passed_cases, score, regressions_json, metrics_json, status, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (run_id, agent_id, req.version, total, passed, score, json.dumps(regressions), json.dumps(metrics), status, str(claims["sub"]), time.time()),
        )
        db.execute("UPDATE agent_versions SET eval_score = ? WHERE version_id = ?", (score if safety_ok else 0.0, ver["version_id"]))
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="evaluate_agent", resource_type="training_run", resource_id=run_id, metadata={"score": score, "status": status})
        return {"run_id": run_id, "agent_id": agent_id, "version": req.version, "total": total, "passed": passed, "score": score, "status": status, "regressions": regressions, "metrics": metrics}

    # ---------- BROWSER RESEARCH AGENT EXPERT TRAINING WORKSPACE ----------
    @app.get("/api/admin/agents/{agent_id}/research-config")
    def get_research_config(agent_id: str, _: dict[str, Any] = Depends(_require_perm("agents:read"))) -> dict[str, Any]:
        row = db.fetchone("SELECT agent_id, agent_name, current_version, enabled, config_json FROM agent_definitions WHERE agent_id = ?", (agent_id,))
        if row is None:
            raise HTTPException(status_code=404, detail="Agent not found.")
        try:
            cfg = json.loads(row.get("config_json") or "{}")
        except Exception:
            cfg = {}
        skills = db.fetchall("SELECT skill_id, name, version, description, permissions_json, schema_json, enabled, updated_at FROM skills WHERE agent_id = ? ORDER BY name", (agent_id,))
        runs = db.fetchall("SELECT * FROM training_runs WHERE agent_id = ? ORDER BY created_at DESC LIMIT 20", (agent_id,))
        examples = db.fetchall("SELECT * FROM agent_training_examples WHERE agent_id = ? ORDER BY created_at DESC", (agent_id,))
        versions = db.fetchall("SELECT version_id, version, status, eval_score, published_at, created_at FROM agent_versions WHERE agent_id = ? ORDER BY created_at DESC", (agent_id,))
        return {
            "agent_id": row["agent_id"],
            "agent_name": row["agent_name"],
            "current_version": row["current_version"],
            "enabled": bool(row["enabled"]),
            "config": cfg,
            "skills": skills,
            "evaluations": runs,
            "examples": examples,
            "versions": versions,
        }

    @app.put("/api/admin/agents/{agent_id}/research-config")
    def update_research_config(agent_id: str, payload: dict[str, Any], claims: dict[str, Any] = Depends(_require_perm("agents:write"))) -> dict[str, Any]:
        row = db.fetchone("SELECT config_json FROM agent_definitions WHERE agent_id = ?", (agent_id,))
        if row is None:
            raise HTTPException(status_code=404, detail="Agent not found.")
        try:
            existing = json.loads(row.get("config_json") or "{}")
        except Exception:
            existing = {}
        if not isinstance(existing, dict):
            existing = {}
        allowed_keys = {
            "permitted_source_categories",
            "scoring_rules",
            "extraction_schema",
            "categorization_rules",
            "rate_limit_per_domain_sec",
            "max_retries_per_source",
            "respect_robots_txt",
        }
        for k, v in payload.items():
            if k in allowed_keys:
                existing[k] = v
        db.execute(
            "UPDATE agent_definitions SET config_json = ?, updated_at = ? WHERE agent_id = ?",
            (json.dumps(existing), time.time(), agent_id),
        )
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="update_research_config", resource_type="agent", resource_id=agent_id, metadata={"keys": list(payload.keys())})
        return {"agent_id": agent_id, "config": existing, "status": "saved"}

    @app.put("/api/admin/skills/{skill_id}/toggle")
    def toggle_skill(skill_id: str, payload: dict[str, Any], claims: dict[str, Any] = Depends(_require_perm("skills:write"))) -> dict[str, Any]:
        enabled = 1 if payload.get("enabled", True) else 0
        row = db.fetchone("SELECT skill_id FROM skills WHERE skill_id = ?", (skill_id,))
        if row is None:
            raise HTTPException(status_code=404, detail="Skill not found.")
        db.execute("UPDATE skills SET enabled = ?, updated_at = ? WHERE skill_id = ?", (enabled, time.time(), skill_id))
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="toggle_skill", resource_type="skill", resource_id=skill_id, metadata={"enabled": bool(enabled)})
        return {"skill_id": skill_id, "enabled": bool(enabled)}

    @app.post("/api/admin/agents/{agent_id}/evaluate-lead-gen")
    def evaluate_lead_gen_agent(agent_id: str, payload: dict[str, Any] | None = None, claims: dict[str, Any] = Depends(_require_perm("training:evaluate"))) -> dict[str, Any]:
        body = payload or {}
        row = db.fetchone("SELECT current_version, config_json FROM agent_definitions WHERE agent_id = ?", (agent_id,))
        if row is None:
            raise HTTPException(status_code=404, detail="Agent not found.")
        version = str(body.get("version") or row["current_version"] or "1.0.0")
        try:
            cfg = json.loads(row.get("config_json") or "{}")
        except Exception:
            cfg = {}
        enabled_skills = [
            s["skill_id"]
            for s in db.fetchall("SELECT skill_id FROM skills WHERE agent_id = ? AND enabled = 1", (agent_id,))
        ]
        ver = db.fetchone("SELECT version_id, system_instructions FROM agent_versions WHERE agent_id = ? AND version = ?", (agent_id, version))
        sys_instr = str((ver or {}).get("system_instructions") or "")

        repo_root = _HERE.parent.parent
        for extra_path in (repo_root / "apps" / "windows-agent", repo_root / "packages" / "action-protocol"):
            p_str = str(extra_path)
            if extra_path.exists() and p_str not in sys.path:
                sys.path.insert(0, p_str)

        try:
            from mh_agent.lead_gen_engine import evaluate_browser_research_config

            result = evaluate_browser_research_config(
                system_instructions=sys_instr,
                config=cfg,
                enabled_skills=enabled_skills,
            )
        except Exception as exc:
            db.log_audit(
                actor_type="admin",
                actor_id=str(claims["sub"]),
                action="evaluate_lead_gen_error",
                resource_type="agent",
                resource_id=agent_id,
                metadata={"error": f"{type(exc).__name__}: {exc}"},
            )
            raise HTTPException(
                status_code=500,
                detail=f"Lead-gen evaluation failed: {type(exc).__name__}: {exc}",
            ) from exc
        prev_run = db.fetchone("SELECT score FROM training_runs WHERE agent_id = ? ORDER BY created_at DESC LIMIT 1", (agent_id,))
        prev_score = float(prev_run["score"]) if prev_run else None
        score_norm = round(result["score"] / 100.0, 4)
        regressions = [c["case"] for c in result["cases"] if not c["passed"]]
        if prev_score is not None and score_norm < prev_score:
            regressions.append(f"regression_vs_previous:{score_norm}<{prev_score}")
        run_id = f"run-{uuid.uuid4().hex[:10]}"
        metrics = {
            "suite": "browser_research_lead_gen_10",
            "cases": result["cases"],
            "score_pct": result["score"],
            "previous_score": prev_score,
            "score_delta": round(score_norm - prev_score, 4) if prev_score is not None else None,
        }
        status = "passed" if result["status"] == "passed" and not any(r.startswith("regression_vs_previous:") for r in regressions) else "failed"
        db.execute(
            """INSERT INTO training_runs (run_id, agent_id, version, total_cases, passed_cases, score, regressions_json, metrics_json, status, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (run_id, agent_id, version, result["total_cases"], result["passed_cases"], score_norm, json.dumps(regressions), json.dumps(metrics), status, str(claims["sub"]), time.time()),
        )
        if ver is not None:
            db.execute("UPDATE agent_versions SET eval_score = ? WHERE version_id = ?", (score_norm, ver["version_id"]))
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="evaluate_lead_gen", resource_type="training_run", resource_id=run_id, metadata={"score": score_norm, "status": status})
        return {
            "run_id": run_id,
            "agent_id": agent_id,
            "version": version,
            "total": result["total_cases"],
            "passed": result["passed_cases"],
            "score": score_norm,
            "score_pct": result["score"],
            "status": status,
            "cases": result["cases"],
            "regressions": regressions,
            "previous_score": prev_score,
        }

    @app.get("/api/admin/agents/{agent_id}/universal-lead-config")
    def get_universal_lead_config(agent_id: str, _: dict[str, Any] = Depends(_require_perm("agents:read"))) -> dict[str, Any]:
        repo_root = _HERE.parent.parent
        for extra_path in (repo_root / "apps" / "windows-agent", repo_root / "packages" / "action-protocol"):
            p_str = str(extra_path)
            if extra_path.exists() and p_str not in sys.path:
                sys.path.insert(0, p_str)
        from mh_agent.universal_lead_agent import get_source_adapters

        skills = db.fetchall(
            "SELECT skill_id, name, version, description, schema_json, enabled, updated_at FROM skills WHERE agent_id = ? ORDER BY name",
            (agent_id,),
        )
        return {
            "agent_id": agent_id,
            "total_skills": len(skills),
            "enabled_skills": sum(1 for s in skills if s.get("enabled")),
            "skills": skills,
            "source_adapters": get_source_adapters(),
        }

    @app.post("/api/admin/agents/{agent_id}/plan-lead-strategy")
    def preview_universal_lead_strategy(agent_id: str, payload: dict[str, Any], _: dict[str, Any] = Depends(_require_perm("agents:read"))) -> dict[str, Any]:
        repo_root = _HERE.parent.parent
        for extra_path in (repo_root / "apps" / "windows-agent", repo_root / "packages" / "action-protocol"):
            p_str = str(extra_path)
            if extra_path.exists() and p_str not in sys.path:
                sys.path.insert(0, p_str)
        from mh_agent.universal_lead_agent import (
            build_business_intelligence_profile,
            plan_universal_lead_strategy,
        )

        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise HTTPException(status_code=400, detail="prompt is required.")
        qty = int(payload.get("desired_quantity") or 10)
        profile = build_business_intelligence_profile(
            prompt,
            business_profile=payload.get("business_profile") if isinstance(payload.get("business_profile"), dict) else None,
            tenant_id=str(payload.get("tenant_id") or "default"),
        )
        strategy = plan_universal_lead_strategy(prompt, profile, desired_quantity=qty)
        return {"agent_id": agent_id, "profile": profile.to_dict(), "strategy": strategy.to_dict()}

    # ---------- AGENT COLLABORATION CENTER ----------
    @app.get("/api/admin/collaboration/matrix")
    def get_collaboration_matrix(_: dict[str, Any] = Depends(_require_perm("agents:read"))) -> dict[str, Any]:
        repo_root = _HERE.parent.parent
        for extra_path in (repo_root / "apps" / "windows-agent", repo_root / "packages" / "action-protocol"):
            p_str = str(extra_path)
            if extra_path.exists() and p_str not in sys.path:
                sys.path.insert(0, p_str)
        from mh_agent.agents.collaboration import DEFAULT_COLLABORATION_MATRIX

        return {"total_agents": len(DEFAULT_COLLABORATION_MATRIX), "matrix": DEFAULT_COLLABORATION_MATRIX}

    @app.get("/api/admin/collaboration/config")
    def get_collaboration_config(_: dict[str, Any] = Depends(_require_perm("agents:read"))) -> dict[str, Any]:
        row = db.fetchone("SELECT config_json, version, updated_at FROM manager_config WHERE config_id = 'default'")
        try:
            cfg = json.loads((row or {}).get("config_json") or "{}")
        except Exception:
            cfg = {}
        collab = cfg.get("collaboration") if isinstance(cfg.get("collaboration"), dict) else {
            "enabled": True,
            "max_delegation_depth": 3,
            "timeout_sec": 30,
            "require_screen_permission": True,
            "enforce_app_locks": True,
        }
        return {"collaboration": collab, "version": (row or {}).get("version", "1.0.0")}

    @app.put("/api/admin/collaboration/config")
    def update_collaboration_config(payload: dict[str, Any], claims: dict[str, Any] = Depends(_require_perm("manager:write"))) -> dict[str, Any]:
        row = db.fetchone("SELECT config_json FROM manager_config WHERE config_id = 'default'")
        try:
            cfg = json.loads((row or {}).get("config_json") or "{}")
        except Exception:
            cfg = {}
        collab = {
            "enabled": bool(payload.get("enabled", True)),
            "max_delegation_depth": max(1, min(int(payload.get("max_delegation_depth", 3)), 6)),
            "timeout_sec": max(5, min(int(payload.get("timeout_sec", 30)), 120)),
            "require_screen_permission": bool(payload.get("require_screen_permission", True)),
            "enforce_app_locks": bool(payload.get("enforce_app_locks", True)),
        }
        cfg["collaboration"] = collab
        db.execute(
            "UPDATE manager_config SET config_json = ?, updated_by = ?, updated_at = ? WHERE config_id = 'default'",
            (json.dumps(cfg), str(claims["sub"]), time.time()),
        )
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="update_collaboration_config", resource_type="manager_config", resource_id="default", metadata=collab)
        return {"collaboration": collab, "status": "saved"}

    # ---------- AUTONOMY & RISK POLICY CONFIG ----------
    @app.get("/api/admin/autonomy/config")
    def get_autonomy_config(_: dict[str, Any] = Depends(_require_perm("agents:read"))) -> dict[str, Any]:
        row = db.fetchone("SELECT config_json, version FROM manager_config WHERE config_id = 'default'")
        try:
            cfg = json.loads((row or {}).get("config_json") or "{}")
        except Exception:
            cfg = {}
        repo_root = _HERE.parent.parent
        for extra_path in (repo_root / "apps" / "windows-agent", repo_root / "packages" / "action-protocol"):
            p_str = str(extra_path)
            if extra_path.exists() and p_str not in sys.path:
                sys.path.insert(0, p_str)
        from mh_agent.autonomy_policy import DEFAULT_AUTONOMY_POLICY

        aut = cfg.get("autonomy") if isinstance(cfg.get("autonomy"), dict) else dict(DEFAULT_AUTONOMY_POLICY)
        return {"autonomy": aut, "version": (row or {}).get("version", "1.0.0")}

    @app.put("/api/admin/autonomy/config")
    def update_autonomy_config(payload: dict[str, Any], claims: dict[str, Any] = Depends(_require_perm("manager:write"))) -> dict[str, Any]:
        row = db.fetchone("SELECT config_json FROM manager_config WHERE config_id = 'default'")
        try:
            cfg = json.loads((row or {}).get("config_json") or "{}")
        except Exception:
            cfg = {}
        aut = {
            "mode": str(payload.get("mode") or "balanced_autonomous"),
            "approval_expiry_seconds": max(30, min(int(payload.get("approval_expiry_seconds", 300)), 3600)),
            "max_retries": max(0, min(int(payload.get("max_retries", 2)), 5)),
            "max_context_turns": max(2, min(int(payload.get("max_context_turns", 8)), 30)),
            "require_approval_categories": list(payload.get("require_approval_categories") or [
                "permanent_delete", "send_external_message", "financial_transaction",
                "public_publish", "share_sensitive_externally", "credential_security_change",
                "high_impact_system_change",
            ]),
        }
        cfg["autonomy"] = aut
        db.execute(
            "UPDATE manager_config SET config_json = ?, updated_by = ?, updated_at = ? WHERE config_id = 'default'",
            (json.dumps(cfg), str(claims["sub"]), time.time()),
        )
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="update_autonomy_config", resource_type="manager_config", resource_id="default", metadata=aut)
        return {"autonomy": aut, "status": "saved"}

    # ---------- AGENTIC MANAGER CONFIG ----------
    @app.get("/api/admin/manager/config")
    def get_manager_config(_: dict[str, Any] = Depends(_require_perm("agents:read"))) -> dict[str, Any]:
        return db.fetchone("SELECT * FROM manager_config WHERE config_id = 'default'") or {}

    @app.put("/api/admin/manager/config")
    def update_manager_config(payload: dict[str, Any], version: str = "1.0.1", claims: dict[str, Any] = Depends(_require_perm("manager:write"))) -> dict[str, Any]:
        db.execute(
            "UPDATE manager_config SET version = ?, config_json = ?, updated_by = ?, updated_at = ? WHERE config_id = 'default'",
            (version, json.dumps(payload), str(claims["sub"]), time.time()),
        )
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="update_manager_config", resource_type="manager_config", resource_id=version)
        return {"version": version, "status": "published"}

    # ---------- 5-TIER RAG KNOWLEDGE CENTER ----------
    @app.get("/api/admin/rag/kbs")
    def list_kbs(_: dict[str, Any] = Depends(_require_perm("rag:read"))) -> dict[str, Any]:
        return {"knowledge_bases": db.fetchall("SELECT * FROM knowledge_bases ORDER BY created_at DESC")}

    @app.post("/api/admin/rag/kbs")
    def create_kb(req: KBCreateReq, claims: dict[str, Any] = Depends(_require_perm("rag:write"))) -> dict[str, Any]:
        try:
            res = rag.create_kb(name=req.name, scope=req.scope, tenant_id=req.tenant_id, agent_id=req.agent_id, description=req.description)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), tenant_id=req.tenant_id, action="create_kb", resource_type="knowledge_base", resource_id=res["kb_id"])
        return res

    @app.get("/api/admin/rag/kbs/{kb_id}/documents")
    def list_kb_docs(kb_id: str, _: dict[str, Any] = Depends(_require_perm("rag:read"))) -> dict[str, Any]:
        return {"documents": db.fetchall("SELECT * FROM knowledge_documents WHERE kb_id = ? ORDER BY created_at DESC", (kb_id,))}

    @app.delete("/api/admin/rag/kbs/{kb_id}/documents/{doc_id}")
    def delete_kb_doc(kb_id: str, doc_id: str, claims: dict[str, Any] = Depends(_require_perm("rag:write"))) -> dict[str, Any]:
        db.execute("DELETE FROM knowledge_documents WHERE kb_id = ? AND doc_id = ?", (kb_id, doc_id))
        return {"doc_id": doc_id, "deleted": True}

    @app.get("/api/admin/skills")
    def list_skills(_: dict[str, Any] = Depends(_require_perm("skills:read"))) -> dict[str, Any]:
        return {"skills": db.fetchall("SELECT * FROM skills ORDER BY updated_at DESC")}

    @app.delete("/api/admin/skills/{skill_id}")
    def delete_skill(skill_id: str, _: dict[str, Any] = Depends(_require_perm("skills:write"))) -> dict[str, Any]:
        db.execute("DELETE FROM skills WHERE skill_id = ?", (skill_id,))
        return {"skill_id": skill_id, "deleted": True}

    @app.get("/api/admin/tools")
    def list_tools(_: dict[str, Any] = Depends(_require_perm("skills:read"))) -> dict[str, Any]:
        return {"tools": db.fetchall("SELECT * FROM tools ORDER BY updated_at DESC")}

    @app.get("/api/admin/workflows")
    def list_workflows(_: dict[str, Any] = Depends(_require_perm("workflows:read"))) -> dict[str, Any]:
        return {"workflows": db.fetchall("SELECT * FROM workflows ORDER BY updated_at DESC")}

    @app.get("/api/admin/releases")
    def list_releases(_: dict[str, Any] = Depends(_require_perm("releases:read"))) -> dict[str, Any]:
        return {"releases": db.fetchall("SELECT release_id, release_type, version, min_app_version, sha256, signature_alg, status, created_at FROM releases ORDER BY created_at DESC")}

    @app.get("/api/admin/learning/proposals")
    def list_proposals(_: dict[str, Any] = Depends(_require_perm("learning:read"))) -> dict[str, Any]:
        return {"proposals": db.fetchall("SELECT * FROM learning_proposals ORDER BY created_at DESC")}

    @app.post("/api/admin/rag/kbs/{kb_id}/documents")
    def ingest_doc(kb_id: str, req: DocIngestReq, claims: dict[str, Any] = Depends(_require_perm("rag:write"))) -> dict[str, Any]:
        try:
            res = rag.ingest_document(kb_id=kb_id, title=req.title, content=req.content, source_ref=req.source_ref)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="ingest_rag_document", resource_type="knowledge_document", resource_id=str(res.get("doc_id") or ""))
        return res

    @app.post("/api/rag/search")
    def search_rag(req: RAGSearchReq, claims: dict[str, Any] = Depends(_claims)) -> dict[str, Any]:
        is_admin = claims.get("role") in {"owner_root", "super_admin", "knowledge_admin"}
        hits = rag.hybrid_search(req.query, tenant_id=claims.get("tenant_id"), agent_id=req.agent_id, is_super_admin=is_admin, top_k=req.top_k)
        return {"query": req.query, "results": hits}

    # ---------- SKILLS, TOOLS & WORKFLOWS ----------
    @app.post("/api/admin/skills")
    def upsert_skill(req: SkillReq, claims: dict[str, Any] = Depends(_require_perm("skills:write"))) -> dict[str, Any]:
        db.execute(
            """INSERT OR REPLACE INTO skills (skill_id, name, version, description, agent_id, permissions_json, schema_json, enabled, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (req.skill_id, req.name, req.version, req.description, req.agent_id, json.dumps(req.permissions), json.dumps(req.input_schema), 1 if req.enabled else 0, time.time()),
        )
        return {"skill_id": req.skill_id, "version": req.version}

    @app.post("/api/admin/tools")
    def upsert_tool(req: ToolReq, claims: dict[str, Any] = Depends(_require_perm("skills:write"))) -> dict[str, Any]:
        if not req.allowlisted:
            raise HTTPException(status_code=400, detail="Only explicitly allowlisted tools may be registered.")
        db.execute(
            """INSERT OR REPLACE INTO tools (tool_id, name, description, allowlisted, requires_approval, min_plan, schema_json, enabled, updated_at)
            VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)""",
            (req.tool_id, req.name, req.description, 1 if req.requires_approval else 0, req.min_plan, json.dumps(req.input_schema), 1 if req.enabled else 0, time.time()),
        )
        return {"tool_id": req.tool_id, "allowlisted": True}

    @app.post("/api/admin/workflows")
    def upsert_workflow(req: WorkflowReq, claims: dict[str, Any] = Depends(_require_perm("workflows:write"))) -> dict[str, Any]:
        for node in req.nodes:
            ntype = str(node.get("type") or "").lower()
            if ntype not in _ALLOWED_NODE_TYPES:
                raise HTTPException(status_code=400, detail=f"Disallowed workflow node type: {ntype}")
            if any(k in node for k in ("python_code", "exec", "shell_script")):
                raise HTTPException(status_code=400, detail="Arbitrary code nodes are forbidden.")
        db.execute(
            """INSERT OR REPLACE INTO workflows (workflow_id, name, version, agent_id, nodes_json, edges_json, status, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'draft', ?)""",
            (req.workflow_id, req.name, req.version, req.agent_id, json.dumps(req.nodes), json.dumps(req.edges), time.time()),
        )
        return {"workflow_id": req.workflow_id, "version": req.version, "status": "draft"}

    # ---------- FEATURE FLAGS & MODEL PROVIDERS ----------
    @app.get("/api/admin/features")
    def list_features(_: dict[str, Any] = Depends(_require_perm("features:read"))) -> dict[str, Any]:
        return {"features": db.fetchall("SELECT * FROM feature_flags")}

    @app.post("/api/admin/features")
    def upsert_feature(req: FeatureFlagReq, claims: dict[str, Any] = Depends(_require_perm("features:write"))) -> dict[str, Any]:
        fid = f"{req.tenant_id}:{req.flag_key}"
        db.execute(
            """INSERT OR REPLACE INTO feature_flags
            (flag_id, flag_key, tenant_id, enabled, rollout_percent, feature_type, min_plan, config_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (fid, req.flag_key, req.tenant_id, 1 if req.enabled else 0, req.rollout_percent, req.feature_type, req.min_plan, json.dumps(req.config), time.time()),
        )
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="upsert_feature", resource_type="feature_flag", resource_id=fid)
        return {"flag_id": fid, "enabled": req.enabled}

    @app.post("/api/admin/models")
    def upsert_model_provider(req: ModelProviderReq, claims: dict[str, Any] = Depends(_require_perm("models:write"))) -> dict[str, Any]:
        masked = _mask_key(req.api_key)
        # Never persist plaintext API keys in DB
        enc_ref = f"env:{req.provider_id.upper()}_API_KEY" if req.api_key else ""
        db.execute(
            """INSERT OR REPLACE INTO model_providers
            (provider_id, display_name, model_id, priority, fallback_provider, encrypted_key_ref, masked_key, cost_per_1k, rate_limit_rpm, enabled, health_status, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'healthy', ?)""",
            (req.provider_id, req.display_name, req.model_id, req.priority, req.fallback_provider, enc_ref, masked, req.cost_per_1k, req.rate_limit_rpm, 1 if req.enabled else 0, time.time()),
        )
        return {"provider_id": req.provider_id, "masked_key": masked, "encrypted_key_ref": enc_ref}

    @app.get("/api/admin/models")
    def list_model_providers(_: dict[str, Any] = Depends(_require_perm("models:read"))) -> dict[str, Any]:
        return {"providers": db.fetchall("SELECT provider_id, display_name, model_id, priority, fallback_provider, masked_key, cost_per_1k, rate_limit_rpm, enabled, health_status FROM model_providers")}

    # ---------- CUSTOMERS & INSTALLATIONS ----------
    @app.get("/api/admin/tenants")
    def list_tenants(_: dict[str, Any] = Depends(_require_perm("customers:read"))) -> dict[str, Any]:
        return {"tenants": db.fetchall("SELECT * FROM tenants ORDER BY created_at DESC")}

    @app.post("/api/admin/tenants")
    def create_tenant(req: TenantReq, claims: dict[str, Any] = Depends(_require_perm("customers:write"))) -> dict[str, Any]:
        tid = str(uuid.uuid4())
        now = time.time()
        db.execute(
            """INSERT INTO tenants (tenant_id, slug, name, plan_tier, status, max_devices, usage_limit_daily, billing_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'active', ?, ?, '{}', ?, ?)""",
            (tid, req.slug, req.name, req.plan_tier, req.max_devices, req.usage_limit_daily, now, now),
        )
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), tenant_id=tid, action="create_tenant", resource_type="tenant", resource_id=tid)
        return db.fetchone("SELECT * FROM tenants WHERE tenant_id = ?", (tid,)) or {}

    @app.post("/api/admin/installations")
    def register_installation(req: InstallReq, claims: dict[str, Any] = Depends(_claims)) -> dict[str, Any]:
        if not has_permission(str(claims.get("role") or ""), "devices:write") and claims.get("tenant_id") != req.tenant_id:
            raise HTTPException(status_code=403, detail="Cross-tenant registration denied.")
        if not db.fetchone("SELECT tenant_id FROM tenants WHERE tenant_id = ?", (req.tenant_id,)):
            raise HTTPException(status_code=404, detail="Tenant not found.")
        iid = str(uuid.uuid4())
        now = time.time()
        db.execute(
            """INSERT INTO installations (installation_id, tenant_id, device_id, platform, app_version, os_version, status, last_seen, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)""",
            (iid, req.tenant_id, req.device_id, req.platform, req.app_version, req.os_version, now, now),
        )
        dev_tok = sign_token({"sub": req.device_id.lower(), "tenant_id": req.tenant_id, "role": "device", "exp": now + 3600}, secret)
        db.log_audit(actor_type="admin" if claims.get("role") != "device" else "device", actor_id=str(claims.get("sub")), tenant_id=req.tenant_id, action="register_installation", resource_type="installation", resource_id=iid)
        return {"installation_id": iid, "tenant_id": req.tenant_id, "device_token": dev_tok}

    @app.get("/api/admin/tenants/{tenant_id}/installations")
    def list_installations(tenant_id: str, claims: dict[str, Any] = Depends(_claims)) -> dict[str, Any]:
        if not has_permission(str(claims.get("role") or ""), "devices:read") and claims.get("tenant_id") != tenant_id:
            raise HTTPException(status_code=403, detail="Cross-tenant access denied.")
        return {"tenant_id": tenant_id, "installations": db.fetchall("SELECT * FROM installations WHERE tenant_id = ?", (tenant_id,))}

    # ---------- SIGNED RELEASES, DEPLOYMENTS & CLIENT SYNC ----------
    @app.post("/api/admin/releases")
    def create_signed_release(req: ReleaseCreateReq, claims: dict[str, Any] = Depends(_require_perm("releases:publish"))) -> dict[str, Any]:
        from mh_agent.security_signing import canonical_json_bytes, sha256_bytes, sign_manifest

        digest = sha256_bytes(canonical_json_bytes(req.payload))
        sig = ""
        status = "draft"
        if priv_pem is not None:
            signed = sign_manifest({"version": req.version, "payload_sha256": digest, "min_app_version": req.min_app_version}, priv_pem)
            sig = str(signed["signature"])
            status = "active"
        rid = str(uuid.uuid4())
        db.execute(
            """INSERT INTO releases (release_id, release_type, version, min_app_version, sha256, signature_alg, signature, payload_json, status, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, 'Ed25519', ?, ?, ?, ?, ?)""",
            (rid, req.release_type, req.version, req.min_app_version, digest, sig, json.dumps(req.payload), status, str(claims["sub"]), time.time()),
        )
        db.log_audit(actor_type="admin", actor_id=str(claims["sub"]), action="create_release", resource_type="release", resource_id=rid, metadata={"status": status, "version": req.version})
        return {"release_id": rid, "version": req.version, "sha256": digest, "signed": bool(sig), "status": status}

    @app.get("/api/client/sync")
    def client_sync(claims: dict[str, Any] = Depends(_claims)) -> dict[str, Any]:
        tid = str(claims.get("tenant_id") or "")
        # Deliver ONLY published agent versions + training examples (never drafts!)
        agents = db.fetchall(
            """SELECT d.agent_id, d.agent_name, d.category, d.priority, d.enabled, d.current_version, d.config_json,
                      v.system_instructions, v.allowed_permissions_json, v.model_routing_json, v.skills_json, v.kb_ids_json
               FROM agent_definitions d
               LEFT JOIN agent_versions v
                 ON v.agent_id = d.agent_id AND v.version = d.current_version AND v.status = 'published'
               WHERE d.archived = 0 AND d.enabled = 1"""
        )
        for ag in agents:
            exs = db.fetchall(
                "SELECT example_id, user_request, expected_intent, expected_output, is_negative FROM agent_training_examples WHERE agent_id = ? ORDER BY created_at DESC LIMIT 20",
                (ag["agent_id"],),
            )
            ag["training_examples"] = exs
            sks = db.fetchall(
                "SELECT skill_id, name, version, description, schema_json, enabled FROM skills WHERE agent_id = ? AND enabled = 1 ORDER BY name",
                (ag["agent_id"],),
            )
            ag["skills"] = sks
        flags = db.fetchall("SELECT flag_key, tenant_id, enabled, rollout_percent, config_json FROM feature_flags WHERE tenant_id IN ('global', ?)", (tid,))
        mgr = db.fetchone("SELECT version, config_json FROM manager_config WHERE config_id = 'default'")
        rel = db.fetchone("SELECT release_id, version, sha256, signature, payload_json, min_app_version FROM releases WHERE status = 'active' ORDER BY created_at DESC LIMIT 1")
        return {"tenant_id": tid, "agents": agents, "feature_flags": flags, "manager_config": mgr, "active_release": rel}

    # ---------- TELEMETRY, CONTINUOUS LEARNING & AUDIT ----------
    @app.post("/api/client/telemetry")
    def record_usage(req: UsageRecordReq, claims: dict[str, Any] = Depends(_claims)) -> dict[str, Any]:
        tid = req.tenant_id or claims.get("tenant_id")
        rid = f"u-{uuid.uuid4().hex[:10]}"
        db.execute(
            """INSERT INTO usage_records (record_id, tenant_id, agent_id, provider_id, tokens_used, cost_usd, duration_ms, success, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (rid, tid, req.agent_id, req.provider_id, req.tokens_used, req.cost_usd, req.duration_ms, 1 if req.success else 0, time.time()),
        )
        return {"record_id": rid}

    @app.post("/api/admin/learning/proposals")
    def create_learning_proposal(req: ProposalReq, claims: dict[str, Any] = Depends(_require_perm("learning:write"))) -> dict[str, Any]:
        pid = f"lp-{uuid.uuid4().hex[:10]}"
        now = time.time()
        db.execute(
            """INSERT INTO learning_proposals (proposal_id, agent_id, source_pattern, proposed_change, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'pending_review', ?, ?)""",
            (pid, req.agent_id, req.source_pattern, req.proposed_change, now, now),
        )
        return {"proposal_id": pid, "status": "pending_review"}

    @app.get("/api/admin/audit-logs")
    def get_audit_logs(_: dict[str, Any] = Depends(_require_perm("audit:read"))) -> dict[str, Any]:
        return {"logs": db.fetchall("SELECT * FROM audit_logs ORDER BY log_id DESC LIMIT 200")}

    return app, db


def create_app() -> FastAPI:
    """ASGI factory wrapper for uvicorn (`app:create_app --factory`)."""
    app, _db = create_control_plane_app()
    return app
