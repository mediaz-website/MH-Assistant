# MH Assistant — Phase 0–5 Master Practical Examination Plan

**Date:** 2026-12-14  
**Starting Git Checkpoint:** `6e2adab` (`APP_VERSION = "2.33"`)  
**Exam Workspace (Isolated):** `C:\Antigravity projects\mh-exam-workspace`  
**Examiner Role:** Independent examiner, test controller, evidence collector, and bug-fixer.

---

## 1. Initial Audit Summary
- **Git Status:** Clean at `6e2adab` (includes Phase 4 `bf1bc9c`, tracker/UI fixes `79256cb` & `2d0d91d`, Phase 5 memory integration `236c68e`, `test_real_desktop_capture.py` fix `5de768d`, OTA fix `064cd57`, and v2.33 build `6e2adab`).
- **Launch Methods Verified:**
  - Desktop UI (`MHDesktopWindow` via `mh_agent.desktop_ui` / `dist\MH-Assistant.exe`)
  - Live Host (`build_live_host_app` + `TestClient` / local bridge on `127.0.0.1:8765`)
- **Known Environment Constraints (Pre-Exam):**
  - Native MS Office & Adobe Creative Cloud apps are NOT installed on this laptop (`OfficePdfAgent` uses pure-Python OOXML/PDF libraries).
  - Playwright Chromium binary (`ms-playwright`) availability will be tested directly in Exam 1.
  - Physical Android/Wear OS hardware & live SMS/Razorpay gateways remain out-of-band/blocked where applicable.

---

## 2. Sequential Exam Order
1. **Exam 1 — Foundation & Individual Feature Exam** (19 test cases across files, apps, terminal, timeout/retry/cancel, browser, DialogGuard, DOCX/XLSX/PPTX/PDF, coding project, live tracker, specialist names, View/Open/Correction, partial status, local memory CRUD/persistence/secrets/isolation, startup/shutdown/security).
   - Fix any defects found, restart/retest through MH Assistant, record in `MH_EXAM_1_FOUNDATION_REPORT.md` & `MH_PRACTICAL_EXAM_DEFECT_LEDGER.md`.
2. **Exam 2 — Integrated Intelligence Exam** (Main Agent coordination, DAG dependencies, parallel execution, research, Word/Excel/PowerPoint/PDF, coding project + tests, saved preferences, live progress, failure recovery, View/Open/Correction, cancellation, missing output handling).
   - Fix any defects found, retest, record in `MH_EXAM_2_INTEGRATION_REPORT.md`.
3. **Exam 3 — Deepest End-to-End Operator Exam** (Complete simulated Indian consumer brand launch project submitted as one unified user objective through MH Assistant).
   - Fix any defects found, retest, record in `MH_EXAM_3_DEEP_OPERATOR_REPORT.md`.
4. **Final Full Regression Suite & Master Report** (`MH_PRACTICAL_EXAM_MASTER_REPORT.md` + updated `MH_CURRENT_PROJECT_AUDIT.md`), without rebuilding the final installer.
