"""Specialist App & MVP Workflows with preconditions, backups, and output verification."""

from __future__ import annotations

import csv
import shutil
import time
from pathlib import Path
from typing import Any


def image_resize_and_organize(
    source_dir: str,
    client_name: str,
    max_width: int = 1280,
    max_height: int = 1280,
) -> dict[str, Any]:
    """Locate images in source_dir, resize them, and save into a client-named subfolder with verification."""
    from PIL import Image

    src = Path(source_dir).expanduser().resolve()
    if not src.is_dir():
        return {"verified": False, "error": f"Source folder not found: {src}"}

    safe_client = "".join(c for c in client_name.strip() if c.isalnum() or c in (" ", "_", "-")).strip()
    if not safe_client:
        return {"verified": False, "error": "Invalid client_name"}

    out_dir = src / safe_client
    out_dir.mkdir(parents=True, exist_ok=True)
    exts = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
    images = [p for p in src.iterdir() if p.is_file() and p.suffix.lower() in exts]
    if not images:
        return {"verified": False, "error": "No supported image files found in source folder", "output_dir": str(out_dir)}

    processed: list[dict[str, Any]] = []
    for img_path in images:
        target = out_dir / img_path.name
        with Image.open(img_path) as im:
            im_copy = im.copy()
            im_copy.thumbnail((max(16, int(max_width)), max(16, int(max_height))))
            im_copy.save(target)
            w, h = im_copy.size
        if target.is_file() and target.stat().st_size > 0:
            processed.append({"file": target.name, "width": w, "height": h, "size_bytes": target.stat().st_size})

    verified = len(processed) == len(images) and len(processed) > 0
    return {
        "skill": "image_resize_and_organize",
        "source_dir": str(src),
        "output_dir": str(out_dir),
        "processed_count": len(processed),
        "total_found": len(images),
        "files": processed[:25],
        "verified": verified,
    }


def spreadsheet_cleanup_report(
    input_path: str,
    output_path: str = "",
    deduplicate: bool = True,
) -> dict[str, Any]:
    """Clean whitespace/empty rows/duplicates in a CSV (or XLSX if openpyxl is installed) and write summary report."""
    src = Path(input_path).expanduser().resolve()
    if not src.is_file():
        return {"verified": False, "error": f"Spreadsheet not found: {src}"}

    ext = src.suffix.lower()
    rows: list[list[str]] = []
    if ext == ".csv":
        with src.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh)
            for row in reader:
                cleaned = [str(cell).strip() for cell in row]
                if any(cleaned):
                    rows.append(cleaned)
    elif ext == ".xlsx":
        try:
            import openpyxl  # type: ignore
        except Exception as exc:
            return {"verified": False, "error": f"openpyxl not available for .xlsx: {exc}"}
        wb = openpyxl.load_workbook(src, data_only=True)
        ws = wb.active
        for row in ws.iter_rows(values_only=True):
            cleaned = [("" if v is None else str(v).strip()) for v in row]
            if any(cleaned):
                rows.append(cleaned)
    else:
        return {"verified": False, "error": f"Unsupported spreadsheet extension: {ext}"}

    if not rows:
        return {"verified": False, "error": "Spreadsheet has no non-empty rows"}

    header = rows[0]
    body = rows[1:]
    raw_count = len(body)
    if deduplicate:
        seen: set[tuple[str, ...]] = set()
        unique_body: list[list[str]] = []
        for r in body:
            key = tuple(r)
            if key not in seen:
                seen.add(key)
                unique_body.append(r)
        body = unique_body

    out_csv = Path(output_path).expanduser().resolve() if output_path else src.with_name(f"{src.stem}_cleaned.csv")
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(body)

    report_path = out_csv.with_name(f"{out_csv.stem}_report.md")
    removed_dupes = raw_count - len(body)
    report_text = (
        f"# Spreadsheet Cleanup Report\n\n"
        f"- **Source**: `{src.name}`\n"
        f"- **Cleaned Output**: `{out_csv.name}`\n"
        f"- **Columns**: {len(header)}\n"
        f"- **Input Data Rows**: {raw_count}\n"
        f"- **Clean Data Rows**: {len(body)}\n"
        f"- **Duplicates Removed**: {removed_dupes}\n"
    )
    report_path.write_text(report_text, encoding="utf-8")

    return {
        "skill": "spreadsheet_cleanup_report",
        "output_csv": str(out_csv),
        "report_path": str(report_path),
        "input_rows": raw_count,
        "clean_rows": len(body),
        "duplicates_removed": removed_dupes,
        "verified": out_csv.is_file() and report_path.is_file(),
    }


def creative_project_workflow(
    app_name: str,
    project_path: str,
    expected_export_path: str = "",
) -> dict[str, Any]:
    """Create a safety backup before creative app edits (Photoshop/Premiere/After Effects) and verify export."""
    proj = Path(project_path).expanduser().resolve()
    if not proj.exists():
        return {"verified": False, "error": f"Project path not found: {proj}"}

    backup_root = proj.parent / "_mh_backups"
    backup_root.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    if proj.is_file():
        backup_target = backup_root / f"{proj.stem}_{stamp}{proj.suffix}"
        shutil.copy2(proj, backup_target)
    else:
        backup_target = backup_root / f"{proj.name}_{stamp}"
        shutil.copytree(proj, backup_target, dirs_exist_ok=True)

    export_verified = True
    export_size = 0
    if expected_export_path.strip():
        exp = Path(expected_export_path).expanduser().resolve()
        export_verified = exp.is_file() and exp.stat().st_size > 0
        export_size = exp.stat().st_size if exp.is_file() else 0

    return {
        "skill": "creative_project_workflow",
        "app_name": app_name.strip(),
        "project_path": str(proj),
        "backup_path": str(backup_target),
        "backup_created": backup_target.exists(),
        "expected_export_path": expected_export_path,
        "export_verified": export_verified,
        "export_size_bytes": export_size,
        "verified": backup_target.exists() and export_verified,
    }


def browser_research_save(
    topic: str,
    sources: list[dict[str, str]],
    output_path: str,
) -> dict[str, Any]:
    """Save structured research summary + source links to disk and verify non-empty output."""
    out = Path(output_path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# Research Summary: {topic.strip()}", ""]
    for idx, src in enumerate(sources or [], start=1):
        title = str(src.get("title") or f"Source {idx}").strip()
        url = str(src.get("url") or "").strip()
        note = str(src.get("summary") or "").strip()
        lines.append(f"## {idx}. {title}")
        if url:
            lines.append(f"- URL: {url}")
        if note:
            lines.append(f"- Summary: {note}")
        lines.append("")
    content = "\n".join(lines).strip() + "\n"
    out.write_text(content, encoding="utf-8")
    return {
        "skill": "browser_research_save",
        "output_path": str(out),
        "source_count": len(sources or []),
        "size_bytes": out.stat().st_size if out.is_file() else 0,
        "verified": out.is_file() and out.stat().st_size > 0,
    }


def run_specialist_skill(skill: str, params: dict[str, Any]) -> dict[str, Any]:
    """Dispatch a specialist skill by name."""
    name = (skill or "").strip().lower()
    if name == "image_resize_and_organize":
        return image_resize_and_organize(
            source_dir=str(params.get("source_dir") or ""),
            client_name=str(params.get("client_name") or ""),
            max_width=int(params.get("max_width") or 1280),
            max_height=int(params.get("max_height") or 1280),
        )
    if name == "spreadsheet_cleanup_report":
        return spreadsheet_cleanup_report(
            input_path=str(params.get("input_path") or ""),
            output_path=str(params.get("output_path") or ""),
            deduplicate=bool(params.get("deduplicate", True)),
        )
    if name == "creative_project_workflow":
        return creative_project_workflow(
            app_name=str(params.get("app_name") or "Creative App"),
            project_path=str(params.get("project_path") or ""),
            expected_export_path=str(params.get("expected_export_path") or ""),
        )
    if name == "browser_research_save":
        return browser_research_save(
            topic=str(params.get("topic") or "Research"),
            sources=list(params.get("sources") or []),
            output_path=str(params.get("output_path") or ""),
        )
    if name == "create_xlsx":
        from .office_pdf import create_xlsx

        out = Path(str(params.get("resolved_path") or params.get("path") or ""))
        return create_xlsx(
            out,
            sheet_name=str(params.get("sheet_name") or "Sheet1"),
            rows=params.get("rows"),
        )
    if name == "create_docx":
        from .office_pdf import create_docx

        out = Path(str(params.get("resolved_path") or params.get("path") or ""))
        return create_docx(
            out,
            title=str(params.get("title") or out.stem),
            paragraphs=list(params.get("paragraphs") or []),
            table_rows=params.get("table_rows"),
            require_table=bool(params.get("require_table", False)),
        )
    if name == "create_pptx":
        from .office_pdf import create_pptx

        out = Path(str(params.get("resolved_path") or params.get("path") or ""))
        return create_pptx(out, slides=params.get("slides"))
    if name == "create_pdf":
        from .office_pdf import create_pdf_from_text

        out = Path(str(params.get("resolved_path") or params.get("path") or ""))
        return create_pdf_from_text(
            out,
            title=str(params.get("title") or out.stem),
            lines=list(params.get("lines") or []),
            table_rows=params.get("table_rows"),
            require_table=bool(params.get("require_table", False)),
        )
    if name == "verify_office_pdf":
        from .office_pdf import verify_office_pdf

        target = Path(str(params.get("resolved_path") or params.get("path") or ""))
        return verify_office_pdf(
            target,
            expected_sheet=params.get("expected_sheet"),
            expected_min_rows=int(params.get("expected_min_rows") or 0),
            require_formulas=bool(params.get("require_formulas", False)),
            expected_terms=params.get("expected_terms"),
            expected_table_rows=int(params.get("expected_table_rows") or 0),
            expected_customers=params.get("expected_customers"),
            expected_metrics=params.get("expected_metrics"),
        )
    if name == "verify_cross_format":
        from .office_pdf import verify_cross_format_report

        d_path = Path(str(params.get("resolved_docx_path") or params.get("docx_path") or ""))
        p_path = Path(str(params.get("resolved_pdf_path") or params.get("pdf_path") or ""))
        return verify_cross_format_report(
            d_path,
            p_path,
            expected_customers=params.get("expected_customers"),
            expected_metrics=params.get("expected_metrics"),
            expected_terms=params.get("expected_terms"),
        )
    return {"verified": False, "error": f"Unknown specialist skill: {skill}"}
