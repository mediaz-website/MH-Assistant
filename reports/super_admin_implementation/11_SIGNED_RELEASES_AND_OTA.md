# 11 — Signed Releases & OTA
- API: `POST /api/admin/releases` computes canonical SHA-256 digest and signs with Ed25519 private key when `MH_RELEASE_SIGNING_KEY_PATH` is provided (unsigned releases stay `draft`, never `active`).
- Client verification (`apps/windows-agent/mh_agent/security_signing.py`): verifies Ed25519 signature + SHA-256 checksum + version compatibility + forbids executable code fields, with atomic activation and automatic rollback to `previous_bundle.json`.
