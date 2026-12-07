"""
Add many documents to the legal library at once.

1. Put the files in one folder (e.g. D:\\LegalAI\\data\\raw).
2. Create a CSV file (open in Excel, save as CSV UTF-8) with these columns:
     file,title,doc_type,number,doc_date,authority,subject,status,language,department
   - file: file name relative to the folder (e.g. circulars\\pension_2019.pdf)
   - doc_type: Act / Rule / Circular / Notification / Resolution /
               High Court Judgment / Supreme Court Judgment / Past Reply / Other
   - status: In force / Amended / Superseded
   - department: exact department name, or leave blank for "all departments"
3. Run:
     python scripts\\ingest_folder.py D:\\LegalAI\\data\\raw D:\\LegalAI\\data\\metadata.csv
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import extract, library  # noqa: E402
from app.db import get_db, init_db  # noqa: E402


def main(folder, csv_path):
    init_db()
    folder = Path(folder)
    with get_db() as db:
        depts = {r["name"].lower(): r["id"] for r in db.execute("SELECT * FROM departments")}
        existing = {r["filename"] for r in db.execute("SELECT filename FROM documents")}
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    ok = failed = skipped = 0
    for i, row in enumerate(rows, 1):
        name = (row.get("file") or "").strip()
        path = folder / name
        label = f"[{i}/{len(rows)}] {name}"
        if not name or not path.exists():
            print(f"{label}: file not found - skipped")
            failed += 1
            continue
        if name in existing:
            print(f"{label}: already in library - skipped")
            skipped += 1
            continue
        dept_name = (row.get("department") or "").strip().lower()
        if dept_name and dept_name not in depts:
            print(f"{label}: unknown department '{row['department']}' - skipped")
            failed += 1
            continue
        try:
            text, pages = extract.extract_text(path, progress=lambda m: print(f"   {m}"))
            meta = {
                "title": (row.get("title") or path.stem).strip(),
                "doc_type": (row.get("doc_type") or "Other").strip(),
                "number": row.get("number") or None, "doc_date": row.get("doc_date") or None,
                "authority": row.get("authority") or None, "subject": row.get("subject") or None,
                "status": (row.get("status") or "In force").strip(),
                "language": row.get("language") or None, "filename": name, "pages": pages,
                "department_id": depts.get(dept_name) if dept_name else None,
            }
            doc_id = library.add_document(meta, text)
            print(f"{label}: added (id {doc_id}, {len(text.split())} words)")
            ok += 1
        except Exception as e:
            print(f"{label}: FAILED - {e}")
            failed += 1
    print(f"\nDone. Added {ok}, skipped {skipped}, failed {failed}.")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    main(sys.argv[1], sys.argv[2])
