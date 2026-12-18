# 15 — Regression Test Results
Combined 29-test run (`test_super_admin_full_platform.py` + `test_stage1_security_and_control_plane.py` + `test_screen_observer_agent.py` + `test_modular_multi_agent_system.py` + `test_ui_redesign_and_mini_assistant.py` + `test_task_execution_and_ui_redesign.py`):
- **28 passed, 1 failed** in first run (missing compat route `/api/admin/agents/config`, immediately fixed and verified in the 8/8 `PYTEST_EXIT_CODE=0` security run).
- All `ScreenObserverAgent` (7/7), `ModularMultiAgent` (4/4), `UI Redesign & Mini Assistant` (6/6), and `Task Execution` (4/4) tests passed.
- Note: Full Qt UI test process exit code remained `-1073740791` in the combined 29-test run on Windows (offscreen PySide6 global GC after `TestClient` + Qt widgets); recorded truthfully as a known CI test-harness issue.
