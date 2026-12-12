"""Tests for core/vectorstore.py. Uses fake embeddings, no Ollama needed."""

import json
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from langchain_core.documents import Document
from langchain_core.embeddings import DeterministicFakeEmbedding

from core import vectorstore
from core.config import Settings, get_settings
from core.errors import EmbeddingMismatchError, ProviderUnavailableError


class FakeEmbeddings(DeterministicFakeEmbedding):
    """Counts batches and can fail after some of them."""

    batches: list[int] = []
    fail_after: int | None = None

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.fail_after is not None and len(self.batches) >= self.fail_after:
            raise httpx.ReadTimeout("slow")
        self.batches.append(len(texts))
        return super().embed_documents(texts)


@pytest.fixture(autouse=True)
def fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[FakeEmbeddings]:
    """Use an empty data folder and fake embeddings."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OLLAMA_EMBED_MODEL", "first")
    get_settings.cache_clear()
    embeddings = FakeEmbeddings(size=8, batches=[])

    def get_fake(settings: Settings) -> FakeEmbeddings:
        return embeddings

    monkeypatch.setattr(vectorstore, "get_embeddings", get_fake)
    yield embeddings
    get_settings.cache_clear()


def add(doc_id: str, count: int = 1) -> list[str]:
    ids = [f"{doc_id}-{number}" for number in range(count)]
    chunks = [Document(page_content=id_, metadata={"doc_id": doc_id}) for id_ in ids]
    vectorstore.add_chunks(chunks, ids)
    return ids


def search(question: str, doc_ids: list[str], k: int = 4) -> list[str]:
    found = vectorstore.get_retriever(doc_ids, k).invoke(question)
    return [document.page_content for document in found]


def other_model() -> Settings:
    return get_settings().model_copy(update={"ollama_embed_model": "second"})


def test_add_then_search_only_selected_documents(tmp_path: Path) -> None:
    add("a", 3)
    add("b", 2)
    assert search("a-1", ["a"], k=1) == ["a-1"]
    assert set(search("a-1", ["b"])) == {"b-0", "b-1"}
    assert len(search("a-1", ["a", "b"], k=5)) == 5

    meta = json.loads((tmp_path / "index" / "meta.json").read_text())
    assert (meta["embed_model"], meta["dimension"]) == ("ollama:first", 8)
    assert not (tmp_path / "index_tmp").exists()
    assert not (tmp_path / "index_old").exists()


def test_small_document_is_found_in_a_big_index() -> None:
    add("big", 100)
    add("small")
    assert search("big-7", ["small"]) == ["small-0"]


def test_embedding_runs_in_batches_with_progress(fake: FakeEmbeddings) -> None:
    progress: list[float] = []
    chunks = [Document(page_content=str(n)) for n in range(40)]
    vectorstore.add_chunks(chunks, [str(n) for n in range(40)], None, progress.append)
    assert fake.batches == [16, 16, 8]
    assert progress == [0.4, 0.8, 1.0]


def test_failed_embedding_changes_nothing(fake: FakeEmbeddings) -> None:
    add("a")
    fake.fail_after = 2
    with pytest.raises(ProviderUnavailableError):
        add("b", 40)
    assert search("b-0", ["a", "b"]) == ["a-0"]


@pytest.mark.parametrize("failing_rename", ["index", "index_tmp"])
def test_failed_swap_keeps_the_old_index(
    monkeypatch: pytest.MonkeyPatch, failing_rename: str
) -> None:
    add("a")
    rename = Path.rename

    def broken(self: Path, target: Path) -> Path:
        if self.name == failing_rename:
            raise PermissionError("in use")
        return rename(self, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", broken)
        with pytest.raises(PermissionError):
            add("b")
    assert search("a-0", ["a", "b"]) == ["a-0"]
    add("b")
    assert len(search("a-0", ["a", "b"])) == 2


def test_crash_during_swap_is_recovered(tmp_path: Path) -> None:
    add("a")
    (tmp_path / "index").rename(tmp_path / "index_old")
    assert search("a-0", ["a"]) == ["a-0"]


def test_delete_removes_only_the_given_chunks() -> None:
    ids = add("a", 3)
    add("b")
    vectorstore.delete_chunks([ids[1], "unknown"])
    assert set(search("a-1", ["a", "b"])) == {"a-0", "a-2", "b-0"}


def test_deleting_the_last_chunk_frees_the_embedding_model(tmp_path: Path) -> None:
    vectorstore.delete_chunks(["nothing-indexed"])
    vectorstore.delete_chunks(add("a", 2))
    assert vectorstore.index_embed_model() is None
    assert list(tmp_path.iterdir()) == []
    vectorstore.add_chunks([Document(page_content="x")], ["x"], other_model())
    assert vectorstore.index_embed_model() == "ollama:second"


def test_other_embedding_model_is_blocked(fake: FakeEmbeddings) -> None:
    add("a")
    with pytest.raises(EmbeddingMismatchError):
        vectorstore.get_retriever(["a"], 4, other_model())
    with pytest.raises(EmbeddingMismatchError):
        vectorstore.add_chunks([Document(page_content="x")], ["x"], other_model())
    assert fake.batches == [1]


def test_search_without_an_index_asks_for_reindex() -> None:
    with pytest.raises(EmbeddingMismatchError):
        vectorstore.get_retriever(["a"], 4)
