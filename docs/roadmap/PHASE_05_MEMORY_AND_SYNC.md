# Phase 05 — Memory, Learning & Personalization

**Status:** `Done` (Code & Automated Tests)  
**Modules:**
- [memory_engine.py](file:///c:/Antigravity%20projects/mh-computer-assistant/apps/windows-agent/mh_agent/memory_engine.py)
- [ai_memory.py](file:///c:/Antigravity%20projects/mh-computer-assistant/apps/windows-agent/mh_agent/ai_memory.py) (preserved & reused `redact_secrets`)
- [test_phase5_memory_and_sync.py](file:///c:/Antigravity%20projects/mh-computer-assistant/tests/unit/test_phase5_memory_and_sync.py)

---

## Implemented Architecture

1. **Dedicated Local SQLite Database (`default_memory_db_path`):** `%LOCALAPPDATA%\MH-Assistant\memory\mh_memory.db` — fast, lightweight, zero external DB server.
2. **6 Memory Categories:** `user_preferences`, `working_style`, `approved_workflows`, `task_history`, `project_context`, `errors_and_fixes`.
3. **Credential Exclusion:** `_contains_sensitive_secret` + `redact_secrets` block passwords, API keys, tokens, and OTPs from general learning memory.
4. **Daily Background Learning (`run_daily_learning_cycle`):** Promotes repeated **completed + verified** tasks into versioned workflows with `version`, `last_used_at`, `success_count`, `failure_count`, `success_rate`, `app_dependency`, and `verification_rule`; never promotes failed/unverified tasks.
5. **User Controls & Local-Only Mode:** `inspect_memory`, `edit_entry`, `delete_entry`, `export_memory`, `set_enabled`, and `set_local_only_mode`.
6. **Encrypted Multi-Device Sync:** Requires `account_password` + `otp_code` + `source_confirmed` + `destination_confirmed` + non-revoked registered device; uses PBKDF2-HMAC-SHA256 + HMAC-SHA256 integrity verification, conflict-preserving merge (no silent overwrite), `revoke_device`, and `list_transfer_history`.
