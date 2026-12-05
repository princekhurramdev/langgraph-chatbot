"""
Per-chat document indexes for Chat with Docs.

FaissDocIndex keeps a FAISS index on disk per chat (local use and tests).
PostgresDocIndex keeps chunks and their embeddings in Supabase (pgvector) and the original files
in Supabase Storage, so nothing is lost when the server restarts.

Both have the same methods: list_documents, get, add, remove, delete_chat.
"""

import json
import logging
import shutil
import time
from pathlib import Path
from urllib.parse import quote

import httpx
import numpy as np
from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_core.vectorstores.utils import maximal_marginal_relevance

from src.langgraphagenticai.rag.index import build_vector_store, split_documents
from src.langgraphagenticai.rag.loader import load_files

log = logging.getLogger("app")


# ---------- local: FAISS files ----------
class FaissDocIndex:
    def __init__(self, index_dir, embeddings_factory):
        self.index_dir = Path(index_dir)
        self.embeddings_factory = embeddings_factory
        self._cache = {}

    def _path(self, chat_id):
        return self.index_dir / chat_id

    def list_documents(self, chat_id):
        meta = self._path(chat_id) / "files.json"
        return json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else []

    def get(self, chat_id):
        """(vector_store, version) for a chat, loading it from disk if needed; (None, None) if empty."""
        if not chat_id:
            return None, None
        path = self._path(chat_id)
        if not (path / "index.faiss").exists():
            return None, None
        version = (path / "index.faiss").stat().st_mtime_ns
        cached = self._cache.get(chat_id)
        if cached and cached[1] == version:
            return cached
        store = FAISS.load_local(
            str(path), self.embeddings_factory(), allow_dangerous_deserialization=True  # our own files
        )
        self._cache[chat_id] = (store, version)
        return store, version

    def add(self, chat_id, files):
        """
        Index (name, bytes) files into the chat's index. Returns (all_files, new_chunks).
        Uploading a file with the same name again replaces the old copy.
        """
        new_store, chunk_count = build_vector_store(load_files(files), self.embeddings_factory())
        new_names = [name for name, _ in files]
        existing, _ = self.get(chat_id)
        if existing is not None:
            self._delete_chunks(existing, set(new_names))
            existing.merge_from(new_store)
            new_store = existing

        path = self._path(chat_id)
        path.mkdir(parents=True, exist_ok=True)
        new_store.save_local(str(path))
        names = [name for name in self.list_documents(chat_id) if name not in new_names]
        names += list(dict.fromkeys(new_names))
        (path / "files.json").write_text(json.dumps(names), encoding="utf-8")
        return names, chunk_count

    @staticmethod
    def _delete_chunks(store, names) -> int:
        ids = [doc_id for doc_id, doc in store.docstore._dict.items() if doc.metadata.get("source") in names]
        if ids:
            store.delete(ids)
        return len(ids)

    def remove(self, chat_id, name):
        """Remove one file and its chunks. Returns the remaining files; KeyError if unknown."""
        names = self.list_documents(chat_id)
        if name not in names:
            raise KeyError(name)
        remaining = [n for n in names if n != name]
        store, _ = self.get(chat_id)
        if not remaining or store is None:
            self.delete_chat(chat_id)
            return []
        self._delete_chunks(store, {name})
        store.save_local(str(self._path(chat_id)))
        (self._path(chat_id) / "files.json").write_text(json.dumps(remaining), encoding="utf-8")
        return remaining

    def delete_chat(self, chat_id):
        self._cache.pop(chat_id, None)
        shutil.rmtree(self._path(chat_id), ignore_errors=True)


# ---------- Supabase: Storage for the original files ----------
class SupabaseStorage:
    """Upload and delete files in a private Supabase Storage bucket with the server's secret key."""

    def __init__(self, url, service_key, bucket="documents"):
        self.base = f"{url.rstrip('/')}/storage/v1/object"
        self.bucket = bucket
        self.headers = {"apikey": service_key, "Authorization": f"Bearer {service_key}"}

    def upload(self, path, data: bytes) -> bool:
        try:
            response = httpx.post(
                f"{self.base}/{self.bucket}/{quote(path)}",
                content=data,
                headers={**self.headers, "x-upsert": "true", "Content-Type": "application/octet-stream"},
                timeout=60,
            )
            response.raise_for_status()
            return True
        except Exception as error:  # the index still works without the original file
            log.warning("Could not store %s in Supabase Storage: %s", path, error)
            return False

    def remove(self, paths) -> None:
        if not paths:
            return
        try:
            httpx.request(
                "DELETE", f"{self.base}/{self.bucket}", json={"prefixes": list(paths)}, headers=self.headers, timeout=30
            ).raise_for_status()
        except Exception as error:
            log.warning("Could not delete %s from Supabase Storage: %s", paths, error)


# ---------- Supabase: pgvector ----------
def _vector(values) -> str:
    return "[" + ",".join(f"{v:.7g}" for v in values) + "]"


class PgChatRetriever:
    """Searches one chat's chunks in Postgres; used by the search_documents tool like a vector store."""

    def __init__(self, pool, chat_id, embeddings_factory):
        self.pool, self.chat_id, self.embeddings_factory = pool, chat_id, embeddings_factory

    def _nearest(self, query, limit):
        query_vector = self.embeddings_factory().embed_query(query)
        with self.pool.connection() as conn:
            rows = conn.execute(
                """SELECT file_name, page, content, embedding::text AS embedding FROM doc_chunks
                   WHERE chat_id = %s ORDER BY embedding <=> %s::vector LIMIT %s""",
                (self.chat_id, _vector(query_vector), limit),
            ).fetchall()
        return query_vector, rows

    @staticmethod
    def _document(row):
        metadata = {"source": row["file_name"]}
        if row["page"] is not None:
            metadata["page"] = row["page"]
        return Document(page_content=row["content"], metadata=metadata)

    def similarity_search(self, query, k=4):
        return [self._document(row) for row in self._nearest(query, k)[1]]

    def max_marginal_relevance_search(self, query, k=4, fetch_k=12):
        """The fetch_k nearest chunks, then MMR picks k that are relevant and not repetitive."""
        query_vector, rows = self._nearest(query, fetch_k)
        if not rows:
            return []
        embeddings = [json.loads(row["embedding"]) for row in rows]
        picked = maximal_marginal_relevance(np.array(query_vector), embeddings, k=min(k, len(rows)))
        return [self._document(rows[i]) for i in picked]


class PostgresDocIndex:
    def __init__(self, pool, embeddings_factory, storage: SupabaseStorage | None = None):
        self.pool = pool
        self.embeddings_factory = embeddings_factory
        self.storage = storage

    def list_documents(self, chat_id):
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT name FROM doc_files WHERE chat_id = %s ORDER BY created_at, name", (chat_id,)
            ).fetchall()
        return [row["name"] for row in rows]

    def get(self, chat_id):
        if not chat_id:
            return None, None
        with self.pool.connection() as conn:
            row = conn.execute("SELECT max(created_at) AS version FROM doc_files WHERE chat_id = %s", (chat_id,)).fetchone()
        if row["version"] is None:
            return None, None
        return PgChatRetriever(self.pool, chat_id, self.embeddings_factory), row["version"]

    def add(self, chat_id, files):
        chunks = split_documents(load_files(files))
        vectors = self.embeddings_factory().embed_documents([chunk.page_content for chunk in chunks])
        names = list(dict.fromkeys(name for name, _ in files))
        now = time.time()

        stored = {}
        if self.storage:
            for name, data in files:
                path = f"{chat_id}/{name}"
                stored[name] = path if self.storage.upload(path, data) else None

        with self.pool.connection() as conn, conn.transaction():
            # Same name again replaces the old copy (its chunks go with it: ON DELETE CASCADE).
            conn.execute("DELETE FROM doc_files WHERE chat_id = %s AND name = ANY(%s)", (chat_id, names))
            for name in names:
                conn.execute(
                    "INSERT INTO doc_files (chat_id, name, storage_path, created_at) VALUES (%s, %s, %s, %s)",
                    (chat_id, name, stored.get(name), now),
                )
            with conn.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO doc_chunks (chat_id, file_name, page, content, embedding) VALUES (%s, %s, %s, %s, %s::vector)",
                    [
                        (chat_id, chunk.metadata["source"], chunk.metadata.get("page"), chunk.page_content, _vector(vector))
                        for chunk, vector in zip(chunks, vectors)
                    ],
                )
        return self.list_documents(chat_id), len(chunks)

    def remove(self, chat_id, name):
        with self.pool.connection() as conn:
            row = conn.execute(
                "DELETE FROM doc_files WHERE chat_id = %s AND name = %s RETURNING storage_path", (chat_id, name)
            ).fetchone()
        if row is None:
            raise KeyError(name)
        if self.storage and row["storage_path"]:
            self.storage.remove([row["storage_path"]])
        return self.list_documents(chat_id)

    def delete_chat(self, chat_id):
        with self.pool.connection() as conn:
            rows = conn.execute("DELETE FROM doc_files WHERE chat_id = %s RETURNING storage_path", (chat_id,)).fetchall()
        if self.storage:
            self.storage.remove([row["storage_path"] for row in rows if row["storage_path"]])
