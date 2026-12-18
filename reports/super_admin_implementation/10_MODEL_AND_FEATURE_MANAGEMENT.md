# 10 — Model & Feature Management
- **Models (`GET/POST /api/admin/models`):** Stores provider metadata, priority, fallback, cost rate, RPM limit, and **masked key only** (`••••1234`) + `encrypted_key_ref`. Plaintext API keys are never stored in DB.
- **Features (`GET/POST /api/admin/features`):** Global & tenant-specific flags, rollout percentage, `feature_type` (`dynamic_config` vs `native_code`), and `min_plan`.
