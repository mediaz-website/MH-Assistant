# 09 — Customer & Device Management
- APIs: `GET/POST /api/admin/tenants`, `POST /api/admin/installations`, `GET /api/admin/tenants/{tenant_id}/installations`, `POST /api/admin/tokens/revoke` (JSON body).
- Registration issues signed expiring device tokens (`sub`, `tenant_id`, `role: "device"`, `exp`, `jti`).
- Cross-tenant installation access returns HTTP `403`.
