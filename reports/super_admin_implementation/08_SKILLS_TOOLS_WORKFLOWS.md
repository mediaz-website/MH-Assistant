# 08 — Skills, Tools & Workflows
- APIs: `POST /api/admin/skills`, `POST /api/admin/tools`, `POST /api/admin/workflows`.
- **Allowlist Security:** Non-allowlisted tools rejected (`400`).
- **No Arbitrary Code Execution:** Workflows only allow structured node types (`start`, `agent`, `tool`, `condition`, `approval`, `parallel`, `wait_retry`, `verification`, `recovery`, `end`); any node containing `python_code`, `exec`, or `shell_script` is rejected (`400`).
