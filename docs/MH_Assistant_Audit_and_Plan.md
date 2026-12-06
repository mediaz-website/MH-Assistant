# MH Assistant — Repository Audit & Implementation Plan

**Git Checkpoint Tag:** `pre-mh-assistant-redesign` (commit `6614c8e`)  
**Audit Date:** 2026-12-06

---

## 1. Repository Audit (Existing Working Components)

1. **Android-to-PC Remote Control Path:**
   - **Mobile:** `apps/android/lib/services/relay_client.dart` (`RelayClient`) -> `wss://relay.mediazhub.com/ws/{device_id}` -> `apps/android/lib/screens/remote_desktop_screen.dart` (`RemoteDesktopScreen`).
   - **Host:** `apps/windows-agent/mh_agent/live_host.py` (`cloudflare_outbound_loop` + `stream_loop`), `screen_capture.py` (`MssCaptureBackend` with `_active_input_desktop()` and `ImageGrab` fallback), `input_controller.py` (`InputController`), `remote_session.py` (`RemoteSessionManager`).
   - **Verified:** Real desktop capture (`1920x1080` -> `1280x720` JPEG), live streaming, pinch-zoom, Touchpad, Touch/Voice/Typing ON-OFF, Landscape fullscreen.

2. **Text & Voice Command Path:**
   - **Mobile:** `apps/android/lib/screens/voice_screen.dart` (`VoiceScreen` with `speech_to_text`, `flutter_tts` `hi-IN`/`en-IN`, text command input, command history) + Hold-to-Talk mic on `RemoteDesktopScreen`.
   - **Host:** `voice_router.py` (`VoiceIntentRouter` for English/Hinglish/Hindi local intents) + `ai_planner.py` (`CloudLLMPlannerProvider` + `SafePlanExecutor` with HKCU `GEMINI_API_KEY` lookup) + `command_router.py` (allowlisted actions).

3. **Wake-on-LAN & Power Trigger Path:**
   - **Protocol:** `packages/action-protocol/mh_protocol/wake.py` (`WakeCapability`, `WakeStatus`, `DevicePowerProfile`, `WakeRequest`).
   - **Host:** `apps/windows-agent/mh_agent/wol.py` (`normalize_mac`, `build_magic_packet`, `send_magic_packet`, `inspect_wol_capability`, `WakeManager`) + `/api/power-profile`, `/devices/{id}/wake`, `/wake-requests/{request_id}`.
   - **Mobile:** `apps/android/lib/services/wake_service.dart` (`WakeService`) with separate `Fingerbot ON` (SwitchBot API v1.1 / Webhook) and `AC / WoL ON` (Smart Plug / WoL) buttons.

4. **Signaling & Relay Architecture:**
   - **Cloudflare Workers + Durable Objects:** `services/cloudflare-relay/worker.js` deployed at `wss://relay.mediazhub.com`.
   - **Local Relay:** `services/signaling-relay/mh_relay/server.py`.
   - **Pairing & Auth:** `pairing.py` (8-char one-time code, QR JSON / `mhpair://` deep link, SHA-256 hashed bearer tokens, revocation).

5. **Incomplete Integrations / Gaps Identified:**
   - **Branding:** Still uses "MH Computer Assistant" / "Mediazz Hub" in app title, `AndroidManifest.xml`, `desktop_ui.py`, and screens instead of unified **MH Assistant** (`Intelligent Remote Control`).
   - **Mobile UI:** Missing animated 3D Splash Screen, dedicated 3D Home Dashboard (`Home | Devices | Remote | Assistant | Settings`), Installed Applications browser, and device rename/trusted-device management.
   - **Installed Apps Discovery:** Missing Windows registry app enumeration (`HKLM/HKCU Uninstall`) + authenticated `/api/installed-apps` & remote launch protocol.
   - **Desktop App & PC-to-PC Control:** `desktop_ui.py` lacks Splash Screen, Computers/Ecosystem view, Installed Apps view, and PC-to-PC remote viewer/controller.
   - **Windows Installer:** Currently ships a raw `.exe` (`MH-Computer-Assistant.exe`) rather than a polished **MH-Assistant-Setup.exe** silent/progress installer with desktop/Start Menu shortcuts and animated splash.
   - **WebRTC:** Currently streams adaptive JPEG frames over authenticated WebSocket relay (`wss://relay.mediazhub.com`). Direct WebRTC P2P + TURN requires a `flutter_webrtc` / `aiortc` + metered TURN integration (note: domain alone does not provide TURN relay bandwidth).

---

## 2. Phased Implementation Plan

| Phase | Scope | Key Files | Tests / Acceptance Criteria |
|---|---|---|---|
| **Phase 1** | **Unified Branding + 3D Mobile UI** (`MH Assistant` everywhere, 3D Animated Splash Screen, 3D Home Dashboard, `Home \| Devices \| Remote \| Assistant \| Settings` navigation, Rename PC) | `AndroidManifest.xml`, `mh_theme.dart`, `splash_screen.dart`, `home_dashboard_screen.dart`, `connect_screen.dart` (Devices), `main.dart` | `flutter analyze` (0 issues), `flutter test` (splash, 5 tabs, 3D cards, rename/power buttons), build `MH-Assistant-Android.apk` |
| **Phase 2** | **Installed Apps Discovery + PC-to-PC Remote Control** (Windows Registry app scanner, `/api/installed-apps`, `list_apps` / `launch_app` relay messages, Mobile Installed Apps tab/sheet, Desktop PC-to-PC viewer & controller) | `apps_discovery.py`, `live_host.py`, `installed_apps_screen.dart`, `pc_remote_dialog.py`, `mh_protocol` | Unit + integration tests for registry enumeration, unauthorized rejection, and PC-to-PC frame/input relay (`pytest`) |
| **Phase 3** | **Desktop 3D UI Redesign + `MH-Assistant-Setup.exe`** (Animated Desktop Splash, 3D Dashboard, Computers & Installed Apps sections, Inno Setup / PySide6 Setup Wizard `MH-Assistant-Setup.exe` with silent/progress UI & Start Menu/Desktop shortcuts) | `desktop_ui.py`, `installer_wizard.py` / `MH-Assistant-Setup.spec` | Build `MH-Assistant-Setup.exe`, clean install test, silent tray startup + QR verification |
| **Phase 4** | **Final Docs, Hardware Acceptance & Release Tag** (Quick-Start, Install, Pairing, Security & Privacy, Troubleshooting, Release Notes, `MH-Assistant-Android.apk`, `MH-Assistant-Setup.exe`, `v2.0.0` tag) | `docs/*.md`, `release/MH-Assistant-v2.0.0/` | Full `pytest -v`, `flutter analyze`, `flutter test`, ADB install & live verification |

### Risks & Mitigations
- **TURN / WebRTC Bandwidth:** Cloudflare Workers relays WebSocket frames cleanly without a separate paid TURN server; preserve reliable WebSocket relay streaming as primary/fallback while keeping protocol extensible for WebRTC.
- **Windows Security Rules:** Never bypass UAC or disable Windows Defender Firewall; request elevation/consent only when explicitly required.
