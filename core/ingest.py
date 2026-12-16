"""Document ingestion and re-indexing."""

import hashlib
import logging
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from threading import Lock

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from core import registry, vectorstore
from core.config import Settings, get_settings
from core.errors import (
    EmbeddingMismatchError,
    FileTooLargeError,
    NoTextError,
    ProviderUnavailableError,
    UnsupportedFileError,
)
from core.loaders import SUPPORTED_EXTENSIONS, load_file
from core.providers import embed_model_id
from core.registry import DocumentRecord

logger = logging.getLogger(__name__)

# Receives the step name and the progress within that step, 0 to 1.
ProgressCallback = Callable[[str, float], None]

# One upload or re-index at a time. A re-index replaces the whole index, so an upload
# finishing in the middle of it would vanish from search.
write_lock = Lock()

FILE_MISSING = "The original file is missing. Upload it again."
FILE_UNREADABLE = "The original file can't be read. Upload it again."


def process_file(
    file_name: str,
    data: bytes,
    on_progress: ProgressCallback | None = None,
    settings: Settings | None = None,
    confidential: bool = False,
) -> DocumentRecord:
    """Store an uploaded file and make it searchable.

    Returns the existing record with duplicate=True if the same bytes are already
    indexed. A confidential upload tags that existing record too. An untagged upload
    never removes a tag. If anything fails, the document is marked failed, its file
    is removed, and the index stays as it was.
    """
    settings = settings or get_settings()
    report = on_progress or _ignore_progress
    extension = Path(file_name).suffix.lower()
    _validate(extension, data, settings)
    file_hash = hashlib.sha256(data).hexdigest()
    with write_lock:
        existing = registry.find_by_hash(file_hash)
        if existing and existing.status != "failed":
            if confidential and not existing.confidential:
                registry.set_confidential(existing.id, True)
            return replace(
                existing,
                confidential=existing.confidential or confidential,
                duplicate=True,
            )
        if existing:
            # A failed upload or re-index can leave chunks and a stored file behind.
            vectorstore.delete_chunks(registry.get_chunk_ids(existing.id))
            registry.delete_document(existing.id)
            upload_path(existing).unlink(missing_ok=True)
        record = registry.create_document(
            file_name,
            extension,
            file_hash,
            len(data),
            embed_model_id(settings),
            confidential,
        )
        try:
            _index_document(record, data, report, settings)
        # Streamlit stops a running script with a BaseException, for example when the
        # user reloads the page. That must not leave the document stuck.
        except BaseException as error:
            logger.warning("Document %s failed: %s", record.id, type(error).__name__)
            registry.mark_failed(record.id, _user_message(error))
            upload_path(record).unlink(missing_ok=True)
            raise
    report("Done", 1.0)
    return registry.get_document(record.id) or record


def reindex_all(
    on_progress: ProgressCallback | None = None, settings: Settings | None = None
) -> int:
    """Rebuild the index from the stored files. Return the number of documents.

    The old index stays in use until the new one is complete. A document whose
    stored file is gone or can't be read is skipped and marked failed, and the
    rest are re-indexed.
    """
    settings = settings or get_settings()
    report = on_progress or _ignore_progress
    with write_lock:
        records = [doc for doc in registry.list_documents() if doc.status == "ready"]
        chunks_by_doc: dict[str, list[Document]] = {}
        skipped: dict[str, str] = {}
        for number, record in enumerate(records):
            report("Reading", number / len(records))
            try:
                pages = load_file(upload_path(record))
            except FileNotFoundError:
                logger.warning("Document %s has no stored file", record.id)
                skipped[record.id] = FILE_MISSING
                continue
            except NoTextError:
                logger.warning("Document %s has an unreadable stored file", record.id)
                skipped[record.id] = FILE_UNREADABLE
                continue
            chunks_by_doc[record.id] = _split(record, pages, settings)
        vectorstore.add_chunks(
            [chunk for chunks in chunks_by_doc.values() for chunk in chunks],
            [id_ for doc, chunks in chunks_by_doc.items() for id_ in _ids(doc, chunks)],
            settings,
            lambda fraction: report("Embedding", fraction),
            replace=True,
        )
        for doc_id, chunks in chunks_by_doc.items():
            registry.replace_chunks(
                doc_id, _chunk_rows(doc_id, chunks), embed_model_id(settings)
            )
        for doc_id, message in skipped.items():
            vectorstore.delete_chunks(registry.get_chunk_ids(doc_id))
            registry.mark_file_missing(doc_id, message)
    report("Done", 1.0)
    return len(chunks_by_doc)


def needs_reindex(settings: Settings | None = None) -> bool:
    """Return True if ready documents can't be searched with these settings.

    That is when the index was built with another embedding model, or is missing.
    """
    settings = settings or get_settings()
    if not any(doc.status == "ready" for doc in registry.list_documents()):
        return False
    return vectorstore.index_embed_model() != embed_model_id(settings)


def cleanup_stuck() -> int:
    """Clean up documents left in "processing" by a crash. Return the count.

    Call once when the app process starts, never per browser session, or it would
    cancel an upload running in another tab.
    """
    with write_lock:
        for record in registry.list_documents():
            if record.status == "processing":
                vectorstore.delete_chunks(registry.get_chunk_ids(record.id))
                upload_path(record).unlink(missing_ok=True)
        return registry.cleanup_stuck()


def _validate(extension: str, data: bytes, settings: Settings) -> None:
    if extension not in SUPPORTED_EXTENSIONS:
        raise UnsupportedFileError(f"{extension or 'This file type'} isn't supported")
    if len(data) > settings.max_file_mb * 1024 * 1024:
        raise FileTooLargeError(f"The file is larger than {settings.max_file_mb} MB")
    if not data:
        raise NoTextError("No readable text found")


def _index_document(
    record: DocumentRecord,
    data: bytes,
    report: ProgressCallback,
    settings: Settings,
) -> None:
    report("Reading", 0.0)
    path = upload_path(record)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    pages = load_file(path)

    report("Splitting", 0.0)
    chunks = _split(record, pages, settings)
    # Saved before the vectors, so cleanup_stuck can find them after a crash.
    registry.add_chunks(record.id, _chunk_rows(record.id, chunks))

    report("Embedding", 0.0)
    vectorstore.add_chunks(
        chunks,
        _ids(record.id, chunks),
        settings,
        lambda fraction: report("Embedding", fraction),
    )
    page_count = len(pages) if record.file_ext == ".pdf" else None
    registry.mark_ready(record.id, len(chunks), page_count)


def _split(
    record: DocumentRecord, pages: list[Document], settings: Settings
) -> list[Document]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=settings.chunk_size, chunk_overlap=settings.chunk_overlap
    )
    chunks = splitter.split_documents(pages)
    for index, chunk in enumerate(chunks):
        chunk.metadata |= {
            "doc_id": record.id,
            "source": record.file_name,
            "chunk_index": index,
        }
    return chunks


def _ids(doc_id: str, chunks: list[Document]) -> list[str]:
    return [f"{doc_id}-{index}" for index in range(len(chunks))]


def _chunk_rows(
    doc_id: str, chunks: list[Document]
) -> list[tuple[str, int, int | None]]:
    ids = _ids(doc_id, chunks)
    return [
        (id_, index, chunk.metadata["page"])
        for index, (id_, chunk) in enumerate(zip(ids, chunks, strict=True))
    ]


def upload_path(record: DocumentRecord) -> Path:
    """Return where a document's original file is stored, named by id only."""
    return get_settings().data_dir / "uploads" / f"{record.id}{record.file_ext}"


def _user_message(error: BaseException) -> str:
    if isinstance(
        error, (NoTextError, ProviderUnavailableError, EmbeddingMismatchError)
    ):
        return str(error)
    return "Something went wrong. Upload the file again."


def _ignore_progress(step: str, fraction: float) -> None:
    pass
