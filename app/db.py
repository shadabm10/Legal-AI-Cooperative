"""SQLite database: users, departments, legal library, cases and draft paragraphs."""
import sqlite3
from contextlib import contextmanager

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS departments (
    id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    full_name TEXT,
    pw_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'advocate', 'officer')),
    department_id INTEGER REFERENCES departments(id),
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Legal library: Acts, Rules, Circulars, Notifications, Judgments, Past replies
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    department_id INTEGER REFERENCES departments(id),   -- NULL = applies to all departments
    title TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    number TEXT,
    doc_date TEXT,
    authority TEXT,
    subject TEXT,
    status TEXT NOT NULL DEFAULT 'In force',             -- In force / Amended / Superseded
    superseded_by TEXT,
    language TEXT,
    filename TEXT,
    pages INTEGER,
    uploaded_by INTEGER REFERENCES users(id),
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    text TEXT NOT NULL,
    embedding BLOB
);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text, content='chunks', content_rowid='id', tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;

CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY,
    department_id INTEGER NOT NULL REFERENCES departments(id),
    case_no TEXT NOT NULL,
    title TEXT,
    petitioner TEXT,
    respondent TEXT,
    court TEXT,
    subject TEXT,
    filing_date TEXT,
    notes TEXT,
    petition_file TEXT,
    petition_text TEXT,
    status TEXT NOT NULL DEFAULT 'Registered',
    -- Registered / Generating / Draft ready / Under review / Approved / Error
    progress TEXT,
    created_by INTEGER REFERENCES users(id),
    approved_by INTEGER REFERENCES users(id),
    approved_at TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS paragraphs (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    para_no TEXT NOT NULL,
    seq INTEGER NOT NULL,
    petition_text TEXT NOT NULL,
    issue TEXT,
    stance TEXT,
    draft_text TEXT,          -- what the AI wrote
    final_text TEXT,          -- what the advocate approved (edited)
    refs TEXT,                -- JSON list of sources the AI used
    retrieved TEXT,           -- JSON list of everything retrieved
    flags TEXT,               -- JSON list of warnings (e.g. unknown citation)
    review_score TEXT,        -- Usable as is / Usable with edits / Rewrite needed
    review_comment TEXT,
    reviewed_by INTEGER REFERENCES users(id),
    reviewed_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    user_id INTEGER,
    case_id INTEGER,
    action TEXT NOT NULL,
    detail TEXT,
    ts TEXT DEFAULT CURRENT_TIMESTAMP
);
"""

DEFAULT_DEPARTMENTS = [
    "Cooperative Department",
    "Agriculture Department",
    "Building Construction Department",
]


def connect():
    conn = sqlite3.connect(config.DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def get_db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_db() as db:
        db.executescript(SCHEMA)
        for name in DEFAULT_DEPARTMENTS:
            db.execute("INSERT OR IGNORE INTO departments(name) VALUES (?)", (name,))


def audit(db, user_id, action, case_id=None, detail=None):
    db.execute(
        "INSERT INTO audit_log(user_id, case_id, action, detail) VALUES (?,?,?,?)",
        (user_id, case_id, action, detail),
    )
