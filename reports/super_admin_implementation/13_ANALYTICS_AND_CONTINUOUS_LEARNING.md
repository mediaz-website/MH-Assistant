# 13 — Analytics & Continuous Learning
- **Telemetry:** `POST /api/client/telemetry` stores real `tokens_used`, `cost_usd`, `duration_ms`, and `success` in `usage_records`.
- **Overview (`GET /api/admin/overview`):** Computes live SQL aggregates (zero fake stats).
- **Learning Proposals (`POST /api/admin/learning/proposals`):** Created in `pending_review` state only; never auto-promoted without evaluation & admin approval.
