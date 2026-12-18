# MH Assistant — Screen Observer Agent Architecture

## Overview
`ScreenObserverAgent` is the 12th independent specialist registered in `AgentRegistry.build_default()`. It is a **read-only visual observation and feedback specialist** — it never executes mouse or keyboard actions.

## Workflow
```text
User Request
  → Agentic AI Manager / MainAgentCoordinator
  → ScreenObserverAgent (before-action snapshot)
  → ComputerOperatorAgent (action execution)
  → ScreenObserverAgent (after-action snapshot + diff + structured feedback via AgentMessageBus)
  → QAAgent (final verification handoff)
```

## Components
| File | Responsibility |
|---|---|
| `apps/windows-agent/mh_agent/screen_observer_engine.py` | Permission-controlled, low-resource `ScreenObserverEngine` (Win32 active window detection, UI control enumeration with `ES_PASSWORD` masking, in-memory `mss`/Pillow capture, WinRT `Windows.Media.Ocr` + UI-tree text fallback, `#32770` error/warning dialog detection, 8x8 luminance fingerprint diffing, before/after comparison). |
| `apps/windows-agent/mh_agent/agents/screen_observer.py` | `ScreenObserverAgent(BaseAgent)` with read-only enforcement, structured feedback payload builder, and deduplicated `AgentMessageBus` dispatch to `ComputerOperatorAgent` and `QAAgent`. |
| `apps/windows-agent/mh_agent/agents/registry.py` & `__init__.py` | Registers `ScreenObserverAgent` as the 12th specialist agent. |
| `apps/windows-agent/mh_agent/multi_agent.py` | Exposes `self.observer_agent` and `observe_and_feedback()` on `MainAgentCoordinator`. |
| `apps/windows-agent/mh_agent/floating_mini_ui.py` & `desktop_ui.py` | Adds explicit **👁 Observer** permission toggle (OFF by default), live permission badge, active app indicator, and error alert forwarding inside Floating Mini Assistant. |
| `apps/windows-agent/mh_agent/figma_theme.py` | Adds short label `"Observer"` and icon `"👁"` for Dashboard, Agent Center, and selectors. |

## Privacy & Security Controls
- **Explicit Permission OFF by Default**: `ObservationPolicy.enabled = False`. Any observation call while OFF returns `status="blocked"` / `screen_state="permission_denied"`.
- **No UAC / Secure Desktop Bypass**: Blocks capture and observation on `consent.exe`, `CredentialUIBroker.exe`, `LockApp.exe`, `LogonUI.exe`, `winlogon.exe`, or Secure Desktop titles (`screen_state="secure_blocked"`).
- **Sensitive Data Masking**: Password inputs (`ES_PASSWORD`) are replaced with `***MASKED***`, and regex redaction masks `password`/`passwd`/`secret`/`api_key`/`token`/`bearer` values in window titles and extracted text.
- **In-Memory Screenshots**: Captured frames stay in memory (`mss` -> `PIL.Image`, JPEG buffer) and are never permanently saved unless explicitly approved. For OCR, a short-lived temp PNG is created and deleted in a `finally` block.
- **Low-Spec Optimization**: Configurable `min_interval_sec=0.8` throttling, `max_width=960` downscaling, pure-Pillow 8x8 fingerprint diffing (zero `numpy`/`cv2` dependency), and optional `run_ocr=False` fast path for background Mini Assistant sync.

## Known Limitations
- WinRT OCR runs via PowerShell subprocess (~2–3s on first call); background polling uses `run_ocr=False` (`ui_tree_fast`) to keep CPU usage minimal.
- Chromium/Electron apps (like Chrome) render web content inside a single HWND surface, so Win32 `EnumChildWindows` returns `0` child controls; `visible_text` is extracted via `windows_ocr` instead.
- Real Notepad typing + live error dialog GUI tests were not interactively driven during this automated session to avoid disrupting the user's open desktop windows.
