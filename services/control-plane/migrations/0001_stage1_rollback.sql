-- Rollback for 0001_stage1_control_plane.sql
-- WARNING: Execute only during controlled Stage 1 rollback after exporting data.

BEGIN;

DROP TABLE IF EXISTS audit_logs CASCADE;
DROP TABLE IF EXISTS deployment_jobs CASCADE;
DROP TABLE IF EXISTS releases CASCADE;
DROP TABLE IF EXISTS feature_flags CASCADE;
DROP TABLE IF EXISTS agent_configurations CASCADE;
DROP TABLE IF EXISTS agent_versions CASCADE;
DROP TABLE IF EXISTS agent_definitions CASCADE;
DROP TABLE IF EXISTS device_sessions CASCADE;
DROP TABLE IF EXISTS installations CASCADE;
DROP TABLE IF EXISTS tenants CASCADE;
DROP TABLE IF EXISTS admin_users CASCADE;
DROP TABLE IF EXISTS admin_roles CASCADE;

DROP FUNCTION IF EXISTS public.mh_current_tenant_id();
DROP FUNCTION IF EXISTS public.mh_is_super_admin();

COMMIT;
