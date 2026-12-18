# 06 — Agent Training & Evaluation
- APIs: `POST /api/admin/agents/{id}/examples`, `POST /api/admin/agents/{id}/evaluate`.
- Stores training examples (positive & negative) and evaluates draft versions against instruction compliance.
- **Publish Gate:** Publishing a version with `eval_score < 0.5` is blocked with HTTP `409 Conflict`.
- Note: Implements instruction/RAG/example/evaluation training — does not falsely claim LLM weight fine-tuning.
