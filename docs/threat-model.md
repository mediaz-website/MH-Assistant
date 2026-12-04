# Threat Model (Phase 0)

## Assets to Protect
1. Host Windows desktop session, files, and open applications
2. Device pairing credentials, session tokens, and signing keys
3. Screen stream & input control channel
4. User privacy (screen contents, voice audio, audit logs)

## Trust Boundaries & Mitigations
| Threat | Mitigation |
|---|---|
| **Unauthorized remote connection** | One-time pairing code/QR + explicit host confirmation; revocable per-device tokens; expired/revoked tokens rejected immediately. |
| **Arbitrary OS / shell execution** | Strict allowlisted action router (`L0`–`L3`). No arbitrary shell execution or unrestricted AI command pass-through. |
| **Prompt injection from screen/web** | Screen text and documents are treated as untrusted input; `L2` (file changes) and `L3` (external/irreversible) actions require explicit user approval. |
| **Credential leakage** | Secrets stored in OS secure storage (`keyring` / Windows Credential Manager); tokens/passwords redacted from logs and diagnostics. |
| **Unwanted background spying** | Visible privacy indicator on Windows when a remote session is active, one-tap disconnect/session lock, and black-screen/privacy mode. |
| **Public port exposure** | Outbound authenticated WebSocket signaling + direct P2P with relay fallback; no public inbound ports required on the host PC. |
