# MH Assistant — Quick-Start, Installation, Pairing, Security & Troubleshooting Guide

**Version:** `2.0.0`  
**Brand:** `MH Assistant` — *Intelligent Remote Control*

---

## 1. Deliverables
1. **`MH-Assistant-Android.apk`** — Signed Android release APK.
2. **`MH-Assistant-Setup.exe`** — Windows GUI Setup Installer (installs `MH-Assistant.exe` cleanly into `%LOCALAPPDATA%\Programs\MH-Assistant\`, creates Desktop & Start Menu shortcuts, configures optional background tray startup, and launches MH Assistant without exposing console windows).

---

## 2. Quick-Start & Installation
1. **Windows PC:** Run `MH-Assistant-Setup.exe`, choose whether to auto-start in the background tray at login, and click **Install MH Assistant**.
2. **Android Phone:** Install `MH-Assistant-Android.apk`.
3. **Pair in 10 Seconds:**
   - On Desktop Dashboard, click **Show Pair QR**.
   - On Mobile, go to **Devices -> Pair PC** and scan the QR code (or tap `mhpair://` link).
   - No manual IP addresses, ports, or router configuration required (`wss://relay.mediazhub.com`).

---

## 3. Core Features
- **3D Mobile Interface:** Animated 3D Splash Screen, 3D Home Dashboard (`Home | Devices | Remote | Assistant | Settings`), Rename Computer, `Fingerbot ON` + `AC / WoL ON` Power buttons.
- **Full-Screen Remote Desktop:** Live `1280x720` adaptive JPEG stream, Pinch-to-Zoom (`1x–5x`), Double-Tap Zoom, Touchpad overlay, independent `Touch / Touchpad / Voice / Typing` ON-OFF toggles, real-time live typing keyboard, and Landscape fullscreen mode.
- **Voice & Text Assistant:** English, Hinglish, and Hindi (`hi-IN` / `en-IN`) commands with `cloud` Gemini planning, confirmation for destructive actions, and Task Center tracking.
- **Installed Applications & PC-to-PC Control:** Browse & launch Registry-discovered Windows apps from Mobile or another `MH Assistant` PC (`Computers (PC-to-PC)` tab).

---

## 4. Security & Privacy
- One-time 8-character pairing codes, SHA-256 hashed bearer tokens, immediate device revocation, command allowlisting, explicit approval for risky actions, redacted audit logs, Privacy Black Screen, and visible tray/session status.
- Never bypasses UAC or disables Windows Defender Firewall.

---

## 5. Troubleshooting
- **Remote screen shows lock/sleep:** Unlock Windows; `_active_input_desktop()` automatically re-attaches capture to the active desktop.
- **Voice command not recognizing:** Ensure Microphone permission is granted and Google Speech Services is enabled on Android.
- **Remote Power ON (WoL):** Requires Ethernet + AC power + BIOS WoL + a same-LAN gateway; otherwise use Smart Plug (`AC / WoL ON`) or SwitchBot (`Fingerbot ON`).
