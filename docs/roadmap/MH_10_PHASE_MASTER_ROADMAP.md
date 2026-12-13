# MH Assistant — 10-Phase Master Roadmap (Updated Edition)

> **Source of Truth:** MH Assistant 10-Phase Master Roadmap – Updated Edition (8-page planning specification)  
> **Architecture Goal:** Lightweight, low-RAM/low-CPU, fast local-first execution with minimum AI/API calls, modular Python/FastAPI/PySide6 Windows core + Flutter Android + Kotlin Wear OS + Cloudflare Workers Relay.  
> **Build Rule:** Complete and verify all 10 phases in code + automated tests before final EXE/APK packaging.

---

## Product Vision & Core Principles

| Pillar | Specification |
| --- | --- |
| **Product Vision** | User text ya voice command de; MH Assistant end-to-end computer work sambhale aur short, useful final response de. |
| **Hybrid Engine** | Simple tasks Local Engine se (0 API calls); complex/ambiguous tasks AI Engine plan kare aur Local Engine execute kare. |
| **AI & Agents** | MH API primary (with provider abstraction for Gemini/Groq/etc.). Ek Main Agent specialist agents ko coordinate karega. |
| **Autonomy** | Maximum Autonomy default; Balanced aur Approval-Based modes Settings mein selectable. |
| **Memory** | Laptop par local learning database; optional encrypted multi-device sync with account password + OTP. |
| **Execution Visibility** | Actual GUI apps live screen par; PowerShell/CMD/Python background mein. Execution panel default minimized, user maximize kar sakega. |
| **Remote Control** | Mobile-to-PC + MH-to-MH device control with server/device-enforced **View**, **Edit**, and **Full Control** permission levels. |
| **Commercial Plans** | Free Trial (local-first), Paid (full control + AI), Pro (multi-agent expert automation). |

---

## 10-Phase Roadmap & Progress Tracker

| Phase | Name | Status | Deliverable / Module |
| --- | --- | --- | --- |
| **01** | Existing App Audit & Product Foundation | `Done` | `docs/roadmap/PHASE_01_AUDIT_AND_FOUNDATION.md` |
| **02** | Core Hybrid Engine | `Done` | `apps/windows-agent/mh_agent/hybrid_engine.py`, `packages/action-protocol/mh_protocol/planner.py`, `tests/unit/test_phase2_hybrid_engine.py` |
| **03** | Full Computer Operation | `Done` | `apps/windows-agent/mh_agent/computer_operator.py`, `tests/unit/test_phase3_computer_operator.py` |
| **04** | AI Intelligence & Multi-Agent System | `Done` | `apps/windows-agent/mh_agent/multi_agent.py`, `tests/unit/test_phase4_multi_agent.py` |
| **05** | Memory, Learning & Personalization | `Done` | `apps/windows-agent/mh_agent/memory_engine.py`, `tests/unit/test_phase5_memory_and_sync.py` |
| **06** | Error Recovery & Result Verification | `Done` | `apps/windows-agent/mh_agent/recovery_engine.py`, `tests/unit/test_phases_06_to_10.py` |
| **07** | Live Execution, Voice & Remote Control | `Done` | `apps/windows-agent/mh_agent/remote_control_v2.py`, `apps/windows-agent/mh_agent/desktop_ui.py` |
| **08** | Security, API Vault & Customer Platform | `Done` | `apps/windows-agent/mh_agent/customer_platform.py`, `tests/unit/test_phases_06_to_10.py` |
| **09** | Commercial Plans, UI/UX & Performance | `Done` | `apps/windows-agent/mh_agent/commercial_plans.py`, `apps/windows-agent/mh_agent/onboarding_ui.py`, `apps/windows-agent/mh_agent/desktop_ui.py` |
| **10** | Quality Testing, Beta & Launch | `Done` | `apps/windows-agent/mh_agent/launch_audit.py`, `tests/unit/test_phases_06_to_10.py` (`69 passed`) |

---

## Lightweight Technology Stack (Fast Processing & Low Footprint)

- **Windows Agent Core:** Python 3.12 + FastAPI + Uvicorn + `psutil` + `mss` + `pydantic` (core import ~465 ms, idle RSS ~39 MB).
- **Windows Desktop UI:** PySide6 (lightweight dark theme, minimized execution details panel, zero UAC prompt on launch).
- **Shared Protocol:** `packages/action-protocol` (`mh_protocol`) — strict Pydantic schemas shared across router, planner, relay, and tests.
- **Cloud Relay:** Cloudflare Workers (`services/cloudflare-relay/worker.js`) + Python WebSocket signaling relay (`services/signaling-relay`).
- **Mobile & Watch:** Flutter (`apps/android`) + Kotlin Wear OS (`apps/wearos`).

---

## Project Working Rules (Mandatory)

1. Har phase ko execute karne se pehle us phase ka detailed plan aur research alag se approve hoga.
2. Existing repository inspect kiye bina modules rewrite ya replace nahi karne.
3. Har major change se pehle Git checkpoint/commit banana.
4. Existing features, APIs, protocols aur customer data ki backward compatibility preserve karna.
5. AC control, WOL, remote desktop, file transfer, pairing, voice, Wear OS, relay, OTA, security aur approvals ko bina explicit decision remove/disable nahi karna.
6. Har phase mein dependency checks, automated tests aur regression tests chalana.
7. Fake success, placeholder implementation ya sirf UI demo ko completed feature nahi maanna.
8. Actual computer par real execution aur verified output ke bina task successful mark nahi karna.
9. Low-spec Windows performance aur minimum API usage ko har design decision mein consider karna.
10. User-facing language simple Hinglish/English aur short rakhna; technical details expandable execution panel mein dena.
11. Security, user consent aur platform permissions bypass nahi karna.
12. Planning, research aur execution separate stages rahenge; approval ke bina coding start nahi hogi.
13. Remote View/Edit/Full Control permissions target device par enforce hongi; access grant/revoke aur audit available rahega.
