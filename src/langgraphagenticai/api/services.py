"""Everything the API needs, bundled so tests can swap in fakes."""

import json
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from langchain_community.vectorstores import FAISS
from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from src.langgraphagenticai.api import settings
from src.langgraphagenticai.api.store import ChatStore
from src.langgraphagenticai.graph.graph_builder import GraphBuilder
from src.langgraphagenticai.paths import AINEWS_DIR
from src.langgraphagenticai.rag.index import build_vector_store
from src.langgraphagenticai.rag.loader import load_files
from src.langgraphagenticai.ui.uiconfigfile import Config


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
    _graphs: dict = field(default_factory=dict)
    _indexes: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # ---------- graphs ----------
    def graph(self, usecase, model, *, ask_before_search=True, review_news=True, chat_id=None):
        vector_store, index_version = (None, None)
        if usecase == "Chat with Docs":
            vector_store, index_version = self.get_index(chat_id)
        key = (usecase, model, ask_before_search, review_news, chat_id if vector_store else None, index_version)
        with self._lock:
            if key not in self._graphs:
                self._graphs[key] = GraphBuilder(
                    self.llm_factory(model),
                    tavily_api_key=self.tavily_key(),
                    vector_store=vector_store,
                    ask_before_search=ask_before_search,
                    review_news=review_news,
                    checkpointer=self.store.checkpointer,
                    web_tools=self.web_tools,
                    tavily_client=self.tavily_client,
                    news_output_dir=self.news_dir,
                ).setup_graph(usecase)
            return self._graphs[key]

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
        if not (path / "index.faiss").exists():
            return None, None
        version = (path / "index.faiss").stat().st_mtime_ns
        cached = self._indexes.get(chat_id)
        if cached and cached[1] == version:
            return cached
        store = FAISS.load_local(
            str(path), self.embeddings_factory(), allow_dangerous_deserialization=True  # our own files
        )
        self._indexes[chat_id] = (store, version)
        return store, version

    def add_documents(self, chat_id, files):
        """Index (name, bytes) files into the chat's FAISS index. Returns (all_files, new_chunks)."""
        new_store, chunk_count = build_vector_store(load_files(files), self.embeddings_factory())
        existing, _ = self.get_index(chat_id)
        if existing is not None:
            existing.merge_from(new_store)
            new_store = existing

        path = self._index_path(chat_id)
        path.mkdir(parents=True, exist_ok=True)
        new_store.save_local(str(path))
        names = self.list_documents(chat_id) + [name for name, _ in files]
        (path / "files.json").write_text(json.dumps(names), encoding="utf-8")
        return names, chunk_count

    def delete_chat_data(self, chat_id):
        self._indexes.pop(chat_id, None)
        shutil.rmtree(self._index_path(chat_id), ignore_errors=True)


def default_services() -> AppServices:
    config = Config()
    data_dir = settings.DATA_DIR

    def llm_factory(model):
        return ChatOpenAI(api_key=settings.openai_api_key(), model=model, streaming=True)

    def embeddings_factory():
        return OpenAIEmbeddings(api_key=settings.openai_api_key(), model=config.get_embedding_model())

    return AppServices(
        store=ChatStore(data_dir / "app.db"),
        models=config.get_openai_model_options(),
        llm_factory=llm_factory,
        embeddings_factory=embeddings_factory,
        index_dir=data_dir / "indexes",
    )
