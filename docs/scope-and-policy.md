# Scope & Command Permission Policy (Phase 0)

## Locked Scope
- **Platforms:** Windows 10/11 desktop agent (Python + PySide6) + Android client (Flutter, Phase 4+).
- **Core Capabilities:** Secure pairing, live remote screen & input, voice command pipeline, allowlisted AI task planner, portable installer & APK.
- **Explicit Exclusions:** No UAC/lock-screen bypass, no silent background mic/screen capture without indicator, no custom video codec in Phase 1–3.

## Command Risk Classification (`L0`–`L3`)
| Level | Description | Examples | Execution Rule |
|---|---|---|---|
| **L0** | Read-only | `system_status`, `list_windows`, `task_status` | Allowed after session authorization |
| **L1** | Reversible | `launch_app`, `focus_window`, `set_volume` | Executed via allowlisted local handlers |
| **L2** | File changes | `file_list`, `file_rename`, `file_move`, `file_delete` | Show target & preview; confirm destructive changes |
| **L3** | External / irreversible | `send_email`, `publish`, `admin_change` | Explicit per-action user approval required |

## Data Retention
- Pairing credentials: stored in OS secure storage until revoked.
- Audit logs: local structured JSONL, secrets/tokens redacted, configurable retention.
