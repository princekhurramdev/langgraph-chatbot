"""SQLite persistence: the chats table plus LangGraph's SqliteSaver checkpointer (same file)."""

import sqlite3
import threading
import time
import uuid
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver

DEFAULT_TITLE = "New chat"
UPDATABLE_FIELDS = ("title", "mode", "model", "instructions")


class ChatStore:
    def __init__(self, db_path):
        db_path = Path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path

        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock, self._conn:
            self._conn.execute(
                """CREATE TABLE IF NOT EXISTS chats (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    model TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    instructions TEXT NOT NULL DEFAULT ''
                )"""
            )
            # Databases created before custom instructions existed get the column added.
            columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(chats)")}
            if "instructions" not in columns:
                self._conn.execute("ALTER TABLE chats ADD COLUMN instructions TEXT NOT NULL DEFAULT ''")
            # Chats belong to an account; chats made before accounts existed have none until the first sign-up.
            if "user_id" not in columns:
                self._conn.execute("ALTER TABLE chats ADD COLUMN user_id TEXT")

        self.checkpointer = SqliteSaver(sqlite3.connect(db_path, check_same_thread=False))
        self.checkpointer.setup()

    def list(self, user_id=None):
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM chats WHERE user_id IS ? ORDER BY updated_at DESC", (user_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def claim_unowned(self, user_id):
        """Give every chat that has no account yet to this account. Returns how many moved."""
        with self._lock, self._conn:
            return self._conn.execute("UPDATE chats SET user_id = ? WHERE user_id IS NULL", (user_id,)).rowcount

    def get(self, chat_id):
        with self._lock:
            row = self._conn.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
        return dict(row) if row else None

    def create(self, mode, model, title=DEFAULT_TITLE, instructions="", user_id=None):
        now = time.time()
        chat = {
            "id": str(uuid.uuid4()),
            "title": title,
            "mode": mode,
            "model": model,
            "created_at": now,
            "updated_at": now,
            "instructions": instructions,
            "user_id": user_id,
        }
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO chats (id, title, mode, model, created_at, updated_at, instructions, user_id) "
                "VALUES (:id, :title, :mode, :model, :created_at, :updated_at, :instructions, :user_id)",
                chat,
            )
        return chat

    def update(self, chat_id, **fields):
        allowed = {key: value for key, value in fields.items() if key in UPDATABLE_FIELDS}
        allowed["updated_at"] = time.time()
        assignments = ", ".join(f"{key} = :{key}" for key in allowed)
        with self._lock, self._conn:
            self._conn.execute(f"UPDATE chats SET {assignments} WHERE id = :id", {**allowed, "id": chat_id})
        return self.get(chat_id)

    def delete(self, chat_id):
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
        self.checkpointer.delete_thread(chat_id)

    def delete_threads(self, prefix):
        """Delete every checkpointed thread whose id starts with `prefix` (e.g. finished news runs)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT DISTINCT thread_id FROM checkpoints WHERE substr(thread_id, 1, ?) = ?",
                (len(prefix), prefix),
            ).fetchall()
        for row in rows:
            self.checkpointer.delete_thread(row["thread_id"])
        return len(rows)
