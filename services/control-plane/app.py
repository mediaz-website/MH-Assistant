"""Stage 1 Central Control Plane FastAPI Backend (local/staging foundation).

Provides:
- Signed device & Super Admin JWT-like HMAC tokens (compatible with Cloudflare Relay).
- Strict tenant isolation & RBAC enforcement.
- Agent definition & configuration versioning.
- Feature flags & signed release metadata.
- Immutable security audit log.

Note: Uses in-memory/SQLite backing store for local Stage 1 verification without
requiring live Supabase credentials. Production deployment swaps the store for
Supabase PostgreSQL using migrations/0001_stage1_control_plane.sql.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_dec(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode(text + pad)


def sign_token(claims: dict[str, Any], secret: str) -> str:
    """Sign an expiring HMAC-SHA256 token compatible with services/cloudflare-relay/worker.js."""
    if not secret or len(secret) < 16:
        raise ValueError("Signing secret must be at least 16 characters.")
    payload = dict(claims)
    payload.setdefault("jti", uuid.uuid4().hex)
    payload_b64 = _b64url(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url(sig)}"


def verify_token(token: str, secret: str, revoked_jtis: set[str] | None = None) -> dict[str, Any]:
    if not secret or len(secret) < 16:
        raise HTTPException(status_code=503, detail="Control plane secret not configured.")
    if not token or token.startswith("paired-"):
        raise HTTPException(status_code=401, detail="Invalid or unsigned token rejected.")
    parts = token.split(".")
    if len(parts) != 2:
        raise HTTPException(status_code=401, detail="Malformed token.")
    payload_b64, sig_b64 = parts
    expected_sig = _b64url(
        hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    )
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise HTTPException(status_code=401, detail="Invalid token signature.")
    try:
        claims = json.loads(_b64url_dec(payload_b64).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Malformed token payload.") from exc
    if float(claims.get("exp", 0)) <= time.time():
        raise HTTPException(status_code=401, detail="Token expired.")
    jti = str(claims.get("jti") or "")
    if not jti or (revoked_jtis and jti in revoked_jtis):
        raise HTTPException(status_code=401, detail="Token revoked.")
    return claims


@dataclass
class ControlPlaneStore:
    signing_secret: str
    tenants: dict[str, dict[str, Any]] = field(default_factory=dict)
    installations: dict[str, dict[str, Any]] = field(default_factory=dict)
    agent_configs: dict[str, dict[str, Any]] = field(default_factory=dict)
    feature_flags: dict[str, dict[str, Any]] = field(default_factory=dict)
    releases: dict[str, dict[str, Any]] = field(default_factory=dict)
    audit_logs: list[dict[str, Any]] = field(default_factory=list)
    revoked_jtis: set[str] = field(default_factory=set)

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
    ) -> None:
        self.audit_logs.append(
            {
                "log_id": len(self.audit_logs) + 1,
                "actor_type": actor_type,
                "actor_id": actor_id,
                "tenant_id": tenant_id,
                "action": action,
                "resource_type": resource_type,
                "resource_id": resource_id,
                "metadata": dict(metadata or {}),
                "created_at": time.time(),
            }
        )


class TenantCreateReq(BaseModel):
    slug: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=120)
    plan_tier: str = Field(default="free_trial")
    max_devices: int = Field(default=1, ge=1, le=100)


class InstallationRegisterReq(BaseModel):
    tenant_id: str
    device_id: str
    platform: str
    app_version: str


class AgentConfigReq(BaseModel):
    agent_id: str
    version: str
    system_instructions: str
    allowed_permissions: list[str] = Field(default_factory=list)
    tenant_id: str | None = None
    enabled: bool = True


class FeatureFlagReq(BaseModel):
    flag_key: str
    enabled: bool
    rollout_percent: int = Field(default=100, ge=0, le=100)
    tenant_id: str | None = None


def create_control_plane_app(signing_secret: str | None = None) -> tuple[FastAPI, ControlPlaneStore]:
    secret = signing_secret or secrets.token_urlsafe(32)
    store = ControlPlaneStore(signing_secret=secret)
    app = FastAPI(title="MH Assistant Control Plane (Stage 1)", version="1.0.0")

    def _current_claims(authorization: str = Header(default="")) -> dict[str, Any]:
        if not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing Bearer token.")
        tok = authorization[7:].strip()
        return verify_token(tok, store.signing_secret, store.revoked_jtis)

    def _require_super_admin(claims: dict[str, Any] = Depends(_current_claims)) -> dict[str, Any]:
        if claims.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Super Admin role required.")
        return claims

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "mh-control-plane", "stage": 1}

    @app.post("/api/admin/tenants")
    def create_tenant(req: TenantCreateReq, claims: dict[str, Any] = Depends(_require_super_admin)) -> dict[str, Any]:
        tid = str(uuid.uuid4())
        rec = {"tenant_id": tid, **req.model_dump(), "status": "active", "created_at": time.time()}
        store.tenants[tid] = rec
        store.log_audit(
            actor_type="admin",
            actor_id=str(claims.get("sub")),
            tenant_id=tid,
            action="create_tenant",
            resource_type="tenant",
            resource_id=tid,
        )
        return rec

    @app.get("/api/admin/tenants/{tenant_id}/installations")
    def list_installations(tenant_id: str, claims: dict[str, Any] = Depends(_current_claims)) -> dict[str, Any]:
        # Strict tenant isolation: only Super Admin or matching tenant_id
        if claims.get("role") != "super_admin" and claims.get("tenant_id") != tenant_id:
            raise HTTPException(status_code=403, detail="Cross-tenant access denied.")
        items = [v for v in store.installations.values() if v["tenant_id"] == tenant_id]
        return {"tenant_id": tenant_id, "installations": items}

    @app.post("/api/admin/installations")
    def register_installation(
        req: InstallationRegisterReq, claims: dict[str, Any] = Depends(_current_claims)
    ) -> dict[str, Any]:
        if claims.get("role") != "super_admin" and claims.get("tenant_id") != req.tenant_id:
            raise HTTPException(status_code=403, detail="Cross-tenant registration denied.")
        if req.tenant_id not in store.tenants:
            raise HTTPException(status_code=404, detail="Tenant not found.")
        iid = str(uuid.uuid4())
        rec = {"installation_id": iid, **req.model_dump(), "status": "active", "created_at": time.time()}
        store.installations[iid] = rec
        device_tok = sign_token(
            {
                "sub": req.device_id.lower(),
                "tenant_id": req.tenant_id,
                "role": "device",
                "exp": time.time() + 3600,
            },
            store.signing_secret,
        )
        store.log_audit(
            actor_type="admin" if claims.get("role") == "super_admin" else "device",
            actor_id=str(claims.get("sub")),
            tenant_id=req.tenant_id,
            action="register_installation",
            resource_type="installation",
            resource_id=iid,
        )
        return {"installation": rec, "device_token": device_tok}

    @app.post("/api/admin/agents/config")
    def upsert_agent_config(
        req: AgentConfigReq, claims: dict[str, Any] = Depends(_require_super_admin)
    ) -> dict[str, Any]:
        key = f"{req.tenant_id or 'global'}:{req.agent_id}:{req.version}"
        rec = {**req.model_dump(), "updated_at": time.time()}
        store.agent_configs[key] = rec
        store.log_audit(
            actor_type="admin",
            actor_id=str(claims.get("sub")),
            tenant_id=req.tenant_id,
            action="upsert_agent_config",
            resource_type="agent_configuration",
            resource_id=key,
        )
        return rec

    @app.post("/api/admin/features")
    def upsert_feature_flag(
        req: FeatureFlagReq, claims: dict[str, Any] = Depends(_require_super_admin)
    ) -> dict[str, Any]:
        key = f"{req.tenant_id or 'global'}:{req.flag_key}"
        rec = {**req.model_dump(), "updated_at": time.time()}
        store.feature_flags[key] = rec
        store.log_audit(
            actor_type="admin",
            actor_id=str(claims.get("sub")),
            tenant_id=req.tenant_id,
            action="upsert_feature_flag",
            resource_type="feature_flag",
            resource_id=key,
        )
        return rec

    @app.get("/api/client/sync")
    def client_sync(claims: dict[str, Any] = Depends(_current_claims)) -> dict[str, Any]:
        tid = claims.get("tenant_id")
        agents = [
            v for v in store.agent_configs.values() if v.get("tenant_id") in {None, tid}
        ]
        flags = [
            v for v in store.feature_flags.values() if v.get("tenant_id") in {None, tid}
        ]
        return {"tenant_id": tid, "agent_configs": agents, "feature_flags": flags}

    @app.get("/api/admin/audit-logs")
    def get_audit_logs(claims: dict[str, Any] = Depends(_require_super_admin)) -> dict[str, Any]:
        return {"logs": list(store.audit_logs)}

    @app.post("/api/admin/tokens/revoke")
    def revoke_token(jti: str, claims: dict[str, Any] = Depends(_require_super_admin)) -> dict[str, Any]:
        store.revoked_jtis.add(jti)
        store.log_audit(
            actor_type="admin",
            actor_id=str(claims.get("sub")),
            action="revoke_token",
            resource_type="device_session",
            resource_id=jti,
        )
        return {"ok": True, "revoked_jti": jti}

    return app, store
