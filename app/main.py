"""Web application: login, cases, AI drafting, advocate review, library, users, evaluation."""
import json
import shutil
import threading
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

import config
from app import auth, drafting, export, extract, library, ocr, ollama_client
from app.db import audit, get_db, init_db

APP_DIR = Path(__file__).resolve().parent
app = FastAPI(title="Jharkhand Government Legal AI Assistant")
app.add_middleware(SessionMiddleware, secret_key=config.SECRET_KEY, max_age=8 * 3600)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
templates = Jinja2Templates(directory=APP_DIR / "templates")
templates.env.filters["fromjson"] = lambda s: json.loads(s) if s else []

init_db()

# simple in-memory list of library indexing jobs
JOBS: dict[str, dict] = {}


class LoginRequired(Exception):
    pass


@app.exception_handler(LoginRequired)
async def _login_required(request, exc):
    return RedirectResponse("/login", status_code=303)


def current_user(request: Request, roles=None):
    uid = request.session.get("uid")
    user = auth.get_user(uid) if uid else None
    if not user:
        raise LoginRequired()
    if roles and user["role"] not in roles:
        raise HTTPException(403, "You do not have permission for this action.")
    return user


def render(request, name, user=None, **ctx):
    flash = request.session.pop("flash", None)
    return templates.TemplateResponse(
        request, name, {"user": user, "flash": flash, "config": config, **ctx}
    )


def flash(request, msg, kind="ok"):
    request.session["flash"] = {"msg": msg, "kind": kind}


def departments():
    with get_db() as db:
        return [dict(r) for r in db.execute("SELECT * FROM departments ORDER BY id")]


def load_case(case_id, user):
    with get_db() as db:
        row = db.execute(
            "SELECT c.*, d.name AS department_name, u.full_name AS created_by_name, "
            "a.full_name AS approved_by_name FROM cases c "
            "JOIN departments d ON d.id = c.department_id "
            "LEFT JOIN users u ON u.id = c.created_by "
            "LEFT JOIN users a ON a.id = c.approved_by WHERE c.id = ?", (case_id,)
        ).fetchone()
    if not row:
        raise HTTPException(404, "Case not found")
    case = dict(row)
    if user["role"] != "admin" and user["department_id"] and case["department_id"] != user["department_id"]:
        raise HTTPException(403, "This case belongs to another department.")
    return case


def load_paragraphs(case_id):
    with get_db() as db:
        return [dict(r) for r in db.execute(
            "SELECT * FROM paragraphs WHERE case_id = ? ORDER BY seq", (case_id,))]


def save_upload(upload: UploadFile, subdir):
    folder = config.UPLOAD_DIR / subdir
    folder.mkdir(parents=True, exist_ok=True)
    ext = Path(upload.filename or "").suffix.lower()
    if ext not in extract.SUPPORTED:
        raise HTTPException(400, f"Unsupported file type '{ext}'. Use PDF, DOCX, TXT or an image.")
    dest = folder / f"{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}{ext}"
    with dest.open("wb") as f:
        shutil.copyfileobj(upload.file, f)
    return dest


# ------------------------------------------------------------------ auth --
@app.get("/")
def home(request: Request):
    return RedirectResponse("/dashboard" if request.session.get("uid") else "/login", 303)


@app.get("/login")
def login_page(request: Request):
    return render(request, "login.html")


@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    user = auth.authenticate(username, password)
    if not user:
        flash(request, "Wrong user ID or password.", "error")
        return RedirectResponse("/login", 303)
    request.session["uid"] = user["id"]
    with get_db() as db:
        audit(db, user["id"], "login")
    return RedirectResponse("/dashboard", 303)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", 303)


# ------------------------------------------------------------- dashboard --
@app.get("/dashboard")
def dashboard(request: Request, status: str = "", q: str = ""):
    user = current_user(request)
    sql = ("SELECT c.*, d.name AS department_name, "
           "(SELECT COUNT(*) FROM paragraphs p WHERE p.case_id = c.id) AS n_paras "
           "FROM cases c JOIN departments d ON d.id = c.department_id WHERE 1=1")
    params = []
    if user["role"] != "admin" and user["department_id"]:
        sql += " AND c.department_id = ?"
        params.append(user["department_id"])
    if status:
        sql += " AND c.status = ?"
        params.append(status)
    if q:
        sql += " AND (c.case_no LIKE ? OR c.title LIKE ? OR c.petitioner LIKE ? OR c.subject LIKE ?)"
        params += [f"%{q}%"] * 4
    sql += " ORDER BY c.id DESC"
    with get_db() as db:
        cases = [dict(r) for r in db.execute(sql, params)]
        n_docs = db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    counts = {}
    for c in cases:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    return render(request, "dashboard.html", user, cases=cases, counts=counts, status=status,
                  q=q, n_docs=n_docs, ollama=ollama_client.status(), ocr_state=ocr.check(force=True))


# ----------------------------------------------------------------- cases --
@app.get("/cases/new")
def new_case_page(request: Request):
    user = current_user(request)
    return render(request, "case_new.html", user, departments=departments())


def _read_petition(case_id, path):
    try:
        def prog(msg):
            with get_db() as db:
                db.execute("UPDATE cases SET progress = ? WHERE id = ?", (msg, case_id))
        text, _ = extract.extract_text(path, progress=prog)
        with get_db() as db:
            db.execute("UPDATE cases SET petition_text = ?, status = 'Registered', progress = ? "
                       "WHERE id = ?", (text, f"Petition read: {len(text.split())} words", case_id))
    except Exception as e:
        with get_db() as db:
            db.execute("UPDATE cases SET status = 'Error', progress = ? WHERE id = ?",
                       (f"Could not read petition: {e}", case_id))


@app.post("/cases/new")
def create_case(
    request: Request,
    case_no: str = Form(...), title: str = Form(""), petitioner: str = Form(""),
    respondent: str = Form("The State of Jharkhand & Ors."), court: str = Form("High Court of Jharkhand at Ranchi"),
    subject: str = Form(""), filing_date: str = Form(""), notes: str = Form(""),
    department_id: int = Form(None), petition_text: str = Form(""),
    petition_file: UploadFile = File(None),
):
    user = current_user(request)
    dept = department_id if user["role"] == "admin" and department_id else user["department_id"]
    if not dept:
        raise HTTPException(400, "Select a department.")
    has_file = petition_file is not None and petition_file.filename
    if not has_file and not petition_text.strip():
        flash(request, "Upload the petition file or paste its text.", "error")
        return RedirectResponse("/cases/new", 303)
    path = save_upload(petition_file, "petitions") if has_file else None
    with get_db() as db:
        cur = db.execute(
            "INSERT INTO cases(department_id, case_no, title, petitioner, respondent, court, subject, "
            "filing_date, notes, petition_file, petition_text, status, created_by) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (dept, case_no.strip(), title, petitioner, respondent, court, subject, filing_date, notes,
             str(path) if path else None, petition_text.strip() or None,
             "Reading petition" if path and not petition_text.strip() else "Registered", user["id"]),
        )
        case_id = cur.lastrowid
        audit(db, user["id"], "case_registered", case_id, case_no)
    if path and not petition_text.strip():
        threading.Thread(target=_read_petition, args=(case_id, path), daemon=True).start()
    flash(request, "Case registered. Check the petition text, then click Generate draft.")
    return RedirectResponse(f"/cases/{case_id}", 303)


@app.get("/cases/{case_id}")
def case_page(request: Request, case_id: int):
    user = current_user(request)
    case = load_case(case_id, user)
    paras = load_paragraphs(case_id)
    preview = drafting.split_petition(case["petition_text"] or "") if not paras else []
    return render(request, "case.html", user, case=case, paras=paras, preview=preview,
                  stances=drafting.STANCES)


@app.get("/cases/{case_id}/status")
def case_status(request: Request, case_id: int):
    user = current_user(request)
    case = load_case(case_id, user)
    return JSONResponse({"status": case["status"], "progress": case["progress"]})


@app.post("/cases/{case_id}/text")
def update_text(request: Request, case_id: int, petition_text: str = Form(...)):
    user = current_user(request)
    load_case(case_id, user)
    with get_db() as db:
        db.execute("UPDATE cases SET petition_text = ? WHERE id = ?", (petition_text, case_id))
        audit(db, user["id"], "petition_text_edited", case_id)
    flash(request, "Petition text saved.")
    return RedirectResponse(f"/cases/{case_id}", 303)


@app.post("/cases/{case_id}/generate")
def generate(request: Request, case_id: int):
    user = current_user(request)
    case = load_case(case_id, user)
    if case["status"] in ("Generating", "Reading petition"):
        flash(request, "Already in progress.", "error")
    elif case["status"] == "Approved":
        flash(request, "This reply is already approved. Re-generating is not allowed.", "error")
    elif not (case["petition_text"] or "").strip():
        flash(request, "The petition text is empty.", "error")
    else:
        drafting.start_generation(case_id, user["id"])
    return RedirectResponse(f"/cases/{case_id}", 303)


@app.post("/cases/{case_id}/review")
async def save_review(request: Request, case_id: int):
    user = current_user(request, roles=("admin", "advocate", "officer"))
    case = load_case(case_id, user)
    if case["status"] == "Approved":
        raise HTTPException(400, "Approved replies cannot be edited.")
    form = await request.form()
    now = datetime.now().isoformat(timespec="seconds")
    with get_db() as db:
        for p in load_paragraphs(case_id):
            pid = p["id"]
            final = form.get(f"final_{pid}")
            if final is None:
                continue
            db.execute(
                "UPDATE paragraphs SET final_text=?, stance=?, review_score=?, review_comment=?, "
                "reviewed_by=?, reviewed_at=? WHERE id=?",
                (final, form.get(f"stance_{pid}") or p["stance"], form.get(f"score_{pid}") or None,
                 form.get(f"comment_{pid}") or None, user["id"], now, pid),
            )
        db.execute("UPDATE cases SET status = 'Under review' WHERE id = ?", (case_id,))
        audit(db, user["id"], "review_saved", case_id)
    flash(request, "Review saved.")
    return RedirectResponse(f"/cases/{case_id}#review", 303)


@app.post("/cases/{case_id}/approve")
def approve(request: Request, case_id: int):
    user = current_user(request, roles=("admin", "advocate"))
    load_case(case_id, user)
    paras = load_paragraphs(case_id)
    unscored = [p["para_no"] for p in paras if not p["review_score"]]
    if unscored:
        flash(request, "Score every paragraph before approving. Missing: para " + ", ".join(unscored), "error")
        return RedirectResponse(f"/cases/{case_id}#review", 303)
    with get_db() as db:
        db.execute("UPDATE cases SET status='Approved', approved_by=?, approved_at=? WHERE id=?",
                   (user["id"], datetime.now().isoformat(timespec="seconds"), case_id))
        audit(db, user["id"], "approved", case_id)
    flash(request, "Reply approved. You can now download the final Word file.")
    return RedirectResponse(f"/cases/{case_id}", 303)


@app.post("/cases/{case_id}/reopen")
def reopen(request: Request, case_id: int):
    user = current_user(request, roles=("admin", "advocate"))
    load_case(case_id, user)
    with get_db() as db:
        db.execute("UPDATE cases SET status='Under review', approved_by=NULL, approved_at=NULL WHERE id=?",
                   (case_id,))
        audit(db, user["id"], "reopened", case_id)
    return RedirectResponse(f"/cases/{case_id}", 303)


@app.get("/cases/{case_id}/export")
def export_docx(request: Request, case_id: int):
    user = current_user(request)
    case = load_case(case_id, user)
    paras = load_paragraphs(case_id)
    if not paras:
        raise HTTPException(400, "Generate a draft first.")
    path = export.export_case(case, paras, case["approved_by_name"] if case["status"] == "Approved" else None)
    with get_db() as db:
        audit(db, user["id"], "exported", case_id)
    return FileResponse(path, filename=path.name,
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


# --------------------------------------------------------------- library --
def _ingest_job(job_id, path, meta, user_id):
    job = JOBS[job_id]
    try:
        job["state"] = "Reading file"
        text, pages = extract.extract_text(path, progress=lambda m: job.update(state=m))
        meta["pages"] = pages
        job["state"] = "Indexing"
        doc_id = library.add_document(meta, text, user_id, progress=lambda m: job.update(state=m))
        job.update(state="Done", doc_id=doc_id)
    except Exception as e:
        job.update(state=f"Failed: {e}")


@app.get("/library")
def library_page(request: Request, dept: str = "", doc_type: str = "", q: str = ""):
    user = current_user(request)
    sql = ("SELECT d.*, dp.name AS department_name, (SELECT COUNT(*) FROM chunks c WHERE c.document_id = d.id) AS n_chunks "
           "FROM documents d LEFT JOIN departments dp ON dp.id = d.department_id WHERE 1=1")
    params = []
    if dept == "all":
        sql += " AND d.department_id IS NULL"
    elif dept:
        sql += " AND d.department_id = ?"
        params.append(int(dept))
    if doc_type:
        sql += " AND d.doc_type = ?"
        params.append(doc_type)
    if q:
        sql += " AND (d.title LIKE ? OR d.number LIKE ? OR d.subject LIKE ?)"
        params += [f"%{q}%"] * 3
    sql += " ORDER BY d.id DESC"
    with get_db() as db:
        docs = [dict(r) for r in db.execute(sql, params)]
    return render(request, "library.html", user, docs=docs, departments=departments(),
                  doc_types=library.DOC_TYPES, statuses=library.STATUSES, jobs=JOBS,
                  dept=dept, doc_type=doc_type, q=q)


@app.post("/library/upload")
def library_upload(
    request: Request, file: UploadFile = File(...), title: str = Form(...), doc_type: str = Form(...),
    number: str = Form(""), doc_date: str = Form(""), authority: str = Form(""), subject: str = Form(""),
    status: str = Form("In force"), language: str = Form(""), department_id: str = Form(""),
):
    user = current_user(request, roles=("admin", "advocate"))
    path = save_upload(file, "library")
    meta = {
        "title": title.strip(), "doc_type": doc_type, "number": number or None, "doc_date": doc_date or None,
        "authority": authority or None, "subject": subject or None, "status": status,
        "language": language or None, "filename": file.filename,
        "department_id": int(department_id) if department_id else None,
    }
    job_id = uuid.uuid4().hex[:8]
    JOBS[job_id] = {"title": meta["title"], "state": "Queued", "started": datetime.now().strftime("%H:%M")}
    threading.Thread(target=_ingest_job, args=(job_id, path, meta, user["id"]), daemon=True).start()
    flash(request, f"'{title}' is being added to the library. Refresh in a minute.")
    return RedirectResponse("/library", 303)


@app.post("/library/{doc_id}/status")
def library_status(request: Request, doc_id: int, status: str = Form(...), superseded_by: str = Form("")):
    user = current_user(request, roles=("admin", "advocate"))
    with get_db() as db:
        db.execute("UPDATE documents SET status = ?, superseded_by = ? WHERE id = ?",
                   (status, superseded_by or None, doc_id))
        audit(db, user["id"], "document_status", None, f"doc {doc_id} -> {status}")
    flash(request, "Document status updated.")
    return RedirectResponse("/library", 303)


@app.post("/library/{doc_id}/delete")
def library_delete(request: Request, doc_id: int):
    user = current_user(request, roles=("admin",))
    library.delete_document(doc_id)
    with get_db() as db:
        audit(db, user["id"], "document_deleted", None, f"doc {doc_id}")
    flash(request, "Document deleted.")
    return RedirectResponse("/library", 303)


@app.get("/library/search")
def library_search(request: Request, q: str = "", dept: str = ""):
    user = current_user(request)
    dept_id = int(dept) if dept else user["department_id"]
    results, error = [], None
    if q.strip():
        try:
            results = library.search(q, department_id=dept_id, k=8)
        except ollama_client.OllamaError as e:
            error = str(e)
    return render(request, "search.html", user, q=q, results=results, error=error,
                  departments=departments(), dept=dept)


# ----------------------------------------------------------------- users --
@app.get("/users")
def users_page(request: Request):
    user = current_user(request, roles=("admin",))
    with get_db() as db:
        users = [dict(r) for r in db.execute(
            "SELECT u.*, d.name AS department_name FROM users u "
            "LEFT JOIN departments d ON d.id = u.department_id ORDER BY u.id")]
    return render(request, "users.html", user, users=users, departments=departments(), roles=auth.ROLES)


@app.post("/users")
def users_create(request: Request, username: str = Form(...), full_name: str = Form(""),
                 password: str = Form(...), role: str = Form(...), department_id: str = Form("")):
    admin = current_user(request, roles=("admin",))
    try:
        auth.create_user(username, password, role, int(department_id) if department_id else None, full_name)
        with get_db() as db:
            audit(db, admin["id"], "user_created", None, username)
        flash(request, f"User '{username}' created.")
    except Exception as e:
        flash(request, f"Could not create user: {e}", "error")
    return RedirectResponse("/users", 303)


@app.post("/users/{uid}/toggle")
def users_toggle(request: Request, uid: int):
    admin = current_user(request, roles=("admin",))
    if uid == admin["id"]:
        raise HTTPException(400, "You cannot deactivate yourself.")
    with get_db() as db:
        db.execute("UPDATE users SET active = 1 - active WHERE id = ?", (uid,))
    return RedirectResponse("/users", 303)


@app.post("/departments")
def add_department(request: Request, name: str = Form(...)):
    current_user(request, roles=("admin",))
    with get_db() as db:
        db.execute("INSERT OR IGNORE INTO departments(name) VALUES (?)", (name.strip(),))
    flash(request, f"Department '{name}' added.")
    return RedirectResponse("/users", 303)


# ------------------------------------------------------------ evaluation --
@app.get("/evaluation")
def evaluation(request: Request):
    user = current_user(request, roles=("admin", "advocate"))
    with get_db() as db:
        rows = [dict(r) for r in db.execute(
            "SELECT p.review_score, p.flags, p.draft_text, p.final_text, c.department_id "
            "FROM paragraphs p JOIN cases c ON c.id = p.case_id")]
    total = len(rows)
    scores = {"Usable as is": 0, "Usable with edits": 0, "Rewrite needed": 0, "Not scored": 0}
    made_up = edited = 0
    for r in rows:
        scores[r["review_score"] or "Not scored"] = scores.get(r["review_score"] or "Not scored", 0) + 1
        flags = json.loads(r["flags"] or "[]")
        if any("made-up" in f for f in flags):
            made_up += 1
        if (r["final_text"] or "").strip() != (r["draft_text"] or "").strip():
            edited += 1
    scored = total - scores["Not scored"]
    usable = scores["Usable as is"] + scores["Usable with edits"]
    return render(request, "evaluation.html", user, total=total, scores=scores, scored=scored,
                  usable_pct=round(100 * usable / scored) if scored else None,
                  made_up=made_up, edited=edited)
