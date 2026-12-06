"""Turn uploaded files into LangChain Documents (PDF pages keep their page number)."""

from io import BytesIO
from pathlib import Path

from langchain_core.documents import Document
from pypdf import PdfReader

SUPPORTED_EXTENSIONS = ("pdf", "txt", "md")


def load_file(name: str, data: bytes) -> list[Document]:
    suffix = Path(name).suffix.lower().lstrip(".")

    if suffix == "pdf":
        reader = PdfReader(BytesIO(data))
        documents = []
        for page_number, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                documents.append(
                    Document(page_content=text, metadata={"source": name, "page": page_number})
                )
        return documents

    if suffix in ("txt", "md"):
        text = data.decode("utf-8-sig", errors="replace").strip()
        return [Document(page_content=text, metadata={"source": name})] if text else []

    raise ValueError(f"Unsupported file type: {name}")


def load_files(files) -> list[Document]:
    """Load (name, bytes) pairs, e.g. from Streamlit's file_uploader."""
    documents = []
    for name, data in files:
        documents.extend(load_file(name, data))
    return documents
