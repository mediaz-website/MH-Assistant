# 12 — Windows & Android Integration
- **Windows:** `apps/windows-agent/mh_agent/control_plane_client.py` (`ControlPlaneSyncClient`) pulls `/api/client/sync`, verifies Ed25519 signed bundles, caches `last_sync.json` offline, falls back cleanly when unreachable, and toggles `AgentRegistry` availability safely.
- **Qt Shutdown Fix:** `MHDesktopWindow.shutdown()` now stops child `QTimer`s inside top-level `self.mini_assistant`.
- **Android:** Existing Flutter app remains compatible; live relay cutover to `/ws/{tenant_id}/{peer_id}` with Control Plane device tokens is documented as pending deployment step.
