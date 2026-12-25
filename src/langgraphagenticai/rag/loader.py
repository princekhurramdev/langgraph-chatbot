"""Turn uploaded files into LangChain Documents (PDF pages keep their page number)."""

from io import BytesIO
from pathlib import Path

from langchain_core.documents import Document
from pypdf import PdfReader

SUPPORTED_EXTENSIONS = ("pdf", "txt", "md")


def load_file(name: str, data: bytes, max_pages: int = 0, max_chars: int = 0) -> list[Document]:
    """One file's text. Raises ValueError if it is over max_pages or max_chars (0 = no limit)."""
    suffix = Path(name).suffix.lower().lstrip(".")

    if suffix == "pdf":
        reader = PdfReader(BytesIO(data))
        if max_pages and len(reader.pages) > max_pages:
            raise ValueError(f"{name} has {len(reader.pages)} pages. The most allowed is {max_pages}.")
        documents, length = [], 0
        for page_number, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            length += len(text)
            _check_length(name, length, max_chars)
            if text:
                documents.append(
                    Document(page_content=text, metadata={"source": name, "page": page_number})
                )
        return documents

    if suffix in ("txt", "md"):
        text = data.decode("utf-8-sig", errors="replace").strip()
        _check_length(name, len(text), max_chars)
        return [Document(page_content=text, metadata={"source": name})] if text else []

    raise ValueError(f"Unsupported file type: {name}")


def _check_length(name: str, length: int, max_chars: int) -> None:
    if max_chars and length > max_chars:
        raise ValueError(f"{name} has too much text. The most allowed is {max_chars:,} characters.")


def load_files(files, max_pages: int = 0, max_chars: int = 0) -> list[Document]:
    """Load (name, bytes) pairs, e.g. from the upload endpoint."""
    documents = []
    for name, data in files:
        documents.extend(load_file(name, data, max_pages, max_chars))
    return documents
