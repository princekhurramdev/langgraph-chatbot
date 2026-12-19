import sqlite3
from datetime import datetime, timedelta

import pytest

from src.langgraphagenticai.backup import backup


def make_data(tmp_path):
    data = tmp_path / "data"
    (data / "indexes" / "chat-1").mkdir(parents=True)
    (data / "indexes" / "chat-1" / "files.json").write_text('["a.txt"]', encoding="utf-8")
    with sqlite3.connect(data / "app.db") as conn:
        conn.execute("CREATE TABLE chats (id TEXT)")
        conn.execute("INSERT INTO chats VALUES ('chat-1')")
    conn.close()
    return data


def test_backup_copies_the_database_and_indexes(tmp_path):
    data = make_data(tmp_path)
    target = backup(data, tmp_path / "backups")
    conn = sqlite3.connect(target / "app.db")
    assert conn.execute("SELECT id FROM chats").fetchall() == [("chat-1",)]
    conn.close()
    assert (target / "indexes" / "chat-1" / "files.json").read_text(encoding="utf-8") == '["a.txt"]'


def test_only_the_newest_backups_are_kept(tmp_path):
    data = make_data(tmp_path)
    start = datetime(2026, 1, 1)
    for day in range(4):
        backup(data, tmp_path / "backups", keep=2, now=start + timedelta(days=day))
    assert sorted(path.name for path in (tmp_path / "backups").iterdir()) == ["2026-01-03_000000", "2026-01-04_000000"]


def test_missing_database_is_a_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        backup(tmp_path / "nothing", tmp_path / "backups")
