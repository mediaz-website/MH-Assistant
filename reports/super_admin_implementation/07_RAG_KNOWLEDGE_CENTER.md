# 07 — RAG Knowledge Center
Location: `services/control-plane/rag_engine.py`.
- **5 Scopes:** `global`, `agent`, `workflow`, `tenant`, `private_user`.
- **Pipeline:** Chunking (`500` chars / `80` overlap), SHA-256 duplicate detection, pluggable `EmbeddingProvider` (`LocalHashEmbeddingProvider` baseline), hybrid semantic cosine + keyword scoring, and source citations (`doc_id`, `title`, `source_ref`).
- **Tenant Isolation:** Verified — Tenant A search never returns Tenant B chunks.
