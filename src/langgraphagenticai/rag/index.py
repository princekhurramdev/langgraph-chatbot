"""Split documents into chunks and index them in an in-memory FAISS store."""

from langchain_community.vectorstores import FAISS
from langchain_text_splitters import RecursiveCharacterTextSplitter


def build_vector_store(documents, embeddings, chunk_size=1000, chunk_overlap=150):
    """Return (vector_store, chunk_count). Raises ValueError if there is no text."""
    splitter = RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    chunks = splitter.split_documents(documents)
    if not chunks:
        raise ValueError(
            "No text could be extracted from the uploaded files "
            "(scanned PDFs without a text layer are not supported)."
        )
    return FAISS.from_documents(chunks, embeddings), len(chunks)
