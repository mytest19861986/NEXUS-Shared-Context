import hashlib
import hmac
import secrets
import time
from datetime import datetime, timezone

from config import LOCKOUT_SECONDS, MAX_LOGIN_ATTEMPTS, SESSION_TTL_SECONDS
from migrations import get_db


def _hash_password(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000).hex()


def is_owner_configured(db_path: str) -> bool:
    with get_db(db_path) as conn:
        row = conn.execute("SELECT id FROM owner_credentials WHERE id=1").fetchone()
        return row is not None


def setup_owner(db_path: str, password: str, expected_setup_token: str = "", provided_setup_token: str = "") -> tuple[bool, str]:
    if expected_setup_token:
        if not provided_setup_token or not hmac.compare_digest(provided_setup_token, expected_setup_token):
            return False, "Valid one-time setup_token required"
    if len(password) < 8:
        return False, "Password must be at least 8 characters"
    now = datetime.now(timezone.utc).isoformat()
    salt = secrets.token_bytes(16)
    pw_hash = _hash_password(password, salt)
    with get_db(db_path) as conn:
        existing = conn.execute("SELECT id FROM owner_credentials WHERE id=1").fetchone()
        if existing:
            return False, "Owner already configured"
        conn.execute(
            "INSERT INTO owner_credentials (id, salt_hex, pw_hash_hex, failed_attempts, locked_until, created_at) VALUES (1, ?, ?, 0, 0, ?)",
            (salt.hex(), pw_hash, now),
        )
    return True, ""


def login_owner(db_path: str, password: str) -> tuple[bool, dict]:
    now_ts = time.time()
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_db(db_path) as conn:
        row = conn.execute("SELECT * FROM owner_credentials WHERE id=1").fetchone()
        if not row:
            return False, {"code": 400, "error": "Owner not configured"}
        if row["locked_until"] and now_ts < row["locked_until"]:
            return False, {"code": 429, "error": "Too many failed login attempts; temporarily locked"}
        expected = row["pw_hash_hex"]
        actual = _hash_password(password, bytes.fromhex(row["salt_hex"]))
        if not hmac.compare_digest(actual, expected):
            attempts = row["failed_attempts"] + 1
            locked_until = now_ts + LOCKOUT_SECONDS if attempts >= MAX_LOGIN_ATTEMPTS else 0
            conn.execute(
                "UPDATE owner_credentials SET failed_attempts=?, locked_until=? WHERE id=1",
                (attempts, locked_until),
            )
            return False, {"code": 401, "error": "Invalid credentials"}

        conn.execute("UPDATE owner_credentials SET failed_attempts=0, locked_until=0 WHERE id=1")
        sid = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(24)
        exp = now_ts + SESSION_TTL_SECONDS
        conn.execute(
            "INSERT INTO sessions (session_id, csrf_token, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (sid, csrf, exp, now_iso),
        )
        return True, {"session_id": sid, "csrf_token": csrf, "expires_at": exp}


def validate_session(db_path: str, session_id: str, csrf_token: str = "", require_csrf: bool = True) -> bool:
    if not session_id:
        return False
    now_ts = time.time()
    with get_db(db_path) as conn:
        row = conn.execute("SELECT * FROM sessions WHERE session_id=?", (session_id,)).fetchone()
        if not row:
            return False
        if now_ts > row["expires_at"]:
            conn.execute("DELETE FROM sessions WHERE session_id=?", (session_id,))
            return False
        if require_csrf:
            if not csrf_token or not hmac.compare_digest(csrf_token, row["csrf_token"]):
                return False
        return True


def get_session_csrf(db_path: str, session_id: str) -> str | None:
    if not session_id or not isinstance(session_id, str):
        return None
    now_ts = time.time()
    with get_db(db_path) as conn:
        row = conn.execute(
            "SELECT csrf_token, expires_at FROM sessions WHERE session_id=?",
            (session_id,),
        ).fetchone()
        if not row:
            return None
        if now_ts > row["expires_at"]:
            conn.execute("DELETE FROM sessions WHERE session_id=?", (session_id,))
            return None
        return str(row["csrf_token"])


def logout_session(db_path: str, session_id: str):
    if not session_id:
        return
    with get_db(db_path) as conn:
        conn.execute("DELETE FROM sessions WHERE session_id=?", (session_id,))
