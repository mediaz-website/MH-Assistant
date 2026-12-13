# Phase 04 — AI Intelligence & Multi-Agent System

**Status:** `Done` (Code & Automated Tests)  
**Modules:**
- [multi_agent.py](file:///c:/Antigravity%20projects/mh-computer-assistant/apps/windows-agent/mh_agent/multi_agent.py)
- [test_phase4_multi_agent.py](file:///c:/Antigravity%20projects/mh-computer-assistant/tests/unit/test_phase4_multi_agent.py)

---

## Implemented Architecture

1. **Single User-Facing Coordinator (`MainAgentCoordinator`):** Accepts `ObjectiveBrief` (`goal`, `context`, `constraints`, `deadline_sec`, `expected_output`) and coordinates `SubtaskSpec` execution.
2. **6 Specialist Agents (`SPECIALIST_PROFILES`):** `ComputerOperatorAgent`, `BrowserResearchAgent`, `CodingAgent`, `DataExcelAgent`, `FilesDocumentsAgent`, `MediaAgent` — each with strict `scope`, `allowed_tools`, and standardized `HandoffResult`.
3. **Conflict-Free Parallel Execution:** Independent subtasks run concurrently while `_has_resource_conflict()` prevents two specialists from mutating the same `resource_keys` simultaneously.
4. **Safety & Resource Controls:** Enforces `max_loops`, `token_budget`, `deadline_sec`, tool-scope enforcement (`rejected_tool`), and low-confidence clarification.
5. **Commercial Entitlement Separation (`EntitlementTier`):** `free_trial` (single-agent), `paid` (up to 2 parallel), `pro` (up to 6 parallel specialist agents).
