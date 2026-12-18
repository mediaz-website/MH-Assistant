"""Autonomous Unknown-Task Research Engine: UNDERSTAND -> RESEARCH -> PLAN -> VERIFY."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_INJECTION_PATTERNS = (
    r"(?i)ignore\s+(?:all\s+)?previous\s+instructions",
    r"(?i)system\s+prompt",
    r"(?i)you\s+are\s+now\s+",
    r"(?i)execute\s+shell\s+command",
)


def sanitize_untrusted_text(text: str, *, max_len: int = 4000) -> str:
    """Strip prompt-injection directives from external web/document content."""
    clean = (text or "").strip()
    for pat in _INJECTION_PATTERNS:
        clean = re.sub(pat, "[REDACTED_DIRECTIVE]", clean)
    return clean[:max_len]


@dataclass
class ResearchDossier:
    objective: str
    knowledge_gap_detected: bool
    capability_summary: str = ""
    known_facts: list[str] = field(default_factory=list)
    researched_facts: list[dict[str, str]] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    verified_facts: list[str] = field(default_factory=list)
    recommended_capabilities: list[str] = field(default_factory=list)
    proposed_steps: list[dict[str, Any]] = field(default_factory=list)


class AutonomousResearchEngine:
    """Resolves unfamiliar tasks by checking local KB first, then public docs/APIs, then building a safe plan."""

    def __init__(self, *, kb: Any = None, capability_registry: Any = None) -> None:
        self.kb = kb
        self.capability_registry = capability_registry

    def investigate(self, objective: str, *, allow_web: bool = True) -> ResearchDossier:
        dossier = ResearchDossier(objective=objective, knowledge_gap_detected=False)

        # 1. Check local capabilities (stored in capability_summary, never masquerading as KB facts)
        if self.capability_registry is not None:
            dossier.recommended_capabilities = self.capability_registry.select_tools_for_goal(objective)
            snap = self.capability_registry.discover()
            dossier.capability_summary = (
                f"Local capabilities available: {snap.get('available_count', 0)}/{snap.get('total_count', 0)}"
            )

        # 2. Check Personal Knowledge Base first
        kb_hits = []
        if self.kb is not None and hasattr(self.kb, "search"):
            try:
                kb_hits = self.kb.search(objective, top_k=3)
            except Exception:
                kb_hits = []
        if kb_hits:
            for h in kb_hits:
                dossier.known_facts.append(
                    f"[KB: {h.get('kb_name', 'Personal')}/{h.get('title', 'Doc')}] "
                    f"{sanitize_untrusted_text(str(h.get('snippet') or ''), max_len=240)}"
                )
        else:
            dossier.knowledge_gap_detected = True

        # 3. External public documentation research when KB has no direct answer
        if allow_web and dossier.knowledge_gap_detected:
            ext = self._search_public_docs(objective)
            dossier.researched_facts.extend(ext)

        # 4. Build candidate execution steps
        if dossier.recommended_capabilities:
            for cap in dossier.recommended_capabilities:
                dossier.proposed_steps.append({"capability": cap, "action": f"use_{cap}"})
        elif dossier.researched_facts:
            dossier.proposed_steps.append({"capability": "research_summary", "action": "present_verified_findings"})
        else:
            dossier.assumptions.append("No matching local tool or public documentation found without further user detail.")

        return dossier

    @staticmethod
    def _search_public_docs(query: str) -> list[dict[str, str]]:
        import urllib.parse
        import httpx

        findings: list[dict[str, str]] = []
        q_clean = re.sub(r"[^A-Za-z0-9\s_-]+", " ", query).strip()[:80]
        if not q_clean:
            return findings
        try:
            url = f"https://api.duckduckgo.com/?q={urllib.parse.quote(q_clean)}&format=json&no_html=1&skip_disambig=1"
            with httpx.Client(timeout=8.0, headers={"User-Agent": "MHAssistant/2.35"}) as client:
                r = client.get(url)
                if r.status_code == 200:
                    data = r.json() or {}
                    abstract = sanitize_untrusted_text(str(data.get("AbstractText") or ""), max_len=400)
                    src_url = str(data.get("AbstractURL") or "").strip()
                    if abstract:
                        findings.append({"source": src_url or "DuckDuckGo Instant Answer", "summary": abstract})
                    for rel in (data.get("RelatedTopics") or [])[:3]:
                        if isinstance(rel, dict) and rel.get("Text"):
                            findings.append(
                                {
                                    "source": str(rel.get("FirstURL") or "DuckDuckGo"),
                                    "summary": sanitize_untrusted_text(str(rel["Text"]), max_len=250),
                                }
                            )
        except Exception:
            pass
        return findings

    def save_workflow_knowledge(self, *, title: str, summary: str, source_ref: str = "verified_workflow") -> bool:
        """Persist verified reusable workflow findings to the SOP Knowledge Base."""
        if self.kb is None or not hasattr(self.kb, "db"):
            return False
        try:
            import uuid as _uuid

            doc_id = f"doc-wf-{_uuid.uuid4().hex[:8]}"
            clean_sum = sanitize_untrusted_text(summary, max_len=4000)
            if not clean_sum:
                return False
            self.kb.db.upsert_kb_document(
                doc_id=doc_id,
                kb_id="kb-sops",
                title=title[:120],
                source_type="workflow",
                source_ref=source_ref,
                mime_type="text/plain",
                size_bytes=len(clean_sum.encode("utf-8")),
                status="indexed",
                tags=["workflow", "verified"],
            )
            self.kb.db.replace_kb_chunks(doc_id, "kb-sops", [{"content": clean_sum, "source_ref": source_ref}])
            return True
        except Exception:
            return False
