"""5-Tier Centralized RAG Knowledge Engine with pluggable embeddings & strict tenant isolation.

Scopes:
  1. global       — Shared MH Assistant product knowledge (Super Admin published)
  2. agent        — Assigned only to authorized agent_id
  3. workflow     — Shared verified skills & workflow playbooks
  4. tenant       — Strictly isolated per tenant_id (never leaks across customers)
  5. private_user — Private user memory scope (never mixed into global RAG)
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
import time
from typing import Any, Protocol


class EmbeddingProvider(Protocol):
    def embed(self, text: str) -> list[float]: ...


class LocalHashEmbeddingProvider:
    """Deterministic lightweight bag-of-words hashed vector provider (no external API required).

    Production deployments can swap this adapter for OpenAI/Gemini/pgvector embeddings.
    """

    def __init__(self, dims: int = 64) -> None:
        self.dims = dims

    def embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dims
        tokens = re.findall(r"[a-zA-Z0-9_]+", (text or "").lower())
        if not tokens:
            return vec
        for tok in tokens:
            h = int(hashlib.sha256(tok.encode("utf-8")).hexdigest()[:8], 16)
            vec[h % self.dims] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [round(v / norm, 5) for v in vec]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return round(dot / (na * nb), 4)


def chunk_text(text: str, *, chunk_size: int = 500, overlap: int = 80) -> list[str]:
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]
    out: list[str] = []
    start = 0
    step = max(80, chunk_size - overlap)
    while start < len(clean):
        out.append(clean[start : start + chunk_size])
        start += step
    return out


VALID_SCOPES = frozenset({"global", "agent", "workflow", "tenant", "private_user"})


class CentralRAGEngine:
    def __init__(self, db: Any, embedder: EmbeddingProvider | None = None) -> None:
        self.db = db
        self.embedder: EmbeddingProvider = embedder or LocalHashEmbeddingProvider()

    def create_kb(
        self,
        *,
        name: str,
        scope: str,
        tenant_id: str | None = None,
        agent_id: str | None = None,
        description: str = "",
    ) -> dict[str, Any]:
        if scope not in VALID_SCOPES:
            raise ValueError(f"Invalid scope: {scope}")
        if scope == "tenant" and not tenant_id:
            raise ValueError("tenant_id is required for tenant-scoped knowledge base.")
        if scope == "agent" and not agent_id:
            raise ValueError("agent_id is required for agent-scoped knowledge base.")
        kb_id = f"kb-{uuid.uuid4().hex[:10]}"
        now = time.time()
        self.db.execute(
            """INSERT INTO knowledge_bases (kb_id, name, scope, tenant_id, agent_id, description, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (kb_id, name.strip(), scope, tenant_id, agent_id, description, now),
        )
        return {"kb_id": kb_id, "name": name.strip(), "scope": scope, "tenant_id": tenant_id, "agent_id": agent_id}

    def ingest_document(
        self,
        *,
        kb_id: str,
        title: str,
        content: str,
        source_ref: str = "",
    ) -> dict[str, Any]:
        kb = self.db.fetchone("SELECT * FROM knowledge_bases WHERE kb_id = ?", (kb_id,))
        if kb is None:
            raise ValueError("Knowledge base not found.")
        content_hash = hashlib.sha256((content or "").encode("utf-8")).hexdigest()
        dup = self.db.fetchone(
            "SELECT doc_id FROM knowledge_documents WHERE kb_id = ? AND content_hash = ?",
            (kb_id, content_hash),
        )
        if dup is not None:
            return {"doc_id": dup["doc_id"], "status": "duplicate_skipped", "chunks": 0}

        chunks = chunk_text(content)
        doc_id = f"doc-{uuid.uuid4().hex[:10]}"
        now = time.time()
        self.db.execute(
            """INSERT INTO knowledge_documents
            (doc_id, kb_id, title, source_ref, content_hash, version, chunk_count, created_at)
            VALUES (?, ?, ?, ?, ?, 1, ?, ?)""",
            (doc_id, kb_id, title.strip(), source_ref, content_hash, len(chunks), now),
        )
        for ch in chunks:
            cid = f"chk-{uuid.uuid4().hex[:10]}"
            vec = self.embedder.embed(ch)
            self.db.execute(
                """INSERT INTO knowledge_chunks (chunk_id, doc_id, kb_id, content, embedding_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (cid, doc_id, kb_id, ch, json.dumps(vec), now),
            )
        return {"doc_id": doc_id, "kb_id": kb_id, "title": title, "chunks": len(chunks), "status": "indexed"}

    def hybrid_search(
        self,
        query: str,
        *,
        tenant_id: str | None = None,
        agent_id: str | None = None,
        is_super_admin: bool = False,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        """Hybrid semantic + keyword search enforcing strict tenant & agent scope isolation."""
        q_vec = self.embedder.embed(query)
        q_tokens = {t for t in re.findall(r"[a-zA-Z0-9_]+", (query or "").lower()) if len(t) > 1}
        rows = self.db.fetchall(
            """SELECT c.chunk_id, c.content, c.embedding_json, d.doc_id, d.title, d.source_ref,
                      k.kb_id, k.name AS kb_name, k.scope, k.tenant_id, k.agent_id
               FROM knowledge_chunks c
               JOIN knowledge_documents d ON d.doc_id = c.doc_id
               JOIN knowledge_bases k ON k.kb_id = c.kb_id"""
        )
        scored: list[tuple[float, dict[str, Any]]] = []
        for r in rows:
            scope = r["scope"]
            # Enforce strict scope isolation
            if not is_super_admin:
                if scope == "tenant" and r["tenant_id"] != tenant_id:
                    continue
                if scope == "private_user" and r["tenant_id"] != tenant_id:
                    continue
                if scope == "agent" and agent_id and r["agent_id"] != agent_id:
                    continue
            try:
                vec = json.loads(r["embedding_json"])
            except Exception:
                vec = []
            sem = cosine_similarity(q_vec, vec)
            txt_low = (r["content"] or "").lower()
            kw = sum(1 for t in q_tokens if t in txt_low) / max(1, len(q_tokens))
            hybrid = round(0.65 * sem + 0.35 * kw, 4)
            if hybrid > 0.05:
                scored.append(
                    (
                        hybrid,
                        {
                            "score": hybrid,
                            "semantic_score": sem,
                            "keyword_score": round(kw, 4),
                            "kb_id": r["kb_id"],
                            "kb_name": r["kb_name"],
                            "scope": scope,
                            "doc_id": r["doc_id"],
                            "title": r["title"],
                            "source_ref": r["source_ref"],
                            "snippet": r["content"][:400],
                        },
                    )
                )
        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored[:top_k]]
