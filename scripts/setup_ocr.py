"""
Set up Tesseract OCR for Hindi + English.

Downloads the language files into the app's own "tessdata" folder (no admin rights needed)
and checks that Tesseract can read them.

Usage:
    python scripts\\setup_ocr.py           standard models (good speed and accuracy)
    python scripts\\setup_ocr.py --best    "best" models (more accurate, about 2x slower)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests  # noqa: E402

import config  # noqa: E402
from app import ocr  # noqa: E402

LANGS = ["eng", "hin"]
REPOS = {
    "standard": "https://github.com/tesseract-ocr/tessdata/raw/main/{}.traineddata",
    "best": "https://github.com/tesseract-ocr/tessdata_best/raw/main/{}.traineddata",
}


def download(url, dest):
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        tmp = dest.with_suffix(".part")
        size = 0
        with tmp.open("wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
                size += len(chunk)
        tmp.replace(dest)
    return size


def main():
    flavour = "best" if "--best" in sys.argv else "standard"
    print(f"Tesseract OCR setup ({flavour} models)\n")

    s = ocr.check(force=True)
    if not s["cmd"]:
        print("Tesseract is not installed.\n"
              "Install it with:  winget install -e --id UB-Mannheim.TesseractOCR\n"
              "or download from https://github.com/UB-Mannheim/tesseract/wiki , then run this again.")
        sys.exit(1)
    print(f"Tesseract found: {s['cmd']}")

    config.TESSDATA_DIR.mkdir(parents=True, exist_ok=True)
    force = "--best" in sys.argv or "--force" in sys.argv
    for lang in LANGS:
        dest = config.TESSDATA_DIR / f"{lang}.traineddata"
        if dest.exists() and not force:
            print(f"  {lang}: already present")
            continue
        url = REPOS[flavour].format(lang)
        print(f"  {lang}: downloading ...", end="", flush=True)
        try:
            size = download(url, dest)
            print(f" {size / 1e6:.1f} MB")
        except Exception as e:
            print(f" FAILED ({e})")
            print(f"    Download it manually from {url}\n    and save it into {config.TESSDATA_DIR}")

    s = ocr.check(force=True)
    print(f"\nLanguages available: {', '.join(s['langs']) or 'none'}")
    if s["error"]:
        print("PROBLEM:", s["error"])
        sys.exit(1)
    print(f"OCR ready. Using languages: {s['lang']}")


if __name__ == "__main__":
    main()
