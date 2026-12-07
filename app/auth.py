"""Password hashing and user helpers (standard library only)."""
import hashlib
import hmac
import secrets

from app.db import get_db

ROLES = ("admin", "advocate", "officer")


def hash_password(password: str, salt: str | None = None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode(), 200_000)
    return digest.hex(), salt


def verify_password(password: str, pw_hash: str, salt: str) -> bool:
    digest, _ = hash_password(password, salt)
    return hmac.compare_digest(digest, pw_hash)


def create_user(username, password, role, department_id=None, full_name=None):
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    if len(password) < 8:
        raise ValueError("password must be at least 8 characters")
    pw_hash, salt = hash_password(password)
    with get_db() as db:
        db.execute(
            "INSERT INTO users(username, full_name, pw_hash, salt, role, department_id) "
            "VALUES (?,?,?,?,?,?)",
            (username.strip().lower(), full_name, pw_hash, salt, role, department_id),
        )


def authenticate(username, password):
    with get_db() as db:
        row = db.execute(
            "SELECT * FROM users WHERE username = ? AND active = 1",
            (username.strip().lower(),),
        ).fetchone()
    if row and verify_password(password, row["pw_hash"], row["salt"]):
        return dict(row)
    return None


def get_user(user_id):
    with get_db() as db:
        row = db.execute(
            "SELECT u.*, d.name AS department_name FROM users u "
            "LEFT JOIN departments d ON d.id = u.department_id "
            "WHERE u.id = ? AND u.active = 1",
            (user_id,),
        ).fetchone()
    return dict(row) if row else None
