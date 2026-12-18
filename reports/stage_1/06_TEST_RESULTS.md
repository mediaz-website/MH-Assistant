# 06 — Stage 1 Test Results

**Command Executed:**
```powershell
.\.venv\Scripts\python.exe -m pytest tests/integration/test_stage1_security_and_control_plane.py tests/integration/test_screen_observer_agent.py tests/integration/test_modular_multi_agent_system.py tests/integration/test_ui_redesign_and_mini_assistant.py tests/integration/test_task_execution_and_ui_redesign.py -v
```
**Result:** **28 passed, 0 failed, 1 warning in 25.11s**

| Test Suite | Passed | Failed |
|---|---:|---:|
| `test_stage1_security_and_control_plane.py` (Auth, AES-GCM, DPAPI, Ed25519 OTA, Rollback, Control Plane RBAC/Isolation, Relay Contract) | 7 | 0 |
| `test_screen_observer_agent.py` | 7 | 0 |
| `test_modular_multi_agent_system.py` | 4 | 0 |
| `test_ui_redesign_and_mini_assistant.py` | 6 | 0 |
| `test_task_execution_and_ui_redesign.py` | 4 | 0 |

## Not Executed Live
- Live Cloudflare Worker WebSocket runtime test against deployed `relay.mediazhub.com` (not deployed during Stage 1).
- Live Supabase PostgreSQL migration + RLS query test (no live Supabase project credentials in repo).
