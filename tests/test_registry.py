"""Tests for core/registry.py."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from core import registry
from core.config import get_settings
from core.errors import RegistryUnreadableError
from core.registry import DocumentRecord


@pytest.fixture(autouse=True)
def db_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """Point the registry at an empty temp database."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    registry.init_db()
    yield tmp_path / "data" / "app.db"
    get_settings.cache_clear()


def create(file_hash: str, file_ext: str = ".pdf", size: int = 10) -> DocumentRecord:
    return registry.create_document(
        "report.pdf", file_ext, file_hash, size, "ollama:embed"
    )


def test_init_db_keeps_existing_data(db_path: Path) -> None:
    doc = create("a")
    registry.init_db()
    assert registry.get_document(doc.id) == doc
    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_failed_migration_leaves_nothing_behind(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "other"))
    get_settings.cache_clear()

    def broken(conn: sqlite3.Connection) -> None:
        conn.execute("CREATE TABLE documents (id TEXT)")
        raise RuntimeError("crash")

    with monkeypatch.context() as patch:
        patch.setattr(registry, "_migrate_1", broken)
        with pytest.raises(RuntimeError):
            registry.init_db()
    registry.init_db()
    assert registry.list_documents() == []


def test_lookup_and_newest_first() -> None:
    first, second = create("a"), create("b")
    assert first.status == "processing"
    assert registry.list_documents() == [second, first]
    assert registry.find_by_hash("a") == first
    assert registry.find_by_hash("missing") is None
    assert registry.get_document("missing") is None


@pytest.mark.parametrize(
    ("file_hash", "file_ext", "size"),
    [("a", ".pdf", 10), ("b", ".xlsx", 10), ("b", ".pdf", 0)],
)
def test_bad_rows_are_rejected(file_hash: str, file_ext: str, size: int) -> None:
    create("a")
    with pytest.raises(sqlite3.IntegrityError):
        create(file_hash, file_ext, size)
    assert len(registry.list_documents()) == 1


def test_unknown_status_is_rejected(db_path: Path) -> None:
    create("a")
    with (
        closing(sqlite3.connect(db_path)) as conn,
        pytest.raises(sqlite3.IntegrityError),
    ):
        conn.execute("UPDATE documents SET status = 'other'")


def test_status_only_leaves_processing() -> None:
    ready, failed = create("a"), create("b")
    registry.mark_ready(ready.id, chunk_count=5, page_count=2)
    registry.mark_failed(failed.id, "No readable text")

    saved = registry.get_document(ready.id)
    assert saved is not None
    assert (saved.status, saved.chunk_count, saved.page_count) == ("ready", 5, 2)
    saved = registry.get_document(failed.id)
    assert saved is not None
    assert (saved.status, saved.error_message) == ("failed", "No readable text")

    with pytest.raises(ValueError):
        registry.mark_failed(ready.id, "late")
    with pytest.raises(ValueError):
        registry.mark_ready(failed.id, 1, None)
    with pytest.raises(ValueError):
        registry.mark_ready("missing", 1, None)


def test_a_ready_document_with_a_missing_file_can_be_marked_failed() -> None:
    doc, other = create("a"), create("b")
    registry.mark_ready(doc.id, 1, None)
    registry.mark_file_missing(doc.id, "gone")
    saved = registry.get_document(doc.id)
    assert saved is not None
    assert (saved.status, saved.error_message) == ("failed", "gone")
    with pytest.raises(ValueError):
        registry.mark_file_missing(doc.id, "again")
    with pytest.raises(ValueError):
        registry.mark_file_missing(other.id, "still processing")


def test_chunks_are_ordered_atomic_and_deleted_with_the_document() -> None:
    doc, other = create("a"), create("b")
    registry.add_chunks(doc.id, [("c2", 1, None), ("c1", 0, 1)])
    registry.add_chunks(other.id, [("o1", 0, 1)])
    assert registry.get_chunk_ids(doc.id) == ["c1", "c2"]

    with pytest.raises(sqlite3.IntegrityError):
        registry.add_chunks(doc.id, [("c3", 2, 1), ("c4", 0, 1)])
    assert registry.get_chunk_ids(doc.id) == ["c1", "c2"]
    with pytest.raises(sqlite3.IntegrityError):
        registry.add_chunks("missing", [("c5", 0, 1)])

    registry.delete_document(doc.id)
    assert registry.get_chunk_ids(doc.id) == []
    assert registry.list_documents() == [other]
    assert registry.get_chunk_ids(other.id) == ["o1"]


def test_cleanup_only_touches_processing_rows() -> None:
    ready, stuck = create("a"), create("b")
    registry.mark_ready(ready.id, 1, 1)
    assert registry.cleanup_stuck() == 1
    assert registry.cleanup_stuck() == 0
    saved = registry.get_document(stuck.id)
    assert saved is not None and saved.status == "failed" and saved.error_message
    saved = registry.get_document(ready.id)
    assert saved is not None and saved.status == "ready"


def test_a_damaged_database_is_reported(db_path: Path) -> None:
    db_path.write_bytes(b"not a database" * 100)
    with pytest.raises(RegistryUnreadableError):
        registry.init_db()
    with pytest.raises(RegistryUnreadableError):
        registry.list_documents()


def test_damage_past_the_header_is_found_at_startup(db_path: Path) -> None:
    for number in range(50):
        create(str(number))
    data = bytearray(db_path.read_bytes())
    data[4096:] = b"\xff" * (len(data) - 4096)  # Keep the header page.
    db_path.write_bytes(data)
    with pytest.raises(RegistryUnreadableError):
        registry.init_db()


def test_a_locked_database_is_not_called_damaged(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connect = sqlite3.connect

    def impatient(path: Path) -> sqlite3.Connection:
        return connect(path, timeout=0)

    monkeypatch.setattr(sqlite3, "connect", impatient)
    with closing(connect(db_path)) as other:
        other.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            create("a")


def test_documents_start_untagged_and_the_tag_can_change() -> None:
    doc = create("a")
    assert doc.confidential is False
    assert registry.get_document(doc.id) == doc

    registry.set_confidential(doc.id, True)
    assert registry.get_document(doc.id) == DocumentRecord(
        **{**doc.__dict__, "confidential": True}
    )
    registry.set_confidential(doc.id, False)
    assert registry.list_documents()[0].confidential is False


def test_new_documents_can_be_tagged_at_once() -> None:
    doc = registry.create_document(
        "secret.pdf", ".pdf", "s", 10, "ollama:embed", confidential=True
    )
    assert registry.get_document(doc.id) == doc
    assert doc.confidential is True


def test_migration_keeps_old_documents_untagged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "old"))
    get_settings.cache_clear()
    path = tmp_path / "old" / "app.db"
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as conn, conn:
        registry._migrate_1(conn)
        conn.execute(
            "INSERT INTO documents (id, file_name, file_ext, file_hash,"
            " file_size_bytes, embed_model, status, created_at)"
            " VALUES ('old', 'a.txt', '.txt', 'h', 1, 'm', 'ready', 't')"
        )
    registry.init_db()
    old = registry.get_document("old")
    assert old is not None and old.confidential is False
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
