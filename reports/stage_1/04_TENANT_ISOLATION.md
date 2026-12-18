# 04 — Tenant Isolation

- **Cloudflare Relay (`worker.js`):** Each tenant connects to `/ws/{tenant_id}/{peer_id}`, routed to `env.RELAY_ROOM.idFromName("tenant:" + tenantId)`. Socket tags are `${tenantId}:${peerId}`, and both `sender_id` and `tenant_id` are validated on every message. Cross-tenant `target_id` delivery is impossible.
- **Control Plane (`services/control-plane/app.py`):** Device tokens carry `tenant_id`. Reading/registering installations checks `claims["role"] == "super_admin" or claims["tenant_id"] == tenant_id` (`403` otherwise). `/api/client/sync` filters strictly to `tenant_id in {None, tid}`.
- **Supabase SQL (`0001_stage1_control_plane.sql`):** RLS policies restrict `tenants`, `installations`, `device_sessions`, `agent_configurations`, `feature_flags`, and `deployment_jobs` by `mh_current_tenant_id()` or `mh_is_super_admin()`.
- **Local Desktop:** Existing private user SQLite DB and memory remain local-only; nothing is auto-uploaded.
