"""Filesystem locations resolved from the package, so the app works from any cwd."""

from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parents[1]
AINEWS_DIR = PROJECT_ROOT / "AINews"
APP_CONFIG_FILE = PACKAGE_DIR / "config" / "app_config.ini"
