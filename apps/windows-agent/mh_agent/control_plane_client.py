"""Windows Desktop Control Plane Sync Adapter (offline-first, Ed25519 verified).

Connects existing AgentRegistry/MainAgentCoordinator to remotely published
signed intelligence bundles without requiring code rebuilds. Preserves full
local execution when offline and retains last-known-good bundle for rollback.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx

from .security_signing import IntelligenceBundleManager


class ControlPlaneSyncClient:
    """Authenticates to Control Plane, pulls signed bundles, caches offline & applies safely."""

    def __init__(
        self,
        *,
        base_url: str,
        device_token: str,
        cache_dir: Path,
        public_key_pem: bytes | None = None,
        app_version: str = "2.35",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.device_token = device_token
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_file = self.cache_dir / "last_sync.json"
        self.app_version = app_version
        self.bundle_mgr = (
            IntelligenceBundleManager(self.cache_dir / "bundles", public_key_pem)
            if public_key_pem
            else None
        )

    def load_cached_sync(self) -> dict[str, Any] | None:
        if not self.cache_file.exists():
            return None
        try:
            data = json.loads(self.cache_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def sync_now(self, *, agent_registry: Any = None, timeout_sec: float = 6.0) -> dict[str, Any]:
        """Pull latest authorized config from Control Plane; fall back cleanly when offline."""
        headers = {"Authorization": f"Bearer {self.device_token}"}
        try:
            with httpx.Client(timeout=timeout_sec) as client:
                resp = client.get(f"{self.base_url}/api/client/sync", headers=headers)
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            cached = self.load_cached_sync()
            return {
                "ok": False,
                "mode": "offline_cache" if cached else "local_default",
                "error": str(exc),
                "data": cached,
            }

        # Verify signed release bundle before applying if present and public key configured
        rel = data.get("active_release")
        if rel and self.bundle_mgr is not None:
            payload = rel.get("payload_json")
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except Exception:
                    payload = {}
            bundle = {
                "package_version": rel.get("version", "0.0.0"),
                "min_app_version": rel.get("min_app_version", "2.0.0"),
                "payload": payload if isinstance(payload, dict) else {},
                "payload_sha256": rel.get("sha256", ""),
                "signature": rel.get("signature", ""),
                "signature_alg": "Ed25519",
            }
            act = self.bundle_mgr.activate_bundle(bundle, current_app_version=self.app_version)
            if not act.ok:
                return {"ok": False, "mode": "signature_rejected", "error": act.error, "rolled_back": act.rolled_back}

        # Cache last-known-good sync for offline execution
        self.cache_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

        # Safely apply ONLY published agent training configs & availability (never arbitrary code)
        applied_agents: list[str] = []
        if agent_registry is not None and hasattr(agent_registry, "get"):
            for ag_cfg in data.get("agents") or []:
                aid = str(ag_cfg.get("agent_id") or "")
                ag = agent_registry.get(aid)
                if ag is None:
                    continue
                if "enabled" in ag_cfg:
                    ag.availability = bool(ag_cfg["enabled"])
                instr = str(ag_cfg.get("system_instructions") or "").strip()
                if instr:
                    ag.role_instructions = instr
                ver = str(ag_cfg.get("current_version") or "").strip()
                if ver:
                    ag.version = ver
                if isinstance(ag_cfg.get("training_examples"), list):
                    setattr(ag, "training_examples", list(ag_cfg["training_examples"]))
                if ag_cfg.get("kb_ids_json"):
                    try:
                        setattr(ag, "assigned_kb_ids", json.loads(ag_cfg["kb_ids_json"]))
                    except Exception:
                        pass
                if ag_cfg.get("config_json"):
                    try:
                        parsed_cfg = json.loads(ag_cfg["config_json"]) if isinstance(ag_cfg["config_json"], str) else ag_cfg["config_json"]
                        if isinstance(parsed_cfg, dict):
                            setattr(ag, "research_config", parsed_cfg)
                    except Exception:
                        pass
                if isinstance(ag_cfg.get("skills"), list):
                    setattr(ag, "configured_skills", list(ag_cfg["skills"]))
                applied_agents.append(aid)

        return {"ok": True, "mode": "synced", "applied_agents": applied_agents, "data": data}
