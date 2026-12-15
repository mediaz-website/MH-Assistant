"""Personal Knowledge Base & Learning Pipeline: Multi-KB, safe ingestion, chunking & scoped retrieval."""

from __future__ import annotations

import csv
import io
import re
import uuid
import zipfile
from pathlib import Path
from typing import Any

from .persistence import OperatorDatabase, get_operator_db
from .research_engine import sanitize_untrusted_text

DEFAULT_KBS: tuple[tuple[str, str, str, str], ...] = (
    ("kb-personal", "Personal Knowledge", "personal", "Personal notes, preferences, and private references"),
    ("kb-business", "Business Knowledge", "business", "Business strategy, pricing, services, and leads"),
    ("kb-sops", "Company SOPs", "sops", "Standard operating procedures and repeatable playbooks"),
    ("kb-clients", "Client Projects", "clients", "Client briefs, deliverables, and brand guidelines"),
    ("kb-tech", "Technical Documentation", "technical", "APIs, scripts, tools, and engineering docs"),
)

MAX_INGEST_BYTES = 50 * 1024 * 1024  # 50 MB safety cap


def _chunk_text(text: str, *, chunk_size: int = 600, overlap: int = 80) -> list[str]:
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]
    chunks: list[str] = []
    start = 0
    step = max(100, chunk_size - overlap)
    while start < len(clean):
        chunks.append(clean[start : start + chunk_size])
        start += step
    return chunks


class PersonalKnowledgeBase:
    """Manages multiple user knowledge bases, safe multi-format ingestion, and scoped search."""

    def __init__(self, db: OperatorDatabase | None = None) -> None:
        self.db = db or get_operator_db()
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        for kb_id, name, cat, desc in DEFAULT_KBS:
            self.db.create_kb(kb_id=kb_id, name=name, category=cat, description=desc)

    def create_kb(self, name: str, category: str = "custom", description: str = "") -> dict[str, Any]:
        kb_id = f"kb-{uuid.uuid4().hex[:8]}"
        self.db.create_kb(kb_id=kb_id, name=name.strip(), category=category, description=description)
        return {"kb_id": kb_id, "name": name.strip(), "category": category, "enabled": True}

    def list_kbs(self) -> list[dict[str, Any]]:
        return self.db.list_kbs()

    def set_kb_enabled(self, kb_id: str, enabled: bool) -> None:
        self.db.toggle_kb(kb_id, enabled)

    def list_documents(self, kb_id: str | None = None) -> list[dict[str, Any]]:
        return self.db.list_kb_documents(kb_id)

    def delete_document(self, doc_id: str) -> None:
        self.db.delete_kb_document(doc_id)

    def _extract_file_text(self, p: Path) -> tuple[str, dict[str, Any]]:
        ext = p.suffix.lower()
        meta: dict[str, Any] = {"ext": ext}
        if ext in {".txt", ".md", ".log", ".json", ".py"}:
            return p.read_text(encoding="utf-8", errors="replace"), meta
        if ext == ".csv":
            rows = []
            with p.open("r", encoding="utf-8", errors="replace") as f:
                for row in csv.reader(f):
                    rows.append(" | ".join(row))
            return "\n".join(rows), meta
        if ext == ".pdf":
            import pypdf

            reader = pypdf.PdfReader(str(p))
            meta["pages"] = len(reader.pages)
            return "\n".join((pg.extract_text() or "") for pg in reader.pages), meta
        if ext in {".docx", ".doc"}:
            import docx

            doc = docx.Document(str(p))
            parts = [para.text for para in doc.paragraphs if para.text.strip()]
            for tbl in doc.tables:
                for row in tbl.rows:
                    parts.append(" | ".join(c.text.strip() for c in row.cells))
            return "\n".join(parts), meta
        if ext in {".xlsx", ".xls"}:
            import openpyxl

            wb = openpyxl.load_workbook(str(p), data_only=True)
            parts = []
            for sname in wb.sheetnames:
                ws = wb[sname]
                parts.append(f"[Sheet: {sname}]")
                for r in ws.iter_rows(values_only=True):
                    vals = [str(v) if v is not None else "" for v in r]
                    if any(vals):
                        parts.append(" | ".join(vals))
            return "\n".join(parts), meta
        if ext == ".pptx":
            # Safe XML slide text extraction without external pptx dependency crashes
            texts: list[str] = []
            with zipfile.ZipFile(p, "r") as zf:
                for name in sorted(zf.namelist()):
                    if name.startswith("ppt/slides/slide") and name.endswith(".xml"):
                        raw_xml = zf.read(name).decode("utf-8", errors="replace")
                        texts.extend(re.findall(r"<a:t[^>]*>([^<]+)</a:t>", raw_xml))
            return "\n".join(texts), meta
        if ext in {".png", ".jpg", ".jpeg", ".bmp", ".webp"}:
            try:
                from .ocr_engine import extract_text_from_image

                ocr_txt = extract_text_from_image(p)
                if ocr_txt:
                    return ocr_txt, {**meta, "ocr": True}
            except Exception:
                pass
            return f"Image file indexed: {p.name} ({p.stat().st_size} bytes)", {**meta, "ocr": False}
        if ext in {".mp3", ".wav", ".m4a", ".mp4", ".mov"}:
            return f"Media asset indexed: {p.name} ({p.stat().st_size} bytes). Audio/video transcription requires speech model.", meta
        if ext == ".zip":
            texts = []
            total_uncomp = 0
            with zipfile.ZipFile(p, "r") as zf:
                for info in zf.infolist():
                    # Zip-slip & decompression bomb protection
                    if ".." in info.filename or info.filename.startswith(("/", "\\")):
                        raise ValueError(f"Unsafe archive member path blocked: {info.filename}")
                    total_uncomp += info.file_size
                    if total_uncomp > MAX_INGEST_BYTES:
                        raise ValueError("Archive uncompressed size exceeds 50 MB safety limit.")
                    if info.filename.lower().endswith((".txt", ".md", ".csv", ".json")) and not info.is_dir():
                        texts.append(f"[{info.filename}]\n" + zf.read(info.filename).decode("utf-8", errors="replace"))
            return "\n\n".join(texts) or f"Archive indexed: {p.name}", meta
        raise ValueError(f"Unsupported file format: {ext}")

    def ingest_file(
        self,
        kb_id: str,
        file_path: str | Path,
        *,
        tags: list[str] | None = None,
        title: str | None = None,
    ) -> dict[str, Any]:
        p = Path(file_path).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"File not found: {p}")
        size = p.stat().st_size
        if size > MAX_INGEST_BYTES:
            raise ValueError(f"File exceeds 50 MB safety limit: {p.name}")

        raw_text, meta = self._extract_file_text(p)
        safe_text = sanitize_untrusted_text(raw_text, max_len=200000)
        chunks = _chunk_text(safe_text)
        doc_id = f"doc-{uuid.uuid4().hex[:10]}"
        self.db.upsert_kb_document(
            doc_id=doc_id,
            kb_id=kb_id,
            title=title or p.name,
            source_type="file",
            source_ref=str(p),
            mime_type=p.suffix.lower(),
            size_bytes=size,
            status="indexed",
            tags=tags or [],
            metadata={**meta, "chunk_count": len(chunks)},
        )
        self.db.replace_kb_chunks(
            doc_id,
            kb_id,
            [{"content": c, "source_ref": str(p)} for c in chunks],
        )
        return {"doc_id": doc_id, "kb_id": kb_id, "title": title or p.name, "chunks": len(chunks), "status": "indexed"}

    def ingest_url(
        self,
        kb_id: str,
        url: str,
        *,
        title: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        import httpx

        clean_url = url.strip()
        if not clean_url.startswith(("http://", "https://")):
            raise ValueError("Only http/https URLs are supported.")
        with httpx.Client(timeout=12.0, headers={"User-Agent": "MHAssistant/2.35"}) as client:
            resp = client.get(clean_url)
            resp.raise_for_status()
            body = re.sub(r"<[^>]+>", " ", resp.text)
        safe_text = sanitize_untrusted_text(body, max_len=100000)
        chunks = _chunk_text(safe_text)
        doc_id = f"doc-{uuid.uuid4().hex[:10]}"
        self.db.upsert_kb_document(
            doc_id=doc_id,
            kb_id=kb_id,
            title=title or clean_url[:80],
            source_type="url",
            source_ref=clean_url,
            mime_type="text/html",
            size_bytes=len(safe_text.encode("utf-8")),
            status="indexed",
            tags=tags or [],
            metadata={"chunk_count": len(chunks)},
        )
        self.db.replace_kb_chunks(
            doc_id,
            kb_id,
            [{"content": c, "source_ref": clean_url} for c in chunks],
        )
        return {"doc_id": doc_id, "kb_id": kb_id, "title": title or clean_url[:80], "chunks": len(chunks), "status": "indexed"}

    def search(self, query: str, *, kb_ids: list[str] | None = None, top_k: int = 5) -> list[dict[str, Any]]:
        tokens = {t for t in re.findall(r"[a-zA-Z0-9_]+", (query or "").lower()) if len(t) > 2}
        if not tokens:
            return []
        rows = self.db.fetch_kb_chunks(kb_ids=kb_ids)
        scored: list[tuple[int, dict[str, Any]]] = []
        for r in rows:
            txt_low = str(r.get("content") or "").lower()
            score = sum(1 for tok in tokens if tok in txt_low)
            if (query or "").strip().lower() in txt_low:
                score += 3
            if score > 0:
                scored.append((score, r))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            {
                "score": sc,
                "kb_id": r["kb_id"],
                "kb_name": r["kb_name"],
                "doc_id": r["doc_id"],
                "title": r["title"],
                "source_ref": r["source_ref"],
                "snippet": r["content"],
            }
            for sc, r in scored[:top_k]
        ]

    def export_kb(self, kb_id: str) -> dict[str, Any]:
        docs = self.db.list_kb_documents(kb_id)
        chunks = self.db.fetch_kb_chunks(kb_ids=[kb_id])
        return {"kb_id": kb_id, "documents": docs, "chunks": chunks}
