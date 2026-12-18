# 01 — Stage 1 Security Remediation

| Vulnerability | Status | File | Fix Applied |
|---|---|---|---|
| Relay auth bypass (`paired-*` / unset secret) | COMPLETED AND VERIFIED (code + contract test); live Worker deploy pending | `services/cloudflare-relay/worker.js` | Removed `paired-*` trust & unset-secret fallback; fail closed (`503`) if `RELAY_AUTH_SECRET` missing/short; verify HMAC-SHA256 expiring device token (`sub`, `tenant_id`, `exp`, `jti`) + revocation check |
| Global shared Durable Object room | COMPLETED AND VERIFIED (code + contract test); live Worker deploy pending | `services/cloudflare-relay/worker.js` | Partitioned DO rooms by `tenant:<tenant_id>`; required `/ws/{tenant_id}/{peer_id}`; rejected invalid IDs & cross-tenant envelopes |
| Hardcoded local default credentials | COMPLETED AND VERIFIED | `apps/windows-agent/mh_agent/auth_roles.py` | Removed default passwords; added `needs_admin_setup()` & `setup_initial_admin()`, strong password policy, `scrypt` memory-hard hashing, 5-fail/60s lockout, session revoke, legacy SHA-256 auto-upgrade |
| Custom SHA-256/XOR vault encryption | COMPLETED AND VERIFIED | `apps/windows-agent/mh_agent/customer_platform.py` | Upgraded `EncryptedKeyVault` to **AES-256-GCM (AEAD)** with 12-byte nonce & AAD (`customer_id::name`); added `migrate_legacy_entries()` preserving failed records untouched |
| Insecure `B64:` DPAPI fallback | COMPLETED AND VERIFIED | `apps/windows-agent/mh_agent/credentials_manager.py` | Removed `B64:` encode/decode fallback; fails closed with `RuntimeError` when DPAPI is unavailable |
| Unsigned OTA & config bundles | COMPLETED AND VERIFIED (verification code); production signing keys pending | `apps/windows-agent/mh_agent/security_signing.py` | Added Ed25519 manifest signing/verification, SHA-256 artifact checksum verification, atomic activation, code-execution field blocking, and automatic rollback to last-known-good |
