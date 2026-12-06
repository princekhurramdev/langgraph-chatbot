"""Server settings. API keys come only from the environment / .env and never reach the browser."""

import os
from pathlib import Path

from dotenv import load_dotenv

from src.langgraphagenticai.paths import PROJECT_ROOT

load_dotenv(PROJECT_ROOT / ".env")

DATA_DIR = Path(os.getenv("APP_DATA_DIR", PROJECT_ROOT / "data"))
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"

# UI mode id -> GraphBuilder use case
CHAT_MODES = {
    "chat": "Basic Chatbot",
    "web": "Chatbot with Web",
    "docs": "Chat with Docs",
}
NEWS_USECASE = "AI News"
NEWS_FREQUENCIES = ("daily", "weekly", "monthly")


def _reload_env() -> None:
    """Pick up keys added to .env while the server is running (no restart needed)."""
    load_dotenv(PROJECT_ROOT / ".env")


def openai_api_key() -> str:
    _reload_env()
    return os.getenv("OPENAI_API_KEY", "")


def tavily_api_key() -> str:
    _reload_env()
    return os.getenv("TAVILY_API_KEY", "")
