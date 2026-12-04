# Acceptance Checklist (Phase 0–3 Gate Tracker)

## Phase 0 — Requirements & Baseline
- [x] Repository layout created (`apps/`, `services/`, `packages/`, `tests/`, `docs/`)
- [x] Hardware baseline recorded (`docs/hardware-baseline.md`)
- [x] Threat model defined (`docs/threat-model.md`)
- [x] Scope & `L0`–`L3` permission policy locked (`docs/scope-and-policy.md`)

## Phase 1 — Windows Agent Shell
- [x] Tray app/service starts, stops, logs, and exposes device status & config
- [x] Allowlisted actions only (`launch_app`, `focus_window`, `system_status`, approved `file_*`)
- [x] Action timeout, cancellation, structured results, and error recovery
- [x] Arbitrary shell/unlisted actions blocked & tested

## Phase 2 — Secure Pairing & Connectivity
- [x] One-time pairing code + QR payload with explicit host confirmation
- [x] Revocable device credentials stored in OS secure storage
- [x] Authenticated signaling & encrypted relay fallback (no public inbound ports)
- [x] Expired, wrong-device, and revoked tokens rejected

## Phase 3 — Remote Screen & Input
- [x] Desktop screen capture with adaptive FPS/resolution/quality & multi-monitor support
- [x] Touch-to-pointer, click, drag, scroll, keyboard, and zoom input injection
- [x] Background pause/throttle, privacy indicator, session lock, and instant disconnect
- [x] Adaptive scaling & session privacy verified in automated tests *(live LAN/external network test with Android client pending Phase 4)*
