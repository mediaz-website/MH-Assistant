# MH Computer Assistant (Mediazz Hub)

Lightweight, secure, and fast remote Windows computer assistant controlled from Android.

## Repository Layout
- `apps/windows-agent/` — Windows desktop agent (Python + PySide6 tray app, allowlisted local command router, screen capture, input injection, pairing client)
- `apps/android/` — Flutter Android client (Phase 4+)
- `services/signaling-relay/` — Authenticated pairing, signaling, and encrypted relay fallback service
- `packages/action-protocol/` — Shared typed schemas for commands (`L0`–`L3`), pairing, WebRTC signaling, and remote desktop control
- `assets/brand/` — Mediazz Hub monochrome branding assets
- `tests/` — Unit, integration, and security tests
- `docs/` — Hardware baseline, threat model, scope & policy, and acceptance checklist

## Quick Start (Development)
```powershell
.\.venv\Scripts\python.exe -m pytest
```
