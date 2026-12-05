"""Turn uploaded files into LangChain Documents (PDF pages keep their page number)."""

from io import BytesIO
from pathlib import Path

from langchain_core.documents import Document
from pypdf import PdfReader

SUPPORTED_EXTENSIONS = ("pdf", "docx", "txt", "md")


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

    if suffix == "docx":
        return [Document(page_content=text, metadata={"source": name})] if (text := docx_text(data)) else []

    if suffix in ("txt", "md"):
        text = data.decode("utf-8-sig", errors="replace").strip()
        return [Document(page_content=text, metadata={"source": name})] if text else []

    raise ValueError(f"Unsupported file type: {name}")


def docx_text(data: bytes) -> str:
    """The text of a Word (.docx) file: paragraphs, then table rows (cells joined with " | ")."""
    from docx import Document as WordDocument  # python-docx

    try:
        word = WordDocument(BytesIO(data))
    except Exception as error:
        raise ValueError("This Word file could not be read. Save it as .docx and try again.") from error
    lines = [paragraph.text.strip() for paragraph in word.paragraphs]
    for table in word.tables:
        for row in table.rows:
            lines.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(line for line in lines if line).strip()


def load_files(files) -> list[Document]:
    """Load (name, bytes) pairs, e.g. from Streamlit's file_uploader."""
    documents = []
    for name, data in files:
        documents.extend(load_file(name, data))
    return documents
