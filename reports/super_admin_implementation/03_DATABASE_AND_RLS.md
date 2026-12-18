# 03 — Database & RLS
- **Local/Staging Persistence:** `services/control-plane/db.py` (`ControlPlaneDB` SQLite) — survives restarts (`test_full_super_admin_control_plane_e2e` verified).
- **Supabase PostgreSQL Migrations:**
  - `services/control-plane/migrations/0001_stage1_control_plane.sql` (hardened: `UNIQUE NULLS NOT DISTINCT` on `feature_flags`, tightened `agent_defs_read` and `audit_logs_insert` policies) + `0001_stage1_rollback.sql`.
  - `services/control-plane/migrations/0002_super_admin_full.sql` (`admin_sessions`, `agent_instructions`, `agent_training_examples`, `evaluation_datasets`, `training_runs`, `skills`, `tools`, `workflows`, `knowledge_bases`, `knowledge_documents`, `knowledge_chunks` with `vector(1536)`, `model_providers`, `usage_records`, `learning_proposals`, `notifications` + RLS) + `0002_super_admin_rollback.sql`.
- **Status:** Local SQLite verified; live Supabase PostgreSQL NOT deployed/verified.
