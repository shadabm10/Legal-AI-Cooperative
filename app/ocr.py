"""Tesseract OCR (Hindi + English) for scanned petitions and legal documents."""
import io
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import config

try:
    import pytesseract
    from PIL import Image, ImageOps
except ImportError:  # pragma: no cover
    pytesseract = None
    Image = ImageOps = None

# Usual install locations on Windows (UB Mannheim installer / winget)
_CANDIDATES = [
    config.TESSERACT_CMD,
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
    os.path.expandvars(r"%LOCALAPPDATA%\Tesseract-OCR\tesseract.exe"),
]

_state = {"checked": False, "cmd": None, "langs": [], "lang": None, "tessdata": None, "error": None}


def _find_cmd():
    for c in _CANDIDATES:
        if c and Path(c).exists():
            return c
    return shutil.which("tesseract")


def _tessdata_dir():
    """Use the app's own tessdata folder if it has language files (no admin rights needed)."""
    d = config.TESSDATA_DIR
    if d.exists() and any(d.glob("*.traineddata")):
        return d
    return None


def _list_langs(cmd, tessdata):
    args = [cmd, "--list-langs"]
    if tessdata:
        args[1:1] = ["--tessdata-dir", str(tessdata)]
    out = subprocess.run(args, capture_output=True, text=True, timeout=30,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    lines = (out.stdout + out.stderr).splitlines()
    return [ln.strip() for ln in lines if ln.strip() and " " not in ln.strip() and not ln.startswith("List")]


def check(force=False):
    """Find Tesseract and the installed languages. Result is cached."""
    if _state["checked"] and not force:
        return _state
    _state.update(checked=True, cmd=None, langs=[], lang=None, tessdata=None, error=None)
    if pytesseract is None:
        _state["error"] = "Python package 'pytesseract' is not installed (run setup.bat again)."
        return _state
    cmd = _find_cmd()
    if not cmd:
        _state["error"] = ("Tesseract is not installed. Run setup.bat again, or install it from "
                           "https://github.com/UB-Mannheim/tesseract/wiki")
        return _state
    pytesseract.pytesseract.tesseract_cmd = cmd
    tessdata = _tessdata_dir()
    if tessdata:
        # Point Tesseract at the app's language files through the environment, not the
        # command line: a folder path with spaces breaks pytesseract's argument parsing on Windows.
        os.environ["TESSDATA_PREFIX"] = str(tessdata)
    try:
        langs = _list_langs(cmd, tessdata)
    except Exception as e:
        _state["error"] = f"Tesseract found but could not run: {e}"
        return _state
    wanted = [l for l in config.TESSERACT_LANG.split("+") if l]
    have = [l for l in wanted if l in langs]
    missing = [l for l in wanted if l not in langs]
    _state.update(cmd=cmd, langs=langs, tessdata=str(tessdata) if tessdata else None,
                  lang="+".join(have) if have else None)
    if missing:
        _state["error"] = (f"Tesseract language data missing: {', '.join(missing)}. "
                           "Run:  python scripts\\setup_ocr.py")
    if not have:
        _state["lang"] = None
    return _state


def available():
    s = check()
    return bool(s["cmd"] and s["lang"])


def _prepare(png_bytes):
    img = Image.open(io.BytesIO(png_bytes))
    img = ImageOps.grayscale(img)
    img = ImageOps.autocontrast(img)
    return img


def ocr_image(png_bytes: bytes) -> str:
    s = check()
    if not s["cmd"] or not s["lang"]:
        raise RuntimeError(s["error"] or "Tesseract OCR is not available.")
    cfg = "--oem 1 --psm 3 -c preserve_interword_spaces=1"
    return pytesseract.image_to_string(_prepare(png_bytes), lang=s["lang"], config=cfg)


def ocr_many(images, on_page=None):
    """OCR several page images in parallel (Tesseract runs as separate processes).
    `on_page()` is called after each page is finished."""
    results = [""] * len(images)
    workers = max(1, min(config.OCR_WORKERS, len(images)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(ocr_image, img): i for i, img in enumerate(images)}
        for fut in as_completed(futures):
            results[futures[fut]] = fut.result()
            if on_page:
                on_page()
    return results
