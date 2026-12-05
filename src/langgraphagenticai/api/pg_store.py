"""
PostgreSQL persistence (Supabase): the same methods as store.ChatStore, plus LangGraph's
PostgresSaver for checkpoints. Used when DATABASE_URL is set.

The tables are created by supabase/migrations/0001_app_schema.sql; the checkpoint tables are
created by PostgresSaver.setup() on first start.
"""

import time

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from src.langgraphagenticai.api.store import CHAT_FIELDS, DEFAULT_TITLE, LOCAL_USER, USAGE_TOTALS, new_chat, start_of_today

CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations")


def connect(database_url, max_size=5) -> ConnectionPool:
    """
    A small connection pool. Use Supabase's *Session pooler* connection string (IPv4).
    prepare_threshold=None turns off prepared statements, which poolers don't always support.
    """
    return ConnectionPool(
        database_url,
        min_size=1,
        max_size=max_size,
        kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": None},
        open=True,
    )


class PostgresChatStore:
    def __init__(self, pool: ConnectionPool):
        self.pool = pool
        self.checkpointer = PostgresSaver(pool)
        self.checkpointer.setup()
        # The checkpoint tables are created in the public schema; lock them away from the public
        # Data API like the app's own tables (the server connects as the owner and is unaffected).
        with pool.connection() as conn:
            for table in CHECKPOINT_TABLES:
                conn.execute(f"ALTER TABLE IF EXISTS public.{table} ENABLE ROW LEVEL SECURITY")

    def list(self, user_id=LOCAL_USER):
        with self.pool.connection() as conn:
            return conn.execute(
                "SELECT * FROM chats WHERE user_id = %s ORDER BY updated_at DESC", (user_id,)
            ).fetchall()

    def get(self, chat_id):
        with self.pool.connection() as conn:
            return conn.execute("SELECT * FROM chats WHERE id = %s", (chat_id,)).fetchone()

    def create(self, mode, model, user_id=LOCAL_USER, title=DEFAULT_TITLE):
        chat = new_chat(mode, model, user_id, title)
        with self.pool.connection() as conn:
            conn.execute(
                "INSERT INTO chats (id, user_id, title, mode, model, created_at, updated_at) "
                "VALUES (%(id)s, %(user_id)s, %(title)s, %(mode)s, %(model)s, %(created_at)s, %(updated_at)s)",
                chat,
            )
        return chat

    def update(self, chat_id, **fields):
        allowed = {key: value for key, value in fields.items() if key in CHAT_FIELDS}
        allowed["updated_at"] = time.time()
        assignments = ", ".join(f"{key} = %({key})s" for key in allowed)
        with self.pool.connection() as conn:
            conn.execute(f"UPDATE chats SET {assignments} WHERE id = %(id)s", {**allowed, "id": chat_id})
        return self.get(chat_id)

    def delete(self, chat_id):
        with self.pool.connection() as conn:
            conn.execute("DELETE FROM chats WHERE id = %s", (chat_id,))
        self.checkpointer.delete_thread(chat_id)

    # ---------- token usage ----------
    def record_usage(self, kind, chat_id, model, input_tokens, output_tokens, user_id=None):
        with self.pool.connection() as conn:
            conn.execute(
                "INSERT INTO usage (user_id, kind, chat_id, model, input_tokens, output_tokens, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (user_id, kind, chat_id, model, input_tokens, output_tokens, time.time()),
            )

    def usage_summary(self, user_id=None, now=None):
        now = now or time.time()
        scope, scope_params = ("(user_id = %s OR user_id IS NULL)", (user_id,)) if user_id else ("TRUE", ())

        with self.pool.connection() as conn:
            def one(where="TRUE", params=()):
                return conn.execute(
                    f"SELECT {USAGE_TOTALS} FROM usage WHERE {scope} AND {where}", (*scope_params, *params)
                ).fetchone()

            def grouped(column):
                return conn.execute(
                    f"SELECT {column} AS name, {USAGE_TOTALS} FROM usage WHERE {scope} "
                    f"GROUP BY {column} ORDER BY SUM(input_tokens + output_tokens) DESC",
                    scope_params,
                ).fetchall()

            return {
                "today": one("created_at >= %s", (start_of_today(now),)),
                "last_7_days": one("created_at >= %s", (now - 7 * 86400,)),
                "all_time": one(),
                "by_model": grouped("model"),
                "by_kind": grouped("kind"),
            }
