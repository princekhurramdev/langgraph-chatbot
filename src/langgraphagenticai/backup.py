"""Back up your chats and document indexes.

    python -m src.langgraphagenticai.backup       (or:  .\\run.ps1 -Backup)

Copies data/app.db (with SQLite's backup API, so it is safe while the server is running) and
data/indexes into backups/YYYY-MM-DD_HHMMSS/. Only the newest KEEP_BACKUPS copies are kept.
To restore, stop the server and copy a backup's files back into data/.
"""

import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from src.langgraphagenticai.paths import PROJECT_ROOT

KEEP_BACKUPS = 10
BACKUP_DIR = PROJECT_ROOT / "backups"


def backup(data_dir, backup_dir=BACKUP_DIR, keep=KEEP_BACKUPS, now=None) -> Path:
    """Write one backup and return its folder. Older backups beyond `keep` are deleted."""
    data_dir, backup_dir = Path(data_dir), Path(backup_dir)
    database = data_dir / "app.db"
    if not database.exists():
        raise FileNotFoundError(f"No chat database at {database}; nothing to back up.")

    target = backup_dir / (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    target.mkdir(parents=True, exist_ok=False)
    source = sqlite3.connect(database)
    copy = sqlite3.connect(target / "app.db")
    try:
        with copy:
            source.backup(copy)
    finally:
        copy.close()
        source.close()
    if (data_dir / "indexes").is_dir():
        shutil.copytree(data_dir / "indexes", target / "indexes")

    folders = sorted((path for path in backup_dir.iterdir() if path.is_dir()), reverse=True)
    for old in folders[keep:]:
        shutil.rmtree(old, ignore_errors=True)
    return target


def main() -> int:
    from src.langgraphagenticai.api.settings import DATA_DIR

    try:
        target = backup(DATA_DIR)
    except FileNotFoundError as error:
        print(error)
        return 1
    print(f"Backup saved to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
