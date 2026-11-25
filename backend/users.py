import hashlib
import hmac
import re
import bcrypt
from psycopg2 import errors
from backend.db import cursor

MIN_PASSWORD = 8


def _hash(pw):
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def _check_password(pw):
    if len(pw) < MIN_PASSWORD:
        raise ValueError(f"Password must be at least {MIN_PASSWORD} characters.")
    if len(pw.encode()) > 72:
        raise ValueError("Password is too long (72 bytes maximum).")


def _fingerprint(password_hash):
    """Changes whenever the password changes -> old sessions stop matching."""
    return hashlib.sha256(password_hash.encode()).hexdigest()[:16]


def login(username, password):
    username = username.strip()
    if not username or not password or len(username) > 50 or len(password.encode()) > 72:
        return None
    with cursor() as cur:
        cur.execute("SELECT user_id, username, password_hash, full_name, role, is_active "
                    "FROM users WHERE username = %s", (username,))
        row = cur.fetchone()
    if row is None or not row[5]:
        return None
    try:
        good = bcrypt.checkpw(password.encode(), row[2].encode())
    except ValueError:
        return None
    if not good:
        return None
    return {"user_id": row[0], "username": row[1], "full_name": row[3],
            "role": row[4], "pv": _fingerprint(row[2])}


def session_valid(user_id, pv):
    """True only if the account exists, is active, and the password is unchanged since login."""
    if not isinstance(user_id, int):
        return False
    with cursor() as cur:
        cur.execute("SELECT is_active, password_hash FROM users WHERE user_id = %s", (user_id,))
        row = cur.fetchone()
    return bool(row and row[0] and hmac.compare_digest(_fingerprint(row[1]), str(pv or "")))


def list_users():
    with cursor() as cur:
        cur.execute("SELECT user_id, username, full_name, role, is_active "
                    "FROM users ORDER BY role, username")
        return [dict(zip(("user_id", "username", "full_name", "role", "is_active"), r))
                for r in cur.fetchall()]


def create_user(username, password, full_name, role):
    username, full_name = username.strip(), full_name.strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{3,30}", username):
        raise ValueError("Username must be 3-30 letters, numbers, or underscores.")
    if not full_name:
        raise ValueError("Full name is required.")
    if len(full_name) > 100:
        raise ValueError("Full name must be 100 characters or fewer.")
    if role not in ("admin", "staff"):
        raise ValueError("Role must be admin or staff.")
    _check_password(password)
    try:
        with cursor() as cur:
            cur.execute("INSERT INTO users (username, password_hash, full_name, role) "
                        "VALUES (%s,%s,%s,%s)", (username, _hash(password), full_name, role))
    except errors.UniqueViolation:
        raise ValueError("That username is already taken.")


def set_active(user_id, active, acting_user_id):
    if not active and user_id == acting_user_id:
        raise ValueError("You can't deactivate your own account.")
    with cursor() as cur:
        cur.execute("SELECT role FROM users WHERE user_id = %s", (user_id,))
        row = cur.fetchone()
        if row is None:
            raise ValueError("This account no longer exists.")
        if not active and row[0] == "admin":
            cur.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND is_active "
                        "AND user_id <> %s", (user_id,))
            if cur.fetchone()[0] == 0:
                raise ValueError("At least one active admin account must remain.")
        cur.execute("UPDATE users SET is_active = %s WHERE user_id = %s", (active, user_id))


def reset_password(user_id, new_password):
    _check_password(new_password)
    with cursor() as cur:
        cur.execute("UPDATE users SET password_hash=%s WHERE user_id=%s",
                    (_hash(new_password), user_id))
        if cur.rowcount == 0:
            raise ValueError("This account no longer exists.")


def too_many_failures(ip, limit=5):
    with cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM login_attempts WHERE ip=%s "
                    "AND attempted_at > now() - interval '5 minutes'", (ip,))
        return cur.fetchone()[0] >= limit


def record_failure(ip):
    with cursor() as cur:
        cur.execute("INSERT INTO login_attempts (ip) VALUES (%s)", (ip,))
        cur.execute("DELETE FROM login_attempts WHERE attempted_at < now() - interval '1 day'")


def clear_failures(ip):
    with cursor() as cur:
        cur.execute("DELETE FROM login_attempts WHERE ip=%s", (ip,))