"""FAISS index access. The only module that touches FAISS."""

import json
import pickle
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock

import faiss
import numpy as np
from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.retrievers import BaseRetriever

from core.config import Settings, get_settings
from core.errors import EmbeddingMismatchError
from core.providers import embed_model_id, get_embeddings, provider_errors

# Small enough that one request finishes well within the timeout on a laptop CPU.
EMBED_BATCH_SIZE = 16

# Streamlit runs each browser session in its own thread.
# shortcut: guards one process only, use a file lock if the app ever runs as several.
_lock = RLock()

Metadata = dict[str, str | int | None]

# A word with at least one digit, such as "7090", "A-12" or "v2".
CODE_TERM = re.compile(r"[\w-]*\d[\w-]*")


@dataclass
class Chunk:
    """One stored chunk. Its position in VectorIndex.chunks is its FAISS row."""

    id: str
    text: str
    metadata: Metadata


@dataclass
class VectorIndex:
    """A FAISS index plus the chunks behind its rows, kept in the same order."""

    index: faiss.Index
    chunks: list[Chunk] = field(default_factory=list)

    @classmethod
    def empty(cls, dimension: int) -> "VectorIndex":
        """Return an index with no chunks, using L2 distance."""
        return cls(faiss.IndexFlatL2(dimension))

    def ids(self) -> set[str]:
        """Return the ids of all stored chunks."""
        return {chunk.id for chunk in self.chunks}

    def add(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        """Add chunks with their embeddings."""
        self.index.add(np.array(vectors, dtype=np.float32))
        self.chunks += chunks

    def delete(self, ids: set[str]) -> None:
        """Remove the chunks with these ids. A flat index keeps the rest in order."""
        rows = [row for row, chunk in enumerate(self.chunks) if chunk.id in ids]
        self.index.remove_ids(faiss.IDSelectorBatch(np.array(rows, dtype=np.int64)))
        self.chunks = [chunk for chunk in self.chunks if chunk.id not in ids]

    def search(
        self, vector: list[float], doc_ids: set[str], k: int, query: str = ""
    ) -> list[Chunk]:
        """Return the k best chunks that belong to the given documents.

        Chunks that contain a rare code or number from the query come first, then
        the nearest chunks by embedding.
        """
        vector_array = np.array([vector], dtype=np.float32)
        # Filtering happens after the search, so search everything or miss matches.
        _, rows = self.index.search(vector_array, self.index.ntotal)
        found = [self.chunks[row] for row in rows[0] if row >= 0]
        ranked = [chunk for chunk in found if chunk.metadata.get("doc_id") in doc_ids]
        exact = exact_matches(query, ranked, k)
        exact_ids = {chunk.id for chunk in exact}
        rest = [chunk for chunk in ranked if chunk.id not in exact_ids]
        return (exact + rest)[:k]

    def save(self, folder: Path) -> None:
        """Write index.faiss and chunks.json into folder."""
        folder.mkdir(parents=True)
        faiss.write_index(self.index, str(folder / "index.faiss"))
        rows = [
            {"id": chunk.id, "text": chunk.text, "metadata": chunk.metadata}
            for chunk in self.chunks
        ]
        (folder / "chunks.json").write_text(json.dumps(rows), encoding="utf-8")

    @classmethod
    def load(cls, folder: Path) -> "VectorIndex":
        """Read an index that save() wrote."""
        rows = json.loads((folder / "chunks.json").read_text(encoding="utf-8"))
        chunks = [Chunk(row["id"], row["text"], row["metadata"]) for row in rows]
        return cls(faiss.read_index(str(folder / "index.faiss")), chunks)


def exact_matches(query: str, ranked: list[Chunk], k: int) -> list[Chunk]:
    """Return the chunks that contain a code or number from the query.

    Embeddings find meaning but often miss exact codes such as "7090". A term counts
    only if it is in k chunks or fewer, so a common number like a year changes
    nothing. Chunks with more of the terms come first, then by their rank.
    """
    rare: list[set[str]] = []
    for term in set(CODE_TERM.findall(query.lower())):
        pattern = re.compile(rf"(?<![\w-]){re.escape(term)}(?![\w-])", re.IGNORECASE)
        ids = {chunk.id for chunk in ranked if pattern.search(chunk.text)}
        if 0 < len(ids) <= k:
            rare.append(ids)
    counts = {chunk.id: sum(chunk.id in ids for ids in rare) for chunk in ranked}
    matched = [chunk for chunk in ranked if counts[chunk.id]]
    # sorted() is stable, so chunks with the same count keep their embedding rank.
    return sorted(matched, key=lambda chunk: -counts[chunk.id])[:k]


class ChunkRetriever(BaseRetriever):
    """Finds the k best chunks of some documents. Returned by get_retriever."""

    index: VectorIndex
    embeddings: Embeddings
    doc_ids: set[str]
    k: int

    model_config = {"arbitrary_types_allowed": True}

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        vector = self.embeddings.embed_query(query)
        return [
            Document(
                page_content=chunk.text, metadata=dict(chunk.metadata), id=chunk.id
            )
            for chunk in self.index.search(vector, self.doc_ids, self.k, query)
        ]


def load_index() -> VectorIndex | None:
    """Load the app's own index from DATA_DIR, or return None if there is none.

    An index written by the old LangChain wrapper is converted on first load.
    """
    with _lock:
        _recover()
        live = _live_dir()
        if not live.exists():
            return None
        if not (live / "chunks.json").exists():
            _save(_load_legacy(live), index_embed_model())
        return VectorIndex.load(live)


def add_chunks(
    chunks: list[Document],
    ids: list[str],
    settings: Settings | None = None,
    on_progress: Callable[[float], None] | None = None,
    replace: bool = False,
) -> None:
    """Embed chunks in batches and add them to the index. All of them or none.

    With replace=True they become the whole index, whatever model it used before.
    Otherwise raises EmbeddingMismatchError if the index uses another model.
    """
    if not chunks:
        return
    settings = settings or get_settings()
    if not replace:
        _require_same_model(settings)
    vectors = _embed(chunks, settings, on_progress)
    stored = [
        Chunk(id_, chunk.page_content, chunk.metadata)
        for id_, chunk in zip(ids, chunks, strict=True)
    ]
    # Loaded only now, because embedding takes minutes and others may save meanwhile.
    with _lock:
        if not replace:
            _require_same_model(settings)
        index = None if replace else load_index()
        if index is None:
            index = VectorIndex.empty(len(vectors[0]))
        index.add(stored, vectors)
        _save(index, embed_model_id(settings))


def delete_chunks(ids: list[str]) -> None:
    """Remove chunks from the index. Ids that are not in it are ignored."""
    with _lock:
        index = load_index()
        if index is None:
            return
        stored = index.ids()
        found = stored.intersection(ids)
        if not found:
            return
        if found == stored:
            # An empty index would still tie the app to its embedding model.
            shutil.rmtree(_tmp_dir(), ignore_errors=True)
            _live_dir().rename(_tmp_dir())
            shutil.rmtree(_tmp_dir(), ignore_errors=True)
            return
        index.delete(found)
        _save(index, index_embed_model())


def get_retriever(
    doc_ids: list[str], k: int, settings: Settings | None = None
) -> BaseRetriever:
    """Return a retriever for the k best chunks of the selected documents.

    Raises EmbeddingMismatchError if the index is missing or uses another embedding
    model. Both are fixed by re-indexing.
    """
    settings = settings or get_settings()
    with _lock:
        _require_same_model(settings)
        index = load_index()
    if index is None:
        raise EmbeddingMismatchError("There is no index. Re-index to keep searching.")
    return ChunkRetriever(
        index=index, embeddings=get_embeddings(settings), doc_ids=set(doc_ids), k=k
    )


def document_texts(doc_ids: list[str]) -> list[str]:
    """Return the text of every stored chunk of these documents."""
    index = load_index()
    if index is None:
        return []
    wanted = set(doc_ids)
    return [
        chunk.text for chunk in index.chunks if chunk.metadata.get("doc_id") in wanted
    ]


def index_embed_model() -> str | None:
    """Return the embedding model id the index was built with, or None."""
    with _lock:
        _recover()
        meta = _live_dir() / "meta.json"
        if not meta.exists():
            return None
        model: str = json.loads(meta.read_text(encoding="utf-8"))["embed_model"]
        return model


def _embed(
    chunks: list[Document],
    settings: Settings,
    on_progress: Callable[[float], None] | None,
) -> list[list[float]]:
    embeddings = get_embeddings(settings)
    texts = [chunk.page_content for chunk in chunks]
    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        with provider_errors(settings):
            vectors += embeddings.embed_documents(
                texts[start : start + EMBED_BATCH_SIZE]
            )
        if on_progress:
            on_progress(len(vectors) / len(texts))
    return vectors


def _live_dir() -> Path:
    return get_settings().data_dir / "index"


def _tmp_dir() -> Path:
    return get_settings().data_dir / "index_tmp"


def _old_dir() -> Path:
    return get_settings().data_dir / "index_old"


def _require_same_model(settings: Settings) -> None:
    with _lock:
        if index_embed_model() != embed_model_id(settings) and _live_dir().exists():
            raise EmbeddingMismatchError("The index uses a different embedding model")


def _save(index: VectorIndex, embed_model: str | None) -> None:
    """Write to index_tmp, then swap it in. The old index survives any failure."""
    live, tmp, old = _live_dir(), _tmp_dir(), _old_dir()
    shutil.rmtree(tmp, ignore_errors=True)
    index.save(tmp)
    meta = {
        "embed_model": embed_model,
        "dimension": index.index.d,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    (tmp / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    # Windows can't replace a folder in one step, so move the old one aside first.
    if live.exists():
        shutil.rmtree(old, ignore_errors=True)
        live.rename(old)
    try:
        tmp.rename(live)
    finally:
        _recover()
    shutil.rmtree(old, ignore_errors=True)


def _recover() -> None:
    """Put the old index back if a swap stopped halfway."""
    if _old_dir().exists() and not _live_dir().exists():
        _old_dir().rename(_live_dir())


class _LegacyDocstore:
    """Stands in for the old langchain_community InMemoryDocstore when unpickling."""

    _dict: dict[str, Document]


class _LegacyUnpickler(pickle.Unpickler):
    """Reads the old index.pkl, and refuses any class except the two it holds."""

    def find_class(self, module: str, name: str) -> type:
        if (module, name) == (
            "langchain_community.docstore.in_memory",
            "InMemoryDocstore",
        ):
            return _LegacyDocstore
        if (module, name) == ("langchain_core.documents.base", "Document"):
            return Document
        raise pickle.UnpicklingError(f"Unexpected class {module}.{name} in the index")


def _load_legacy(folder: Path) -> VectorIndex:
    """Read index.faiss + index.pkl as written by the LangChain FAISS wrapper.

    Safe only because the app itself wrote this folder, and the unpickler allows
    nothing but plain documents.
    """
    with (folder / "index.pkl").open("rb") as file:
        docstore, row_to_id = _LegacyUnpickler(file).load()
    chunks = []
    for row in range(len(row_to_id)):
        document = docstore._dict[row_to_id[row]]
        chunks.append(Chunk(row_to_id[row], document.page_content, document.metadata))
    return VectorIndex(faiss.read_index(str(folder / "index.faiss")), chunks)
