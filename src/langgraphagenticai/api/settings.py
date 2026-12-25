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

# Host names the server answers to. Anything else is refused, so a web page that points its own
# domain at 127.0.0.1 ("DNS rebinding") can't use this app or its keys. "testserver" is FastAPI's
# TestClient. On a server, put its public address in ALLOWED_HOSTS in .env (comma-separated).


def env_list(name: str) -> list[str]:
    return [item.strip() for item in os.getenv(name, "").split(",") if item.strip()]


def env_flag(name: str, default: bool) -> bool:
    value = os.getenv(name, "").strip().lower()
    return value in ("1", "true", "yes", "on") if value else default


ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver", *env_list("ALLOWED_HOSTS")]
SECURE_COOKIES = env_flag("SECURE_COOKIES", False)  # true when the site is served over https
ALLOW_SIGNUP = env_flag("ALLOW_SIGNUP", True)  # false: no new accounts after the first one
# The account with no daily limits, and the only one that can save news. Blank = the first account.
OWNER_USERNAME = os.getenv("OWNER_USERNAME", "").strip()
NEWS_FREQUENCIES = ("daily", "weekly", "monthly")


def _reload_env() -> None:
    """Pick up keys added to or changed in .env while the server is running (no restart needed)."""
    load_dotenv(PROJECT_ROOT / ".env", override=True)


def openai_api_key() -> str:
    _reload_env()
    return os.getenv("OPENAI_API_KEY", "")


def tavily_api_key() -> str:
    _reload_env()
    return os.getenv("TAVILY_API_KEY", "")
