# 03 — Database Migrations (Supabase PostgreSQL)

- **Forward Migration:** `services/control-plane/migrations/0001_stage1_control_plane.sql`
- **Rollback Script:** `services/control-plane/migrations/0001_stage1_rollback.sql`
- **Status:** IMPLEMENTED BUT NOT LIVE-VERIFIED (No live Supabase credentials configured in repo; zero destructive actions performed.)

## Tables Included (12 Core Tables)
`admin_roles`, `admin_users`, `tenants`, `installations`, `device_sessions`, `agent_definitions`, `agent_versions`, `agent_configurations`, `feature_flags`, `releases`, `deployment_jobs`, `audit_logs`.

## Security & Indexing
- Extensions: `pgcrypto`, `vector` (reserved for Stage 5 central RAG).
- Primary keys, foreign keys, `CHECK` constraints, and tenant lookup indexes included.
- **Row Level Security (RLS)** enabled on all 12 tables with `public.mh_is_super_admin()` and `public.mh_current_tenant_id()` helpers.
- `audit_logs` is append-only for regular actors (read restricted to Super Admin).
- **Important:** Never expose the Supabase `service_role` key to Windows or Android clients.
