"""Local accounts: users, hashed passwords and login sessions, stored in the app's own SQLite file.

Nothing leaves your computer. Passwords are hashed with scrypt (Python's standard library) and a
random salt; the database only ever holds the hash. A login sets an HttpOnly cookie holding a random
session token; the database stores only a SHA-256 of that token, so a copied database can't be used
to sign in.
"""

import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time
import uuid
from pathlib import Path

SESSION_COOKIE = "session"
REMEMBER_DAYS = 30  # "Remember me": the cookie survives closing the browser
SESSION_DAYS = 1  # otherwise: the cookie ends with the browser session, and the server forgets it after a day

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8
MAX_PASSWORD = 200

_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}


# ---------- passwords ----------
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, **_SCRYPT)
    return "scrypt${n}${r}${p}${salt}${digest}".format(
        **_SCRYPT, salt=base64.b64encode(salt).decode(), digest=base64.b64encode(digest).decode()
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(
            password.encode("utf-8"), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=len(expected)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def check_new_account(username: str, email: str, password: str) -> None:
    """Raise ValueError with a message for the user if the details can't be used."""
    if not USERNAME_PATTERN.match(username):
        raise ValueError("Username must be 3 to 32 characters: letters, numbers, dots, dashes or underscores.")
    if email and not EMAIL_PATTERN.match(email):
        raise ValueError("That email address doesn't look right.")
    check_password(password)


def check_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"Password must be at least {MIN_PASSWORD} characters.")
    if len(password) > MAX_PASSWORD:
        raise ValueError(f"Password can be at most {MAX_PASSWORD} characters.")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ---------- storage ----------
class AuthStore:
    def __init__(self, db_path):
        db_path = Path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock, self._conn:
            self._conn.execute(
                """CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    email TEXT UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    created_at REAL NOT NULL
                )"""
            )
            self._conn.execute(
                """CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                )"""
            )

    @staticmethod
    def _public(row):
        return {"id": row["id"], "username": row["username"], "email": row["email"]} if row else None

    def count_users(self) -> int:
        with self._lock:
            return self._conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def owner_id(self, username: str = "") -> str | None:
        """The owner: the account called `username`, or else the first account ever created."""
        with self._lock:
            if username:
                row = self._conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            else:
                row = self._conn.execute("SELECT id FROM users ORDER BY created_at, rowid LIMIT 1").fetchone()
        return row["id"] if row else None

    def create_user(self, username: str, email: str, password: str) -> dict:
        username, email = username.strip(), (email or "").strip()
        check_new_account(username, email, password)
        user_id = str(uuid.uuid4())
        try:
            with self._lock, self._conn:
                self._conn.execute(
                    "INSERT INTO users (id, username, email, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                    (user_id, username, email or None, hash_password(password), time.time()),
                )
        except sqlite3.IntegrityError as error:
            taken = "email address" if "email" in str(error) else "username"
            raise ValueError(f"That {taken} is already taken.") from error
        return {"id": user_id, "username": username, "email": email or None}

    def _find(self, identifier: str):
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM users WHERE username = ? OR email = ?", (identifier.strip(), identifier.strip())
            ).fetchone()

    def authenticate(self, identifier: str, password: str) -> dict | None:
        """The user for a username-or-email and password, or None."""
        row = self._find(identifier)
        if row is None:
            hash_password(password)  # spend the same time, so a wrong username isn't faster than a wrong password
            return None
        return self._public(row) if verify_password(password, row["password_hash"]) else None

    def set_password(self, identifier: str, password: str) -> dict:
        """Change a password (used by the reset command) and sign that user out everywhere."""
        check_password(password)
        row = self._find(identifier)
        if row is None:
            raise KeyError(identifier)
        with self._lock, self._conn:
            self._conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), row["id"]))
            self._conn.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))
        return self._public(row)

    # ---------- sessions ----------
    def create_session(self, user_id: str, remember: bool) -> tuple[str, int | None]:
        """Return (token, cookie max-age in seconds or None for a browser-session cookie)."""
        token = secrets.token_urlsafe(32)
        days = REMEMBER_DAYS if remember else SESSION_DAYS
        now = time.time()
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            self._conn.execute(
                "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (_token_hash(token), user_id, now, now + days * 86400),
            )
        return token, (REMEMBER_DAYS * 86400 if remember else None)

    def user_for_token(self, token: str | None) -> dict | None:
        if not token:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT users.* FROM sessions JOIN users ON users.id = sessions.user_id "
                "WHERE sessions.token_hash = ? AND sessions.expires_at > ?",
                (_token_hash(token), time.time()),
            ).fetchone()
        return self._public(row)

    def delete_session(self, token: str | None) -> None:
        if token:
            with self._lock, self._conn:
                self._conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


class LoginThrottle:
    """After MAX_FAILURES wrong passwords for a name within WINDOW seconds, refuse it for LOCK seconds."""

    MAX_FAILURES = 5
    WINDOW = 300
    LOCK = 60

    def __init__(self):
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}

    def seconds_locked(self, identifier: str) -> int:
        key, now = identifier.strip().lower(), time.time()
        with self._lock:
            recent = [t for t in self._failures.get(key, []) if now - t < self.WINDOW]
            self._failures[key] = recent
            if len(recent) >= self.MAX_FAILURES:
                return max(0, int(recent[-1] + self.LOCK - now) + 1) if now - recent[-1] < self.LOCK else 0
            return 0

    def failed(self, identifier: str) -> None:
        with self._lock:
            self._failures.setdefault(identifier.strip().lower(), []).append(time.time())

    def succeeded(self, identifier: str) -> None:
        with self._lock:
            self._failures.pop(identifier.strip().lower(), None)
