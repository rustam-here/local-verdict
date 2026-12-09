"""Turn task files into model input: text (for every model) or page images (for models with vision).

text:  PDF via pypdfium2, Excel via openpyxl (cell values, one block per sheet), PowerPoint via python-pptx
       (titles, text, tables, per slide), Word via python-docx (paragraphs and tables). Images have no text form.
image: PDF pages rendered by pypdfium2; PNG/JPEG as they are. Office files are shown through their rendered
       PDF (`render` in the task), the way a person would see the document on screen.

The conversion is part of what is measured: a run records which converter produced the model's input.
"""

import base64
import io
from pathlib import Path

CONVERTERS = {".pdf": "pypdfium2", ".xlsx": "openpyxl", ".pptx": "python-pptx", ".docx": "python-docx"}
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


class NeedsVision(ValueError):
    """The file has no text form (a scan, a chart, a screenshot)."""


def pdf_text(path: Path) -> str:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(path))
    pages = []
    for i in range(len(pdf)):
        text = pdf[i].get_textpage().get_text_range()
        pages.append(f"--- page {i + 1} ---\n{text.strip()}")
    return "\n".join(pages)


def xlsx_text(path: Path) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(str(path), data_only=True, read_only=True)
    blocks = []
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            if any(v is not None for v in row):
                rows.append("\t".join("" if v is None else str(v) for v in row))
        blocks.append(f"### sheet: {ws.title}\n" + "\n".join(rows))
    return "\n\n".join(blocks)


def pptx_text(path: Path) -> str:
    from pptx import Presentation

    out = []
    for i, slide in enumerate(Presentation(str(path)).slides, start=1):
        parts = []
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                parts.append(shape.text_frame.text.strip())
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    parts.append(" | ".join(cell.text.strip() for cell in row.cells))
        out.append(f"--- slide {i} ---\n" + "\n".join(parts))
    return "\n".join(out)


def docx_text(path: Path) -> str:
    from docx import Document

    doc = Document(str(path))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


def to_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in IMAGE_TYPES:
        raise NeedsVision(f"{path.name} is an image")
    reader = {".pdf": pdf_text, ".xlsx": xlsx_text, ".pptx": pptx_text, ".docx": docx_text}.get(suffix)
    if reader is None:
        raise ValueError(f"no text converter for {path.suffix}")
    return reader(path)


def pdf_pages_png(path: Path, scale: float = 2.0, max_pages: int = 4) -> list[bytes]:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(path))
    out = []
    for i in range(min(len(pdf), max_pages)):
        image = pdf[i].render(scale=scale).to_pil()
        buf = io.BytesIO()
        image.save(buf, format="PNG", optimize=True)
        out.append(buf.getvalue())
    return out


def to_data_uris(path: Path) -> list[str]:
    suffix = path.suffix.lower()
    if suffix in IMAGE_TYPES:
        return [f"data:{IMAGE_TYPES[suffix]};base64," + base64.b64encode(path.read_bytes()).decode()]
    if suffix == ".pdf":
        return ["data:image/png;base64," + base64.b64encode(png).decode() for png in pdf_pages_png(path)]
    raise ValueError(f"{path.name}: give a rendered PDF for the image view of {path.suffix} files")
