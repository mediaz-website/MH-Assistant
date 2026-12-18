"""Multi-Model AI Intelligence Router: Capability registry, complexity routing, fallback & cost tracking."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ModelSpec:
    provider: str  # openai | gemini | anthropic | groq | openrouter | ollama
    model_id: str
    tier: str  # lightweight | balanced | reasoning
    supports_tools: bool = True
    cost_per_1k_tokens_usd: float = 0.0
    max_context_tokens: int = 32000
    supports_vision: bool = False
    supports_coding: bool = True
    speed_score: int = 8  # 1..10


MODEL_REGISTRY: tuple[ModelSpec, ...] = (
    ModelSpec("groq", "llama-3.1-8b-instant", "lightweight", True, 0.0001, 32000, False, True, 10),
    ModelSpec("gemini", "gemini-2.0-flash", "lightweight", True, 0.00015, 1000000, True, True, 9),
    ModelSpec("openai", "gpt-4o-mini", "lightweight", True, 0.0003, 128000, True, True, 9),
    ModelSpec("anthropic", "claude-3-5-haiku-latest", "balanced", True, 0.0008, 200000, True, True, 8),
    ModelSpec("groq", "llama-3.3-70b-versatile", "balanced", True, 0.0006, 128000, False, True, 8),
    ModelSpec("groq", "deepseek-r1-distill-llama-70b", "reasoning", True, 0.0008, 128000, False, True, 8),
    ModelSpec("openai", "gpt-4o", "reasoning", True, 0.005, 128000, True, True, 7),
    ModelSpec("gemini", "gemini-2.5-pro", "reasoning", True, 0.0035, 1000000, True, True, 7),
    ModelSpec("anthropic", "claude-3-5-sonnet-latest", "reasoning", True, 0.006, 200000, True, True, 7),
    ModelSpec("ollama", "llama3.2", "lightweight", False, 0.0, 16000, False, True, 6),
)


class MultiModelRouter:
    """Selects optimal AI model by task complexity, handles fallbacks, rate-limits & tracks token/cost usage."""

    def __init__(self, db: Any = None, *, allowed_providers: set[str] | None = None) -> None:
        self.db = db
        self.allowed_providers = {p.lower() for p in allowed_providers} if allowed_providers else None
        self._rate_limited_until: dict[str, float] = {}
        self._provider_failures: dict[str, int] = {}
        self.usage_log: list[dict[str, Any]] = []

    @staticmethod
    def classify_task_complexity(goal: str) -> str:
        low = (goal or "").lower()
        word_count = len(low.split())
        if any(
            k in low
            for k in (
                "architect", "debug", "refactor", "research", "analyze", "compare",
                "multi-step", "recovery", "security", "audit", "database", "script",
            )
        ) or word_count > 35:
            return "reasoning"
        if any(k in low for k in ("create", "report", "excel", "word", "pdf", "email")) or word_count > 12:
            return "balanced"
        return "lightweight"

    def available_providers(self) -> list[str]:
        now = time.time()
        avail: list[str] = []
        env_map = {
            "openai": ("OPENAI_API_KEY",),
            "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
            "anthropic": ("ANTHROPIC_API_KEY",),
            "groq": ("GROQ_API_KEY",),
            "openrouter": ("OPENROUTER_API_KEY",),
        }
        for prov, keys in env_map.items():
            if self.allowed_providers is not None and prov not in self.allowed_providers:
                continue
            if any(str(os.environ.get(k) or "").strip() for k in keys):
                if self._rate_limited_until.get(prov, 0.0) <= now:
                    avail.append(prov)
        return avail

    def provider_health(self) -> dict[str, str]:
        now = time.time()
        avail = set(self.available_providers())
        health: dict[str, str] = {}
        for prov in ("openai", "gemini", "anthropic", "groq", "openrouter", "ollama"):
            if self.allowed_providers is not None and prov not in self.allowed_providers:
                health[prov] = "blocked_by_privacy"
            elif self._rate_limited_until.get(prov, 0.0) > now:
                health[prov] = "rate_limited"
            elif prov in avail:
                health[prov] = "degraded" if self._provider_failures.get(prov, 0) >= 2 else "healthy"
            else:
                health[prov] = "unconfigured"
        return health

    def mark_rate_limited(self, provider: str, cooldown_sec: float = 30.0) -> None:
        self._rate_limited_until[provider] = time.time() + max(1.0, cooldown_sec)

    def select_model(self, goal: str, *, preferred_provider: str | None = None) -> ModelSpec:
        tier = self.classify_task_complexity(goal)
        avail = set(self.available_providers())
        candidates = [m for m in MODEL_REGISTRY if (not avail or m.provider in avail)]
        if preferred_provider:
            pref = [m for m in candidates if m.provider == preferred_provider.lower()]
            if pref:
                candidates = pref
        exact = [m for m in candidates if m.tier == tier]
        if exact:
            return exact[0]
        return candidates[0] if candidates else MODEL_REGISTRY[0]

    def record_usage(
        self,
        *,
        task_id: str,
        spec: ModelSpec,
        prompt_tokens: int,
        completion_tokens: int,
        success: bool,
        latency_ms: float = 0.0,
    ) -> dict[str, Any]:
        total_tok = max(0, prompt_tokens) + max(0, completion_tokens)
        est_cost = round((total_tok / 1000.0) * spec.cost_per_1k_tokens_usd, 6)
        entry = {
            "task_id": task_id,
            "provider": spec.provider,
            "model_id": spec.model_id,
            "tier": spec.tier,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tok,
            "estimated_cost_usd": est_cost,
            "success": success,
            "latency_ms": round(latency_ms, 1),
            "ts": time.time(),
        }
        self.usage_log.append(entry)
        if self.db is not None and hasattr(self.db, "record_model_usage"):
            try:
                self.db.record_model_usage(**entry)
            except Exception:
                pass
        return entry

    async def generate_with_fallback(
        self,
        prompt: str,
        *,
        task_id: str = "adhoc",
        preferred_provider: str | None = None,
    ) -> dict[str, Any]:
        """Try selected model via CloudLLMPlannerProvider with automatic provider fallback."""
        from .ai_planner import CloudLLMPlannerProvider

        spec = self.select_model(prompt, preferred_provider=preferred_provider)
        tier = spec.tier
        avail = set(self.available_providers())
        # Respect privacy allowlist: never silently switch to disallowed providers
        candidates = [
            m
            for m in MODEL_REGISTRY
            if (self.allowed_providers is None or m.provider in self.allowed_providers)
            and (not avail or m.provider in avail)
        ]
        if not candidates:
            candidates = [spec]
        ordered = [spec] + [c for c in candidates if c.model_id != spec.model_id and c.tier == tier] + [
            c for c in candidates if c.model_id != spec.model_id and c.tier != tier
        ]
        for cand in ordered[:3]:
            t0 = time.perf_counter()
            try:
                prov = CloudLLMPlannerProvider(model=cand.model_id, provider_pref=cand.provider)
                raw = await prov.complete_text(prompt) if hasattr(prov, "complete_text") else ""
                if raw:
                    self._provider_failures[cand.provider] = 0
                    self.record_usage(
                        task_id=task_id,
                        spec=cand,
                        prompt_tokens=max(1, len(prompt) // 4),
                        completion_tokens=max(1, len(raw) // 4),
                        success=True,
                        latency_ms=(time.perf_counter() - t0) * 1000,
                    )
                    return {"ok": True, "provider": cand.provider, "model": cand.model_id, "tier": cand.tier, "text": raw}
            except Exception as exc:  # noqa: BLE001
                self._provider_failures[cand.provider] = self._provider_failures.get(cand.provider, 0) + 1
                if "429" in str(exc) or "rate" in str(exc).lower():
                    self.mark_rate_limited(cand.provider)
                self.record_usage(
                    task_id=task_id,
                    spec=cand,
                    prompt_tokens=max(1, len(prompt) // 4),
                    completion_tokens=0,
                    success=False,
                    latency_ms=(time.perf_counter() - t0) * 1000,
                )
        return {"ok": False, "provider": spec.provider, "model": spec.model_id, "tier": spec.tier, "text": ""}
