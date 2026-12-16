"""Tests for core/loaders.py."""

import shutil
import zipfile
from pathlib import Path

import pytest
from pypdf import PdfWriter

from core import loaders
from core.errors import NoTextError, UnsupportedFileError
from core.loaders import load_file

FIXTURES = Path(__file__).parent / "fixtures"


def test_pdf_pages_are_numbered_from_one() -> None:
    pages = load_file(FIXTURES / "sample.pdf")
    assert [page.metadata for page in pages] == [{"page": 1}, {"page": 2}, {"page": 3}]
    assert "shipping takes 5 business days" in pages[1].page_content


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("sample.docx", "25 vacation days"),
        ("sample.txt", "The café opens at 8:00."),
        ("sample.md", "pull a model"),
    ],
)
def test_other_types_have_no_page(name: str, text: str) -> None:
    [document] = load_file(FIXTURES / name)
    assert text in document.page_content
    assert document.metadata == {"page": None}


def test_uppercase_extension(tmp_path: Path) -> None:
    path = tmp_path / "SAMPLE.PDF"
    shutil.copy(FIXTURES / "sample.pdf", path)
    assert len(load_file(path)) == 3


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "cp1252"])
def test_windows_text_encodings(tmp_path: Path, encoding: str) -> None:
    path = tmp_path / "note.txt"
    path.write_text("Café – 5 €", encoding=encoding)
    assert load_file(path)[0].page_content == "Café – 5 €"


def test_windows_line_endings_become_paragraph_breaks(tmp_path: Path) -> None:
    path = tmp_path / "note.md"
    path.write_bytes(b"one\r\n\r\ntwo")
    assert load_file(path)[0].page_content == "one\n\ntwo"


@pytest.mark.parametrize("name", ["table.xlsx", "noextension"])
def test_unsupported_types(name: str) -> None:
    with pytest.raises(UnsupportedFileError):
        load_file(Path(name))


def test_pdf_without_text_layer() -> None:
    with pytest.raises(NoTextError):
        load_file(FIXTURES / "no_text.pdf")


@pytest.mark.parametrize("name", ["bad.pdf", "bad.docx", "empty.pdf", "blank.txt"])
def test_damaged_or_empty_files(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.write_bytes(b"not a real file" if name.startswith("bad") else b"")
    with pytest.raises(NoTextError):
        load_file(path)


def test_zip_that_is_not_a_word_file(tmp_path: Path) -> None:
    path = tmp_path / "fake.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("other.xml", "<a/>")
    with pytest.raises(NoTextError):
        load_file(path)


WORD_XML = (
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    "<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
)


def test_docx_that_unpacks_too_large_is_refused_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A real zip bomb would be gigabytes. A small limit shows the same check.
    monkeypatch.setattr(loaders, "MAX_DOCX_TEXT_BYTES", 1000)
    path = tmp_path / "bomb.docx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", WORD_XML.format(text="a" * 600))
        archive.writestr("word/header1.xml", WORD_XML.format(text="b" * 600))
    with pytest.raises(NoTextError):
        load_file(path)


def test_docx_under_the_unpack_limit_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(loaders, "MAX_DOCX_TEXT_BYTES", 1000)
    path = tmp_path / "small.docx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", WORD_XML.format(text="hello"))
        # Images are never unpacked for text, so they don't count.
        archive.writestr("word/media/image1.png", b"x" * 5000)
    [document] = load_file(path)
    assert "hello" in document.page_content


def test_password_protected_pdf(tmp_path: Path) -> None:
    writer = PdfWriter(clone_from=FIXTURES / "sample.pdf")
    writer.encrypt("secret", algorithm="RC4-128")
    path = tmp_path / "locked.pdf"
    writer.write(path)
    with pytest.raises(NoTextError):
        load_file(path)
