# Performance & Profiling Report (Phase 10)

Measured on **2026-12-04** on the primary host laptop (**HP EliteBook 840 G6**, Windows 11 Pro Build 22631, Python 3.12.10).

| Metric | Blueprint Target | Measured Result | Status |
|---|---|---|---|
| **Agent Core Idle Memory (RSS)** | < 150–250 MB | **32.61 MB** | Pass |
| **Agent Core Idle CPU** | < 2–3% avg | **0.00%** (0.5s idle window) | Pass |
| **Basic Local Command (`system_status`, 100 runs)** | p95 < 1,000 ms | **p50 = 112.01 ms / p95 = 118.26 ms** | Pass |
| **Python Automated Test Suite** | All tests pass | **19 passed** (`pytest -v`) | Pass |
| **Android `flutter analyze` & `flutter test`** | 0 issues / all pass | **0 issues / 2 passed** | Pass |

## Pending Physical Hardware Checks
- 10-minute full PySide6 tray UI memory/CPU soak test.
- Second Windows PC clean install/upgrade/uninstall verification.
- Real Android phone rotation, background/foreground, and low-battery soak test.
