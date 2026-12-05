"""Everything the API needs, bundled so tests can swap in fakes."""

import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from src.langgraphagenticai.api import settings
from src.langgraphagenticai.api.auth import SupabaseAuth
from src.langgraphagenticai.api.doc_index import FaissDocIndex, PostgresDocIndex, SupabaseStorage
from src.langgraphagenticai.api.news_store import FileNewsStore, PostgresNewsStore
from src.langgraphagenticai.api.rate_limit import RateLimiter
from src.langgraphagenticai.api.store import ChatStore
from src.langgraphagenticai.graph.graph_builder import GraphBuilder
from src.langgraphagenticai.paths import AINEWS_DIR
from src.langgraphagenticai.ui.uiconfigfile import Config

log = logging.getLogger("app")


@dataclass
class AppServices:
    store: Any  # ChatStore (SQLite) or PostgresChatStore (Supabase)
    models: list[str]
    llm_factory: Callable[[str], Any]
    embeddings_factory: Callable[[], Any]
    index_dir: Path | None = None  # FAISS indexes, when no doc_index is given
    news_dir: Path = AINEWS_DIR  # news files, when no news_store is given
    doc_index: Any = None  # FaissDocIndex or PostgresDocIndex
    news_store: Any = None  # FileNewsStore or PostgresNewsStore
    auth: Any = None  # SupabaseAuth when login is on; None = no login (single local user)
    openai_key: Callable[[], str] = settings.openai_api_key
    tavily_key: Callable[[], str] = settings.tavily_api_key
    web_tools: list | None = None  # injected in tests
    tavily_client: Any = None  # injected in tests
    auto_title: bool = True
    limits: settings.RateLimits = field(default_factory=settings.RateLimits.off)  # tests run without limits
    limiter: RateLimiter = field(default_factory=RateLimiter)
    _news_running: dict = field(default_factory=dict)  # frequency -> start time
    model_lister: Callable[[], list[str]] | None = None  # asks OpenAI which models the key can use
    _available: tuple = (0.0, None)  # (checked_at, models) cache for available_models()
    _graphs: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self):
        if self.doc_index is None:
            self.doc_index = FaissDocIndex(self.index_dir or settings.DATA_DIR / "indexes", self.embeddings_factory)
        if self.news_store is None:
            self.news_store = FileNewsStore(self.news_dir)

    # ---------- graphs ----------
    def graph(self, usecase, model, *, ask_before_search=True, chat_id=None):
        vector_store, index_version = (None, None)
        if usecase == "Chat with Docs":
            vector_store, index_version = self.get_index(chat_id)
        key = (usecase, model, ask_before_search, chat_id if vector_store else None, index_version)
        with self._lock:
            if key not in self._graphs:
                self._graphs[key] = GraphBuilder(
                    self.llm_factory(model),
                    tavily_api_key=self.tavily_key(),
                    vector_store=vector_store,
                    ask_before_search=ask_before_search,
                    checkpointer=self.store.checkpointer,
                    web_tools=self.web_tools,
                    tavily_client=self.tavily_client,
                    news_store=self.news_store,
                ).setup_graph(usecase)
            return self._graphs[key]

    # ---------- models ----------
    MODEL_CHECK_TTL = 3600  # seconds between checks with OpenAI

    def available_models(self) -> list[str]:
        """
        The configured models (uiconfigfile.ini) that the OpenAI key can actually use, in the
        configured order. If OpenAI can't be asked, or none match, the configured list is used.
        """
        if self.model_lister is None or not self.openai_key():
            return list(self.models)
        checked_at, cached = self._available
        if cached is not None and time.monotonic() - checked_at < self.MODEL_CHECK_TTL:
            return cached
        try:
            usable = set(self.model_lister())
            models = [model for model in self.models if model in usable]
            missing = [model for model in self.models if model not in usable]
            if missing:
                log.warning("Models not available to this OpenAI key (hidden): %s", ", ".join(missing))
            models = models or list(self.models)
        except Exception as error:  # no network, bad key...: keep the configured list
            log.warning("Could not check the OpenAI model list: %s", error)
            models = list(self.models)
        self._available = (time.monotonic(), models)
        return models

    # ---------- one news run per frequency at a time ----------
    NEWS_RUN_TIMEOUT = 600  # seconds; a run older than this no longer blocks new ones

    def start_news_run(self, frequency) -> bool:
        """Mark a news run as started; False if one for this frequency is still running."""
        now = time.monotonic()
        with self._lock:
            started = self._news_running.get(frequency)
            if started is not None and now - started < self.NEWS_RUN_TIMEOUT:
                return False
            self._news_running[frequency] = now
            return True

    def finish_news_run(self, frequency) -> None:
        with self._lock:
            self._news_running.pop(frequency, None)

    # ---------- per-chat document indexes (FAISS files or Supabase pgvector) ----------
    def list_documents(self, chat_id):
        return self.doc_index.list_documents(chat_id)

    def get_index(self, chat_id):
        """(vector_store, version) for a chat; (None, None) if it has no documents."""
        return self.doc_index.get(chat_id)

    def add_documents(self, chat_id, files):
        """Index (name, bytes) files. Returns (all_files, new_chunks); same name replaces the old copy."""
        return self.doc_index.add(chat_id, files)

    def remove_document(self, chat_id, name):
        """Remove one file and its chunks. Returns the remaining files; KeyError if unknown."""
        return self.doc_index.remove(chat_id, name)

    def delete_chat_data(self, chat_id):
        self.doc_index.delete_chat(chat_id)


def default_services() -> AppServices:
    config = Config()
    data_dir = settings.DATA_DIR

    def llm_factory(model):
        return ChatOpenAI(api_key=settings.openai_api_key(), model=model, streaming=True, stream_usage=True)

    def model_lister():
        from openai import OpenAI

        return [model.id for model in OpenAI(api_key=settings.openai_api_key(), timeout=10).models.list()]

    def embeddings_factory():
        return OpenAIEmbeddings(api_key=settings.openai_api_key(), model=config.get_embedding_model())

    # Supabase when DATABASE_URL is set (chats, checkpoints, documents, news and usage in Postgres;
    # original files in Supabase Storage); otherwise local SQLite + FAISS files + AINews/ files.
    if settings.database_url():
        from src.langgraphagenticai.api.pg_store import PostgresChatStore, connect

        pool = connect(settings.database_url())
        storage = None
        if settings.supabase_url() and settings.supabase_service_key():
            storage = SupabaseStorage(settings.supabase_url(), settings.supabase_service_key())
        storage_parts = dict(
            store=PostgresChatStore(pool),
            doc_index=PostgresDocIndex(pool, embeddings_factory, storage),
            news_store=PostgresNewsStore(pool),
        )
        log.info("Storage: Supabase Postgres%s", " + Storage" if storage else " (no SUPABASE_SERVICE_KEY: originals not kept)")
    else:
        storage_parts = dict(store=ChatStore(data_dir / "app.db"), index_dir=data_dir / "indexes")
        log.info("Storage: local SQLite and files in %s", data_dir)

    auth = None
    if settings.auth_enabled():
        auth = SupabaseAuth(settings.supabase_url(), settings.supabase_publishable_key())
        log.info("Login: Supabase Auth")

    return AppServices(
        models=config.get_openai_model_options(),
        llm_factory=llm_factory,
        embeddings_factory=embeddings_factory,
        limits=settings.RateLimits.from_env(),
        model_lister=model_lister,
        auth=auth,
        **storage_parts,
    )
