"""A LangChain tool that searches the user's uploaded documents."""

from langchain_core.tools import tool

DOCS_SYSTEM_PROMPT = (
    "You answer questions about the user's uploaded documents. "
    "Call the search_documents tool before answering any question about the documents. "
    "Base your answer only on the passages it returns and cite them inline using the "
    "bracketed tags exactly as given, for example [report.pdf p.3]. "
    "If the passages do not contain the answer, say that the documents don't cover it."
)


def format_citation(metadata: dict) -> str:
    source = metadata.get("source", "document")
    page = metadata.get("page")
    return f"[{source} p.{page}]" if page else f"[{source}]"


def create_retriever_tool(vector_store, k=4):
    @tool("search_documents")
    def search_documents(query: str) -> str:
        """Search the user's uploaded documents and return the most relevant passages with citation tags."""
        documents = vector_store.similarity_search(query, k=k)
        if not documents:
            return "No relevant passages were found in the uploaded documents."
        return "\n\n---\n\n".join(
            f"{format_citation(doc.metadata)}\n{doc.page_content}" for doc in documents
        )

    return search_documents
