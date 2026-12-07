"""Create the first admin user.  Usage:  python scripts\\create_admin.py"""
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.auth import create_user  # noqa: E402
from app.db import init_db  # noqa: E402

init_db()
from app.db import get_db  # noqa: E402

with get_db() as _db:
    _n = _db.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
if _n and input(f"{_n} admin account(s) already exist. Create another? (y/N): ").strip().lower() != "y":
    sys.exit(0)
print("Create an administrator account for the Legal AI Assistant\n")
username = input("Admin user ID: ").strip()
full_name = input("Full name: ").strip()
while True:
    pw = getpass.getpass("Password (min. 8 characters): ")
    if pw == getpass.getpass("Repeat password: ") and len(pw) >= 8:
        break
    print("Passwords did not match or are too short. Try again.")
try:
    create_user(username, pw, "admin", None, full_name or None)
    print(f"\nAdmin '{username}' created. Start the app with run.bat and log in.")
except Exception as e:
    print(f"Could not create user: {e}")
