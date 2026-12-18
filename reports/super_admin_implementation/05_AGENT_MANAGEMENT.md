# 05 — Agent Management
All 13 existing AI components (`AgenticAIManager` + 12 specialists incl. `ScreenObserverAgent`) are seeded idempotently into `agent_definitions` and `agent_versions` (`1.0.0`, `published`).
- APIs: `GET /api/admin/agents`, `POST /api/admin/agents`, `PATCH /api/admin/agents/{id}/toggle`, `POST /api/admin/agents/{id}/clone`, `POST /api/admin/agents/{id}/versions`, `POST /api/admin/agents/{id}/versions/{v}/publish`, `POST /api/admin/agents/{id}/rollback`, plus backward-compatible `POST /api/admin/agents/config`.
- Verified via `test_full_super_admin_control_plane_e2e`.
