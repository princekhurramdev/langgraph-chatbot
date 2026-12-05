"""Server settings. API keys come only from the environment / .env and never reach the browser."""

import os
from dataclasses import dataclass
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


# ---------- usage limits (protect the OpenAI / Tavily credits) ----------
def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    return default if value is None else value.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class RateLimits:
    """Every number can be changed in .env; 0 turns that one limit off."""

    enabled: bool = True
    messages_per_minute: int = 20  # chat messages + search approvals, per visitor
    messages_per_day: int = 200
    uploads_per_hour: int = 10  # document uploads, per visitor
    news_cooldown_seconds: int = 300  # per frequency, shared by everyone
    news_runs_per_day: int = 20  # all frequencies, shared by everyone
    daily_ai_request_cap: int = 500  # every paid request, all visitors together
    max_message_chars: int = 8000
    trust_proxy: bool = False  # read the visitor IP from X-Forwarded-For (only behind a proxy like Render)

    @classmethod
    def off(cls) -> "RateLimits":
        return cls(enabled=False)

    @classmethod
    def from_env(cls) -> "RateLimits":
        d = cls()
        return cls(
            enabled=_bool_env("RATE_LIMIT_ENABLED", d.enabled),
            messages_per_minute=_int_env("RATE_LIMIT_MESSAGES_PER_MINUTE", d.messages_per_minute),
            messages_per_day=_int_env("RATE_LIMIT_MESSAGES_PER_DAY", d.messages_per_day),
            uploads_per_hour=_int_env("RATE_LIMIT_UPLOADS_PER_HOUR", d.uploads_per_hour),
            news_cooldown_seconds=_int_env("NEWS_COOLDOWN_SECONDS", d.news_cooldown_seconds),
            news_runs_per_day=_int_env("NEWS_RUNS_PER_DAY", d.news_runs_per_day),
            daily_ai_request_cap=_int_env("DAILY_AI_REQUEST_CAP", d.daily_ai_request_cap),
            max_message_chars=_int_env("MAX_MESSAGE_CHARS", d.max_message_chars),
            trust_proxy=_bool_env("TRUST_PROXY", d.trust_proxy),
        )


# ---------- Supabase (optional) ----------
# Without these the app runs locally: SQLite + FAISS files + AINews/ files, and no login.
def database_url() -> str:
    """Postgres connection string (Supabase: Connect -> Session pooler). Turns on database storage."""
    return os.getenv("DATABASE_URL", "").strip()


def supabase_url() -> str:
    return os.getenv("SUPABASE_URL", "").strip().rstrip("/")


def supabase_publishable_key() -> str:
    """Public key the browser uses for sign-in (publishable / anon key). Safe to show in the page."""
    return (os.getenv("SUPABASE_PUBLISHABLE_KEY") or os.getenv("SUPABASE_ANON_KEY") or "").strip()


def supabase_service_key() -> str:
    """Secret / service_role key: server only, used for Supabase Storage. Never sent to the browser."""
    return (os.getenv("SUPABASE_SERVICE_KEY") or os.getenv("SUPABASE_SECRET_KEY") or "").strip()


def auth_enabled() -> bool:
    """Login is required when Supabase Auth is configured, unless AUTH_REQUIRED=false."""
    return bool(supabase_url() and supabase_publishable_key()) and _bool_env("AUTH_REQUIRED", True)


def cors_origins() -> list[str]:
    """Sites allowed to call the API from a browser: the Vite dev server plus CORS_ORIGINS (comma-separated)."""
    extra = [origin.strip().rstrip("/") for origin in os.getenv("CORS_ORIGINS", "").split(",") if origin.strip()]
    return ["http://localhost:5173", "http://127.0.0.1:5173", *extra]
