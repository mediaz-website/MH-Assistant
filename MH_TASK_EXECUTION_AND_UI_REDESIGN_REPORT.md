# MH Assistant — Task Execution Fix + ChatGPT-Style UI Redesign Report

**Date:** 2026-12-14  
**Base Commit:** `1984867` (`APP_VERSION = "2.34"`)  
**Installer Rebuild:** Not performed (per instructions)

---

## 1. Root Cause of the Two-Step Planning & False-Completion Bug
- **Root Cause (`apps/windows-agent/mh_agent/multi_agent.py`):**
  - `MainAgentCoordinator.decompose_goal()` split `"Create a folder and 3 files, write relevant content, read all files and verify them"` into clauses, but `"3 files"`, `"write relevant content"`, and `"read all files"` matched no parser branch and were silently dropped. Meanwhile `"verify them"` / fallback left only `create_folder()` + `system_status()`, and `coordinate()` marked the task `completed`/`verified` without verifying the requested deliverables.
- **Fix Implemented:**
  - Updated `MainAgentCoordinator.decompose_goal()` to parse multi-file counts (`\d+ files`, word numbers `one..five`, `ek..paanch`), content-writing clauses (`write`/`content`/`likho`), file-reading clauses (`read`/`padho`), and QA verification clauses, generating all 8 dependency-ordered subtasks (`create_folder` → 3 × `FilesDocumentsAgent:file_write` → 3 × `QAAgent:file_read` → `QAAgent:file_list`) and never emitting `system_status()` unless explicitly requested.
  - Added deliverable verification (`verify_task_completion`) inside `MainAgentCoordinator.coordinate()` so any missing folder or file results in `status="partial"`, `verified=False` instead of `completed`.

---

## 2. Files Changed
- `apps/windows-agent/mh_agent/multi_agent.py` — Full multi-file/content/read/verify decomposition + `verify_task_completion` deliverable gate in `coordinate()`.
- `apps/windows-agent/mh_agent/persistence.py` — Added `chat_task_details` table & index `(chat_id, user_id, started_at)` in existing `pc_operator.db` (`OperatorDatabase`) with `upsert_chat_task_detail()`, `list_chat_task_details()`, and `get_chat_task_detail()`.
- `apps/windows-agent/mh_agent/chat_widget.py` — Renamed `"📋 Plan & Logs"` to `"📋 Task Details"`, made `_TaskTrackerCard` default collapsed (`▸ Task Details` / `▾ Task Details`) with bold command title, timestamps, per-agent subtasks, outputs/verification, errors, `load_task_detail_record()`, and clear `"🎤"` microphone composer icon (`Start / Stop Voice Input`).
- `apps/windows-agent/mh_agent/desktop_ui.py` — ChatGPT-style layout: fresh AI Operator + new chat on launch, collapsible `left_sidebar` (Recent Chats + single `☰ Menu ▾` for all pages/tools, hidden by default), left-side resizable `ai_operator_panel` inside `QSplitter` (hidden by default), top-bar `☰ Chats & Menu` / `🤖 Operator` / `＋ New Chat` toggles, and live `chat_task_details` DB persistence & reload on chat switch.
- `tests/integration/test_task_execution_and_ui_redesign.py` — Mandatory acceptance tests for 3-file execution, partial gate, DB persistence/isolation across restart, and ChatGPT-style UI/Task Details.

---

## 3. Verification & Test Results (Observed)
- **Targeted Acceptance + Phase 4 Suite** (`pytest tests/integration/test_task_execution_and_ui_redesign.py tests/integration/test_phase4_chat_progress_fix.py tests/integration/test_phase4_multi_agent_e2e.py -v`):
  - **`9 passed, 1 warning in 19.27s`** (verified 8-subtask 3-file execution + read + verify, `0` `system_status` calls, `partial` when `file_3.txt` missing, `OperatorDatabase` restart persistence & user isolation, fresh launch on AI Operator with new chat, hidden-by-default sidebar & left-side resizable operator panel, Hide/Show toggles, `📋 Task Details` rename, `🎤` mic icon, and default-collapsed Task Details dropdown).
- **Full Regression Suite** (`pytest -q`):
  - **`93 passed, 1 failed, 1 warning in 79.48s`**
  - The 1 failure is `test_real_desktop_capture.py::test_real_mss_and_imagegrab_capture_active_desktop` at `ImageGrab.grab(all_screens=False)` (`OSError: screen grab failed` when Windows display locks/transitions; `MssCaptureBackend.grab_monitor(1)` passed).

### Remaining Limitations
- `dist\MH-Assistant.exe` / `MH-Assistant-Setup.exe` (`v2.34`) has not been rebuilt yet to include these latest UI/execution commits (per instructions: "Do not rebuild installer yet").
