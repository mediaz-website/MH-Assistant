"""Lightweight Pure-Python Office (Word .docx, Excel .xlsx, PowerPoint .pptx) & PDF Engine."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any


def _col_letter(idx: int) -> str:
    res = ""
    n = idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


# ---------------- WORD (.docx) ----------------

def create_docx(
    path: Path,
    *,
    title: str,
    paragraphs: list[str] | None = None,
    heading_bold: bool = True,
    table_rows: list[list[str]] | None = None,
) -> dict[str, Any]:
    """Create a valid OOXML Word (.docx) file and verify it by reopening."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import docx as _docx  # type: ignore

        doc = _docx.Document()
        if title:
            doc.add_heading(title, level=1)
        for para in paragraphs or []:
            doc.add_paragraph(str(para))
        if table_rows:
            cols = max((len(r) for r in table_rows), default=1)
            tbl = doc.add_table(rows=len(table_rows), cols=cols)
            tbl.style = "Table Grid"
            for r_i, row in enumerate(table_rows):
                for c_i, val in enumerate(row):
                    if c_i < cols:
                        tbl.cell(r_i, c_i).text = str(val)
        doc.save(str(path))
        verified = read_docx(path)
        return {
            "path": str(path),
            "generation_mode": "library_ooxml",
            "engine": "python-docx",
            "verified": bool(verified["word_count"] > 0),
            "word_count": verified["word_count"],
            "paragraph_count": verified.get("paragraph_count", 0),
            "table_count": verified.get("table_count", 0),
            "text_preview": verified["text"][:300],
        }
    except ImportError:
        pass
    paras_xml: list[str] = []
    if title:
        rpr = "<w:rPr><w:b/><w:sz w:val=\"32\"/></w:rPr>" if heading_bold else "<w:rPr><w:sz w:val=\"32\"/></w:rPr>"
        paras_xml.append(
            f"<w:p><w:r>{rpr}<w:t>{html.escape(title)}</w:t></w:r></w:p>"
        )
    for para in paragraphs or []:
        paras_xml.append(f"<w:p><w:r><w:t>{html.escape(str(para))}</w:t></w:r></w:p>")

    if table_rows:
        rows_xml = []
        for row in table_rows:
            cells = "".join(
                f"<w:tc><w:p><w:r><w:t>{html.escape(str(c))}</w:t></w:r></w:p></w:tc>"
                for c in row
            )
            rows_xml.append(f"<w:tr>{cells}</w:tr>")
        paras_xml.append(f"<w:tbl>{''.join(rows_xml)}</w:tbl>")

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(paras_xml)}</w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", doc_xml)

    verified = read_docx(path)
    return {
        "path": str(path),
        "generation_mode": "library_ooxml",
        "verified": bool(verified["word_count"] > 0),
        "word_count": verified["word_count"],
        "text_preview": verified["text"][:300],
    }


def read_docx(path: Path) -> dict[str, Any]:
    if not path.is_file() or not zipfile.is_zipfile(path):
        return {"path": str(path), "valid_zip": False, "text": "", "word_count": 0, "paragraph_count": 0, "table_count": 0}
    try:
        import docx as _docx  # type: ignore

        doc = _docx.Document(str(path))
        parts: list[str] = [p.text for p in doc.paragraphs if p.text.strip()]
        for tbl in doc.tables:
            for row in tbl.rows:
                row_txt = " | ".join(c.text.strip() for c in row.cells)
                if row_txt.strip():
                    parts.append(row_txt)
        joined = "\n".join(parts)
        return {
            "path": str(path),
            "valid_zip": True,
            "text": joined,
            "word_count": len(joined.split()),
            "paragraph_count": len(doc.paragraphs),
            "table_count": len(doc.tables),
        }
    except ImportError:
        with zipfile.ZipFile(path, "r") as zf:
            root = ET.fromstring(zf.read("word/document.xml"))
        texts = [el.text for el in root.iter() if el.tag.endswith("}t") and el.text]
        joined = " ".join(texts)
        return {"path": str(path), "valid_zip": True, "text": joined, "word_count": len(joined.split())}


# ---------------- EXCEL (.xlsx) ----------------

def create_xlsx(
    path: Path,
    *,
    sheet_name: str = "Sheet1",
    rows: list[list[Any]] | None = None,
) -> dict[str, Any]:
    """Create a valid OOXML Excel (.xlsx) workbook supporting numbers, text, and '=FORMULA' cells."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet_rows = rows or [["Item", "Amount"], ["Sample", 100], ["Total", "=SUM(B2:B2)"]]
    try:
        import openpyxl  # type: ignore
        from openpyxl.styles import Font  # type: ignore

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = (sheet_name or "Sheet1")[:31]
        formula_count = 0
        for r_idx, row in enumerate(sheet_rows, 1):
            for c_idx, val in enumerate(row, 1):
                cell = ws.cell(row=r_idx, column=c_idx, value=val)
                if r_idx == 1:
                    cell.font = Font(bold=True)
                if isinstance(val, str) and val.startswith("="):
                    formula_count += 1
        wb.save(str(path))
        verified = read_xlsx(path)
        return {
            "path": str(path),
            "generation_mode": "library_ooxml",
            "engine": "openpyxl",
            "verified": verified["row_count"] == len(sheet_rows) and (sheet_name[:31] in verified.get("sheets", [])),
            "sheets": verified.get("sheets", []),
            "row_count": verified["row_count"],
            "formulas": verified["formulas"],
            "formula_count": formula_count,
        }
    except ImportError:
        pass
    row_xml_parts: list[str] = []
    formula_count = 0

    for r_idx, row in enumerate(sheet_rows, 1):
        cells_xml: list[str] = []
        for c_idx, val in enumerate(row, 1):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if isinstance(val, str) and val.startswith("="):
                formula_count += 1
                cells_xml.append(f'<c r="{ref}"><f>{html.escape(val[1:])}</f></c>')
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                cells_xml.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                cells_xml.append(
                    f'<c r="{ref}" t="inlineStr"><is><t>{html.escape(str(val))}</t></is></c>'
                )
        row_xml_parts.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(row_xml_parts)}</sheetData></worksheet>'
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{html.escape(sheet_name[:31])}" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)

    verified = read_xlsx(path)
    return {
        "path": str(path),
        "generation_mode": "library_ooxml",
        "verified": verified["row_count"] == len(sheet_rows),
        "row_count": verified["row_count"],
        "formulas": verified["formulas"],
        "formula_count": formula_count,
    }


def read_xlsx(path: Path) -> dict[str, Any]:
    if not path.is_file() or not zipfile.is_zipfile(path):
        return {"path": str(path), "valid_zip": False, "sheets": [], "row_count": 0, "formulas": []}
    try:
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(str(path), data_only=False)
        ws = wb.active
        formulas: list[str] = []
        rows_data: list[list[Any]] = []
        for row in ws.iter_rows(values_only=True):
            rows_data.append(list(row))
            for val in row:
                if isinstance(val, str) and val.startswith("="):
                    formulas.append(val[1:])
        return {
            "path": str(path),
            "valid_zip": True,
            "sheets": list(wb.sheetnames),
            "row_count": ws.max_row or len(rows_data),
            "formulas": formulas,
            "rows": rows_data,
        }
    except ImportError:
        with zipfile.ZipFile(path, "r") as zf:
            root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        rows = root.findall(f".//{ns}row")
        formulas = [f.text for f in root.findall(f".//{ns}f") if f.text]
        return {"path": str(path), "valid_zip": True, "sheets": ["Sheet1"], "row_count": len(rows), "formulas": formulas}


# ---------------- POWERPOINT (.pptx) ----------------

def create_pptx(
    path: Path,
    *,
    slides: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create a valid OOXML PowerPoint (.pptx) presentation and verify slides."""
    path.parent.mkdir(parents=True, exist_ok=True)
    slide_list = slides or [{"title": "MH Assistant Presentation", "body": "Generated locally"}]

    content_overrides = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
    ]
    sld_ids = []
    pres_rels = []

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, sdata in enumerate(slide_list, 1):
            title = html.escape(str(sdata.get("title") or f"Slide {idx}"))
            body = html.escape(str(sdata.get("body") or ""))
            slide_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr/>'
                f'<p:txBody><a:bodyPr/><a:p><a:r><a:t>{title}</a:t></a:r></a:p>'
                f'<a:p><a:r><a:t>{body}</a:t></a:r></a:p></p:txBody></p:sp>'
                "</p:spTree></p:cSld></p:sld>"
            )
            zf.writestr(f"ppt/slides/slide{idx}.xml", slide_xml)
            content_overrides.append(
                f'<Override PartName="/ppt/slides/slide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
            )
            rid = f"rId{idx}"
            sld_ids.append(f'<p:sldId id="{255 + idx}" r:id="{rid}"/>')
            pres_rels.append(
                f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{idx}.xml"/>'
            )

        pres_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<p:sldIdLst>{"".join(sld_ids)}</p:sldIdLst></p:presentation>'
        )
        zf.writestr("ppt/presentation.xml", pres_xml)
        zf.writestr(
            "ppt/_rels/presentation.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(pres_rels)
            + "</Relationships>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            + "".join(content_overrides)
            + "</Types>",
        )

    verified = read_pptx(path)
    return {
        "path": str(path),
        "generation_mode": "library_ooxml",
        "verified": verified["slide_count"] == len(slide_list),
        "slide_count": verified["slide_count"],
        "titles": verified["titles"],
    }


def read_pptx(path: Path) -> dict[str, Any]:
    titles: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        slide_names = sorted(n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
        for name in slide_names:
            root = ET.fromstring(zf.read(name))
            texts = [el.text for el in root.iter() if el.tag.endswith("}t") and el.text]
            if texts:
                titles.append(texts[0])
    return {"path": str(path), "slide_count": len(slide_names), "titles": titles}


# ---------------- PDF (.pdf) ----------------

def create_pdf_from_text(path: Path, *, title: str, lines: list[str]) -> dict[str, Any]:
    """Generate a valid single-page PDF 1.4 document with searchable text."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from reportlab.lib.pagesizes import LETTER  # type: ignore
        from reportlab.pdfbase import pdfmetrics  # type: ignore
        from reportlab.pdfbase.ttfonts import TTFont  # type: ignore
        from reportlab.pdfgen import canvas  # type: ignore

        font_name = "Helvetica"
        arial_ttf = Path("C:/Windows/Fonts/arial.ttf")
        if arial_ttf.is_file():
            try:
                pdfmetrics.registerFont(TTFont("ArialUnicode", str(arial_ttf)))
                font_name = "ArialUnicode"
            except Exception:
                font_name = "Helvetica"

        c = canvas.Canvas(str(path), pagesize=LETTER)
        width, height = LETTER
        y = height - 54
        if title:
            c.setFont(font_name, 14)
            t_txt = title if font_name != "Helvetica" else title.replace("₹", "INR ")
            c.drawString(48, y, t_txt[:110])
            y -= 26
        c.setFont(font_name, 10)
        for ln in lines:
            txt = str(ln) if font_name != "Helvetica" else str(ln).replace("₹", "INR ")
            chunks = [txt[i : i + 95] for i in range(0, max(1, len(txt)), 95)]
            for ch in chunks:
                if y < 54:
                    c.showPage()
                    c.setFont(font_name, 10)
                    y = height - 54
                c.drawString(48, y, ch)
                y -= 15
        c.save()
        info = inspect_pdf(path)
        return {
            "path": str(path),
            "generation_mode": "library_pdf14",
            "engine": "reportlab",
            "verified": info["valid_pdf"] and bool(info["extracted_text"].strip()),
            "bytes": path.stat().st_size,
            "page_count": info.get("page_count", 1),
            "extracted_text": info["extracted_text"][:300],
        }
    except ImportError:
        pass
    safe_lines = [title] + [str(ln) for ln in lines]
    stream_cmds = ["BT", "/F1 12 Tf", "50 760 Td", "16 TL"]
    for idx, ln in enumerate(safe_lines[:40]):
        esc = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream_cmds.append(f"({esc}) Tj" if idx == 0 else f"T* ({esc}) Tj")
    stream_cmds.append("ET")
    stream_bytes = "\n".join(stream_cmds).encode("latin-1", errors="replace")

    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
        + stream_bytes
        + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    path.write_bytes(bytes(out))

    info = inspect_pdf(path)
    return {
        "path": str(path),
        "generation_mode": "library_pdf14",
        "verified": info["valid_pdf"] and bool(info["extracted_text"]),
        "bytes": path.stat().st_size,
        "extracted_text": info["extracted_text"][:300],
    }


def inspect_pdf(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"path": str(path), "valid_pdf": False, "page_count": 0, "extracted_text": "", "bytes": 0}
    raw = path.read_bytes()
    valid = raw.startswith(b"%PDF-")
    extracted = ""
    page_count = 0
    if valid:
        try:
            from pypdf import PdfReader  # type: ignore

            reader = PdfReader(str(path))
            page_count = len(reader.pages)
            extracted = "\n".join((pg.extract_text() or "") for pg in reader.pages).strip()
        except Exception:
            text_chunks = re.findall(rb"\(([^()]{1,200})\)\s*Tj", raw)
            extracted = " ".join(c.decode("latin-1", errors="replace") for c in text_chunks)
            page_count = max(1, len(re.findall(rb"/Type\s*/Page\b", raw)))
    return {
        "path": str(path),
        "valid_pdf": valid,
        "page_count": page_count,
        "extracted_text": extracted,
        "bytes": len(raw),
    }


def verify_office_pdf(
    path: Path,
    *,
    expected_sheet: str | None = None,
    expected_min_rows: int = 0,
    require_formulas: bool = False,
    expected_terms: list[str] | None = None,
) -> dict[str, Any]:
    """Strictly read-only independent QA validator for .xlsx, .docx, and .pdf deliverables."""
    if not path.is_file():
        return {"path": str(path), "verified": False, "error": f"File not found: {path}"}
    ext = path.suffix.lower()
    terms = [t for t in (expected_terms or []) if t]

    if ext == ".xlsx":
        info = read_xlsx(path)
        if not info.get("valid_zip"):
            return {"path": str(path), "verified": False, "error": "Invalid XLSX (not a valid ZIP/OOXML archive)."}
        sheets = info.get("sheets") or []
        if expected_sheet and expected_sheet not in sheets:
            return {"path": str(path), "verified": False, "error": f"Expected sheet '{expected_sheet}' missing (found {sheets})."}
        if expected_min_rows and int(info.get("row_count") or 0) < expected_min_rows:
            return {"path": str(path), "verified": False, "error": f"Expected at least {expected_min_rows} rows, got {info.get('row_count')}."}
        formulas = info.get("formulas") or []
        if require_formulas and not formulas:
            return {"path": str(path), "verified": False, "error": "Expected Excel formulas, found 0."}
        calc_amounts: list[float] = []
        for r in (info.get("rows") or [])[1:]:
            if len(r) >= 4 and isinstance(r[2], (int, float)) and isinstance(r[3], (int, float)):
                calc_amounts.append(float(r[2]) * float(r[3]))
        calc_summary = (
            {
                "total": sum(calc_amounts),
                "average": sum(calc_amounts) / len(calc_amounts),
                "max": max(calc_amounts),
                "min": min(calc_amounts),
            }
            if calc_amounts
            else {}
        )
        return {
            "path": str(path),
            "format": "xlsx",
            "verified": True,
            "sheets": sheets,
            "row_count": info.get("row_count"),
            "formulas": formulas,
            "calculated_summary": calc_summary,
        }

    if ext == ".docx":
        info = read_docx(path)
        if not info.get("valid_zip") or int(info.get("word_count") or 0) <= 0:
            return {"path": str(path), "verified": False, "error": "Invalid or empty DOCX (OOXML check failed)."}
        txt_low = str(info.get("text") or "").lower()
        missing_terms = [t for t in terms if t.lower() not in txt_low]
        if missing_terms:
            return {"path": str(path), "verified": False, "error": f"DOCX missing expected content: {missing_terms}"}
        return {
            "path": str(path),
            "format": "docx",
            "verified": True,
            "word_count": info.get("word_count"),
            "paragraph_count": info.get("paragraph_count"),
            "table_count": info.get("table_count"),
        }

    if ext == ".pdf":
        info = inspect_pdf(path)
        if not info.get("valid_pdf") or int(info.get("page_count") or 0) < 1 or not str(info.get("extracted_text") or "").strip():
            return {"path": str(path), "verified": False, "error": "Invalid or unreadable PDF (%PDF header or extracted text missing)."}
        txt_low = str(info.get("extracted_text") or "").lower()
        missing_terms = [t for t in terms if t.lower() not in txt_low]
        if missing_terms:
            return {"path": str(path), "verified": False, "error": f"PDF missing expected content: {missing_terms}"}
        return {
            "path": str(path),
            "format": "pdf",
            "verified": True,
            "page_count": info.get("page_count"),
            "bytes": info.get("bytes"),
        }

    return {"path": str(path), "verified": False, "error": f"Unsupported binary validation extension: {ext}"}
