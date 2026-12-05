# Hardware Baseline (Phase 0)

Recorded on: **2026-12-04**

## Primary Development & Host Laptop
| Metric | Measured Value |
|---|---|
| **System Model** | HP EliteBook 840 G6 |
| **OS** | Microsoft Windows 11 Pro (Build 22631) |
| **Processor** | 1x x64 Processor (Intel Core i5/i7 8th Gen class) |
| **RAM** | 12,103 MB (~12 GB) |
| **GPU** | Intel(R) UHD Graphics 620 |
| **Disk (C:)** | 228.69 GB used / 26.46 GB free |
| **Python** | 3.12.10 |
| **Node.js** | v24.22.1 |
| **Git** | 2.56.1.windows.1 |

## Target Performance Budgets
- **Idle Agent CPU:** < 2–3% average over 10 minutes
- **Idle Agent Memory:** < 150–250 MB
- **Basic Local Command:** p95 < 1 second
- **Remote Interaction Latency:** 100–250 ms on good network
- **Screen Stream:** Adaptive 10–30 FPS (720p/1080p, downgrades on weak bandwidth)

## Second-PC & Mobile Test Targets
- **Second Windows PC:** Pending confirmation (needed for Phase 9/10 clean-install & pilot tests on a second machine)
- **Android Test Device:** **realme narzo 30 (`RMX2156` / `SCFAO7BM4985DMMF`)** — verified with signed `v1.0.0` APK (`70.8 MB`), camera QR scanner, all 5 tabs, and background/foreground lifecycle.
