# Changelog

All notable changes to **MH Computer Assistant** are documented in this file.

## [0.3.0-dev] — 2026-12-04
### Phase 0 — Requirements & Baseline
- Initialized repository layout, `.gitignore`, `SECURITY.md`, hardware baseline, threat model, scope/policy, and acceptance checklist.

### Phase 1 — Windows Agent Shell
- Implemented `mh_protocol` typed action schemas (`L0`–`L3`), structured results, and error codes.
- Implemented Windows agent core (`mh_agent`), allowlisted action router, timeout/cancellation, audit logger, and PySide6 tray UI.

### Phase 2 — Secure Pairing & Connectivity
- Implemented one-time pairing code & QR payload generation with explicit host confirmation.
- Implemented OS secure credential storage (`keyring` with encrypted fallback), revocable device tokens, and authenticated WebSocket signaling/relay service (`mh_relay`).

### Phase 3 — Remote Screen & Input
- Implemented `mss` desktop screen capture with adaptive resolution/FPS/JPEG quality, multi-monitor selection, and background pause/throttle.
- Implemented Windows `ctypes` SendInput mouse/keyboard/scroll/zoom controller, privacy indicator, session lock, and WebRTC/data-channel signaling bridge.
