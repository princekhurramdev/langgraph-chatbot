"""Saved AI news summaries: one file per day in AINews/{frequency}/YYYY-MM-DD.md."""

import re
from datetime import date, datetime
from pathlib import Path

ENTRY_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def is_entry(entry: str) -> bool:
    """True for a YYYY-MM-DD entry name (also guards against path tricks like '../')."""
    return bool(entry and ENTRY_PATTERN.match(entry))


def today_entry() -> str:
    return date.today().isoformat()


def entry_path(news_dir, frequency: str, entry: str) -> Path:
    if not is_entry(entry):
        raise ValueError(f"Invalid news entry: {entry!r}")
    return Path(news_dir) / frequency / f"{entry}.md"


def list_entries(news_dir, frequency: str) -> list[str]:
    """Saved entries for a frequency, newest first."""
    folder = Path(news_dir) / frequency
    if not folder.is_dir():
        return []
    return sorted((path.stem for path in folder.glob("*.md") if is_entry(path.stem)), reverse=True)


def migrate_legacy_files(news_dir, frequencies) -> list[Path]:
    """
    Move old single-file summaries (AINews/daily_summary.md) into the dated layout,
    named after the day they were last saved. A file is left alone if that day already
    has a summary, so nothing is ever overwritten.
    """
    moved = []
    for frequency in frequencies:
        legacy = Path(news_dir) / f"{frequency}_summary.md"
        if not legacy.is_file():
            continue
        saved_on = datetime.fromtimestamp(legacy.stat().st_mtime).date().isoformat()
        target = entry_path(news_dir, frequency, saved_on)
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        legacy.replace(target)
        moved.append(target)
    return moved
