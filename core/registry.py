"""SQLite document registry. The only module that touches SQLite."""

import sqlite3
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from core.config import get_settings
from core.errors import RegistryUnreadableError


@dataclass
class DocumentRecord:
    """One row of the documents table."""

    id: str
    file_name: str
    file_ext: str
    file_hash: str
    file_size_bytes: int
    page_count: int | None
    chunk_count: int
    embed_model: str
    status: Literal["processing", "ready", "failed"]
    error_message: str | None
    created_at: str
    confidential: bool = False
    duplicate: bool = False  # Not stored. Set when an upload was already indexed.


def init_db() -> None:
    """Create the database, or migrate it to the latest schema.

    Raises RegistryUnreadableError if the database is damaged.
    """
    with _connect() as conn:
        # Finds damage that would otherwise only show up later, on some other query.
        if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RegistryUnreadableError("The document database is damaged")
        # Takes the write lock first, so two sessions can't migrate at once.
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version < 1:
            _migrate_1(conn)
        if version < 2:
            _migrate_2(conn)


def list_documents() -> list[DocumentRecord]:
    """Return all documents, newest first."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM documents ORDER BY created_at DESC, rowid DESC"
        ).fetchall()
    return [_record(row) for row in rows]


def get_document(doc_id: str) -> DocumentRecord | None:
    """Return one document, or None if the id is unknown."""
    with _connect() as conn:
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    return _record(row) if row else None


def find_by_hash(file_hash: str) -> DocumentRecord | None:
    """Return the document with this SHA-256, whatever its status, or None."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE file_hash = ?", (file_hash,)
        ).fetchone()
    return _record(row) if row else None


def create_document(
    file_name: str,
    file_ext: str,
    file_hash: str,
    file_size_bytes: int,
    embed_model: str,
    confidential: bool = False,
) -> DocumentRecord:
    """Insert a document with status "processing"."""
    record = DocumentRecord(
        id=str(uuid.uuid4()),
        file_name=file_name,
        file_ext=file_ext,
        file_hash=file_hash,
        file_size_bytes=file_size_bytes,
        page_count=None,
        chunk_count=0,
        embed_model=embed_model,
        status="processing",
        error_message=None,
        created_at=datetime.now(UTC).isoformat(timespec="microseconds"),
        confidential=confidential,
    )
    with _connect() as conn:
        conn.execute(
            "INSERT INTO documents (id, file_name, file_ext, file_hash,"
            " file_size_bytes, embed_model, status, created_at, confidential)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.id,
                file_name,
                file_ext,
                file_hash,
                file_size_bytes,
                embed_model,
                record.status,
                record.created_at,
                int(confidential),
            ),
        )
    return record


def mark_ready(doc_id: str, chunk_count: int, page_count: int | None) -> None:
    """Move a document from "processing" to "ready"."""
    with _connect() as conn:
        updated = conn.execute(
            "UPDATE documents SET status = 'ready', chunk_count = ?, page_count = ?"
            " WHERE id = ? AND status = 'processing'",
            (chunk_count, page_count, doc_id),
        ).rowcount
    _require_processing(updated, doc_id)


def mark_failed(doc_id: str, message: str) -> None:
    """Move a document from "processing" to "failed" with a user-safe message."""
    with _connect() as conn:
        updated = conn.execute(
            "UPDATE documents SET status = 'failed', error_message = ?"
            " WHERE id = ? AND status = 'processing'",
            (message, doc_id),
        ).rowcount
    _require_processing(updated, doc_id)


def mark_file_missing(doc_id: str, message: str) -> None:
    """Move a document from "ready" to "failed": its file is gone or unreadable."""
    with _connect() as conn:
        updated = conn.execute(
            "UPDATE documents SET status = 'failed', error_message = ?"
            " WHERE id = ? AND status = 'ready'",
            (message, doc_id),
        ).rowcount
    if not updated:
        raise ValueError(f"Document {doc_id} is not ready")


def add_chunks(doc_id: str, chunk_rows: Iterable[tuple[str, int, int | None]]) -> None:
    """Store (chunk id, chunk index, page) rows. All of them or none."""
    with _connect() as conn:
        _insert_chunks(conn, doc_id, chunk_rows)


def replace_chunks(
    doc_id: str, chunk_rows: list[tuple[str, int, int | None]], embed_model: str
) -> None:
    """Swap a document's chunk rows and embedding model after a re-index."""
    with _connect() as conn:
        conn.execute("DELETE FROM chunks WHERE document_id = ?", (doc_id,))
        _insert_chunks(conn, doc_id, chunk_rows)
        conn.execute(
            "UPDATE documents SET chunk_count = ?, embed_model = ? WHERE id = ?",
            (len(chunk_rows), embed_model, doc_id),
        )


def get_chunk_ids(doc_id: str) -> list[str]:
    """Return a document's chunk ids in document order."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id FROM chunks WHERE document_id = ? ORDER BY chunk_index",
            (doc_id,),
        ).fetchall()
    return [row["id"] for row in rows]


def delete_document(doc_id: str) -> None:
    """Delete a document and its chunk rows. Unknown ids are ignored."""
    with _connect() as conn:
        conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))


def set_confidential(doc_id: str, confidential: bool) -> None:
    """Turn a document's confidential tag on or off. Unknown ids are ignored."""
    with _connect() as conn:
        conn.execute(
            "UPDATE documents SET confidential = ? WHERE id = ?",
            (int(confidential), doc_id),
        )


def cleanup_stuck() -> int:
    """Mark documents left in "processing" by a crash as failed. Return the count."""
    with _connect() as conn:
        return conn.execute(
            "UPDATE documents SET status = 'failed', error_message = ?"
            " WHERE status = 'processing'",
            ("Processing was interrupted. Upload the file again.",),
        ).rowcount


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    """Open a connection. Commit on success, roll back on error, always close."""
    path = get_settings().data_dir / "app.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        with conn:
            yield conn
    except sqlite3.DatabaseError as error:
        code = getattr(error, "sqlite_errorcode", 0) & 0xFF  # Drop the extended part.
        if code not in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
            raise
        raise RegistryUnreadableError("The document database is damaged") from error
    finally:
        conn.close()


def _record(row: sqlite3.Row) -> DocumentRecord:
    values = dict(row)
    values["confidential"] = bool(values["confidential"])
    return DocumentRecord(**values)


def _insert_chunks(
    conn: sqlite3.Connection,
    doc_id: str,
    chunk_rows: Iterable[tuple[str, int, int | None]],
) -> None:
    conn.executemany(
        "INSERT INTO chunks (id, document_id, chunk_index, page) VALUES (?, ?, ?, ?)",
        [(chunk_id, doc_id, index, page) for chunk_id, index, page in chunk_rows],
    )


def _require_processing(updated: int, doc_id: str) -> None:
    if not updated:
        raise ValueError(f"Document {doc_id} is not being processed")


def _migrate_1(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            file_name TEXT NOT NULL,
            file_ext TEXT NOT NULL
                CHECK (file_ext IN ('.pdf', '.docx', '.txt', '.md')),
            file_hash TEXT NOT NULL UNIQUE,
            file_size_bytes INTEGER NOT NULL CHECK (file_size_bytes > 0),
            page_count INTEGER,
            chunk_count INTEGER NOT NULL DEFAULT 0,
            embed_model TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('processing', 'ready', 'failed')),
            error_message TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE chunks (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
            chunk_index INTEGER NOT NULL,
            page INTEGER,
            UNIQUE (document_id, chunk_index)
        )
        """
    )
    conn.execute("CREATE INDEX idx_documents_created ON documents (created_at DESC)")
    conn.execute("CREATE INDEX idx_chunks_document ON chunks (document_id)")
    conn.execute("PRAGMA user_version = 1")


def _migrate_2(conn: sqlite3.Connection) -> None:
    """Add the confidential tag. Existing documents start untagged."""
    conn.execute(
        "ALTER TABLE documents ADD COLUMN confidential INTEGER NOT NULL DEFAULT 0"
        " CHECK (confidential IN (0, 1))"
    )
    conn.execute("PRAGMA user_version = 2")
