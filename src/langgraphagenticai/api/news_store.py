"""
Where AI News summaries are kept: the latest one per frequency plus a history.

FileNewsStore writes Markdown files to AINews/ (local use). PostgresNewsStore keeps them in the
news_summaries table (Supabase), so they survive restarts on hosts with a temporary disk.
"""

import re
import time
from datetime import datetime
from pathlib import Path

HISTORY_KEEP = 30  # past summaries kept per frequency


class FileNewsStore:
    """AINews/{frequency}_summary.md (latest) and AINews/history/{frequency}/{YYYY-MM-DD_HHMMSS}.md."""

    HISTORY_ID = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}$")

    def __init__(self, folder):
        self.folder = Path(folder)

    def _entry(self, path, location):
        return {"markdown": path.read_text(encoding="utf-8"), "updated_at": path.stat().st_mtime, "location": location}

    def latest(self, frequency):
        path = self.folder / f"{frequency}_summary.md"
        return self._entry(path, f"AINews/{frequency}_summary.md") if path.exists() else None

    def history(self, frequency):
        folder = self.folder / "history" / frequency
        files = sorted(folder.glob("*.md"), reverse=True) if folder.exists() else []
        return [{"id": p.stem, "updated_at": p.stat().st_mtime} for p in files if self.HISTORY_ID.match(p.stem)]

    def entry(self, frequency, entry_id):
        if not self.HISTORY_ID.match(entry_id):
            return None
        path = self.folder / "history" / frequency / f"{entry_id}.md"
        return self._entry(path, f"AINews/history/{frequency}/{entry_id}.md") if path.exists() else None

    def save(self, frequency, markdown) -> str:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{frequency}_summary.md"
        path.write_text(markdown, encoding="utf-8", newline="\n")

        history = self.folder / "history" / frequency
        history.mkdir(parents=True, exist_ok=True)
        (history / f"{datetime.now():%Y-%m-%d_%H%M%S}.md").write_text(markdown, encoding="utf-8", newline="\n")
        for old in sorted(history.glob("*.md"), reverse=True)[HISTORY_KEEP:]:
            old.unlink(missing_ok=True)
        return str(path)


class PostgresNewsStore:
    """Rows in news_summaries; the newest row of a frequency is its latest summary."""

    def __init__(self, pool):
        self.pool = pool

    @staticmethod
    def _row(row):
        return {"markdown": row["markdown"], "updated_at": row["created_at"], "location": "Supabase · news_summaries"}

    def latest(self, frequency):
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT markdown, created_at FROM news_summaries WHERE frequency = %s ORDER BY created_at DESC LIMIT 1",
                (frequency,),
            ).fetchone()
        return self._row(row) if row else None

    def history(self, frequency):
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT id, created_at FROM news_summaries WHERE frequency = %s ORDER BY created_at DESC LIMIT %s",
                (frequency, HISTORY_KEEP),
            ).fetchall()
        return [{"id": str(row["id"]), "updated_at": row["created_at"]} for row in rows]

    def entry(self, frequency, entry_id):
        if not entry_id.isdigit():
            return None
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT markdown, created_at FROM news_summaries WHERE frequency = %s AND id = %s",
                (frequency, int(entry_id)),
            ).fetchone()
        return self._row(row) if row else None

    def save(self, frequency, markdown) -> str:
        with self.pool.connection() as conn, conn.transaction():
            row = conn.execute(
                "INSERT INTO news_summaries (frequency, markdown, created_at) VALUES (%s, %s, %s) RETURNING id",
                (frequency, markdown, time.time()),
            ).fetchone()
            conn.execute(
                """DELETE FROM news_summaries WHERE frequency = %s AND id NOT IN (
                       SELECT id FROM news_summaries WHERE frequency = %s ORDER BY created_at DESC LIMIT %s)""",
                (frequency, frequency, HISTORY_KEEP),
            )
        return f"news_summaries #{row['id']}"
