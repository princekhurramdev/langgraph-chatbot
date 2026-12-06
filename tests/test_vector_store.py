import pytest
from langchain_core.documents import Document
from langchain_core.embeddings import DeterministicFakeEmbedding

from src.langgraphagenticai.rag.vector_store import VectorStore

EMBEDDINGS = DeterministicFakeEmbedding(size=16)


def docs(*texts, source="a.txt"):
    return [Document(page_content=text, metadata={"source": source}) for text in texts]


def test_search_save_and_load(tmp_path):
    store = VectorStore.from_documents(docs("alpha", "beta", "gamma"), EMBEDDINGS)
    assert store.similarity_search("beta", k=1)[0].page_content == "beta"  # fake embeddings are deterministic per text
    store.save_local(tmp_path)
    assert not (tmp_path / "index.pkl").exists()  # plain JSON, no pickle

    loaded = VectorStore.load_local(tmp_path, EMBEDDINGS)
    assert sorted(d.page_content for d in loaded.documents.values()) == ["alpha", "beta", "gamma"]
    assert loaded.similarity_search("gamma", k=1)[0].page_content == "gamma"


def test_merge_and_delete():
    store = VectorStore.from_documents(docs("alpha", "beta"), EMBEDDINGS)
    store.merge_from(VectorStore.from_documents(docs("delta", source="b.txt"), EMBEDDINGS))
    assert store.index.ntotal == 3 and len(store.documents) == 3

    store.delete([doc_id for doc_id, doc in store.documents.items() if doc.metadata["source"] == "a.txt"])
    assert store.index.ntotal == 1
    assert [d.page_content for d in store.similarity_search("anything", k=5)] == ["delta"]

    store.delete(list(store.documents))
    assert store.similarity_search("anything") == []


def test_indexes_saved_by_the_old_langchain_wrapper_are_converted(tmp_path):
    community = pytest.importorskip("langchain_community.vectorstores")
    community.FAISS.from_documents(docs("old alpha", "old beta"), EMBEDDINGS).save_local(str(tmp_path))

    store = VectorStore.load_local(tmp_path, EMBEDDINGS)
    assert sorted(d.page_content for d in store.documents.values()) == ["old alpha", "old beta"]
    assert store.similarity_search("old beta", k=1)[0].page_content == "old beta"
    assert (tmp_path / "docs.json").exists() and (tmp_path / "index.pkl.bak").exists()
    assert not (tmp_path / "index.pkl").exists()
