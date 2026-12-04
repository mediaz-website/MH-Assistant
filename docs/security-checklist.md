# Security & Privacy Checklist (Phase 8)

## Transport & Channel Authentication
- [x] Relay and signaling require `auth` envelope as the first WebSocket frame (`services/signaling-relay/mh_relay/server.py`); unauthenticated, expired, or revoked devices receive `auth_error` and socket close `4001`.
- [x] Sender-ID spoofing is dropped on the relay (`env.sender_id != peer_id`).
- [x] Production deployment uses `wss://` / TLS + WebRTC DTLS/SRTP; no public inbound ports required on the Windows host.

## Least Privilege & OS Safeguards
- [x] Normal user agent (`mh_agent`) runs with standard user privileges; no UAC, lock-screen, or protected credential bypass.
- [x] `CommandRouter` enforces strict `L0`–`L3` allowlisted actions and approved-directory path containment.
- [x] `SafePlanExecutor` validates every AI-generated step against the allowlist and halts for explicit user approval on `L2`/`L3` actions.

## Privacy, Retention & Redaction
- [x] Visible remote-session status in tray tooltip/menu and Android Connect/Remote views, with one-tap disconnect and session lock.
- [x] Push-to-Talk (`push_to_talk_confirmed`) required before voice intent parsing; no silent background mic capture.
- [x] Device tokens stored in OS secure storage (`keyring` / Windows Credential Manager on PC, `flutter_secure_storage` / Android Keystore on phone).
- [x] Audit logs and diagnostics redact `token`, `password`, `secret`, `api_key`, `otp`, and `authorization` fields (`***REDACTED***`).
- [x] Untrusted screen/web text is sanitized (`sanitize_untrusted_screen_text`) before reaching the AI planner.
