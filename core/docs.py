"""Document deletion across the index, the registry and the uploads folder."""

import logging

from core import registry, vectorstore
from core.ingest import upload_path, write_lock

logger = logging.getLogger(__name__)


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
        vectorstore.delete_chunks(registry.get_chunk_ids(doc_id))
        registry.delete_document(doc_id)
        upload_path(record).unlink(missing_ok=True)
    logger.info("Deleted document %s", doc_id)
