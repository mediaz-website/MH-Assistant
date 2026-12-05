# Changelog

All notable changes to **MH Computer Assistant** are documented in this file.

## [1.0.0] — 2026-12-05
### Production Release Candidate Complete
- **Cloudflare Global Relay**: Deployed `services/cloudflare-relay/worker.js` (Workers + Durable Objects) on custom domain `wss://relay.mediazhub.com`.
- **Android Live Voice & Task Center**: Added `speech_to_text`, `flutter_tts`, `TaskCenterScreen` (`L2`/`L3` approvals), Camera + Gallery QR scan, `mhpair://` deep-link pairing, and Wi-Fi `Update Now` self-updater.
- **Cloud AI Planner**: Added `CloudLLMPlannerProvider` (Gemini REST via `MH_AI_API_KEY` / `GEMINI_API_KEY` with safe fallback) wired to `SafePlanExecutor`.
- **Signed Release & Packaging**: Signed release APK (`MH-Computer-Assistant-Android.apk`, 66.7 MB), standalone Windows `.exe` (`MH-Computer-Assistant.exe`), `Quick-Start.pdf`, and `SHA256SUMS.txt`.

## [1.0.0-rc1] — 2026-12-04
### Phases 5–10 — Voice, Safe AI Planner, Reliability, Security, Packaging & Pilot
- **Phase 5**: Added Push-to-Talk `VoiceScreen` in Flutter and Hinglish/English `VoiceIntentRouter` in `mh_agent`.
- **Phase 6**: Added structured `ExecutionPlan`/`PlannedStep` schemas, `SafePlanExecutor`, and `sanitize_untrusted_screen_text` prompt-injection defense.
- **Phase 7**: Added `TaskLifecycleState`, `TaskProgressEvent`, and `ReliabilityManager` (heartbeat, bounded retries, idempotency keys, redacted diagnostics).
- **Phase 8**: Completed `docs/security-checklist.md` and abuse-case security tests.
- **Phase 9**: Added `build/package_release.ps1` and generated `release/MH-Computer-Assistant-v1.0.0/` with `SHA256SUMS.txt`.
- **Phase 10**: Profiled agent core (32.61 MB RSS, 0.00% idle CPU, 118.26 ms p95 over 100 actions) in `docs/performance-report.md`.

## [0.4.0-dev] — 2026-12-04
### Phase 4 — Android App Foundation
- Created Flutter Android application in `apps/android/` with Mediazz Hub monochrome design system (`assets/brand/mh_logo.svg`, dark/light modes, lightweight 3D-style cards).
- Implemented Pairing, Connect/Device List, Remote Desktop (touch-to-pointer, long-press right-click, drag, pinch-to-zoom, toggleable keyboard overlay, landscape mode, privacy black screen, session lock), and Security & Settings screens.
- Added `flutter_secure_storage`, microphone permission rationale (`permission_handler`), `WidgetsBindingObserver` lifecycle pause/resume, and accessibility text/touch scaling.
- Verified with `flutter analyze`, `flutter test`, and built debug APK (`apps/android/build/app/outputs/flutter-apk/app-debug.apk`).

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
