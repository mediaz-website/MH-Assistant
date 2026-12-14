# MH Assistant — Practical Examination Defect Ledger (Exams 1–3)

**Date:** 2026-12-14  
**Baseline Commit:** `6e2adab` (`APP_VERSION = "2.33"`)

| Defect ID | Exam / Case | Severity | Reproducibility | Affected Module(s) | Root Cause | Fix Description | Fix Commit | Retest Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **DEFECT-01** | Exam 1 / Cases 1, 2, 11 | **High** | Always | `apps/windows-agent/mh_agent/multi_agent.py` | `FilesDocumentsAgent` lacked `file_read`/`file_write` and `CodingAgent` lacked `create_folder`/`file_list` in `SPECIALIST_PROFILES` | Added missing file/folder tools to `allowed_tools` | `37cfb4b` | **PASS** |
| **DEFECT-02** | Exam 1 / Cases 10, 11 | **Medium** | Always | `apps/windows-agent/mh_agent/computer_operator.py` | `register_phase3_skills` registered `inspect_pdf` and `run_python_tests` without `read_pdf` and `run_project_tests` aliases | Registered `read_pdf` and `run_project_tests` aliases in `register_phase3_skills` | `37cfb4b` | **PASS** |
| **DEFECT-03** | Exam 1 / Case 8 | **High** | Always | `apps/windows-agent/mh_agent/computer_operator.py` | `DialogGuard.inspect_text()` returned `action="continue"` for unrecognized non-empty dialogs/popups | Updated `inspect_text()` to return `DialogDecision(detected=True, kind="unknown_dialog", action="ask_user")` | `37cfb4b` | **PASS** |
| **DEFECT-04** | Exam 1 / Case 7 | **High** | Always on Windows Python 3.12 | `apps/windows-agent/mh_agent/command_router.py` | `_handle_web_fetch()` called `urllib.request.urlopen()` without `certifi` CA bundle, failing HTTPS with `CERTIFICATE_VERIFY_FAILED` | Added `ssl.create_default_context(cafile=certifi.where())` in `_handle_web_fetch()` | `37cfb4b` | **PASS** |
| **DEFECT-05** | Exam 1 / Case 2 | **Medium** | Always on Windows when target exists | `apps/windows-agent/mh_agent/task_lifecycle.py` | `CorrectionEngine.apply_correction()` used `orig_path.rename(candidate)`, raising `WinError 183` if target file existed | Backed up existing `candidate` to `.mh_backups` and used `orig_path.replace(candidate)` | `37cfb4b` | **PASS** |
| **DEFECT-06** | Exam 3 / `cap1` | **High** | Always | `apps/windows-agent/mh_agent/multi_agent.py` | `ComputerOperatorAgent` lacked `run_skill` in `allowed_tools`, blocking `check_app_capability` | Added `"run_skill"` to `ComputerOperatorAgent.allowed_tools` | Pending final commit | **PASS** |

---

## Remaining External / Environment Limitations (Honest Status)
- **Native MS Office & Adobe Creative Cloud Automation:** MS Office is not installed on this laptop (pure-Python `.docx`/`.xlsx`/`.pptx`/`.pdf` verified). Adobe Premiere Pro / After Effects / Media Encoder are installed, but headless/GUI timeline rendering was not executed (`BLOCKED` / `Not Tested` in headless exam).
- **Playwright Browser DOM Binary:** `ms-playwright` Chromium binary is not installed; live HTTP/HTTPS web research was verified via `web_fetch` (`certifi` fixed).
- **Physical Android / Wear OS Hardware & Live SMS/Razorpay:** Out-of-band for local desktop exam (`BLOCKED` on hardware/live merchant webhooks).
