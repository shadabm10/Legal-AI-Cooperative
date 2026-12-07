"""Export the reviewed para-wise reply as a Word (.docx) file."""
import json
import re
from datetime import date

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

import config


def _short_ref(label):
    return label


def export_case(case, paragraphs, approved_by_name=None):
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(12)

    def center(text, bold=True, size=12):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(text)
        r.bold = bold
        r.font.size = Pt(size)
        return p

    center(f"IN THE {(case.get('court') or 'HIGH COURT OF JHARKHAND AT RANCHI').upper()}", size=13)
    center(case["case_no"])
    if case.get("petitioner"):
        center(f"{case['petitioner']} ...... Petitioner(s)", bold=False)
        center("Versus", bold=False)
        center(f"{case.get('respondent') or 'The State of Jharkhand & Ors.'} ...... Respondent(s)", bold=False)
    doc.add_paragraph()
    center(f"PARA-WISE REPLY ON BEHALF OF THE RESPONDENTS ({case['department_name'].upper()})")
    doc.add_paragraph()

    all_refs = {}
    for p in paragraphs:
        refs = json.loads(p["refs"] or "[]")
        text = (p["final_text"] or p["draft_text"] or "").strip()
        for r in refs:
            all_refs[r["label"]] = r
            text = text.replace(f"[{r['id']}]", f"({_short_ref(r['label'])})")
        text = re.sub(r"\[S\d+\]", "", text)  # drop any marker that has no source
        h = doc.add_paragraph()
        run = h.add_run(f"Reply to paragraph {p['para_no']}")
        run.bold = True
        if p["stance"]:
            h.add_run(f"  ({p['stance']})").italic = True
        body = doc.add_paragraph(text or "[No reply drafted]")
        body.paragraph_format.first_line_indent = Pt(24)
        body.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    if all_refs:
        doc.add_paragraph()
        doc.add_paragraph().add_run("Documents relied upon").bold = True
        for label in all_refs:
            doc.add_paragraph(label, style="List Number")

    doc.add_paragraph()
    note = doc.add_paragraph()
    r = note.add_run(
        f"Draft prepared with AI assistance on {date.today():%d-%m-%Y}"
        + (f"; reviewed and approved by {approved_by_name}." if approved_by_name
           else "; NOT YET APPROVED by a government advocate.")
    )
    r.italic = True
    r.font.size = Pt(9)

    safe = re.sub(r"[^\w-]+", "_", case["case_no"]).strip("_") or f"case_{case['id']}"
    path = config.EXPORT_DIR / f"Reply_{safe}.docx"
    doc.save(path)
    return path
