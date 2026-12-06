"""A small FAISS vector store for one chat's documents.

Replaces langchain_community's FAISS wrapper (that package is no longer maintained). Passages are
saved as plain JSON next to the FAISS index, not as a Python pickle, so loading an index can never
run code. Indexes saved by the old wrapper (index.pkl) are converted the first time they are opened.

On disk, in the chat's folder:
    index.faiss   the vectors (faiss.write_index)
    docs.json     {"ids": [...], "documents": {id: {"page_content": ..., "metadata": {...}}}}
"""

import json
import pickle
import uuid
from pathlib import Path

import faiss
import numpy as np
from langchain_core.documents import Document

INDEX_FILE = "index.faiss"
DOCS_FILE = "docs.json"
LEGACY_FILE = "index.pkl"  # langchain_community.vectorstores.FAISS


class VectorStore:
    def __init__(self, embeddings, index, ids, documents):
        self.embeddings = embeddings
        self.index = index  # row i of the index is the passage self.ids[i]
        self.ids = list(ids)
        self.documents = dict(documents)  # id -> Document

    # ---------- building ----------
    @classmethod
    def from_documents(cls, documents, embeddings):
        if not documents:
            raise ValueError("No documents to index.")
        vectors = _as_matrix(embeddings.embed_documents([doc.page_content for doc in documents]))
        index = faiss.IndexFlatL2(vectors.shape[1])
        index.add(vectors)
        ids = [uuid.uuid4().hex for _ in documents]
        stored = {doc_id: Document(page_content=doc.page_content, metadata=dict(doc.metadata), id=doc_id) for doc_id, doc in zip(ids, documents, strict=True)}
        return cls(embeddings, index, ids, stored)

    def merge_from(self, other: "VectorStore"):
        """Add every passage of another store (built with the same embeddings) to this one."""
        if other.index.ntotal:
            self.index.add(other.index.reconstruct_n(0, other.index.ntotal))
            self.ids += other.ids
            self.documents.update(other.documents)

    def delete(self, doc_ids):
        """Remove passages by id."""
        doomed = set(doc_ids)
        keep = [row for row, doc_id in enumerate(self.ids) if doc_id not in doomed]
        vectors = self.index.reconstruct_n(0, self.index.ntotal) if self.index.ntotal else np.zeros((0, self.index.d), "float32")
        index = faiss.IndexFlatL2(self.index.d)
        if keep:
            index.add(vectors[keep])
        self.index = index
        self.ids = [self.ids[row] for row in keep]
        for doc_id in doomed:
            self.documents.pop(doc_id, None)

    # ---------- searching ----------
    def similarity_search(self, query: str, k: int = 4):
        if not self.index.ntotal:
            return []
        query_vector = _as_matrix([self.embeddings.embed_query(query)])
        _, rows = self.index.search(query_vector, min(k, self.index.ntotal))
        return [self.documents[self.ids[row]] for row in rows[0] if row != -1]

    # ---------- saving ----------
    def save_local(self, folder):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        faiss.write_index(self.index, str(folder / INDEX_FILE))
        payload = {
            "ids": self.ids,
            "documents": {doc_id: {"page_content": doc.page_content, "metadata": doc.metadata} for doc_id, doc in self.documents.items()},
        }
        (folder / DOCS_FILE).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load_local(cls, folder, embeddings):
        folder = Path(folder)
        if not (folder / DOCS_FILE).exists() and (folder / LEGACY_FILE).exists():
            _convert_legacy(folder)
        index = faiss.read_index(str(folder / INDEX_FILE))
        payload = json.loads((folder / DOCS_FILE).read_text(encoding="utf-8"))
        documents = {
            doc_id: Document(page_content=doc["page_content"], metadata=doc["metadata"], id=doc_id)
            for doc_id, doc in payload["documents"].items()
        }
        return cls(embeddings, index, payload["ids"], documents)


def _as_matrix(vectors):
    return np.asarray(vectors, dtype="float32")


def _convert_legacy(folder: Path):
    """
    Turn an index saved by langchain_community's FAISS (index.pkl) into docs.json. Reading the pickle
    needs that package; these are files this app wrote itself. The old file is kept as index.pkl.bak.
    """
    try:
        import langchain_community.docstore.in_memory  # noqa: F401  (classes the pickle refers to)
    except ImportError as error:
        raise ValueError(
            f"This chat's document index ({folder}) uses an older format. "
            "Remove the documents and upload them again."
        ) from error
    with open(folder / LEGACY_FILE, "rb") as file:
        docstore, row_to_id = pickle.load(file)  # noqa: S301  (our own file, see docstring)
    stored = docstore._dict
    ids = [row_to_id[row] for row in range(len(row_to_id))]
    payload = {
        "ids": ids,
        "documents": {doc_id: {"page_content": stored[doc_id].page_content, "metadata": stored[doc_id].metadata} for doc_id in ids},
    }
    (folder / DOCS_FILE).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    (folder / LEGACY_FILE).replace(folder / f"{LEGACY_FILE}.bak")
