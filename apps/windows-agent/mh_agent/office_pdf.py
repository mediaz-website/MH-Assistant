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
    with zipfile.ZipFile(path, "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    texts = [el.text for el in root.iter() if el.tag.endswith("}t") and el.text]
    joined = " ".join(texts)
    return {"path": str(path), "text": joined, "word_count": len(joined.split())}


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
    with zipfile.ZipFile(path, "r") as zf:
        root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    rows = root.findall(f".//{ns}row")
    formulas = [f.text for f in root.findall(f".//{ns}f") if f.text]
    return {"path": str(path), "row_count": len(rows), "formulas": formulas}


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
    raw = path.read_bytes()
    valid = raw.startswith(b"%PDF-")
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
