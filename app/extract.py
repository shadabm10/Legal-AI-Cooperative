"""Text extraction from PDF / Word / text / image files, with Tesseract OCR for scanned pages."""
from pathlib import Path

import config
from app import ocr

try:
    import pymupdf as fitz  # PyMuPDF (new import name)
except ImportError:  # pragma: no cover
    try:
        import fitz  # PyMuPDF (old import name)
    except ImportError:
        fitz = None

try:
    import docx  # python-docx
except ImportError:  # pragma: no cover
    docx = None

SUPPORTED = {".pdf", ".docx", ".txt", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}
MIN_TEXT_CHARS = 40  # a PDF page with less selectable text than this is treated as scanned

GEMMA_OCR_PROMPT = (
    "Transcribe all text on this page exactly as written. The page may be in Hindi "
    "(Devanagari), English, or both. Keep paragraph numbers and line breaks. "
    "Do not translate, summarise or add anything."
)


def _gemma_ocr(png_bytes):
    from app import ollama_client

    return ollama_client.chat([{"role": "user", "content": GEMMA_OCR_PROMPT}], images=[png_bytes])


def ocr_pages(images, on_page=None):
    """Read scanned page images according to OCR_MODE. Returns one text per image."""
    mode = config.OCR_MODE
    if not images or mode == "off":
        return [""] * len(images)
    if mode in ("tesseract", "auto") and ocr.available():
        return ocr.ocr_many(images, on_page)
    if mode == "tesseract":
        raise RuntimeError(
            "This file has scanned pages but Tesseract OCR is not ready: "
            + (ocr.check()["error"] or "unknown problem")
        )
    out = []
    for img in images:  # mode "gemma", or "auto" without Tesseract
        out.append(_gemma_ocr(img))
        if on_page:
            on_page()
    return out


def extract_pdf(path: Path, progress=None):
    if fitz is None:
        raise RuntimeError("PyMuPDF is not installed (pip install pymupdf)")
    doc = fitz.open(path)
    texts = [page.get_text("text") for page in doc]
    scanned = [i for i, t in enumerate(texts) if len(t.strip()) < MIN_TEXT_CHARS]
    if scanned:
        if progress:
            progress(f"{len(scanned)} of {len(doc)} pages are scanned - starting OCR")
        # render and read in small batches to keep memory low on long files
        batch = max(2, config.OCR_WORKERS * 2)
        done = [0]

        def on_page():
            done[0] += 1
            if progress:
                progress(f"OCR: {done[0]}/{len(scanned)} scanned pages read")

        for start in range(0, len(scanned), batch):
            idx = scanned[start : start + batch]
            images = [doc[i].get_pixmap(dpi=config.OCR_DPI).tobytes("png") for i in idx]
            for i, t in zip(idx, ocr_pages(images, on_page)):
                texts[i] = t
    return "\n\n".join(texts), len(doc)


def extract_docx(path: Path):
    if docx is None:
        raise RuntimeError("python-docx is not installed (pip install python-docx)")
    d = docx.Document(path)
    parts = [p.text for p in d.paragraphs]
    for table in d.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return "\n".join(parts), None


def extract_text(path, progress=None):
    """Return (text, page_count) for a supported file."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        text, pages = extract_pdf(path, progress)
    elif ext == ".docx":
        text, pages = extract_docx(path)
    elif ext == ".txt":
        text, pages = path.read_text(encoding="utf-8", errors="ignore"), None
    elif ext in {".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
        if progress:
            progress("OCR: reading image")
        text, pages = ocr_pages([_image_to_png(path)])[0], 1
    else:
        raise ValueError(f"Unsupported file type: {ext}. Use PDF, DOCX, TXT or an image.")
    return clean_text(text), pages


def _image_to_png(path: Path) -> bytes:
    """Convert any image (incl. multi-page TIFF first page) to PNG bytes."""
    import io

    from PIL import Image

    with Image.open(path) as img:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="PNG")
        return buf.getvalue()


def clean_text(text: str) -> str:
    import unicodedata

    text = unicodedata.normalize("NFC", text)
    # invisible joiners that OCR puts inside Hindi words break searching
    text = text.replace("‌", "").replace("‍", "").replace("﻿", "")
    lines = [ln.rstrip() for ln in text.replace("\r", "").split("\n")]
    out, blank = [], 0
    for ln in lines:
        if not ln.strip():
            blank += 1
            if blank <= 1:
                out.append("")
            continue
        blank = 0
        s = ln.strip()
        # drop bare page numbers like "- 3 -" or "Page 3 of 10"
        if s.strip("-– ").isdigit() or (s.lower().startswith("page ") and " of " in s.lower()):
            continue
        out.append(ln)
    return "\n".join(out).strip()
