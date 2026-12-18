-- MH Assistant Super Admin Control Plane — Stage 1 Initial Migration
-- Target: Supabase PostgreSQL (safe versioned migration; DO NOT run without backup)
-- Rollback: 0001_stage1_rollback.sql

BEGIN;

-- Enable UUID & pgvector (pgvector reserved for Stage 5 central RAG)
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;

-- 1. Roles & Super Admin Users
CREATE TABLE IF NOT EXISTS admin_roles (
    role_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    permissions JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS admin_users (
    admin_user_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    auth_user_id UUID UNIQUE, -- links to Supabase auth.users(id)
    email TEXT UNIQUE NOT NULL,
    role_id TEXT NOT NULL REFERENCES admin_roles(role_id),
    mfa_required BOOLEAN NOT NULL DEFAULT TRUE,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2. Tenants / Customers
CREATE TABLE IF NOT EXISTS tenants (
    tenant_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    plan_tier TEXT NOT NULL DEFAULT 'free_trial' CHECK (plan_tier IN ('free_trial', 'paid', 'pro', 'enterprise')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended', 'deleted')),
    max_devices INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 3. Installations & Device Sessions
CREATE TABLE IF NOT EXISTS installations (
    installation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE RESTRICT,
    device_id TEXT NOT NULL,
    platform TEXT NOT NULL CHECK (platform IN ('windows', 'android')),
    app_version TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked', 'offline')),
    last_seen_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, device_id)
);
CREATE INDEX IF NOT EXISTS idx_installations_tenant ON installations(tenant_id);

CREATE TABLE IF NOT EXISTS device_sessions (
    session_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    installation_id UUID NOT NULL REFERENCES installations(installation_id) ON DELETE CASCADE,
    token_jti TEXT UNIQUE NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_device_sessions_jti ON device_sessions(token_jti);

-- 4. Agent Definitions, Versions & Tenant Configurations
CREATE TABLE IF NOT EXISTS agent_definitions (
    agent_id TEXT PRIMARY KEY,
    agent_name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    is_system BOOLEAN NOT NULL DEFAULT FALSE,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS agent_versions (
    agent_version_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    agent_id TEXT NOT NULL REFERENCES agent_definitions(agent_id) ON DELETE RESTRICT,
    version TEXT NOT NULL,
    system_instructions TEXT NOT NULL,
    allowed_permissions JSONB NOT NULL DEFAULT '[]'::jsonb,
    model_routing JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'staging', 'published', 'deprecated')),
    published_at TIMESTAMPTZ,
    created_by UUID REFERENCES admin_users(admin_user_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (agent_id, version)
);

CREATE TABLE IF NOT EXISTS agent_configurations (
    config_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID REFERENCES tenants(tenant_id) ON DELETE CASCADE, -- NULL = global default
    agent_id TEXT NOT NULL REFERENCES agent_definitions(agent_id) ON DELETE RESTRICT,
    agent_version_id UUID NOT NULL REFERENCES agent_versions(agent_version_id),
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    overrides JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_agent_configs_tenant ON agent_configurations(tenant_id, agent_id);

-- 5. Feature Flags
CREATE TABLE IF NOT EXISTS feature_flags (
    flag_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    flag_key TEXT NOT NULL,
    tenant_id UUID REFERENCES tenants(tenant_id) ON DELETE CASCADE, -- NULL = global flag
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    rollout_percent INTEGER NOT NULL DEFAULT 0 CHECK (rollout_percent BETWEEN 0 AND 100),
    config JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE NULLS NOT DISTINCT (flag_key, tenant_id)
);

-- 6. Releases & Deployment Jobs (Signed OTA + Intelligence Bundles)
CREATE TABLE IF NOT EXISTS releases (
    release_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    release_type TEXT NOT NULL CHECK (release_type IN ('windows_exe', 'android_apk', 'intelligence_bundle')),
    version TEXT NOT NULL,
    min_app_version TEXT NOT NULL DEFAULT '2.0.0',
    artifact_key TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    signature_alg TEXT NOT NULL DEFAULT 'Ed25519',
    signature TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'canary', 'active', 'rolled_back')),
    published_by UUID REFERENCES admin_users(admin_user_id),
    published_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (release_type, version)
);

CREATE TABLE IF NOT EXISTS deployment_jobs (
    job_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    release_id UUID NOT NULL REFERENCES releases(release_id) ON DELETE RESTRICT,
    tenant_id UUID REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'succeeded', 'failed', 'rolled_back')),
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 7. Immutable Security Audit Logs
CREATE TABLE IF NOT EXISTS audit_logs (
    log_id BIGSERIAL PRIMARY KEY,
    actor_type TEXT NOT NULL CHECK (actor_type IN ('admin', 'device', 'system')),
    actor_id TEXT NOT NULL,
    tenant_id UUID REFERENCES tenants(tenant_id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT NOT NULL DEFAULT '',
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_audit_logs_tenant_time ON audit_logs(tenant_id, created_at DESC);

-- ============================================================
-- ROW LEVEL SECURITY (RLS) — STRICT TENANT ISOLATION
-- ============================================================
ALTER TABLE admin_roles ENABLE ROW LEVEL SECURITY;
ALTER TABLE admin_users ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE installations ENABLE ROW LEVEL SECURITY;
ALTER TABLE device_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_definitions ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_configurations ENABLE ROW LEVEL SECURITY;
ALTER TABLE feature_flags ENABLE ROW LEVEL SECURITY;
ALTER TABLE releases ENABLE ROW LEVEL SECURITY;
ALTER TABLE deployment_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY;

-- Helper functions expected in JWT claims (tenant_id / is_super_admin)
CREATE OR REPLACE FUNCTION public.mh_is_super_admin() RETURNS BOOLEAN LANGUAGE sql STABLE AS $$
  SELECT COALESCE((current_setting('request.jwt.claims', true)::jsonb ->> 'role') = 'super_admin', FALSE);
$$;

CREATE OR REPLACE FUNCTION public.mh_current_tenant_id() RETURNS UUID LANGUAGE sql STABLE AS $$
  SELECT NULLIF(current_setting('request.jwt.claims', true)::jsonb ->> 'tenant_id', '')::uuid;
$$;

-- Super Admin full-control policies on global tables
CREATE POLICY admin_roles_super ON admin_roles FOR ALL USING (public.mh_is_super_admin()) WITH CHECK (public.mh_is_super_admin());
CREATE POLICY admin_users_super ON admin_users FOR ALL USING (public.mh_is_super_admin()) WITH CHECK (public.mh_is_super_admin());
CREATE POLICY agent_defs_read ON agent_definitions FOR SELECT USING (public.mh_is_super_admin() OR public.mh_current_tenant_id() IS NOT NULL);
CREATE POLICY agent_defs_write ON agent_definitions FOR ALL USING (public.mh_is_super_admin()) WITH CHECK (public.mh_is_super_admin());
CREATE POLICY agent_vers_read ON agent_versions FOR SELECT USING (status = 'published' OR public.mh_is_super_admin());
CREATE POLICY agent_vers_write ON agent_versions FOR ALL USING (public.mh_is_super_admin()) WITH CHECK (public.mh_is_super_admin());
CREATE POLICY releases_read ON releases FOR SELECT USING (status IN ('canary', 'active') OR public.mh_is_super_admin());
CREATE POLICY releases_write ON releases FOR ALL USING (public.mh_is_super_admin()) WITH CHECK (public.mh_is_super_admin());

-- Strict tenant isolation policies
CREATE POLICY tenants_iso ON tenants FOR SELECT USING (public.mh_is_super_admin() OR tenant_id = public.mh_current_tenant_id());
CREATE POLICY tenants_admin_write ON tenants FOR ALL USING (public.mh_is_super_admin()) WITH CHECK (public.mh_is_super_admin());

CREATE POLICY installations_iso ON installations FOR ALL
  USING (public.mh_is_super_admin() OR tenant_id = public.mh_current_tenant_id())
  WITH CHECK (public.mh_is_super_admin() OR tenant_id = public.mh_current_tenant_id());

CREATE POLICY device_sessions_iso ON device_sessions FOR ALL
  USING (public.mh_is_super_admin() OR tenant_id = public.mh_current_tenant_id())
  WITH CHECK (public.mh_is_super_admin() OR tenant_id = public.mh_current_tenant_id());

CREATE POLICY agent_configs_iso ON agent_configurations FOR SELECT
  USING (public.mh_is_super_admin() OR tenant_id IS NULL OR tenant_id = public.mh_current_tenant_id());
CREATE POLICY agent_configs_write ON agent_configurations FOR ALL
  USING (public.mh_is_super_admin()) WITH CHECK (public.mh_is_super_admin());

CREATE POLICY feature_flags_read ON feature_flags FOR SELECT
  USING (public.mh_is_super_admin() OR tenant_id IS NULL OR tenant_id = public.mh_current_tenant_id());
CREATE POLICY feature_flags_write ON feature_flags FOR ALL
  USING (public.mh_is_super_admin()) WITH CHECK (public.mh_is_super_admin());

CREATE POLICY deployment_jobs_iso ON deployment_jobs FOR SELECT
  USING (public.mh_is_super_admin() OR tenant_id = public.mh_current_tenant_id());
CREATE POLICY deployment_jobs_write ON deployment_jobs FOR ALL
  USING (public.mh_is_super_admin()) WITH CHECK (public.mh_is_super_admin());

-- Immutable audit logs (insert restricted to authenticated super admin or matching tenant; no update/delete)
CREATE POLICY audit_logs_read ON audit_logs FOR SELECT USING (public.mh_is_super_admin());
CREATE POLICY audit_logs_insert ON audit_logs FOR INSERT WITH CHECK (public.mh_is_super_admin() OR tenant_id = public.mh_current_tenant_id());

COMMIT;
