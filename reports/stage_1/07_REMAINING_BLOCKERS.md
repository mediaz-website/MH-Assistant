# 07 — Remaining Blockers & Manual Deployment Requirements

1. **Production Signing Keys (Manual):** Generate an offline Ed25519 keypair for OTA releases & intelligence bundles. Store private key in CI/CD secret vault only; embed public key in Windows & Android clients.
2. **Cloudflare Relay Deployment (Manual):** Set `RELAY_AUTH_SECRET` (>= 16 random bytes) in Cloudflare Worker secrets, optionally bind `REVOKED_JTIS` KV namespace, and deploy `services/cloudflare-relay/worker.js` only together with updated Windows/Android token clients.
3. **Supabase Project Provisioning (Manual):** Create/connect Supabase project, apply `services/control-plane/migrations/0001_stage1_control_plane.sql`, configure Auth + MFA, and run live RLS isolation tests.
4. **Client Token Cutover (Stage 2/10):** Update `live_host.py` and `apps/android/lib/services/relay_client.dart` to connect to `/ws/{tenant_id}/{peer_id}` using signed device tokens issued by Control Plane.
5. **Control Plane Persistent Adapter:** Swap `ControlPlaneStore` in-memory dicts for async Postgres/Supabase repository before production traffic.
