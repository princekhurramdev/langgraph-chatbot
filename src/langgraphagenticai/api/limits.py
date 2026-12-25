"""Daily usage limits, so a public server can't run up the API bills.

Counts live in their own table of the app's SQLite file, so deleting a chat does not give the
questions back. The owner's account is never limited. A limit of 0 means "no limit".
"""

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

EVERYONE = ""  # the user id under which app-wide totals are counted
CHARS_PER_PAGE = 3000  # a generous page of text, to size-limit files that have no real pages
KEEP_DAYS = 30

# kinds counted per member, with the words used in "You've used all 5 ... today."
MEMBER_KINDS = {
    "chat": "simple chat questions",
    "web": "web search questions",
    "docs": "document questions",
    "uploads": "file uploads",
    "news": "news runs",
}


@dataclass(frozen=True)
class Limits:
    # per member, per day
    chat: int = 0
    web: int = 0
    docs: int = 0
    uploads: int = 0  # files
    news: int = 0
    # size of one request
    message_chars: int = 0
    upload_mb: int = 0  # per file
    upload_pages: int = 0  # per file
    # everyone together, per day
    searches: int = 0  # Tavily searches: web chat and news
    signups: int = 0
    # the day starts at midnight in this time zone
    utc_offset_hours: float = 0


class UsageStore:
    def __init__(self, db_path, utc_offset_hours: float = 0):
        db_path = Path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.zone = timezone(timedelta(hours=utc_offset_hours))
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        with self._lock, self._conn:
            # Not "usage": databases from the first hosted version have a table of that name with other columns.
            self._conn.execute(
                """CREATE TABLE IF NOT EXISTS daily_usage (
                    day TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    count INTEGER NOT NULL,
                    PRIMARY KEY (day, user_id, kind)
                )"""
            )

    def today(self) -> str:
        return datetime.now(self.zone).date().isoformat()

    def _count(self, day, user_id, kind) -> int:
        row = self._conn.execute(
            "SELECT count FROM daily_usage WHERE day = ? AND user_id = ? AND kind = ?", (day, user_id, kind)
        ).fetchone()
        return row[0] if row else 0

    def used(self, user_id: str, kind: str) -> int:
        with self._lock:
            return self._count(self.today(), user_id, kind)

    def take(self, user_id: str, kind: str, limit: int, amount: int = 1) -> bool:
        """Count `amount` more uses, unless that would pass `limit` (0 = no limit)."""
        day = self.today()
        oldest = (datetime.now(self.zone).date() - timedelta(days=KEEP_DAYS)).isoformat()
        with self._lock, self._conn:
            if limit and self._count(day, user_id, kind) + amount > limit:
                return False
            self._conn.execute("DELETE FROM daily_usage WHERE day < ?", (oldest,))
            self._conn.execute(
                "INSERT INTO daily_usage (day, user_id, kind, count) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (day, user_id, kind) DO UPDATE SET count = count + excluded.count",
                (day, user_id, kind, amount),
            )
        return True

    def give_back(self, user_id: str, kind: str, amount: int = 1) -> None:
        """Undo a take() for something that did not happen."""
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE daily_usage SET count = MAX(count - ?, 0) WHERE day = ? AND user_id = ? AND kind = ?",
                (amount, self.today(), user_id, kind),
            )
