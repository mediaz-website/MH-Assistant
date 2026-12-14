# MH Assistant — Exam 1: Foundation & Individual Feature Report

**Date:** 2026-12-14  
**Starting Checkpoint:** `6e2adab` (`APP_VERSION = "2.33"`)  
**Workspace:** `C:\Antigravity projects\mh-exam-workspace\exam1`  
**First-Attempt Score:** `11 / 19` passed (`58 / 100` — 6 real defects + 2 runner script mismatches caught)  
**Final Score After Fixes:** `19 / 19` passed (`100 / 100`)

---

## 1. Real Defects Discovered & Fixed During Exam 1
1. **`DEFECT-01` (`multi_agent.py`):** `FilesDocumentsAgent` lacked `file_read`/`file_write` and `CodingAgent` lacked `create_folder`/`file_list` in `SPECIALIST_PROFILES`. Fixed by adding the missing file/folder tools to their `allowed_tools`.
2. **`DEFECT-02` (`computer_operator.py`):** `register_phase3_skills` registered `inspect_pdf` and `run_python_tests`, missing `read_pdf` and `run_project_tests` skill aliases expected by `OfficePdfAgent`/`CodingAgent` workflows. Added both aliases.
3. **`DEFECT-03` (`computer_operator.py`):** `DialogGuard.inspect_text()` returned `action="continue"` for unrecognized non-empty popups/dialogs. Fixed to return `DialogDecision(detected=True, kind="unknown_dialog", action="ask_user", ...)` so unknown popups never auto-continue.
4. **`DEFECT-04` (`command_router.py`):** `_handle_web_fetch()` used `urllib.request.urlopen()` without `certifi` CA bundle on Windows Python 3.12, failing HTTPS fetches with `CERTIFICATE_VERIFY_FAILED`. Fixed to use `ssl.create_default_context(cafile=certifi.where())`.
5. **`DEFECT-05` (`task_lifecycle.py`):** `CorrectionEngine.apply_correction()` used `orig_path.rename(candidate)`, raising `WinError 183` on Windows if the target filename already existed. Fixed to back up `candidate` into `.mh_backups` and call `orig_path.replace(candidate)`.

---

## 2. Task-by-Task Exam 1 Results (Final Post-Fix Run)

| # | Test Case | Task ID | First Attempt | Final Result | Evidence / Notes |
| --- | --- | --- | --- | --- | --- |
| 1 | Create folder + multiple files | `ex1-c1` | FAIL (`DEFECT-01`) | **PASS** | `Completed 3 subtasks across FilesDocumentsAgent.` |
| 2 | Write, read, edit, rename & verify | `ex1-c2` | FAIL (`DEFECT-01` / `DEFECT-05`) | **PASS** | `alpha_v2.txt` + `.mh_backups` verified |
| 3 | Open application (Calculator) | `ex1-c3` | PASS | **PASS** | `pid=8576, verified=True` |
| 4 | App discovery & missing app handling | `ex1-c4` | FAIL (script key) | **PASS** | `Chrome` supported=True; `NonExistentAppXYZ999` not_installed |
| 5 | Safe local terminal (hidden window) | `ex1-c5` | PASS | **PASS** | `EXAM1_TERM_OK` |
| 6 | Task cancellation | `ex1-c6-cancel` | PASS | **PASS** | `status=cancelled` |
| 7 | Browse safe website (`web_fetch`) | `ex1-c7` | FAIL (`DEFECT-04`) | **PASS** | `https://example.com` fetched & verified |
| 8 | DialogGuard safe classification | `ex1-c8` | FAIL (`DEFECT-03`) | **PASS** | `save_prompt` & `unknown_dialog -> ask_user` |
| 9 | Generate DOCX, XLSX, PPTX, PDF | `ex1-c9` | PASS | **PASS** | All 4 files created & verified |
| 10 | Reopen & verify generated docs | `ex1-c10` | FAIL (`DEFECT-02`) | **PASS** | `read_pdf=completed` |
| 11 | Create & run coding project | `ex1-c11` | FAIL (`DEFECT-01` / `DEFECT-02`) | **PASS** | `pytest` passed inside `mini_code` |
| 12 | Live progress tracker states | `ex1-c12` | PASS | **PASS** | Starting, Working, Paused, Failed, Completed verified |
| 13 | Real specialist-agent names/activities | `ex1-c13` | PASS | **PASS** | `TaskManager` events verified |
| 14 | View File, Open Folder & Correction | `ex1-c14` | PASS (after c2) | **PASS** | `dry_run=True` View + `.mh_backups` verified |
| 15 | Partial task status on missing output | `ex1-c15` | PASS | **PASS** | `status=partial` with `missing_file.txt` reported |
| 16 | Memory save/view/edit/delete/restart | `ex1-c16` | PASS | **PASS** | `persisted=True, deleted=True` |
| 17 | Secrets blocked in general memory | `ex1-c17` | PASS | **PASS** | `ValueError` raised on API key |
| 18 | User/customer memory isolation | `ex1-c18` | PASS | **PASS** | `exam_user_1` vs `exam_user_2` isolated |
| 19 | Desktop stability & AccessMode security | `ex1-c19` | FAIL (async call) | **PASS** | `APP_VERSION=2.33`, `AccessMode.OBSERVER` blocked write |
