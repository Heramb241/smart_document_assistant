"""File type to loader mapping and text extraction."""

import codecs
import re
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

import docx2txt
from langchain_core.documents import Document
from pypdf import PdfReader
from pypdf.errors import DependencyError, PyPdfError

from core.errors import NoTextError, UnsupportedFileError

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}

# Broken files, plus PDFs that need a password or an encryption package.
# KeyError is a zip without a Word document inside.
_UNREADABLE = (PyPdfError, DependencyError, BadZipFile, KeyError, ParseError)

# docx2txt unpacks these parts into memory. A small file can unpack to gigabytes and
# crash the app, so the sizes the zip declares are checked first. Python's zipfile
# never unpacks past the declared size.
DOCX_TEXT_PARTS = re.compile(r"word/(document|header\d*|footer\d*)\.xml")
MAX_DOCX_TEXT_BYTES = 100 * 1024 * 1024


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
        return [
            Document(
                # Broken PDF fonts can give characters that can't be sent to Ollama.
                page_content=page.extract_text().encode("utf-8", "ignore").decode(),
                metadata={"page": number},
            )
            for number, page in enumerate(PdfReader(path).pages, start=1)
        ]
    if extension == ".docx":
        _check_docx_size(path)
        text: str = docx2txt.process(str(path))
    else:
        # The splitter looks for \n\n, so Windows line endings would hide paragraphs.
        text = _decode(path.read_bytes()).replace("\r\n", "\n")
    return [Document(page_content=text, metadata={"page": None})]


def _check_docx_size(path: Path) -> None:
    """Refuse a DOCX whose text parts unpack to more than MAX_DOCX_TEXT_BYTES."""
    with ZipFile(path) as docx:
        unpacked = sum(
            info.file_size
            for info in docx.infolist()
            if DOCX_TEXT_PARTS.fullmatch(info.filename)
        )
    if unpacked > MAX_DOCX_TEXT_BYTES:
        raise BadZipFile("The text parts are too large to unpack")


def _decode(data: bytes) -> str:
    """Decode UTF-8, UTF-16 with a byte order mark, or older Windows text."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")
