import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from src.langgraphagenticai.graph.graph_builder import GraphBuilder
from src.langgraphagenticai.rag.index import build_vector_store
from src.langgraphagenticai.rag.loader import load_file, load_files
from src.langgraphagenticai.rag.retriever_tool import create_retriever_tool, format_citation
from tests.conftest import tool_call_message

NOTES = "The project deadline is 15 January.\n\nThe budget is 5000 USD."


@pytest.fixture
def store():
    documents = load_files([("notes.txt", NOTES.encode("utf-8"))])
    vector_store, chunks = build_vector_store(documents, DeterministicFakeEmbedding(size=32))
    assert chunks == 1
    return vector_store


def test_loader_reads_text_and_rejects_unknown_types():
    docs = load_file("notes.md", "# Title\nBody".encode("utf-8"))
    assert docs[0].metadata == {"source": "notes.md"}
    assert load_file("empty.txt", b"   ") == []
    with pytest.raises(ValueError, match="Unsupported"):
        load_file("image.png", b"...")


def test_empty_documents_raise_clear_error():
    with pytest.raises(ValueError, match="No text could be extracted"):
        build_vector_store([], DeterministicFakeEmbedding(size=32))


def test_citation_format():
    assert format_citation({"source": "report.pdf", "page": 3}) == "[report.pdf p.3]"
    assert format_citation({"source": "notes.txt"}) == "[notes.txt]"


def test_retriever_tool_returns_tagged_passages(store):
    output = create_retriever_tool(store).invoke({"query": "deadline"})
    assert output.startswith("[notes.txt]")
    assert "15 January" in output


def test_chat_with_docs_graph_uses_retriever(make_model, config, store):
    model = make_model(
        tool_call_message("search_documents", {"query": "deadline"}),
        AIMessage("The deadline is 15 January [notes.txt]."),
    )
    graph = GraphBuilder(model, vector_store=store).setup_graph("Chat with Docs")
    result = graph.invoke({"messages": [HumanMessage("When is the deadline?")]}, config)

    tool_messages = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert "15 January" in tool_messages[0].content
    assert result["messages"][-1].content.endswith("[notes.txt].")


def test_chat_with_docs_requires_index(make_model):
    with pytest.raises(ValueError, match="document index"):
        GraphBuilder(make_model()).setup_graph("Chat with Docs")


def test_bm25_ranks_exact_term_matches():
    from src.langgraphagenticai.rag.retriever_tool import BM25

    index = BM25(["the cat sat", "invoice INV-4471 is overdue", "dogs and cats"])
    assert index.top("INV-4471", 3) == [1]
    assert index.top("nothing matches", 3) == []


def test_hybrid_search_finds_exact_terms_that_meaning_search_misses():
    from src.langgraphagenticai.rag.retriever_tool import BM25, hybrid_search, stored_documents

    files = [(f"filler{i}.txt", f"General notes number {i} about meetings and plans.".encode()) for i in range(12)]
    files.append(("billing.txt", b"Invoice INV-4471 must be paid by Friday."))
    vector_store, _ = build_vector_store(load_files(files), DeterministicFakeEmbedding(size=32))
    chunks = stored_documents(vector_store)
    assert len(chunks) == 13

    results = hybrid_search(vector_store, "INV-4471", k=2, keyword_index=BM25([c.page_content for c in chunks]), chunks=chunks)
    assert len(results) == 2
    assert any(doc.metadata["source"] == "billing.txt" for doc in results)
