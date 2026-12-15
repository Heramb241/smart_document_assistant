"""Tests for core/docs.py. Uses fake embeddings, no Ollama needed."""

from datetime import datetime, tzinfo
from pathlib import Path

import pytest
from conftest import FakeEmbeddings

from core import docs, registry, vectorstore
from core.config import get_settings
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


def break_database() -> None:
    (get_settings().data_dir / "app.db").write_bytes(b"not a database" * 100)


def test_reset_keeps_the_old_files_and_starts_empty() -> None:
    record = upload("sample.txt")
    break_database()
    docs.reset_library()

    assert registry.list_documents() == []
    assert vectorstore.index_embed_model() is None
    [backup] = get_settings().data_dir.glob("backup-*")
    original = (FIXTURES / "sample.txt").read_bytes()
    assert (backup / "uploads" / upload_path(record).name).read_bytes() == original
    assert (backup / "index" / "index.faiss").exists()
    assert (backup / "app.db").read_bytes().startswith(b"not a database")
    assert upload("sample.txt").status == "ready"


def test_reset_leaves_a_working_library_alone() -> None:
    record = upload("sample.txt")
    docs.reset_library()
    assert registry.get_document(record.id) == record
    assert not list(get_settings().data_dir.glob("backup-*"))


class FrozenClock(datetime):
    """Windows can give two quick calls the same time."""

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> "FrozenClock":
        return cls(2026, 1, 1, tzinfo=tz)


def test_a_failed_reset_can_be_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docs, "datetime", FrozenClock)
    upload("sample.txt")
    break_database()
    rename = Path.rename

    def locked(self: Path, target: Path) -> Path:
        if self.name == "uploads":
            raise PermissionError("in use")
        return rename(self, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", locked)
        with pytest.raises(PermissionError):
            docs.reset_library()
    docs.reset_library()
    assert registry.list_documents() == []
    assert len(list(get_settings().data_dir.glob("backup-*/uploads/*"))) == 1


def test_delete_confidential_removes_only_tagged_documents() -> None:
    kept = upload("sample.txt")
    secret = process_file(
        "secret.md", (FIXTURES / "sample.md").read_bytes(), confidential=True
    )
    assert docs.delete_confidential() == 1
    assert registry.get_document(secret.id) is None
    assert not upload_path(secret).exists()
    assert found_doc_ids([kept.id, secret.id]) == {kept.id}
    assert registry.get_document(kept.id) is not None
    assert upload_path(kept).exists()
    assert docs.delete_confidential() == 0
