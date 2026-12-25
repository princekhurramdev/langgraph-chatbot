"""Everything the API needs, bundled so tests can swap in fakes."""

import json
import shutil
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from src.langgraphagenticai.api import settings
from src.langgraphagenticai.api.limits import CHARS_PER_PAGE, Limits
from src.langgraphagenticai.api.store import ChatStore
from src.langgraphagenticai.config.app_config import Config
from src.langgraphagenticai.graph.graph_builder import GraphBuilder
from src.langgraphagenticai.paths import AINEWS_DIR
from src.langgraphagenticai.rag.index import build_vector_store
from src.langgraphagenticai.rag.loader import load_files
from src.langgraphagenticai.rag.vector_store import INDEX_FILE, VectorStore

MAX_CACHED_GRAPHS = 32  # compiled graphs kept in memory (least recently used dropped first)
MAX_CACHED_INDEXES = 8  # FAISS indexes kept in memory; others are reloaded from disk when needed


def _remember(cache: OrderedDict, key, value, max_size):
    """Store value as the most recently used entry and drop the oldest ones over max_size."""
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > max_size:
        cache.popitem(last=False)


@dataclass
class AppServices:
    store: ChatStore
    models: list[str]
    llm_factory: Callable[[str], Any]
    embeddings_factory: Callable[[], Any]
    index_dir: Path
    news_dir: Path = AINEWS_DIR
    openai_key: Callable[[], str] = settings.openai_api_key
    tavily_key: Callable[[], str] = settings.tavily_api_key
    web_tools: list | None = None  # injected in tests
    tavily_client: Any = None  # injected in tests
    auto_title: bool = True
    title_model: str | None = None  # model for auto-titles; None = the first model
    prices: dict = field(default_factory=dict)  # model -> (input, output) USD per 1M tokens
    max_history_tokens: int | None = None  # None = send the whole conversation to the model
    max_cached_graphs: int = MAX_CACHED_GRAPHS
    max_cached_indexes: int = MAX_CACHED_INDEXES
    limits: Limits = field(default_factory=Limits)  # no limits unless configured
    take_search: Callable[[Any], bool] | None = None  # set by the server: may this run search the web?
    _graphs: OrderedDict = field(default_factory=OrderedDict)
    _indexes: OrderedDict = field(default_factory=OrderedDict)
    _lock: threading.RLock = field(default_factory=threading.RLock)

    def __post_init__(self):
        self.title_model = self.title_model or self.models[0]

    # ---------- graphs ----------
    def graph(self, usecase, model, *, ask_before_search=True, review_news=True, chat_id=None):
        with self._lock:
            vector_store, index_version = (None, None)
            if usecase == "Chat with Docs":
                vector_store, index_version = self.get_index(chat_id)
            key = (usecase, model, ask_before_search, review_news, chat_id if vector_store else None, index_version)
            graph = self._graphs.get(key)
            if graph is None:
                graph = GraphBuilder(
                    self.llm_factory(model),
                    tavily_api_key=self.tavily_key(),
                    vector_store=vector_store,
                    ask_before_search=ask_before_search,
                    review_news=review_news,
                    checkpointer=self.store.checkpointer,
                    web_tools=self.web_tools,
                take_search=self.take_search,
                    tavily_client=self.tavily_client,
                    news_output_dir=self.news_dir,
                    max_history_tokens=self.max_history_tokens,
                ).setup_graph(usecase)
            _remember(self._graphs, key, graph, self.max_cached_graphs)
            return graph

    # ---------- per-chat document indexes ----------
    def _index_path(self, chat_id):
        return self.index_dir / chat_id

    def list_documents(self, chat_id):
        meta = self._index_path(chat_id) / "files.json"
        return json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else []

    def get_index(self, chat_id):
        """Return (vector_store, version) for a chat, loading it from disk if needed."""
        if not chat_id:
            return None, None
        path = self._index_path(chat_id)
        if not (path / INDEX_FILE).exists():
            return None, None
        version = (path / INDEX_FILE).stat().st_mtime_ns
        with self._lock:
            cached = self._indexes.get(chat_id)
            if cached and cached[1] == version:
                self._indexes.move_to_end(chat_id)
                return cached
            store = VectorStore.load_local(path, self.embeddings_factory())
            _remember(self._indexes, chat_id, (store, version), self.max_cached_indexes)
            return store, version

    def _write_document_list(self, chat_id, names):
        (self._index_path(chat_id) / "files.json").write_text(json.dumps(names), encoding="utf-8")

    @staticmethod
    def _passage_ids(store, names):
        """Ids of the passages in a FAISS store that came from any of the named files."""
        return [doc_id for doc_id, doc in store.documents.items() if doc.metadata.get("source") in names]

    def add_documents(self, chat_id, files, max_pages=0):
        """
        Index (name, bytes) files into the chat's FAISS index. Returns (all_files, new_chunks).
        A file with the same name as one already indexed replaces it (and within one upload, the last copy wins).
        """
        files = list({name: (name, data) for name, data in files}.values())
        documents = load_files(files, max_pages=max_pages, max_chars=max_pages * CHARS_PER_PAGE)
        new_store, chunk_count = build_vector_store(documents, self.embeddings_factory())
        with self._lock:
            existing, _ = self.get_index(chat_id)
            if existing is not None:
                replaced = self._passage_ids(existing, {name for name, _ in files})
                if len(replaced) < len(existing.documents):
                    if replaced:
                        existing.delete(replaced)
                    existing.merge_from(new_store)
                    new_store = existing
                # else: every old passage is being replaced, so the new index stands alone

            path = self._index_path(chat_id)
            path.mkdir(parents=True, exist_ok=True)
            new_store.save_local(str(path))
            names = self.list_documents(chat_id)
            names += [name for name, _ in files if name not in names]
            self._write_document_list(chat_id, names)
            return names, chunk_count

    def remove_document(self, chat_id, name):
        """Remove one document's passages from the chat's index. Returns the remaining file names."""
        with self._lock:
            names = self.list_documents(chat_id)
            if name not in names:
                raise KeyError(name)
            remaining = [other for other in names if other != name]
            store, _ = self.get_index(chat_id)
            if store is None or not remaining:
                self.delete_chat_data(chat_id)
                return []
            ids = self._passage_ids(store, {name})
            if ids:
                store.delete(ids)
            store.save_local(str(self._index_path(chat_id)))
            self._write_document_list(chat_id, remaining)
            return remaining

    def delete_chat_data(self, chat_id):
        """Forget a chat's index (memory and disk) and any graphs built for it."""
        with self._lock:
            self._indexes.pop(chat_id, None)
            for key in [key for key in self._graphs if key[4] == chat_id]:
                del self._graphs[key]
            shutil.rmtree(self._index_path(chat_id), ignore_errors=True)


def default_services() -> AppServices:
    config = Config()
    data_dir = settings.DATA_DIR

    def llm_factory(model):
        # stream_usage: each reply records its token counts, shown per chat in the UI
        return ChatOpenAI(api_key=settings.openai_api_key(), model=model, streaming=True, stream_usage=True)

    def embeddings_factory():
        return OpenAIEmbeddings(api_key=settings.openai_api_key(), model=config.get_embedding_model())

    return AppServices(
        store=ChatStore(data_dir / "app.db"),
        models=config.get_openai_model_options(),
        llm_factory=llm_factory,
        embeddings_factory=embeddings_factory,
        index_dir=data_dir / "indexes",
        max_history_tokens=config.get_max_history_tokens(),
        title_model=config.get_title_model(),
        prices=config.get_model_prices(),
        limits=config.get_limits(),
    )
