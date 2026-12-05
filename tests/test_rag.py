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


def _word_file(*paragraphs, table=None):
    from io import BytesIO

    from docx import Document as WordDocument

    word = WordDocument()
    for text in paragraphs:
        word.add_paragraph(text)
    if table:
        grid = word.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, value in enumerate(row):
                grid.cell(r, c).text = value
    buffer = BytesIO()
    word.save(buffer)
    return buffer.getvalue()


def test_docx_paragraphs_and_tables_are_loaded():
    from src.langgraphagenticai.rag.loader import load_file

    docs = load_file("plan.docx", _word_file("Budget overview", "", "Launch in May", table=[["Item", "Cost"], ["Servers", "$40"]]))
    assert len(docs) == 1 and docs[0].metadata == {"source": "plan.docx"}
    assert docs[0].page_content == "Budget overview\nLaunch in May\nItem | Cost\nServers | $40"


def test_broken_docx_gives_a_clear_error():
    import pytest

    from src.langgraphagenticai.rag.loader import load_file

    with pytest.raises(ValueError, match="could not be read"):
        load_file("broken.docx", b"not a zip file")
