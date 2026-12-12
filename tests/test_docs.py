"""Tests for core/docs.py. Uses fake embeddings, no Ollama needed."""

from pathlib import Path

import pytest
from conftest import FakeEmbeddings

from core import docs, registry, vectorstore
from core.errors import NoTextError
from core.ingest import process_file, upload_path
from core.registry import DocumentRecord

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def database(fake: FakeEmbeddings) -> None:
    registry.init_db()


def upload(name: str) -> DocumentRecord:
    return process_file(name, (FIXTURES / name).read_bytes())


def found_doc_ids(doc_ids: list[str]) -> set[str]:
    retriever = vectorstore.get_retriever(doc_ids, 10)
    return {document.metadata["doc_id"] for document in retriever.invoke("x")}


def test_delete_removes_vectors_rows_and_file() -> None:
    pdf, text = upload("sample.pdf"), upload("sample.txt")
    docs.delete(pdf.id)

    assert registry.get_document(pdf.id) is None
    assert registry.get_chunk_ids(pdf.id) == []
    assert not upload_path(pdf).exists()
    assert found_doc_ids([pdf.id, text.id]) == {text.id}
    assert upload_path(text).exists()


def test_deleting_the_last_document_empties_the_index() -> None:
    record = upload("sample.txt")
    docs.delete(record.id)
    assert vectorstore.index_embed_model() is None
    assert registry.list_documents() == []


def test_unknown_id_raises() -> None:
    with pytest.raises(ValueError, match="doesn't exist"):
        docs.delete("missing")


def test_missing_file_does_not_block_the_rest() -> None:
    pdf, text = upload("sample.pdf"), upload("sample.txt")
    upload_path(pdf).unlink()
    docs.delete(pdf.id)
    assert registry.get_document(pdf.id) is None
    assert found_doc_ids([pdf.id, text.id]) == {text.id}


def test_failed_document_can_be_deleted() -> None:
    with pytest.raises(NoTextError):
        upload("no_text.pdf")
    [record] = registry.list_documents()
    docs.delete(record.id)
    assert registry.list_documents() == []


def test_deleted_document_can_be_uploaded_again() -> None:
    first = upload("sample.txt")
    docs.delete(first.id)
    again = upload("sample.txt")
    assert (again.status, again.duplicate) == ("ready", False)
    assert again.id != first.id
