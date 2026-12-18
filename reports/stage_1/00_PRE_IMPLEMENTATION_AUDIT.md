# 00 — Stage 1 Pre-Implementation Audit

**Git Baseline:** `2b1e5d614fc39bc5d7a8e7cc69fc05f04fea161e` (`master`)  
**Implementation Branch:** `stage-1-control-plane-security` (created from baseline)  
**Uncommitted User Changes:** Preserved untouched (existing root audit markdowns and `reports/super_admin_readiness_audit/`).

## Verified Environment Capabilities
- `cryptography`: **INSTALLED** (supports `AES-256-GCM`, `Ed25519`, `HMAC-SHA256`)
- `fastapi`: **INSTALLED**
- `pytest`: **INSTALLED**
- `sqlite3`: **INSTALLED**
- `argon2` / `nacl` / `jwt`: Not installed (using stdlib `hashlib.scrypt` memory-hard KDF and `cryptography` Ed25519/HMAC-SHA256 instead of adding unapproved deps).

## Files Identified for Stage 1 Hardening
1. `services/cloudflare-relay/worker.js` — Remove `paired-*` & unset-secret auth bypass; enforce signed expiring device tokens, revocation list, and tenant-scoped Durable Object rooms.
2. `apps/windows-agent/mh_agent/auth_roles.py` — Remove hardcoded default credentials; add first-run setup, strong password policy, `scrypt` memory-hard hashing, rate limiting, and secure session tokens.
3. `apps/windows-agent/mh_agent/customer_platform.py` — Upgrade `EncryptedKeyVault` from custom SHA-256 XOR to `AES-256-GCM` (AEAD) with AAD binding and safe legacy migration.
4. `apps/windows-agent/mh_agent/credentials_manager.py` — Remove insecure `B64:` fallback; fail closed when DPAPI is unavailable.
5. `apps/windows-agent/mh_agent/security_signing.py` *(new)* — Ed25519 manifest & SHA-256 artifact verification, signed intelligence bundle validation, atomic activation, and automatic last-known-good rollback.
6. `services/control-plane/` *(new)* — Modular Control Plane FastAPI backend + Supabase PostgreSQL versioned SQL migrations (`0001_stage1_control_plane.sql` + `0001_stage1_rollback.sql`) with strict RLS policies.

## External Integrations Status
- **Cloudflare Relay:** Code present in `services/cloudflare-relay/`. No live deployment performed during Stage 1.
- **Supabase:** No live credentials or project URL found in repository. SQL migrations and integration docs created without pretending a live database was deployed.
