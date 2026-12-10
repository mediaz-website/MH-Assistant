# MH Assistant — Complete Technical & UI/UX Audit Report

**Audit Scope:** Full codebase, architecture, Windows Desktop Agent (`v2.19`), Android Companion App (`v2.19`), Shared Protocol (`packages/action-protocol`), Local & Cloudflare Relays (`services/`), Security, Permissions, Performance, and UI/UX Redesign Plan.  
**Audit Rule:** Strictly inspection-only. No existing source code or configuration files were modified. Every finding below is verified directly against source files in `c:\Antigravity projects\mh-computer-assistant`.

---

## 1. Complete Feature & Module Inventory

### A. Windows Desktop Agent (`apps/windows-agent/mh_agent/`)
| Module | Purpose & Verified Capabilities |
| :--- | :--- |
| `desktop_ui.py` | Main PySide6 GUI (`MHDesktopWindow`), dual-mode layout (`User Mode` vs `Admin Mode` tabs), pairing code/QR, PC-to-PC remote, installed apps browser, user AI chat, voice orb, update checker (`DESKTOP_VERSION = APP_VERSION = "2.19"`). |
| `dashboard_widgets.py` | 18-card animated 3D Mediazz Hub grid (`AnimatedCardButton`) + modal operator dialogs (`BrowserControlDialog`, `FileManagerDialog`, `AIToolsDialog`, `MCPServerDialog`, `TasksAndHistoryDialog`, `ApprovalCenterDialog`, `CredentialsManagerDialog`, `SystemHealthDialog`, `LogsReportDialog`, `PairingHistoryDialog`). |
| `admin_panel.py` | Separate `AdminStudioWindow` / Admin tab with Fleet Dashboard, CMS config, Dev Code Studio, and Gemini AI Assistant. |
| `live_host.py` | Combined FastAPI HTTP server + WebSocket relay (`mh_relay`) + outbound `wss://relay.mediazhub.com` client, handling remote screen streaming, remote input, bidirectional file transfer, voice commands, approvals, pairing history, and `/mcp` JSON-RPC 2.0 endpoint. |
| `command_router.py` | Allowlisted local execution engine with **6 Owner Access Modes** (`Observer`, `Basic`, `Standard`, `Advanced`, `Full Owner`, `Remote Control`), 60s `discover_installed_apps()` cache, `_bring_to_foreground()` Win32 focus helper, file/folder ops, terminal (`powershell`/`cmd`/`python`), GUI input, clipboard, and `read_screen`. |
| `ai_planner.py` | `CloudLLMPlannerProvider` (unified on `gemini-3.5-flash-lite` with `gemini-3.5-flash` / `gemini-3.6-flash` fallback), auto language detection (`Auto`: Hindi Devanagari, Hinglish, English), screen-context capture, 16-turn `_CONVERSATION_MEMORY`, and `SafePlanExecutor`. |
| `ai_tools.py` | Registry for external AI tools (`gemini`, `chatgpt`, `claude`): uses configured API key when present, or falls back to opening official web UI (`gemini.google.com/app`, `chatgpt.com`, `claude.ai`). |
| `mcp_server.py` | JSON-RPC 2.0 MCP server (`protocolVersion: 2024-11-05`) mounted at `POST /mcp`, exposing 11 allowlisted tools + `task_history`, respecting `AccessMode`. |
| `credentials_manager.py` | Manages `credentials/` folder + Windows DPAPI (`CryptProtectData`) encryption for `gemini`, `openai`, `anthropic`, `custom_ai`. |
| `approval_manager.py` | Risky action queue (`file_delete`, destructive `run_terminal` commands) with owner approval/deny state. |
| `pairing.py` | 6-digit pairing codes, QR payloads, hashed token verification, persistent pairing history (`reconnect`, `unpair`, `delete`, `block`, `unblock`). |
| `screen_capture.py` / `remote_session.py` | Desktop frame capture with quality profiles (`auto`, `480p`, `720p`, `1080p`) and streaming session lifecycle. |
| `input_controller.py` | Mouse move/click/drag/scroll and keyboard text/key events. |
| `apps_discovery.py` | Discovers installed Windows apps and launches them. |
| `pc_remote_dialog.py` | PC-to-PC remote desktop viewer dialog with display quality selector and file send/receive. |
| `voice_router.py` | Fast-path deterministic voice intent router (`LOCAL_ACTION` vs `AI_PLANNER`) before calling Gemini. |
| `bluetooth_audio.py` | Lists Windows Bluetooth devices and opens Windows Bluetooth settings. |
| `tray_app.py` / `win_service.py` | System tray icon and `--service` / `--prelogin-host` Windows service runner (`launch_desktop.py`). |
| `wol.py` | Wake-on-LAN packet sender and capability inspector. |
| `audit_log.py` / `task_manager.py` / `reliability.py` | JSONL audit logging, task tracking/history, and reliability helpers. |
| `auth_roles.py` / `web_console.py` / `service.py` / `config.py` | Role-based auth (`User` vs `Admin`), embedded HTML web console (`/`, `/web`), core `AgentService`, and `AgentConfig`. |

### B. Android Companion App (`apps/android/lib/`)
| File | Purpose & Verified Capabilities |
| :--- | :--- |
| `main.dart` | App root (`MhComputerAssistantApp`), 5-tab `NavigationBar` (`Home`, `Devices`, `Remote`, `Assistant`, `Settings`), deep-link handler (`app_links`), auto-update check, file download saver, and `stopSiyaWake` call on startup. |
| `screens/home_dashboard_screen.dart` | Search bar, quick-connect PC card, 6 shortcut tiles (`Remote Desktop`, `Voice Control`, `Text Command`, `Wake Computer`, `Installed Apps`, `Task Center`). |
| `screens/connect_screen.dart` / `pairing_screen.dart` / `qr_scanner_screen.dart` | Paired device list, QR scanner (`mobile_scanner`), manual 6-digit code / IP pairing, Wake-on-LAN triggers. |
| `screens/remote_desktop_screen.dart` | Live PC screen viewer, touch-to-mouse, scroll, auto-opening keyboard input bar, quality selector (`auto`, `480p`, `720p`, `1080p`), remote voice command button, and file send/receive. |
| `screens/voice_screen.dart` | WhatsApp-style AI Assistant chat (`gemini-3.5-flash-lite`, `Auto` language), 3D Voice Orb, Always-Mic toggle + 3s auto-send, auto-detected TTS (`hi-IN`/`en-IN`), chat session history, How-to-Use dialog, and inline Approval banner. |
| `screens/installed_apps_screen.dart` | Fetches `/api/installed-apps` and launches PC apps remotely. |
| `screens/task_center_screen.dart` | Displays live task progress and history. |
| `screens/settings_screen.dart` | Dark mode, text scale, large touch targets, update check/install (`update_service.dart`), device revocation/sign-out. |
| `screens/smartwatch_manager_screen.dart` + `services/smartwatch_manager.dart` | **Orphaned module** — implemented with unit tests (`smartwatch_manager_test.dart`) but not wired into `main.dart` navigation. |
| `services/` | `relay_client.dart` (WebSocket client + `task_update` fallback for `voice_response`), `secure_store.dart` (`flutter_secure_storage`), `update_service.dart` (Cloudflare APK updater), `wake_service.dart`, `mobile_host_service.dart`, `permission_service.dart`. |

### C. Shared Protocol & Relays
- `packages/action-protocol/mh_protocol/`: Pydantic schemas (`actions.py`, `pairing.py`, `planner.py`, `remote.py`, `tasks.py`, `voice.py`, `wake.py`).
- `services/signaling-relay/mh_relay/server.py`: Local Python WebSocket signaling relay.
- `services/cloudflare-relay/worker.js`: Cloudflare Workers + Durable Objects (`RelayRoom`) global WebSocket relay + web console host (`wss://relay.mediazhub.com`).

---

## 2. Existing UI/UX Structure & Navigation Flow

### Windows Desktop UI Flow
`launch_desktop.py` → `MHDesktopWindow` (`desktop_ui.py`):
- **Header Bar:** Logo (clickable) + Title + hidden-in-User-Mode buttons (`Account: User`, `Open in Browser`, `Auto-Start`, `Stop Bridge`) + visible `v2.19` badge + `🔔` Bell + `Already Updated (v2.19)` button.
- **Two Separate UI Trees (Mode Split):**
  - **User Mode (`self.user_mode_card`):** Shown by default to standard users. Two-column layout:
    - *Left:* Fixed Pair ID & Show QR, Connect to another PC/Mobile, Paired Devices list (`Reconnect`, `Unpair`, `Delete`, `AC / WoL ON`), `Paired History`, `Send File`, `Receive / Transfers`, and `Owner Access Mode (6 Levels)` + `Revoke`.
    - *Right:* Voice Orb + Live Mic/AI status, Chat History + `How to Use` + `Previous Chats`, Text input + `Ask AI` + `🎙 Mic`.
  - **Admin Mode (`self.tabs`):** 4 top tabs:
    1. `Dashboard`: Pairing card (including a **duplicate** Software Update block!) + Live Session & Audit Log card + **18-card 3D Hub** (`6x3` grid in a `QScrollArea`).
    2. `Admin Panel`: Account/CMS/Dev Studio launcher (`admin_panel.py`).
    3. `Computers (PC-to-PC)`: Remote PC connect & viewer (`pc_remote_dialog.py`).
    4. `Installed Apps`: Windows app discovery & launch list.

### Android Mobile UI Flow
`SplashScreen` → 5-Tab Bottom `NavigationBar` (`main.dart`):
1. `Home` (`HomeDashboardScreen`): Search + active PC quick card + 6 feature shortcuts.
2. `Devices` (`ConnectScreen` / `PairingScreen` / `QrScannerScreen`): Manage paired PCs, QR pair, WoL.
3. `Remote` (`RemoteDesktopScreen`): Live screen stream, touch/scroll/keyboard, quality selector, file transfer, remote voice.
4. `Assistant` (`VoiceScreen`): Voice Orb + Always-Mic + WhatsApp-style chat + approval banner + saved chat sessions.
5. `Settings` (`SettingsScreen`): Preferences, version/update check, permissions, device revocation.

---

## 3. Feature Verification Matrix (Working vs Partial vs Broken vs Missing)

| Feature | Status | Code-Verified Evidence |
| :--- | :--- | :--- |
| **Voice & Text AI Operator (`gemini-3.5-flash-lite`)** | **Working** | Verified live in `ai_planner.py` (3/3 benchmark pass, `1.071s` avg; Hindi/Hinglish/English auto-detection verified). |
| **PC Command Execution & Foreground Focus** | **Working** | `command_router.py` + 6 Access Modes + `_bring_to_foreground()` verified by `33 passed` pytest suite. |
| **Mobile ↔ PC Relay & `voice_response` Sync** | **Working** | `live_host.py` async `voice_command` + `relay_client.dart` `task_update` fallback verified (`flutter test`: `4 passed`). |
| **Remote Desktop Streaming & Input** | **Working** | `screen_capture.py` + `remote_desktop_screen.dart` + `pc_remote_dialog.py` implemented; live FPS/latency depends on network. *(Cannot verify live video FPS without active phone-PC session).* |
| **Bidirectional File Transfer** | **Working** | Tested in `test_bidirectional_file_transfer.py` + `/api/files/upload` + desktop/mobile UI handlers. |
| **Pairing History & Persistent Pair ID** | **Working** | `pairing.py` + `PairingHistoryDialog` (`Reconnect`, `Unpair`, `Delete`, `Block`, `Unblock`). |
| **Credentials Manager (DPAPI)** | **Working** | `credentials_manager.py` encrypts keys via `CryptProtectData` on Windows. |
| **MCP JSON-RPC 2.0 Server** | **Working (Local)** | Mounted at `POST /mcp` in `live_host.py`, exposes 11 tools + `task_history`. |
| **External AI Tools (`ChatGPT`, `Claude`)** | **Partial** | API mode works only if user supplies OpenAI/Anthropic keys; without keys, `open_in_browser` only opens the website (does not auto-prompt or read replies back). |
| **Smartwatch Manager** | **Orphaned / Unused** | `smartwatch_manager_screen.dart` & `smartwatch_manager.dart` exist with passing unit tests, but are disconnected from `main.dart` UI. |
| **Background "Hello Siya" Wake Word** | **Disabled / Inconsistent** | `main.dart` line 76 explicitly calls `stopSiyaWake` on launch, while `voice_screen.dart` How-to-Use text still tells users they can say `"Hello Siya"`. |
| **HTTP API Authentication on `live_host.py`** | **Missing** | REST endpoints (`/mcp`, `/api/credentials`, `/api/files/*`, `/api/logs`) lack auth middleware (see Security section). |
| **Dedicated Desktop Settings Tab** | **Missing** | Clicking the "Settings" 3D card on Desktop jumps to `Admin Panel` (`tabs.setCurrentIndex(1)`); User Mode has no Settings view. |

---

## 4. Technology Stack Summary

- **Desktop Frontend:** Python 3.12, PySide6 (Qt6 Widgets + `QGraphicsDropShadowEffect` + `QPropertyAnimation` + `QtSvgWidgets`), packaged via PyInstaller (`MH-Assistant.exe` + `MH-Assistant-Setup.exe`).
- **Desktop Backend & Automation:** FastAPI, Uvicorn, WebSockets, Pydantic, `psutil`, Win32 `ctypes` (`user32`, `crypt32`), `httpx`, `keyring`.
- **AI & Protocol:** Google Gemini REST (`gemini-3.5-flash-lite`), custom `mh_protocol` Pydantic package, MCP JSON-RPC 2.0 (`2024-11-05`).
- **Mobile App:** Flutter / Dart (`sdk ^3.14.0`), `material_ui`, `web_socket_channel`, `flutter_secure_storage`, `mobile_scanner`, `speech_to_text`, `flutter_tts`, `app_links`, `permission_handler`, `http`.
- **Cloud & Signaling Relay:** Cloudflare Workers + Durable Objects (`services/cloudflare-relay/worker.js`) + local Python `mh_relay`.

---

## 5. User Workflows & Feature Dependencies

1. **Initial Setup & Pairing:** Desktop starts `LiveBridgeThread` (local FastAPI `:8765` + outbound `wss://relay.mediazhub.com`) → generates 6-digit Pair ID & QR → Mobile scans QR or enters Pair ID → `PairingManager` issues & hashes device token → saved in `flutter_secure_storage` and desktop pairing store.
2. **Voice/Text AI Execution:** Mobile `VoiceScreen` (or Desktop User Chat) sends `VoiceCommandRequest` (`model: gemini-3.5-flash-lite`, `language: Auto`) → `live_host.py` runs `VoiceIntentRouter` (fast local match) or `CloudLLMPlannerProvider.generate_plan()` → `SafePlanExecutor` checks `AccessMode` & `ApprovalManager` → `CommandRouter` executes on Windows → emits `task_update` + `voice_response` → Mobile updates chat & speaks reply via `FlutterTts`.
3. **Remote Desktop & File Transfer:** Mobile `Remote` tab (or Desktop `PC-to-PC`) subscribes to `ScreenCaptureManager` frames → sends `InputEvent` (click/scroll/text) → sends/receives files via relay/HTTP `/api/files/upload`.

---

## 6. Security Risks, Permissions & Performance Issues

### Security Risks (Verified in Code)
1. **CRITICAL — Unauthenticated Local REST & MCP Endpoints (`live_host.py:977-1175`):** `/mcp`, `/api/credentials` (POST/DELETE), `/api/files/browse`, `/api/files/upload`, `/api/installed-apps/launch`, and `/api/logs` have no Bearer token or session check. Any local process or LAN client able to reach port `8765` can execute allowlisted tools or read/write approved directories.
2. **HIGH — Cloudflare Relay Accepts Any Non-Empty Token (`worker.js:50-75`):** `RelayRoom` marks a WebSocket `authenticated: true` for any non-empty `payload.token` and closes any existing socket for that `peerId` (`Replaced by new connection`). While the Windows agent verifies the real token for commands, an attacker knowing a `peerId` could DoS/hijack the relay slot.
3. **HIGH — Full App Runs Elevated (`build/MH-Assistant.spec:39`):** `uac_admin=True` runs the entire PySide6 GUI, Qt Web/SVG parsers, FastAPI server, and AI execution loop as Administrator, increasing blast radius and blocking non-admin in-place EXE replacement during updates.
4. **MEDIUM — Plaintext Fallback for Gemini Key (`admin_panel.py:94`):** Falls back to `gemini_key.txt` in `%LOCALAPPDATA%` alongside Windows keyring/DPAPI.

### Performance & Reliability Issues
1. **Desktop UI Threading & Monolith (`desktop_ui.py` ~2,990 lines):** Single massive file handles UI construction, animations, QThread workers, pairing, updates, and chat; hard to maintain and risks UI stutter during heavy log/list updates.
2. **Multiple 3D Drop Shadows (`dashboard_widgets.py`):** 18 `AnimatedCardButton` widgets each attach a `QGraphicsDropShadowEffect` + `QPropertyAnimation` inside a `QScrollArea`, which can cause noticeable software-rendering overhead on low-spec laptops.
3. **Redundant Update Polling / Duplicate Controls:** Header and Pairing Card both render update status/buttons.

---

## 7. UI/UX Problems & Usability Improvements

1. **Split Personality (User Mode vs Admin Mode):** Users see a completely different layout from Admin Mode, hiding useful tools like System Health, File Manager, Approvals, and Logs, while Admin Mode crowds 4 tabs + 2 large cards + an 18-card scrollable grid onto one screen.
2. **Overwhelming 18-Card Grid:** Cards like `Browser Control` and `Website Automation` open the exact same `BrowserControlDialog`; `Voice Assistant` and `Text Commands` cards either jump focus or open `web_console` depending on mode; `Settings` jumps to `Admin Panel`.
3. **Duplicate Controls on Dashboard:** Software Update appears both in the top header (`Already Updated (v2.19)` + `🔔`) and inside the Pairing Card (`Check for Updates` + `Update Now` + progress bar).
4. **Inconsistent Typography & Contrast:** Inline `setStyleSheet(...)` strings are scattered across 2,900+ lines instead of a single centralized design token theme, causing occasional contrast/alignment mismatches.
5. **Stale Guide Text on Mobile:** `voice_screen.dart` How-to-Use dialog still instructs users to say `"Hello Siya"` even though `stopSiyaWake` is called on startup.

---

## 8. Recommended Navigation Structure, Screens & Sections

Replace the split User/Admin + 18-card clutter with a **single unified left-sidebar desktop workspace** (inspired by modern apps like VS Code / Antigravity / Raycast):

| Sidebar Item | Purpose |
| :--- | :--- |
| **1. Home / Overview** | Live connection status, 1-click Pair ID & QR, connected devices, quick AI command bar, and live PC health summary (CPU/RAM/Battery). |
| **2. AI Operator (Chat & Voice)** | Full-height conversational workspace (Voice Orb, Always-Mic, chat history, Previous Chats drawer, inline Approval cards, live execution progress steps). |
| **3. Remote & Files** | Connected PCs (PC-to-PC), Mobile/PC live screen launcher, and Two-Way File Transfer dropzone. |
| **4. Tools & Automation** | Clean categorized cards (not 18 duplicates): Installed Apps, Browser/Web, File Manager, MCP Server, and External AI Tools. |
| **5. Activity & Security** | Owner Access Mode (6 levels + 1-click Revoke), Approval Center, Task History, and Audit Logs. |
| **6. Settings** | Auto-Start, Updates (single unified place + header bell), Credentials Vault (`credentials/`), and Admin Studio toggle (PIN/Login protected). |

---

## 9. Suggestions for a Modern, Professional Desktop Application Redesign

- **Design System & Tokens:** Create a single `theme.py` with consistent spacing (`4/8/12/16/24px`), surface hierarchy (`#0B0D12` canvas, `#121620` sidebar, `#171C28` card, `1px solid rgba(255,255,255,0.08)` borders), and semantic accents (Emerald for Connected/Safe, Blue for Primary CTA, Amber for Approval/Warning, Red for Revoke/Stop).
- **Performance-Friendly Depth:** Replace 18 heavy `QGraphicsDropShadowEffect` instances with crisp CSS border gradients, subtle 1px top-highlight borders, and lightweight hover background transitions.
- **Modularize `desktop_ui.py`:** Split the 2,990-line monolith into `ui/sidebar.py`, `ui/pages/home_page.py`, `ui/pages/assistant_page.py`, `ui/pages/remote_page.py`, `ui/pages/tools_page.py`, `ui/pages/security_page.py`, and `ui/pages/settings_page.py`.
- **Single Source of Truth for Updates & Status:** Keep only a compact version pill + notification bell in the top bar; show download progress & changelog inside Settings → Updates.

---

## Screen-by-Screen UI/UX Redesign Plan (Desktop + Mobile Alignment)

1. **Desktop — Top Bar (Global, 48px):** App icon + `"MH Assistant"` | Live Relay pill (`Connected` / `Reconnecting`) | Active Access Mode pill (`Full Owner`) | `v2.19` + Update Bell | Account/Admin Lock button.
2. **Desktop — Sidebar (220px collapsible):** 6 primary destinations listed in Section 8, with active left accent bar and keyboard shortcuts (`Ctrl+1`..`Ctrl+6`).
3. **Desktop — Home Page:** Top row: 2 cards (*Pair & Connect* with large Pair ID + QR + 6-digit connect input; *System & Active Peer* with CPU/RAM/Battery + connected phone/PC). Bottom row: Recent Tasks & Quick Actions (4–6 high-value tiles, zero duplicates).
4. **Desktop — AI Operator Page:** Left collapsible panel: *Previous Chats* list. Main area: Clean message bubbles + step-by-step live execution timeline (`Understanding → Working on PC → Verifying → Done`) + bottom Voice Orb & Input bar.
5. **Desktop — Remote & Files Page:** Top: Paired Devices table with `Connect`, `Remote Screen`, `WoL`, `Unpair`, `Block`, `Delete`. Bottom: Drag-and-drop Bidirectional File Transfer zone + recent transfers list.
6. **Desktop — Tools & Automation Page:** 2x3 clean card grid: *Installed Apps*, *File Manager*, *Browser Control*, *MCP Server*, *AI Tools*, *System Health* (merging duplicate cards like `Browser Control` + `Website Automation` and `Task Manager` + `Automation History`).
7. **Desktop — Activity & Security Page:** Top banner: 6-level Access Mode segmented selector + red `Emergency Revoke to Observer` button. Tabs below: *Pending Approvals*, *Task History*, *Audit Logs (Export)*.
8. **Desktop — Settings Page:** Sections for *General & Auto-Start*, *Software Updates (with progress bar)*, *Credentials Vault*, and *Admin Studio*.
9. **Mobile Alignment (`apps/android`):** Keep the 5-tab bottom navigation (`Home`, `Devices`, `Remote`, `Assistant`, `Settings`), remove the stale `"Hello Siya"` text from `voice_screen.dart`'s How-to-Use dialog (or wire wake-word cleanly if re-enabled), and remove/archive the orphaned `smartwatch_manager_screen.dart` unless smartwatch support is resumed.
