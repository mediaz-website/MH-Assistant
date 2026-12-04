# MH Computer Assistant — Quick Start Guide (v1.0.0)

## 1. Windows Agent Setup
1. Ensure Python 3.12+ is installed on Windows 10/11.
2. Run `Windows\Install-MH-Agent.ps1` from PowerShell to set up the virtual environment and default config template (each PC generates its own identity; never copy pairing credentials between PCs).
3. Start the tray app (`mh_agent.tray_app`) or relay (`mh_relay.server`).

## 2. Android App Installation
1. Copy `Android\MH-Computer-Assistant-debug.apk` to your Android phone.
2. Allow install from your chosen source when prompted.
3. Open **MH Assistant**, tap **Pair PC**, and scan/paste the one-time pairing code from the Windows agent.

## 3. Troubleshooting
- **Cannot connect**: Verify both devices can reach the relay URL and the device token has not been revoked or expired.
- **Permission prompts**: Microphone permission is only requested when you tap Push-to-Talk in Voice Assistant.
- **Uninstall**: Run `Windows\Uninstall-MH-Agent.ps1` on Windows and uninstall **MH Assistant** on Android.
