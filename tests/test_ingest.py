"""Tests for core/ingest.py. Uses fake embeddings, no Ollama needed."""

from pathlib import Path

import pytest
from conftest import FakeEmbeddings

from core import ingest, registry, vectorstore
from core.config import get_settings
from core.errors import (
    EmbeddingMismatchError,
    FileTooLargeError,
    NoTextError,
    ProviderUnavailableError,
    UnsupportedFileError,
)
from core.ingest import process_file
from core.registry import DocumentRecord

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def database(fake: FakeEmbeddings) -> None:
    registry.init_db()


def upload(name: str) -> DocumentRecord:
    return process_file(name, (FIXTURES / name).read_bytes())


def uploads(tmp_path: Path) -> list[str]:
    folder = tmp_path / "uploads"
    return sorted(path.name for path in folder.iterdir()) if folder.exists() else []


def search(question: str) -> list[dict[str, object]]:
    ids = [document.id for document in registry.list_documents()]
    found = vectorstore.get_retriever(ids, 1).invoke(question)
    return [document.metadata for document in found]


def test_pdf_is_stored_and_searchable(tmp_path: Path) -> None:
    steps: list[tuple[str, float]] = []
    data = (FIXTURES / "sample.pdf").read_bytes()
    record = process_file(
        "My report.PDF", data, lambda step, fraction: steps.append((step, fraction))
    )
    assert (record.status, record.page_count, record.chunk_count) == ("ready", 3, 3)
    assert (record.embed_model, record.duplicate) == ("ollama:first", False)
    assert uploads(tmp_path) == [f"{record.id}.pdf"]
    assert registry.get_chunk_ids(record.id) == [f"{record.id}-{n}" for n in range(3)]
    assert search("The warranty lasts two years.") == [
        {
            "doc_id": record.id,
            "source": "My report.PDF",
            "page": 3,
            "chunk_index": 2,
        }
    ]
    assert steps == [
        ("Reading", 0.0),
        ("Splitting", 0.0),
        ("Embedding", 0.0),
        ("Embedding", 1.0),
        ("Done", 1.0),
    ]


@pytest.mark.parametrize("name", ["sample.docx", "sample.txt", "sample.md"])
def test_other_types_have_no_page_count(name: str) -> None:
    record = upload(name)
    assert (record.status, record.page_count, record.chunk_count) == ("ready", None, 1)


def test_long_text_is_split_with_the_given_settings() -> None:
    settings = get_settings().model_copy(update={"chunk_size": 50, "chunk_overlap": 5})
    record = process_file("long.txt", b"some words " * 100, settings=settings)
    assert record.chunk_count > 20


def test_duplicate_is_not_processed_again(fake: FakeEmbeddings, tmp_path: Path) -> None:
    first = upload("sample.txt")
    again = process_file("renamed.txt", (FIXTURES / "sample.txt").read_bytes())
    assert (again.id, again.duplicate, again.file_name) == (
        first.id,
        True,
        "sample.txt",
    )
    assert fake.batches == [1]
    assert len(uploads(tmp_path)) == 1


def test_confidential_upload_is_tagged() -> None:
    data = (FIXTURES / "sample.txt").read_bytes()
    record = process_file("sample.txt", data, confidential=True)
    stored = registry.get_document(record.id)
    assert record.confidential and stored is not None and stored.confidential


def test_duplicate_upload_adds_the_tag_but_never_removes_it() -> None:
    first = upload("sample.txt")
    data = (FIXTURES / "sample.txt").read_bytes()
    tagged = process_file("sample.txt", data, confidential=True)
    assert (tagged.id, tagged.duplicate, tagged.confidential) == (first.id, True, True)
    again = process_file("sample.txt", data)
    assert again.confidential
    stored = registry.get_document(first.id)
    assert stored is not None and stored.confidential


@pytest.mark.parametrize(
    ("name", "data", "error"),
    [
        ("table.xlsx", b"x", UnsupportedFileError),
        ("big.txt", b"x" * (1024 * 1024 + 1), FileTooLargeError),
        ("empty.txt", b"", NoTextError),
    ],
)
def test_invalid_files_are_not_stored(
    tmp_path: Path, name: str, data: bytes, error: type[Exception]
) -> None:
    settings = get_settings().model_copy(update={"max_file_mb": 1})
    with pytest.raises(error):
        process_file(name, data, settings=settings)
    assert registry.list_documents() == []
    assert uploads(tmp_path) == []


def test_scanned_pdf_is_marked_failed(tmp_path: Path) -> None:
    with pytest.raises(NoTextError):
        upload("no_text.pdf")
    [record] = registry.list_documents()
    assert (record.status, record.error_message) == (
        "failed",
        "No readable text found",
    )
    assert uploads(tmp_path) == []


def test_failed_embedding_can_be_retried(fake: FakeEmbeddings, tmp_path: Path) -> None:
    good = upload("sample.txt")
    fake.fail_after = 1
    with pytest.raises(ProviderUnavailableError):
        upload("sample.pdf")
    assert registry.list_documents()[0].status == "failed"
    assert uploads(tmp_path) == [f"{good.id}.txt"]
    assert search("anything")[0]["doc_id"] == good.id

    fake.fail_after = None
    assert upload("sample.pdf").status == "ready"
    assert len(registry.list_documents()) == 2


def test_stopped_script_does_not_leave_the_document_stuck(tmp_path: Path) -> None:
    class StopScript(BaseException):
        pass

    def stop(step: str, fraction: float) -> None:
        if step == "Embedding":
            raise StopScript

    with pytest.raises(StopScript):
        process_file("note.txt", b"hello", stop)
    assert registry.list_documents()[0].status == "failed"
    assert uploads(tmp_path) == []
    assert process_file("note.txt", b"hello").status == "ready"


def test_cleanup_removes_what_a_crash_left(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    good = upload("sample.txt")

    def crash(*args: object) -> None:
        raise RuntimeError("power cut")

    # The vectors are saved, then nothing after that runs.
    with monkeypatch.context() as patch:
        patch.setattr(registry, "mark_ready", crash)
        patch.setattr(registry, "mark_failed", crash)
        with pytest.raises(RuntimeError):
            upload("sample.pdf")
    assert len(uploads(tmp_path)) == 2

    assert ingest.cleanup_stuck() == 1
    assert uploads(tmp_path) == [f"{good.id}.txt"]
    retriever = vectorstore.get_retriever(
        [document.id for document in registry.list_documents()], 10
    )
    assert [found.metadata["doc_id"] for found in retriever.invoke("x")] == [good.id]


def test_reindex_switches_to_another_model(fake: FakeEmbeddings) -> None:
    pdf, text = upload("sample.pdf"), upload("sample.txt")
    with pytest.raises(NoTextError):
        upload("no_text.pdf")
    settings = get_settings().model_copy(
        update={"ollama_embed_model": "second", "chunk_size": 20, "chunk_overlap": 0}
    )
    with pytest.raises(EmbeddingMismatchError):
        process_file("new.txt", b"new", settings=settings)

    steps: list[str] = []
    assert ingest.reindex_all(lambda step, _: steps.append(step), settings) == 2
    assert steps[0] == "Reading" and steps[-1] == "Done"
    assert vectorstore.index_embed_model() == "ollama:second"
    for document in (pdf, text):
        saved = registry.get_document(document.id)
        assert saved is not None and saved.embed_model == "ollama:second"
        assert saved.chunk_count > document.chunk_count
        assert len(registry.get_chunk_ids(document.id)) == saved.chunk_count


def test_failed_reindex_keeps_the_old_index(fake: FakeEmbeddings) -> None:
    record = upload("sample.txt")
    fake.fail_after = 0
    settings = get_settings().model_copy(update={"ollama_embed_model": "second"})
    with pytest.raises(ProviderUnavailableError):
        ingest.reindex_all(settings=settings)
    assert vectorstore.index_embed_model() == "ollama:first"
    assert search("anything")[0]["doc_id"] == record.id


def test_reindex_skips_a_document_whose_file_is_missing() -> None:
    gone, kept = upload("sample.pdf"), upload("sample.txt")
    ingest.upload_path(gone).unlink()
    settings = get_settings().model_copy(update={"ollama_embed_model": "second"})

    assert ingest.reindex_all(settings=settings) == 1
    assert vectorstore.index_embed_model() == "ollama:second"
    failed = registry.get_document(gone.id)
    assert failed is not None and failed.status == "failed"
    assert failed.error_message == "The original file is missing. Upload it again."
    saved = registry.get_document(kept.id)
    assert saved is not None and saved.embed_model == "ollama:second"
    assert not ingest.needs_reindex(settings)
    every_id = [gone.id, kept.id]
    found = vectorstore.get_retriever(every_id, 10, settings).invoke("anything")
    assert {document.metadata["doc_id"] for document in found} == {kept.id}


def test_reindex_skips_a_document_whose_file_is_damaged() -> None:
    broken, kept = upload("sample.pdf"), upload("sample.txt")
    ingest.upload_path(broken).write_bytes(b"not a pdf any more")
    settings = get_settings().model_copy(update={"ollama_embed_model": "second"})

    assert ingest.reindex_all(settings=settings) == 1
    failed = registry.get_document(broken.id)
    assert failed is not None and failed.status == "failed"
    assert failed.error_message == "The original file can't be read. Upload it again."
    saved = registry.get_document(kept.id)
    assert saved is not None and saved.embed_model == "ollama:second"
    assert not ingest.needs_reindex(settings)
    every_id = [broken.id, kept.id]
    found = vectorstore.get_retriever(every_id, 10, settings).invoke("anything")
    assert {document.metadata["doc_id"] for document in found} == {kept.id}


def test_reindex_with_every_file_missing_removes_the_old_index() -> None:
    record = upload("sample.txt")
    ingest.upload_path(record).unlink()
    settings = get_settings().model_copy(update={"ollama_embed_model": "second"})

    assert ingest.reindex_all(settings=settings) == 0
    assert vectorstore.load_index() is None
    assert not ingest.needs_reindex(settings)


def test_reindex_without_documents() -> None:
    assert ingest.reindex_all() == 0


def test_needs_reindex_when_the_embedding_model_changes(fake: FakeEmbeddings) -> None:
    assert not ingest.needs_reindex()
    upload("sample.txt")
    assert not ingest.needs_reindex()
    other = get_settings().model_copy(update={"ollama_embed_model": "second"})
    assert ingest.needs_reindex(other)
    ingest.reindex_all(settings=other)
    assert ingest.needs_reindex()
    assert not ingest.needs_reindex(other)


# QA pass 2, 2026-12-15.


def test_a_document_marked_missing_can_be_uploaded_again() -> None:
    gone = upload("sample.txt")
    ingest.upload_path(gone).unlink()
    settings = get_settings().model_copy(update={"ollama_embed_model": "second"})
    ingest.reindex_all(settings=settings)

    again = process_file(
        "sample.txt", (FIXTURES / "sample.txt").read_bytes(), settings=settings
    )
    assert not again.duplicate and again.status == "ready"
    assert ingest.upload_path(again).exists()
    assert registry.get_document(gone.id) is None


# QA pass 3, 2026-12-16. Tests marked xfail show bugs found in that pass. They are
# strict, so a fix makes them pass and the run fails until the mark is removed.


@pytest.mark.xfail(
    strict=True,
    reason="Uploading a file again after Re-index all marked it unreadable leaves "
    "the old damaged copy in data/uploads with no row pointing at it",
)
def test_uploading_a_damaged_document_again_removes_the_old_copy(
    tmp_path: Path,
) -> None:
    broken = upload("sample.pdf")
    ingest.upload_path(broken).write_bytes(b"not a pdf any more")
    settings = get_settings().model_copy(update={"ollama_embed_model": "second"})
    ingest.reindex_all(settings=settings)

    again = process_file(
        "sample.pdf", (FIXTURES / "sample.pdf").read_bytes(), settings=settings
    )
    assert again.status == "ready"
    assert registry.get_document(broken.id) is None
    assert uploads(tmp_path) == [f"{again.id}.pdf"]
