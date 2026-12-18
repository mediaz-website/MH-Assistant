# 05 — Client Compatibility (Windows & Android)

- **Windows Desktop:** All existing features (PySide6 Dashboard, Chat, Mini Assistant, 12 specialist agents incl. `ScreenObserverAgent`, SQLite 17 tables, pairing, remote desktop, voice) remain intact and passed regression tests.
- **Offline Safety:** `IntelligenceBundleManager` caches `active_bundle.json` and `previous_bundle.json` locally and rolls back automatically on activation failure.
- **No Remote Code Execution:** Intelligence bundles strictly reject `python_code`, `exec`, `shell_script`, and `eval` fields even when properly signed.
- **Relay Migration Note (Windows & Android):** Once the hardened `worker.js` is deployed to Cloudflare, Windows `live_host.py` and Android `relay_client.dart` must switch from `/ws/{peer_id}` with `paired-*` tokens to `/ws/{tenant_id}/{peer_id}` with signed tokens issued by the Control Plane. Until deployment, existing local/source runtime continues operating normally.
