# 01 — Final Architecture
Dual-plane commercial architecture:
- **Control Plane (`services/control-plane/` + `apps/super-admin/`):** FastAPI persistent backend (`ControlPlaneDB` SQLite + Supabase PostgreSQL migration parity `0001`/`0002`), Next.js 15 / React 19 TypeScript dark enterprise Web Panel, 5-tier RAG engine, Training Studio, Ed25519 release signing, Cloudflare R2 release storage, and tenant-scoped Durable Object relay (`services/cloudflare-relay/worker.js`).
- **Execution Plane (`apps/windows-agent/` + `apps/android/`):** Existing `CentralAgenticController`, `MainAgentCoordinator`, 12 specialist agents (incl. `ScreenObserverAgent`), PySide6 desktop UI, Flutter Android app, offline-first `ControlPlaneSyncClient`, and local SQLite memory (never auto-uploaded).
