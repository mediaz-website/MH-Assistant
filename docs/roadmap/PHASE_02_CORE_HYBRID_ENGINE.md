# Phase 02 — Core Hybrid Engine

**Status:** `Done` (Code & Automated Tests)  
**Modules:**
- [planner.py](file:///c:/Antigravity%20projects/mh-computer-assistant/packages/action-protocol/mh_protocol/planner.py)
- [hybrid_engine.py](file:///c:/Antigravity%20projects/mh-computer-assistant/apps/windows-agent/mh_agent/hybrid_engine.py)
- [test_phase2_hybrid_engine.py](file:///c:/Antigravity%20projects/mh-computer-assistant/tests/unit/test_phase2_hybrid_engine.py)

---

## Implemented Architecture

1. **Central Smart Command Router (`SmartCommandRouter`):**
   - Classifies commands into `direct_local` (0 AI calls), `ai_plan`, or `clarify` using deterministic matching + confidence thresholds (`local_threshold`, `clarify_threshold`).
2. **Local Action Engine (`LocalActionEngine` + `SkillRegistry`):**
   - Unified async action interface over `CommandRouter` (allowlisted Windows APIs, files, apps, PowerShell/CMD/Python) plus reusable skills (e.g., `pc_health_snapshot`).
3. **Structured AI Plan Schema (`ExecutionPlan` & `PlannedStep`):**
   - Extended backward-compatibly with `dependencies`, `tools`, `expected_result`, `verification_method`, `can_parallel`, `confidence`, `risk_level`, and `clarification_question`.
4. **MH API Primary + Provider Abstraction (`AIProvider`, `MHAPIProvider`):**
   - Primary `MHAPIProvider` (`MH_API_URL`, `MH_API_KEY`) with ordered `fallback_providers` support.
5. **API Usage Tracking, Caching & Limits (`APIUsageTracker`):**
   - Tracks `api_calls`, `cache_hits`, `local_hits`, `fallback_calls`, enforces `max_requests_per_session`, and caches plans with TTL (`cache_ttl_sec`).
6. **Execution Queue, States, Timeout, Retry, Cancel, Resume & DAG Parallelism (`HybridExecutionEngine`):**
   - States: `queued`, `routing`, `running`, `waiting_clarification`, `paused`, `completed`, `failed`, `cancelled`.
   - Independent safe steps (`can_parallel=True` + `L0_READ_ONLY`/`L1_SAFE_LOCAL`) run concurrently via `asyncio.gather`; dependent steps wait for `dependencies`.
   - Failed tasks preserve `completed_steps` checkpoints so `resume(task_id)` continues without re-running completed steps.
