# 02 — Security & Authentication
- **Password Hashing:** `scrypt` (`n=16384, r=8, p=1`) in `auth_mfa.py` and `auth_roles.py`; zero hardcoded defaults.
- **MFA:** RFC-6238 6-digit TOTP (`generate_totp_secret`, `verify_totp`).
- **7-Role RBAC:** `owner_root`, `super_admin`, `ai_admin`, `knowledge_admin`, `release_manager`, `support_admin`, `auditor`.
- **Rate Limiting & Revocation:** 5 failed attempts → 60s lockout; `POST /api/admin/tokens/revoke` uses JSON body `{"jti": "..."}` persisted in `revoked_tokens`.
- **Vault & DPAPI:** `AES-256-GCM` AEAD with AAD binding (`customer_platform.py`); `B64:` fallback removed (`credentials_manager.py`).
- **Relay:** `worker.js` fails closed (`503` on missing secret), rejects `paired-*`, isolates DO rooms by `tenant:<tenant_id>`.
