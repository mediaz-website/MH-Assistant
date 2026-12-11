# MH Assistant — PC Operator Capabilities & Known Limitations

## 1. Supported Apps & Workflows
- **Desktop Apps**: Launch, focus, switch, and close Windows applications (`launch_app`, `focus_window`, `close_app`, `list_windows`).
- **Windows UI Automation & Local OCR**: Inspect foreground UI controls (`UIAutomationClient`), invoke accessible buttons/menus, and extract on-screen text locally via `Windows.Media.Ocr` (`ocr_engine.py`).
- **Files, Folders & Photo Organization**: Search, create, read, rename, move, copy, and run `image_resize_and_organize` to resize photos into client folders with output verification.
- **Browser & Web Research**: Playwright-based Chrome/Edge automation (`browser_open`, `browser_automate`, `web_fetch`) + `browser_research_save` for saving verified markdown summaries and source links.
- **Spreadsheets & Reports**: `spreadsheet_cleanup_report` for CSV/XLSX whitespace cleanup, deduplication, and markdown summary reports.
- **Creative Apps Safety**: `creative_project_workflow` creates timestamped project backups (`_mh_backups`) before edits and verifies exported output files for Photoshop, Premiere Pro, and After Effects.
- **Terminal, Coding & MCP**: Constrained PowerShell/CMD (`run_terminal`), Python/test execution, and MCP JSON-RPC 2.0 server (`mcp_server.py`).

## 2. Security, Access Modes & Human Handoff
- **6 Owner Access Modes**: `OBSERVER`, `BASIC`, `STANDARD`, `ADVANCED`, `FULL_OWNER`, `REMOTE_CONTROL`.
- **Risk-Gated Approvals**: High-risk actions (permanent delete, elevated/admin changes, sensitive writes) require explicit owner/voice approval (`ApprovalManager`, 90s timeout).
- **OTP / CAPTCHA / MFA Handoff**: Browser workflows automatically detect CAPTCHA, OTP, and 2FA prompts (`detect_user_handoff`) and pause (`waiting_handoff`) for user completion without bypassing security gates.
- **Persistence & Audit**: SQLite database (`pc_operator.db`) + redacted JSONL audit logs (`audit_log.py`) + task checkpoints (`ai_memory.py`).

## 3. Known Limitations
- Apps that do not expose Windows UI Automation trees fall back to screenshot vision / OCR / coordinate input, which can be affected by DPI scaling or sudden UI layout changes.
- `.xlsx` spreadsheet cleanup requires `openpyxl`; `.csv` works with Python's built-in `csv` module.
- CAPTCHA, OTP, MFA, payments, and UAC prompts are never bypassed and always require owner handoff.
- Remote mobile voice/control depends on active Relay/LAN connectivity; if network drops, running agent tasks pause safely at the latest checkpoint.
