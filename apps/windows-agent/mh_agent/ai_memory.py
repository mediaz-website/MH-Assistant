"""Persistent project, task, and preference memory with secret redaction."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any


_SECRET_PATTERNS = (
    re.compile(r"gsk_[A-Za-z0-9]{16,}"),
    re.compile(r"AIza[A-Za-z0-9_\-]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)(api[_\-]?key|token|password|secret)\s*[:=]\s*\S+"),
)


def redact_secrets(text: str) -> str:
    out = text or ""
    for pat in _SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


def default_memory_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant"
    base.mkdir(parents=True, exist_ok=True)
    return base / "ai_memory.json"


class PersistentAIMemory:
    """Stores task history, project context, and user preferences safely on disk."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_memory_path()
        self._data: dict[str, Any] = {
            "projects": {},
            "tasks": [],
            "preferences": {},
            "workflows": [],
            "checkpoints": {},
        }
        self.load()

    def load(self) -> None:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._data["projects"] = dict(raw.get("projects") or {})
                    self._data["tasks"] = list(raw.get("tasks") or [])[-100:]
                    self._data["preferences"] = dict(raw.get("preferences") or {})
                    self._data["workflows"] = list(raw.get("workflows") or [])[-50:]
                    self._data["checkpoints"] = dict(raw.get("checkpoints") or {})
            except Exception:
                pass

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(self._data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass

    def record_task(
        self,
        goal: str,
        status: str,
        summary: str,
        actions: list[str] | None = None,
    ) -> None:
        self._data["tasks"].append(
            {
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "goal": redact_secrets(goal)[:240],
                "status": status,
                "summary": redact_secrets(summary)[:320],
                "actions": (actions or [])[:10],
            }
        )
        self._data["tasks"] = self._data["tasks"][-100:]
        self.save()

    def remember_project(self, name: str, root_path: str, notes: str = "") -> None:
        key = name.strip().lower()
        if not key:
            return
        self._data["projects"][key] = {
            "name": name.strip(),
            "path": root_path.strip(),
            "notes": redact_secrets(notes)[:400],
            "updated_at": time.strftime("%Y-%m-%d %H:%M"),
        }
        self.save()

    def set_preference(self, key: str, value: str) -> None:
        self._data["preferences"][key.strip()] = redact_secrets(value)[:200]
        self.save()

    def search(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        q_words = [w for w in query.lower().split() if len(w) > 2]
        if not q_words:
            return list(reversed(self._data["tasks"][-limit:]))
        scored: list[tuple[int, dict[str, Any]]] = []
        for t in self._data["tasks"]:
            hay = f"{t.get('goal', '')} {t.get('summary', '')}".lower()
            score = sum(1 for w in q_words if w in hay)
            if score > 0:
                scored.append((score, t))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [x[1] for x in scored[:limit]]

    def record_successful_workflow(self, goal: str, actions: list[str]) -> None:
        if not actions:
            return
        self._data.setdefault("workflows", []).append(
            {
                "ts": time.strftime("%Y-%m-%d %H:%M"),
                "goal": redact_secrets(goal)[:180],
                "steps": actions[:12],
            }
        )
        self._data["workflows"] = self._data["workflows"][-50:]
        self.save()

    def save_checkpoint(self, task_id: str, goal: str, iteration: int, observations: list[dict[str, Any]]) -> None:
        self._data.setdefault("checkpoints", {})[task_id] = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "goal": redact_secrets(goal)[:240],
            "iteration": iteration,
            "observations": observations[-10:],
        }
        self.save()

    def load_checkpoint(self, task_id: str) -> dict[str, Any] | None:
        return self._data.get("checkpoints", {}).get(task_id)

    def clear_checkpoint(self, task_id: str) -> None:
        if task_id in self._data.get("checkpoints", {}):
            del self._data["checkpoints"][task_id]
            self.save()

    def get_context_summary(self, goal: str) -> str:
        parts: list[str] = []
        hits = self.search(goal, limit=3)
        if hits:
            parts.append(
                "Relevant past tasks: "
                + "; ".join(f"[{h['status']}] {h['goal']} -> {h['summary'][:90]}" for h in hits)
            )
        wfs = self._data.get("workflows") or []
        if wfs:
            parts.append(
                "Learned successful workflows: "
                + "; ".join(f"{w['goal'][:60]} => {' -> '.join(w['steps'][:5])}" for w in wfs[-3:])
            )
        if self._data["projects"]:
            projs = list(self._data["projects"].values())[-3:]
            parts.append(
                "Known projects: " + ", ".join(f"{p['name']} ({p['path']})" for p in projs)
            )
        if self._data["preferences"]:
            prefs = ", ".join(f"{k}={v}" for k, v in list(self._data["preferences"].items())[:5])
            parts.append(f"User preferences: {prefs}")
        return "\n".join(parts)

    def clear(self, scope: str = "all") -> None:
        if scope in ("all", "tasks"):
            self._data["tasks"] = []
        if scope in ("all", "projects"):
            self._data["projects"] = {}
        if scope in ("all", "preferences"):
            self._data["preferences"] = {}
        self.save()
