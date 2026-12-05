# Wake-on-LAN (WoL) & Remote Power ON Compatibility Report

**Inspected Host:** HP EliteBook 840 G6 (`hp-PC`, Windows 11 Pro Build 22631)  
**Inspection Date:** 2026-12-05

## 1. Network Adapters Detected

| Adapter | Interface Description | Status | MAC Address | Link Speed | WMI `MSPower_DeviceWakeEnable` |
|---|---|---|---|---|---|
| `Ethernet` | `Intel(R) Ethernet Connection (6) I219-LM` | Disconnected | `00-68-EB-62-1B-61` | `0 bps` | `False` (`PCI\VEN_8086&DEV_15BD...`) |
| `Wi-Fi` | `Intel(R) Wi-Fi 6 AX200 160MHz` | Up | `50-E0-85-59-74-B9` | `650 Mbps` | `False` (`PCI\VEN_8086&DEV_2723...`) |
| `Bluetooth Network Connection` | `Bluetooth Device (Personal Area Network)` | Disconnected | `50-E0-85-59-74-BD` | `3 Mbps` | N/A |
| `VPNBlue-TAP` | `TAP-Windows Adapter V9` | Disconnected | `00-FF-17-BC-66-5E` | `1 Gbps` | N/A |

## 2. Power & Hardware Findings

- **Active Connection:** Wi-Fi (`50-E0-85-59-74-B9`) on `Airtel_megha` (`192.168.1.5`).
- **Battery / AC Status:** On battery (`BatteryStatus = 1`, `70%` remaining).
- **WoL State:** Both `Intel(R) Ethernet Connection (6) I219-LM` and `Intel(R) Wi-Fi 6 AX200 160MHz` currently report `MSPower_DeviceWakeEnable = False`, and `Get-NetAdapterPowerManagement` returned Windows System Error 31 on this driver configuration.

## 3. Honest Capability Classification

- **Shutdown (S5) Wake:** **Not supported** out-of-the-box over Wi-Fi on battery; requires Ethernet (`00-68-EB-62-1B-61`) + AC power + BIOS "Wake on LAN" enabled + Windows Fast Startup disabled.
- **Sleep (S3/Modern Standby) Wake:** **Sleep-only / Conditional** — requires enabling Wake on Magic Packet in Device Manager Power Management and keeping AC power connected.
- **Background Always-On (App Closed / Tray Mode):** **Supported** — `MH-Computer-Assistant.exe --minimized` runs in the Windows System Tray at user sign-in so the phone can connect and operate the laptop anytime it is awake/signed in without manually opening the desktop window.

## 4. Recommended Setup for True Remote Power ON

1. Plug Ethernet cable into the laptop's RJ-45 port (`Intel I219-LM`, MAC `00-68-EB-62-1B-61`) and keep AC power connected.
2. In HP BIOS (`F10` at boot -> Advanced -> Built-In Device Options), enable **Wake On LAN (Boot to Hard Drive)** and disable **Deep Sleep** if present.
3. In Windows Device Manager -> Network adapters -> `Intel(R) Ethernet Connection (6) I219-LM` -> Power Management:
   - Check *Allow this device to wake the computer*
   - Check *Only allow a magic packet to wake the computer*
4. Disable Windows **Fast Startup** (`Control Panel -> Power Options -> Choose what the power buttons do`).
5. Keep an always-on **Home Gateway** (Raspberry Pi, mini-PC, or secondary always-on Windows/Linux host on the same LAN) running `mh-relay` / gateway mode to broadcast the UDP Magic Packet on the LAN when triggered remotely.
