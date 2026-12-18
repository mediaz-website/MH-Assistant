# 02 — Control Plane Architecture

Created modular Stage 1 Control Plane foundation at `services/control-plane/app.py`:
- **Token layer:** `sign_token()` / `verify_token()` using HMAC-SHA256 expiring tokens with `jti` revocation (wire-compatible with hardened `services/cloudflare-relay/worker.js`).
- **RBAC:** `_current_claims()` (Bearer token required, rejects `paired-*`, expired, revoked) & `_require_super_admin()`.
- **Endpoints:**
  - `GET /health`
  - `POST /api/admin/tenants` *(Super Admin)*
  - `GET /api/admin/tenants/{tenant_id}/installations` *(Super Admin or matching tenant)*
  - `POST /api/admin/installations` *(Super Admin or matching tenant — issues signed device token)*
  - `POST /api/admin/agents/config` *(Super Admin)*
  - `POST /api/admin/features` *(Super Admin)*
  - `GET /api/client/sync` *(Device JWT — returns global + matching tenant configs/flags)*
  - `GET /api/admin/audit-logs` *(Super Admin)*
  - `POST /api/admin/tokens/revoke` *(Super Admin)*
- **Note:** Currently uses an in-memory `ControlPlaneStore` for local Stage 1 verification. Production deployment swaps to Supabase PostgreSQL via `migrations/0001_stage1_control_plane.sql`.
