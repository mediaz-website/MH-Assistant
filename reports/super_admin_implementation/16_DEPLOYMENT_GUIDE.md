# 16 — Deployment Guide (Manual Authorization Required)

## Required Environment Variables (Names Only — Never Commit Values)
- Control Plane: `MH_CONTROL_PLANE_DB`, `MH_CONTROL_PLANE_SECRET` (>= 16 chars), `MH_RELEASE_SIGNING_KEY_PATH`, `MH_ADMIN_CORS_ORIGINS`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` (server-side only).
- Cloudflare Relay: `RELAY_AUTH_SECRET` (>= 16 chars), `RELEASE_UPLOAD_TOKEN`, optional `REVOKED_JTIS` KV binding.
- Super Admin Web: `NEXT_PUBLIC_CONTROL_PLANE_URL`.

## Local Run
1. Control Plane: `uvicorn app:create_control_plane_app --factory --host 127.0.0.1 --port 8800` (from `services/control-plane`).
2. Web Panel: `cd apps/super-admin && npm install && npm run dev`.
3. Setup root admin via `POST /api/admin/auth/setup` with a strong password (`>=10` chars, mixed case, digit, symbol) and save the returned TOTP secret in an authenticator app.

## Production Deployment (Only After Approval)
1. Apply Supabase migrations `0001_stage1_control_plane.sql` then `0002_super_admin_full.sql`.
2. Deploy updated Windows/Android relay clients using signed tokens + `/ws/{tenant_id}/{peer_id}`.
3. Set `RELAY_AUTH_SECRET` in Cloudflare and deploy `services/cloudflare-relay/worker.js`.
4. Deploy `services/control-plane/` and `apps/super-admin/` behind TLS.
