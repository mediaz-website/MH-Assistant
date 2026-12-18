# 14 — Security Test Results
Command: `.\.venv\Scripts\python.exe -m pytest tests/integration/test_super_admin_full_platform.py tests/integration/test_stage1_security_and_control_plane.py -v`
- Result: **8 passed, 0 failed, 1 warning in 8.50s**
- **Actual Process Exit Code:** **`0`**
- Verified: MFA login/rejection, 7-role RBAC, legacy `paired-*` rejection, expired/revoked token rejection, JSON-body revocation, AES-256-GCM tamper/wrong-key/migration, DPAPI `B64:` rejection, Ed25519 OTA + rollback, RAG cross-tenant isolation, workflow code-node rejection, masked model keys, and DB persistence across reopen.
