"""Paragraph-wise draft reply generation with Gemma 4 + retrieved legal documents."""
import json
import re
import threading
import traceback

import config
from app import library, ollama_client
from app.db import audit, get_db

STANCES = ["Admitted", "Partly admitted", "Denied", "Matter of record",
           "Not within knowledge", "Legal submission"]

SYSTEM_PROMPT = """You are a legal drafting assistant for the Government of Jharkhand. You help a \
government advocate prepare the State's para-wise reply (counter-affidavit / Statement of Facts) to \
a writ petition or service matter.

Strict rules:
1. Reply ONLY to the single petition paragraph you are given.
2. Use ONLY the numbered SOURCES provided. Cite them inline as [S1], [S2] etc.
3. NEVER invent judgments, case names, citations, circular numbers, dates or facts. If no source \
supports a point, write: "No supporting provision found in the library - advocate to verify."
4. Facts about the petitioner's service (dates, posts, orders) that are not in the sources must be \
marked "[to be verified from service records]".
5. Write in formal Indian legal English, in the voice of the answering respondents ("It is \
humbly submitted that...", "The contents of paragraph X are denied/admitted to the extent...").
6. Be concise: 60 to 220 words.

Return JSON only, with these keys:
{"issue": "the legal issue raised in this paragraph, in one sentence",
 "stance": one of %s,
 "reply": "the draft reply text with [S#] citations",
 "sources_used": ["S1", ...],
 "advocate_check": "what the advocate should verify before filing (one sentence)"}
""" % json.dumps(STANCES)


# ----------------------------------------------------------- paragraphs --
_DEV = str.maketrans("०१२३४५६७८९", "0123456789")
_PARA_RE = re.compile(r"^\s*(?:para(?:graph)?\s*)?([0-9०-९]{1,3})\s*[.)]\s+", re.I | re.M)


def split_petition(text):
    """Split a petition into its numbered paragraphs. Returns list of (para_no, text)."""
    matches = []
    expected = 1
    for m in _PARA_RE.finditer(text):
        n = int(m.group(1).translate(_DEV))
        if n == expected:  # accept only the next number in sequence
            matches.append((n, m.start(), m.end()))
            expected += 1
    paras = []
    if len(matches) >= 2:
        for i, (n, start, body_start) in enumerate(matches):
            end = matches[i + 1][1] if i + 1 < len(matches) else len(text)
            body = text[body_start:end].strip()
            if body:
                paras.append((str(n), body))
        # Text after the last para often holds the PRAYER; keep it in the last para.
        return paras
    # Fallback: blank-line separated blocks of reasonable length
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if len(b.split()) >= 15]
    return [(str(i + 1), b) for i, b in enumerate(blocks)]


# ------------------------------------------------------- citation check --
_CITATION_RE = re.compile(
    r"(AIR\s*\d{4}\s*[A-Za-z]+\s*\d+"
    r"|\(\d{4}\)\s*\d+\s*SCC\s*\d+"
    r"|\d{4}\s*\(\d+\)\s*[A-Z]{2,}\w*\s*\d+"
    r"|[A-Z][\w.&]+(?:\s+[A-Z][\w.&]+){0,4}\s+(?:v\.|vs\.?|versus)\s+[A-Z][\w.&]+(?:\s+[A-Z][\w.&]+){0,4}"
    r"|(?:Memo|Letter|Circular|Notification|Resolution)\s*No\.?\s*[\w/-]+)"
)


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def check_citations(result, sources, petition_para):
    flags = []
    valid = {f"S{i + 1}" for i in range(len(sources))}
    used = [s for s in result.get("sources_used", []) if isinstance(s, str)]
    for s in used:
        if s not in valid:
            flags.append(f"Cites {s}, which was not provided")
    for s in set(re.findall(r"\[(S\d+)\]", result.get("reply", ""))):
        if s not in valid:
            flags.append(f"Reply mentions [{s}], which does not exist")
    haystack = _norm(" ".join(x["text"] + " " + (x.get("number") or "") + " " + x["title"]
                              for x in sources) + " " + petition_para)
    for c in set(_CITATION_RE.findall(result.get("reply", ""))):
        c = re.sub(r"^(?:See|In|Also|Cf\.?|As held in)\s+", "", c.strip())
        if _norm(c) and _norm(c) not in haystack:
            flags.append(f"Possible made-up citation: \"{c.strip()}\" is not in the library - verify")
    if not used and result.get("stance") not in ("Admitted", "Matter of record", "Not within knowledge"):
        flags.append("No library source used - advocate to verify the legal basis")
    return flags


# ---------------------------------------------------------- generation --
def _sources_block(sources):
    if not sources:
        return "SOURCES: none found in the library for this paragraph."
    lines = ["SOURCES:"]
    for i, s in enumerate(sources):
        lines.append(f"[S{i + 1}] {library.cite_label(s)} (status: {s['status']})\n{s['text']}")
    return "\n\n".join(lines)


def draft_paragraph(case, para_no, para_text):
    query = f"{case.get('subject') or ''}\n{para_text}"
    sources = library.search(query, department_id=case["department_id"])
    user_msg = (
        f"CASE: {case['case_no']} - {case.get('title') or ''}\n"
        f"Court: {case.get('court') or 'High Court of Jharkhand'}\n"
        f"Subject: {case.get('subject') or 'Service matter'}\n"
        f"Answering department: {case['department_name']}\n\n"
        f"{_sources_block(sources)}\n\n"
        f"PETITION PARAGRAPH {para_no}:\n{para_text}\n\n"
        f"Draft the State's reply to paragraph {para_no} as JSON."
    )
    result = ollama_client.chat(
        [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user_msg}],
        json_mode=True,
    )
    if "_raw" in result:  # model did not return valid JSON
        result = {"issue": "", "stance": "", "reply": result["_raw"], "sources_used": [],
                  "advocate_check": "Model output was not structured; review carefully."}
    flags = check_citations(result, sources, para_text)
    if result.get("advocate_check"):
        flags.insert(0, "Check: " + str(result["advocate_check"]))
    refs = []
    for s in result.get("sources_used", []):
        m = re.fullmatch(r"S(\d+)", str(s))
        if m and 0 < int(m.group(1)) <= len(sources):
            src = sources[int(m.group(1)) - 1]
            refs.append({"id": s, "doc_id": src["doc_id"], "label": library.cite_label(src),
                         "status": src["status"]})
    retrieved = [{"id": f"S{i + 1}", "doc_id": s["doc_id"], "label": library.cite_label(s),
                  "similarity": s["similarity"], "excerpt": s["text"][:600]}
                 for i, s in enumerate(sources)]
    stance = result.get("stance") if result.get("stance") in STANCES else (result.get("stance") or "")
    return {
        "issue": str(result.get("issue") or ""),
        "stance": str(stance),
        "draft_text": str(result.get("reply") or ""),
        "refs": refs,
        "retrieved": retrieved,
        "flags": flags,
    }


def _set_case(case_id, **fields):
    sets = ", ".join(f"{k} = ?" for k in fields)
    with get_db() as db:
        db.execute(f"UPDATE cases SET {sets} WHERE id = ?", (*fields.values(), case_id))


def generate_case(case_id, user_id=None):
    """Generate drafts for every paragraph of a case (runs in a background thread)."""
    try:
        with get_db() as db:
            case = dict(db.execute(
                "SELECT c.*, d.name AS department_name FROM cases c "
                "JOIN departments d ON d.id = c.department_id WHERE c.id = ?", (case_id,)
            ).fetchone())
        paras = split_petition(case["petition_text"] or "")
        if not paras:
            raise ValueError("Could not find any paragraphs in the petition text.")
        with get_db() as db:
            db.execute("DELETE FROM paragraphs WHERE case_id = ?", (case_id,))
            for seq, (no, text) in enumerate(paras):
                db.execute(
                    "INSERT INTO paragraphs(case_id, para_no, seq, petition_text) VALUES (?,?,?,?)",
                    (case_id, no, seq, text),
                )
            rows = db.execute("SELECT id, para_no, petition_text FROM paragraphs "
                              "WHERE case_id = ? ORDER BY seq", (case_id,)).fetchall()
        for i, row in enumerate(rows):
            _set_case(case_id, progress=f"Drafting paragraph {i + 1} of {len(rows)}")
            try:
                d = draft_paragraph(case, row["para_no"], row["petition_text"])
            except ollama_client.OllamaError:
                raise
            except Exception as e:  # keep going with the other paragraphs
                d = {"issue": "", "stance": "", "draft_text": "", "refs": [], "retrieved": [],
                     "flags": [f"Drafting failed for this paragraph: {e}"]}
            with get_db() as db:
                db.execute(
                    "UPDATE paragraphs SET issue=?, stance=?, draft_text=?, final_text=?, refs=?, "
                    "retrieved=?, flags=? WHERE id=?",
                    (d["issue"], d["stance"], d["draft_text"], d["draft_text"],
                     json.dumps(d["refs"], ensure_ascii=False),
                     json.dumps(d["retrieved"], ensure_ascii=False),
                     json.dumps(d["flags"], ensure_ascii=False), row["id"]),
                )
        _set_case(case_id, status="Draft ready", progress=f"{len(rows)} paragraphs drafted")
        with get_db() as db:
            audit(db, user_id, "draft_generated", case_id, f"{len(rows)} paragraphs, model {config.LLM_MODEL}")
    except Exception as e:
        traceback.print_exc()
        _set_case(case_id, status="Error", progress=str(e)[:500])


def start_generation(case_id, user_id=None):
    _set_case(case_id, status="Generating", progress="Starting...")
    t = threading.Thread(target=generate_case, args=(case_id, user_id), daemon=True)
    t.start()
    return t
