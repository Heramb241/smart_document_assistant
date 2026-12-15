"""Tests for core/vectorstore.py. Uses fake embeddings, no Ollama needed."""

import json
import pickle
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import FakeEmbeddings
from langchain_core.documents import Document

from core import registry, vectorstore
from core.config import Settings, get_settings
from core.errors import EmbeddingMismatchError, ProviderUnavailableError
from core.ingest import process_file

pytestmark = pytest.mark.usefixtures("fake")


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


def test_replace_rebuilds_the_index_with_another_model() -> None:
    add("old", 2)
    chunk = Document(page_content="new", metadata={"doc_id": "new"})
    vectorstore.add_chunks([chunk], ["new"], other_model(), replace=True)
    assert vectorstore.index_embed_model() == "ollama:second"
    retriever = vectorstore.get_retriever(["old", "new"], 4, other_model())
    assert [found.page_content for found in retriever.invoke("old-0")] == ["new"]


LEGACY_INDEX = Path(__file__).parent / "fixtures" / "legacy_index"


def test_index_from_the_old_langchain_wrapper_is_converted(tmp_path: Path) -> None:
    # Written by langchain_community FAISS: a-0, a-1, a-2, b-0, then a-1 deleted.
    shutil.copytree(LEGACY_INDEX, tmp_path / "index")
    assert search("a-0", ["a", "b"]) == ["a-0", "b-0", "a-2"]
    assert vectorstore.get_retriever(["a"], 4).invoke("a-2")[0].metadata == {
        "doc_id": "a",
        "source": "a.pdf",
        "page": 3,
        "chunk_index": 2,
    }
    assert sorted(path.name for path in (tmp_path / "index").iterdir()) == [
        "chunks.json",
        "index.faiss",
        "meta.json",
    ]
    assert vectorstore.index_embed_model() == "ollama:first"
    add("c")
    assert set(search("c-0", ["a", "c"])) == {"a-0", "a-2", "c-0"}


def test_old_index_with_unexpected_contents_is_not_loaded(tmp_path: Path) -> None:
    shutil.copytree(LEGACY_INDEX, tmp_path / "index")
    (tmp_path / "index" / "index.pkl").write_bytes(pickle.dumps(Path("x")))
    with pytest.raises(pickle.UnpicklingError):
        vectorstore.load_index()


def test_core_does_not_need_langchain_community() -> None:
    modules = [f"core.{path.stem}" for path in Path("core").glob("*.py")]
    code = f"import sys, {', '.join(modules)}; print(sorted(sys.modules))"
    loaded = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout
    assert "langchain_community" not in loaded


def rooms(count: int) -> list[vectorstore.Chunk]:
    return [
        vectorstore.Chunk(
            f"r-{number}",
            f"Storage room {number} uses access code {7000 + number}. Built in 2020.",
            {"doc_id": "rooms"},
        )
        for number in range(1, count + 1)
    ]


def test_exact_code_in_the_question_is_found() -> None:
    chunks = [
        Document(page_content=chunk.text, metadata=chunk.metadata)
        for chunk in rooms(100)
    ]
    vectorstore.add_chunks(chunks, [f"r-{number}" for number in range(1, 101)])
    found = search("Which storage room has the access code 7090?", ["rooms"])
    assert found[0] == "Storage room 90 uses access code 7090. Built in 2020."
    assert len(found) == 4


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("Which room has code 7090?", ["r-90"]),
        ("Code 7090 or room 12?", ["r-12", "r-90"]),  # Ties keep their rank.
        ("Room 12, code 7012?", ["r-12"]),
        ("What was built in 2020?", []),  # In every chunk, so not distinctive.
        ("Which room has code 9999?", []),
        ("Which room is the biggest?", []),
    ],
)
def test_exact_matches_only_use_rare_terms(query: str, expected: list[str]) -> None:
    found = vectorstore.exact_matches(query, rooms(100), 4)
    assert [chunk.id for chunk in found] == expected


def test_exact_terms_match_whole_words_only() -> None:
    chunks = rooms(100)
    assert [
        chunk.id for chunk in vectorstore.exact_matches("code 709", chunks, 4)
    ] == []
    assert [chunk.id for chunk in vectorstore.exact_matches("room 9", chunks, 4)] == [
        "r-9"
    ]


def test_document_texts_returns_only_the_chosen_documents(fake: FakeEmbeddings) -> None:
    registry.init_db()
    first = process_file("one.txt", b"Industrial Heaters for plants.")
    process_file("two.txt", b"Rain jackets for hikers.")
    assert vectorstore.document_texts([first.id]) == ["Industrial Heaters for plants."]
    assert vectorstore.document_texts(["unknown"]) == []


def test_document_texts_without_an_index_is_empty() -> None:
    assert vectorstore.document_texts(["any"]) == []
