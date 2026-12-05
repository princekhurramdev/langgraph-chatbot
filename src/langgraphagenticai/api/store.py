"""
Chat persistence: the chats and usage tables plus LangGraph's checkpointer.

ChatStore uses one SQLite file (local use and tests). PostgresChatStore (pg_store.py) has the
same methods and is used when DATABASE_URL is set, e.g. with Supabase.
"""

import sqlite3
import threading
import time
import uuid
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver

DEFAULT_TITLE = "New chat"
LOCAL_USER = "local"  # the only user when login is off
CHAT_FIELDS = ("title", "mode", "model")
USAGE_TOTALS = (
    # CAST so Postgres returns whole numbers (not decimals); SQLite accepts the same SQL.
    "COUNT(*) AS requests, CAST(COALESCE(SUM(input_tokens), 0) AS BIGINT) AS input_tokens, "
    "CAST(COALESCE(SUM(output_tokens), 0) AS BIGINT) AS output_tokens"
)


def new_chat(mode, model, user_id, title=DEFAULT_TITLE):
    now = time.time()
    return {"id": str(uuid.uuid4()), "user_id": user_id, "title": title, "mode": mode, "model": model,
            "created_at": now, "updated_at": now}


def start_of_today(now):
    local = time.localtime(now)
    return time.mktime((local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1))


class ChatStore:
    def __init__(self, db_path):
        db_path = Path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)

        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock, self._conn:
            self._conn.execute(
                """CREATE TABLE IF NOT EXISTS chats (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'local',
                    title TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    model TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )"""
            )
            # One row per paid request: how many OpenAI tokens it used.
            self._conn.execute(
                """CREATE TABLE IF NOT EXISTS usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT,
                    kind TEXT NOT NULL,
                    chat_id TEXT,
                    model TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL,
                    output_tokens INTEGER NOT NULL,
                    created_at REAL NOT NULL
                )"""
            )
            # Databases made before login existed: add the user_id columns (old chats become "local").
            for table, column in (("chats", "user_id TEXT NOT NULL DEFAULT 'local'"), ("usage", "user_id TEXT")):
                names = {row["name"] for row in self._conn.execute(f"PRAGMA table_info({table})")}
                if "user_id" not in names:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column}")

        self.checkpointer = SqliteSaver(sqlite3.connect(db_path, check_same_thread=False))
        self.checkpointer.setup()

    def list(self, user_id=LOCAL_USER):
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM chats WHERE user_id = ? ORDER BY updated_at DESC", (user_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def get(self, chat_id):
        with self._lock:
            row = self._conn.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
        return dict(row) if row else None

    def create(self, mode, model, user_id=LOCAL_USER, title=DEFAULT_TITLE):
        chat = new_chat(mode, model, user_id, title)
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO chats (id, user_id, title, mode, model, created_at, updated_at) "
                "VALUES (:id, :user_id, :title, :mode, :model, :created_at, :updated_at)",
                chat,
            )
        return chat

    def update(self, chat_id, **fields):
        allowed = {key: value for key, value in fields.items() if key in CHAT_FIELDS}
        allowed["updated_at"] = time.time()
        assignments = ", ".join(f"{key} = :{key}" for key in allowed)
        with self._lock, self._conn:
            self._conn.execute(f"UPDATE chats SET {assignments} WHERE id = :id", {**allowed, "id": chat_id})
        return self.get(chat_id)

    def delete(self, chat_id):
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
        self.checkpointer.delete_thread(chat_id)

    # ---------- token usage ----------
    def record_usage(self, kind, chat_id, model, input_tokens, output_tokens, user_id=None):
        """kind: chat | web | docs | news | title."""
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO usage (user_id, kind, chat_id, model, input_tokens, output_tokens, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (user_id, kind, chat_id, model, input_tokens, output_tokens, time.time()),
            )

    def usage_summary(self, user_id=None, now=None):
        """
        Token totals for today, the last 7 days and all time, plus totals by model and by kind.
        With a user_id: that user's requests plus shared ones (AI News, which has no user).
        """
        now = now or time.time()
        scope, scope_params = ("(user_id = ? OR user_id IS NULL)", (user_id,)) if user_id else ("1=1", ())

        def one(where="1=1", params=()):
            with self._lock:
                row = self._conn.execute(
                    f"SELECT {USAGE_TOTALS} FROM usage WHERE {scope} AND {where}", (*scope_params, *params)
                ).fetchone()
            return dict(row)

        def grouped(column):
            with self._lock:
                rows = self._conn.execute(
                    f"SELECT {column} AS name, {USAGE_TOTALS} FROM usage WHERE {scope} "
                    f"GROUP BY {column} ORDER BY SUM(input_tokens + output_tokens) DESC",
                    scope_params,
                ).fetchall()
            return [dict(row) for row in rows]

        return {
            "today": one("created_at >= ?", (start_of_today(now),)),
            "last_7_days": one("created_at >= ?", (now - 7 * 86400,)),
            "all_time": one(),
            "by_model": grouped("model"),
            "by_kind": grouped("kind"),
        }
