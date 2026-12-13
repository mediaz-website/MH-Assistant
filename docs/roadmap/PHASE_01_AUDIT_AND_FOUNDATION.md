# Phase 01 — Existing App Audit & Product Foundation

**Status:** `Done`  
**Audit Date:** 2026-12-13  
**Source of Truth:** Current Git repository (`c:\Antigravity projects\mh-computer-assistant`) + live test execution (`pytest`: **48 passed** in 27.17s).

---

## 1. Repository & Feature Inventory (Honest Status)

> Rule: Code dekh kar live-working claim nahi kiya gaya; sirf automated tests ya verified runtime outputs ke aadhar par status diya gaya hai.

| Feature / Area | Repository Module(s) | Status | Evidence / Notes |
| --- | --- | --- | --- |
| **Local Command Router & File/App Ops** | `apps/windows-agent/mh_agent/command_router.py` | **Working** | Tested in `test_phase1_agent.py`, `test_installed_apps_and_pc_control.py`, `test_universal_operator_v203.py` |
| **Screen Capture & Streaming** | `apps/windows-agent/mh_agent/screen_capture.py`, `live_host.py` | **Working** | Tested in `test_real_desktop_capture.py` & `test_phase3_remote_screen_input.py` |
| **Mouse / Keyboard Remote Input** | `apps/windows-agent/mh_agent/input_controller.py`, `remote_session.py` | **Working** | Tested in `test_phase3_remote_screen_input.py` & `test_live_host_bridge.py` |
| **Pairing & 6-Digit Code Lookup** | `apps/windows-agent/mh_agent/pairing.py`, `desktop_ui.py` | **Working** | Tested in `test_phase2_pairing_and_relay.py` & live relay lookup |
| **Cloudflare Relay & Web Console** | `services/cloudflare-relay/worker.js`, `web_console_html.js` | **Working** | Deployed to `https://relay.mediazhub.com/` (HTTP 200 verified) |
| **Signaling Relay (Python)** | `services/signaling-relay/mh_relay/server.py` | **Working** | Tested in `test_phase2_pairing_and_relay.py` |
| **Wake-on-LAN (WOL) & Power** | `apps/windows-agent/mh_agent/wake.py`, `live_host.py` | **Working** | Tested in `test_remote_power_wol.py` |
| **Bidirectional File Transfer** | `apps/windows-agent/mh_agent/live_host.py` | **Working** | Tested in `test_bidirectional_file_transfer.py` |
| **Voice Pipeline (English/Hinglish)** | `apps/windows-agent/mh_agent/voice_router.py`, `neural_tts.py` | **Working** | Tested in `test_phase5_voice_pipeline.py` |
| **Fast Local Planner & AI Planner** | `fast_local_planner.py`, `ai_planner.py`, `ai_agent.py` | **Partially Working** | Tested with mocks/E2E (`test_autonomous_agent_e2e.py`, `test_phase6_ai_planner.py`), but lacks unified Phase 02 Smart Router, MH API primary abstraction, usage/cache/rate-limits, structured dependency DAG & parallel safe step runner |
| **Approvals & Security Guardrails** | `approval_manager.py`, `credentials_manager.py`, `auth_roles.py` | **Working** | Tested in `test_phase8_security.py`, `test_auth_roles.py` |
| **OTA Desktop Self-Update** | `desktop_ui.py` (`_DesktopUpdateWorker`), `setup_wizard.py` | **Partially Working** | `_PYI_*` fix + progress bar + Restart button implemented & unit-tested via build; needs end-to-end signed package verification (Phase 08) |
| **Android Mobile App** | `apps/android/lib/**` | **Partially Working** | Builds & installs APK (`72.00 MB`) via ADB; needs full multi-device & Phase 07/09 polish |
| **Wear OS / Watch Companion** | `apps/wearos/**`, `smartwatch_manager.py` | **Partially Working** | Kotlin Wear OS + Flutter manager present; no automated watch hardware CI test yet |
| **MH-to-MH View/Edit/Full Control** | `pc_remote_dialog.py`, `command_router.py` (`AccessMode`) | **Partially Working** | `AccessMode` exists locally & `RemotePcControlDialog` works; server/device-enforced `View`/`Edit`/`Full Control` audit trail belongs to Phase 07/08 |
| **Commercial Plans / Billing / Sync** | — | **Missing** | Scheduled for Phase 05, 08, 09 |

---

## 2. Architecture Diagram

```mermaid
flowchart LR
    User["User (Desktop / Android / Browser / Wear OS)"] -->|"Text / Voice / Touch"| UI["Desktop UI (PySide6) / Android (Flutter) / Web Console"]
    UI -->|"HTTPS / WSS"| CF["Cloudflare Relay (wss://relay.mediazhub.com)"]
    UI -->|"Local HTTP/WS :8765"| Host["Windows Live Host (FastAPI + Uvicorn)"]
    CF <-->|"Outbound WSS Bridge"| Host
    Host --> Router["Phase 02 Smart Hybrid Engine"]
    Router -->|"Simple / Deterministic (0 API)"| Local["Local Engine (CommandRouter + Skills + PowerShell/CMD/Python)"]
    Router -->|"Complex / Multi-step"| AI["AI Engine (MH API Primary + Provider Abstraction)"]
    AI -->|"Structured Plan + Dependencies"| Local
    Local -->|"Verified Output & Audit"| Host
```

---

## 3. Baseline Measurements (Observed on 2026-12-13)

| Metric | Measured Value | Target (Lightweight Goal) |
| --- | --- | --- |
| Core Python module import (`config`, `audit_log`, `command_router`, `fast_local_planner`) | **464.84 ms** | < 500 ms |
| Idle Python process RSS (core modules loaded) | **39.25 MB** | < 60 MB |
| `MH-Assistant.exe` bundle size | **106.43 MB** | Optimize in Phase 09 |
| `MH-Assistant-Setup.exe` bundle size | **210.99 MB** | Optimize in Phase 09 |
| `MH-Assistant-Android.apk` size | **72.00 MB** | Optimize in Phase 09 |
| Baseline Automated Test Suite (`pytest`) | **48 passed** in **27.17s** | 100% pass on every phase |

---

## 4. Dependencies, Platforms & External Services

- **OS Support:** Windows 10/11 (x64), Android (Flutter SDK / minSdk per `apps/android/android/app/build.gradle.kts`), Wear OS (`apps/wearos`).
- **Python Runtime:** Python `>=3.11` (venv on `3.12.10`), FastAPI, Uvicorn, Starlette, Pydantic, PySide6, `psutil`, `mss`, `websockets`, `httpx`, `qrcode`, `keyring`.
- **External Services:** Cloudflare Workers (`relay.mediazhub.com`), MH API / Gemini / Groq (AI planning).

---

## 5. Security Baseline Audit

- **Local REST/WS Auth:** Token-based auth + `DesktopAccountStore` roles (`auth_roles.py`); tested in `test_installed_apps_and_pc_control.py`, `test_auth_roles.py`, `test_remote_power_wol.py`.
- **Relay Token Validation:** Token & pairing expiry enforced (`test_phase2_pairing_and_relay.py`, `test_phase8_security.py`).
- **Path & Shell Safety:** `CommandRouter._is_approved_path` restricts file ops to approved directories; arbitrary shell blocked unless allowlisted (`test_phase1_agent.py`).
- **Prompt Injection Defense:** `sanitize_untrusted_screen_text` tested in `test_phase6_ai_planner.py`.
- **Gap Identified (for Phase 08):** Signed OTA update verification, encrypted multi-device sync, server-enforced MH-to-MH `View`/`Edit`/`Full Control`.

---

## 6. Known Bugs / Gaps & Priority Register

| Priority | ID | Gap / Issue | Affected Module(s) | Target Phase |
| --- | --- | --- | --- | --- |
| **Critical** | G-01 | Unify `fast_local_planner`, `ai_planner`, `command_router`, `task_manager`, `reliability` behind a single Smart Hybrid Engine with MH API primary + provider abstraction, usage tracking, caching, & parallel safe steps | `mh_agent/hybrid_engine.py` | **Phase 02** |
| **High** | G-02 | `PlannedStep` / `ExecutionPlan` lack explicit `dependencies`, `tools`, `expected_result`, `verification_method`, `confidence` fields | `mh_protocol/planner.py` | **Phase 02** |
| **High** | G-03 | `live_host.py` has uncommitted local edits; must keep backward compatibility and pass all tests | `mh_agent/live_host.py` | **Phase 02 / 03** |
| **Medium** | G-04 | Signed OTA updates & MH-to-MH server-side `View`/`Edit`/`Full Control` enforcement | `desktop_ui.py`, `live_host.py`, `worker.js` | **Phase 07 / 08** |
| **Later** | G-05 | Bundle size optimization (`106 MB` EXE / `72 MB` APK) & commercial plan entitlements | `build/`, `apps/android` | **Phase 09** |

---

## 7. Regression Test Baseline (Must Always Pass)

- `tests/unit/test_phase1_agent.py` (lifecycle, file ops, path traversal, timeout/cancel, audit redaction)
- `tests/security/test_phase2_pairing_and_relay.py` (pairing, expiry, relay auth)
- `tests/integration/test_phase3_remote_screen_input.py` & `test_real_desktop_capture.py` (capture, input, privacy)
- `tests/unit/test_phase5_voice_pipeline.py` (English/Hinglish intents, noise filter)
- `tests/security/test_phase6_ai_planner.py` (malformed plan rejection, approval gate, prompt injection)
- `tests/unit/test_phase7_reliability.py` (idempotency, bounded retries, redacted diagnostics)
- `tests/security/test_phase8_security.py` (no silent mic, no secret leak, revoked device)
- `tests/integration/test_autonomous_agent_e2e.py`, `test_live_host_bridge.py`, `test_universal_operator_v203.py`
- `tests/unit/test_remote_power_wol.py`, `test_bidirectional_file_transfer.py`, `test_installed_apps_and_pc_control.py`, `test_auth_roles.py`, `test_pc_operator_remaining_features.py`
