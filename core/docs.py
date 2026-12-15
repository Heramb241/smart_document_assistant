"""Changes that span the index, the registry and the uploads folder."""

import logging
from datetime import UTC, datetime

from core import registry, vectorstore
from core.config import get_settings
from core.errors import RegistryUnreadableError
from core.ingest import upload_path, write_lock

logger = logging.getLogger(__name__)

# The database goes last. If a move fails before it, the reset can be tried again.
LIBRARY_ITEMS = (
    "index",
    "index_tmp",
    "index_old",
    "uploads",
    "app.db-wal",
    "app.db-shm",
    "app.db",
)


def delete(doc_id: str) -> None:
    """Remove a document's vectors, rows and original file, in that order.

    Raises ValueError if the id is unknown. A file that is already gone is not an
    error, so a half-finished earlier delete can always be completed.
    """
    # Held so a running re-index can't write the document back into the index.
    with write_lock:
        record = registry.get_document(doc_id)
        if record is None:
            raise ValueError(f"Document {doc_id} doesn't exist")
        _delete_record(record)


def delete_confidential() -> int:
    """Delete every document tagged confidential, all three parts. Return the count.

    Untagged documents are never touched.
    """
    with write_lock:
        records = [doc for doc in registry.list_documents() if doc.confidential]
        for record in records:
            _delete_record(record)
    return len(records)


def _delete_record(record: registry.DocumentRecord) -> None:
    vectorstore.delete_chunks(registry.get_chunk_ids(record.id))
    registry.delete_document(record.id)
    upload_path(record).unlink(missing_ok=True)
    logger.info("Deleted document %s", record.id)


def reset_library() -> None:
    """Start an empty library if the registry is unreadable. Nothing is deleted.

    The old database, index and files move to DATA_DIR/backup-<time>. Does nothing if
    the registry can be read, for example because another tab already reset it.
    """
    with write_lock:
        try:
            registry.init_db()
            registry.list_documents()
            return
        except RegistryUnreadableError:
            logger.warning("The registry is unreadable, starting an empty library")
        data_dir = get_settings().data_dir
        backup = data_dir / f"backup-{datetime.now(UTC):%Y%m%dT%H%M%S%f}"
        # A quick retry can get the same time. What the first try moved stays there.
        backup.mkdir(exist_ok=True)
        for name in LIBRARY_ITEMS:
            if (data_dir / name).exists():
                (data_dir / name).rename(backup / name)
        registry.init_db()
