"""Legal library: chunking, indexing and hybrid search (meaning + exact keywords)."""
import re

import numpy as np

import config
from app import ollama_client
from app.db import get_db

DOC_TYPES = ["Act", "Rule", "Circular", "Notification", "Resolution",
             "High Court Judgment", "Supreme Court Judgment", "Past Reply", "Other"]
STATUSES = ["In force", "Amended", "Superseded"]


# ---------------------------------------------------------------- chunking --
def split_chunks(text, size=None, overlap=None):
    """Split text into overlapping chunks of ~`size` words, preferring paragraph breaks."""
    size = size or config.CHUNK_WORDS
    overlap = overlap or config.CHUNK_OVERLAP_WORDS
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, cur, cur_len = [], [], 0
    for p in paras:
        words = p.split()
        if len(words) > size:  # very long paragraph: hard split
            if cur:
                chunks.append(" ".join(cur))
                cur, cur_len = [], 0
            step = size - overlap
            for i in range(0, len(words), step):
                chunks.append(" ".join(words[i : i + size]))
            continue
        if cur_len + len(words) > size and cur:
            chunks.append(" ".join(cur))
            tail = " ".join(cur).split()[-overlap:]
            cur, cur_len = tail[:], len(tail)
        cur.extend(words)
        cur_len += len(words)
    if cur:
        chunks.append(" ".join(cur))
    return [c for c in chunks if len(c.split()) >= 5]


# ---------------------------------------------------------------- indexing --
def add_document(meta: dict, text: str, user_id=None, progress=None):
    """Store a document and its embedded chunks. Returns the document id."""
    chunks = split_chunks(text)
    if not chunks:
        raise ValueError("No readable text found in this document.")
    header = f"{meta.get('doc_type', '')} {meta.get('number') or ''} {meta.get('title', '')}".strip()
    if progress:
        progress(f"Embedding {len(chunks)} chunks")
    # Prefix each chunk with the document title so search knows the context.
    vectors = ollama_client.embed([f"{header}\n{c}" for c in chunks])
    with get_db() as db:
        cur = db.execute(
            "INSERT INTO documents(department_id, title, doc_type, number, doc_date, authority, "
            "subject, status, superseded_by, language, filename, pages, uploaded_by) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                meta.get("department_id"), meta["title"], meta["doc_type"], meta.get("number"),
                meta.get("doc_date"), meta.get("authority"), meta.get("subject"),
                meta.get("status") or "In force", meta.get("superseded_by"),
                meta.get("language"), meta.get("filename"), meta.get("pages"), user_id,
            ),
        )
        doc_id = cur.lastrowid
        for i, (c, v) in enumerate(zip(chunks, vectors)):
            vec = np.asarray(v, dtype=np.float32)
            vec /= (np.linalg.norm(vec) or 1.0)
            db.execute(
                "INSERT INTO chunks(document_id, idx, text, embedding) VALUES (?,?,?,?)",
                (doc_id, i, c, vec.tobytes()),
            )
    return doc_id


def delete_document(doc_id):
    with get_db() as db:
        db.execute("DELETE FROM chunks WHERE document_id = ?", (doc_id,))
        db.execute("DELETE FROM documents WHERE id = ?", (doc_id,))


# ------------------------------------------------------------------ search --
def _fts_query(text):
    """Build a safe FTS5 OR-query from the most useful words / numbers in text."""
    tokens = re.findall(r"[\w/.-]+", text, flags=re.UNICODE)
    stop = {"the", "and", "of", "to", "in", "a", "is", "that", "for", "by", "on", "was",
            "with", "as", "be", "has", "are", "this", "which", "it", "from", "said", "or",
            "petitioner", "respondent", "respondents", "hon'ble", "court"}
    keep = []
    for t in tokens:
        t = t.strip(".-/")
        if len(t) < 3 or t.lower() in stop:
            continue
        keep.append('"%s"' % t.replace('"', ""))
    return " OR ".join(dict.fromkeys(keep[:40]))


def search(query, department_id=None, k=None, include_superseded=False):
    """Hybrid search: cosine similarity on embeddings + FTS5 keyword match, fused by rank."""
    k = k or config.TOP_K
    where = ["(d.department_id IS NULL OR d.department_id = ?)"]
    params = [department_id]
    if not include_superseded:
        where.append("d.status != 'Superseded'")
    where_sql = " AND ".join(where)

    with get_db() as db:
        rows = db.execute(
            "SELECT c.id, c.text, c.embedding, d.id AS doc_id, d.title, d.doc_type, d.number, "
            "d.doc_date, d.status, d.subject, d.authority FROM chunks c "
            f"JOIN documents d ON d.id = c.document_id WHERE {where_sql}",
            params,
        ).fetchall()
        if not rows:
            return []
        allowed = {r["id"] for r in rows}

        # 1) keyword ranking (good for circular numbers, section names, exact terms)
        kw_rank = {}
        fq = _fts_query(query)
        if fq:
            try:
                hits = db.execute(
                    "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY rank LIMIT 50",
                    (fq,),
                ).fetchall()
                kw_ids = [h[0] for h in hits if h[0] in allowed]
                kw_rank = {cid: i for i, cid in enumerate(kw_ids)}
            except Exception:
                kw_rank = {}

    # 2) meaning ranking
    qv = np.asarray(ollama_client.embed([query])[0], dtype=np.float32)
    qv /= (np.linalg.norm(qv) or 1.0)
    mat = np.vstack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
    sims = mat @ qv
    order = np.argsort(-sims)
    vec_rank = {rows[i]["id"]: pos for pos, i in enumerate(order[:50])}

    # 3) reciprocal rank fusion
    scores = {}
    for cid, pos in vec_rank.items():
        scores[cid] = scores.get(cid, 0) + 1.0 / (60 + pos)
    for cid, pos in kw_rank.items():
        scores[cid] = scores.get(cid, 0) + 1.0 / (60 + pos)
    by_id = {r["id"]: r for r in rows}
    sim_by_id = {rows[i]["id"]: float(sims[i]) for i in range(len(rows))}

    results, per_doc = [], {}
    for cid in sorted(scores, key=scores.get, reverse=True):
        r = by_id[cid]
        if per_doc.get(r["doc_id"], 0) >= 2:  # at most 2 chunks from one document
            continue
        per_doc[r["doc_id"]] = per_doc.get(r["doc_id"], 0) + 1
        results.append({
            "chunk_id": cid, "doc_id": r["doc_id"], "title": r["title"], "doc_type": r["doc_type"],
            "number": r["number"], "doc_date": r["doc_date"], "status": r["status"],
            "authority": r["authority"], "text": r["text"],
            "similarity": round(sim_by_id[cid], 3),
        })
        if len(results) >= k:
            break
    return results


def cite_label(src):
    parts = [src["doc_type"]]
    if src.get("number"):
        parts.append(f"No. {src['number']}")
    parts.append(src["title"])
    if src.get("doc_date"):
        parts.append(f"dated {src['doc_date']}")
    return ", ".join(parts)
