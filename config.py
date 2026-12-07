"""
Central settings for the Legal AI Assistant.
Change values here, or set them as environment variables (see .env.example).
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _env(name, default):
    return os.environ.get(name, default)


# --- Ollama / models -------------------------------------------------------
OLLAMA_URL = _env("OLLAMA_URL", "http://localhost:11434")

# Main drafting model. Pick by GPU memory (VRAM):
#   gemma4:e4b  -> ~8-10 GB VRAM (default "gemma4")
#   gemma4:12b  -> ~10-12 GB VRAM  (recommended starting point)
#   gemma4:26b  -> ~16-20 GB VRAM
#   gemma4:31b  -> ~24 GB VRAM
LLM_MODEL = _env("LLM_MODEL", "gemma4:12b")

# Embedding model used for searching the legal library (multilingual: Hindi + English)
EMBED_MODEL = _env("EMBED_MODEL", "bge-m3")

# Context window given to the model (tokens). Higher = more memory.
NUM_CTX = int(_env("NUM_CTX", "16384"))
TEMPERATURE = float(_env("TEMPERATURE", "0.2"))
REQUEST_TIMEOUT = int(_env("REQUEST_TIMEOUT", "600"))  # seconds

# --- Retrieval ---------------------------------------------------------------
CHUNK_WORDS = int(_env("CHUNK_WORDS", "350"))
CHUNK_OVERLAP_WORDS = int(_env("CHUNK_OVERLAP_WORDS", "60"))
TOP_K = int(_env("TOP_K", "5"))

# --- OCR (scanned pages) -------------------------------------------------------
# "tesseract": Tesseract OCR (default, fast, Hindi + English).
# "auto": Tesseract if installed, otherwise Gemma 4 vision reads the page (slow).
# "gemma": Gemma 4 vision only.  "off": no OCR.
OCR_MODE = _env("OCR_MODE", "tesseract")
TESSERACT_CMD = _env("TESSERACT_CMD", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
# English first: with "hin+eng" Tesseract drops the digit 1 in dates and numbers.
TESSERACT_LANG = _env("TESSERACT_LANG", "eng+hin")
# Language files downloaded by scripts/setup_ocr.py (no admin rights needed)
TESSDATA_DIR = Path(_env("TESSDATA_DIR", str(BASE_DIR / "tessdata")))
OCR_DPI = int(_env("OCR_DPI", "300"))
OCR_WORKERS = int(_env("OCR_WORKERS", str(max(1, min(4, (os.cpu_count() or 2) // 2)))))

# --- Storage -------------------------------------------------------------------
DATA_DIR = Path(_env("DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = DATA_DIR / "legal_ai.db"
UPLOAD_DIR = DATA_DIR / "uploads"
EXPORT_DIR = DATA_DIR / "exports"

# --- Web app -------------------------------------------------------------------
HOST = _env("HOST", "127.0.0.1")
PORT = int(_env("PORT", "8000"))

for d in (DATA_DIR, UPLOAD_DIR, EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Session secret: generated once and kept in data/secret.key
_key_file = DATA_DIR / "secret.key"
if "SECRET_KEY" in os.environ:
    SECRET_KEY = os.environ["SECRET_KEY"]
else:
    if not _key_file.exists():
        import secrets as _secrets
        _key_file.write_text(_secrets.token_hex(32))
    SECRET_KEY = _key_file.read_text().strip()
