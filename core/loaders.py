"""File type to loader mapping and text extraction."""

import codecs
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from langchain_community.document_loaders import Docx2txtLoader, PyPDFLoader
from langchain_core.documents import Document
from pypdf.errors import DependencyError, PyPdfError

from core.errors import NoTextError, UnsupportedFileError

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}

# Broken files, plus PDFs that need a password or an encryption package.
# KeyError is a zip without a Word document inside.
_UNREADABLE = (PyPdfError, DependencyError, BadZipFile, KeyError, ParseError)


def load_file(path: Path) -> list[Document]:
    """Extract the text of a file.

    PDFs give one Document per page, blank pages included, with a "page" number
    starting at 1. Other types give one Document with "page" set to None.

    Raises UnsupportedFileError for other extensions, and NoTextError if the file
    is scanned, empty, damaged or locked with a password.
    """
    extension = path.suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise UnsupportedFileError(f"{extension or 'This file type'} isn't supported")
    try:
        documents = _extract(path, extension)
    except _UNREADABLE as error:
        raise NoTextError("The file can't be read") from error
    if not any(document.page_content.strip() for document in documents):
        raise NoTextError("No readable text found")
    return documents


def _extract(path: Path, extension: str) -> list[Document]:
    if extension == ".pdf":
        pages = PyPDFLoader(str(path)).load()
        return [
            Document(
                # Broken PDF fonts can give characters that can't be sent to Ollama.
                page_content=page.page_content.encode("utf-8", "ignore").decode(),
                metadata={"page": number},
            )
            for number, page in enumerate(pages, start=1)
        ]
    if extension == ".docx":
        text = Docx2txtLoader(str(path)).load()[0].page_content
    else:
        # The splitter looks for \n\n, so Windows line endings would hide paragraphs.
        text = _decode(path.read_bytes()).replace("\r\n", "\n")
    return [Document(page_content=text, metadata={"page": None})]


def _decode(data: bytes) -> str:
    """Decode UTF-8, UTF-16 with a byte order mark, or older Windows text."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")
