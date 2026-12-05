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
- [x] Adaptive scaling & session privacy verified in automated tests *(live LAN/external network test with Android client pending real-device check)*

## Phase 4 — Android App Foundation
- [x] Flutter app built with Pairing, Connect/Device List, Remote Desktop, and Security & Settings screens
- [x] Monochrome Mediazz Hub design system (`assets/brand/mh_logo.svg`, dark/light modes, lightweight 3D-style cards)
- [x] Secure token storage (`flutter_secure_storage`), mic permission rationale (`permission_handler`), and app lifecycle background pause/resume
- [x] Touch-to-pointer, long-press right-click, drag, pinch-to-zoom, toggleable keyboard overlay, landscape mode, and accessibility scaling
- [x] `flutter analyze` (0 issues), `flutter test` (2 passed), and signed release APK built (`MH-Computer-Assistant-Android.apk`, 70.8 MB) and verified on **`realme narzo 30` (`RMX2156`)** (camera QR scanner, all 5 tabs, background/foreground lifecycle)

## Phase 5 — Voice Command Pipeline
- [x] Push-to-Talk gated voice command UI (`VoiceScreen`) with live transcript, correction field, mic privacy indicator, command history, and stop/cancel
- [x] Hinglish/English local intent router (`VoiceIntentRouter`) + AI planner fallback (`tests/unit/test_phase5_voice_pipeline.py`)

## Phase 6 — AI Task Planner & Safe Executor
- [x] Typed `ExecutionPlan` / `PlannedStep` schemas (`mh_protocol.planner`)
- [x] `SafePlanExecutor` validates against allowlist, requires approval for `L2`/`L3`, and sanitizes untrusted screen text (`tests/security/test_phase6_ai_planner.py`)

## Phase 7 — Realtime Feedback & Reliability
- [x] Task lifecycle states (`listening`, `understanding`, `executing`, `waiting_for_approval`, `complete`, `failed`, `cancelled`)
- [x] `ReliabilityManager`: heartbeat, bounded retries, idempotency cache, and redacted diagnostics export (`tests/unit/test_phase7_reliability.py`)

## Phase 8 — Security, Privacy & Permissions
- [x] Security & privacy checklist (`docs/security-checklist.md`) and abuse-case tests (`tests/security/test_phase8_security.py`)

## Phase 9 — Packaging & Installer
- [x] Portable release folder (`release/MH-Computer-Assistant-v1.0.0/`) with Windows install/uninstall scripts, config template, debug APK, `Quick-Start.md`, `Release-Notes.txt`, `THIRD_PARTY_NOTICES.txt`, and `SHA256SUMS.txt`

## Phase 10 — Pilot, Performance & Release
- [x] Host performance benchmark recorded (`docs/performance-report.md`: 32.61 MB RSS, 0.00% idle CPU, 118.26 ms p95)
- [x] Cloudflare global relay (`wss://relay.mediazhub.com`) live end-to-end auth & routing verified
- [x] Git release tagged (`v1.0.0`) *(second Windows PC clean-install check remains for a separate physical PC)*
