"""FAISS index access. The only module that touches FAISS."""

import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock

from langchain_community.vectorstores import FAISS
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


def load_index(embeddings: Embeddings) -> FAISS | None:
    """Load the app's own index from DATA_DIR, or return None if there is none."""
    with _lock:
        _recover()
        if not _live_dir().exists():
            return None
        # The index is a pickle. Safe only because the app itself wrote this folder.
        return FAISS.load_local(
            str(_live_dir()), embeddings, allow_dangerous_deserialization=True
        )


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

    pairs = list(zip(texts, vectors, strict=True))
    metadatas = [chunk.metadata for chunk in chunks]
    # Loaded only now, because embedding takes minutes and others may save meanwhile.
    with _lock:
        if not replace:
            _require_same_model(settings)
        index = None if replace else load_index(embeddings)
        if index is None:
            index = FAISS.from_embeddings(pairs, embeddings, metadatas, ids)
        else:
            index.add_embeddings(pairs, metadatas, ids)
        _save(index, embed_model_id(settings))


def delete_chunks(ids: list[str]) -> None:
    """Remove chunks from the index. Ids that are not in it are ignored."""
    with _lock:
        index = load_index(get_embeddings(get_settings()))
        if index is None:
            return
        stored = set(index.index_to_docstore_id.values())
        found = stored.intersection(ids)
        if not found:
            return
        if found == stored:
            # An empty index would still tie the app to its embedding model.
            shutil.rmtree(_tmp_dir(), ignore_errors=True)
            _live_dir().rename(_tmp_dir())
            shutil.rmtree(_tmp_dir(), ignore_errors=True)
            return
        model = index_embed_model()
        index.delete(list(found))
        _save(index, model)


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
        index = load_index(get_embeddings(settings))
    if index is None:
        raise EmbeddingMismatchError("There is no index. Re-index to keep searching.")
    return index.as_retriever(
        search_kwargs={
            "k": k,
            "filter": {"doc_id": doc_ids},
            # FAISS filters after the search, so fetch everything or miss matches.
            "fetch_k": index.index.ntotal,
        }
    )


def index_embed_model() -> str | None:
    """Return the embedding model id the index was built with, or None."""
    with _lock:
        _recover()
        meta = _live_dir() / "meta.json"
        if not meta.exists():
            return None
        model: str = json.loads(meta.read_text(encoding="utf-8"))["embed_model"]
        return model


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


def _save(index: FAISS, embed_model: str | None) -> None:
    """Write to index_tmp, then swap it in. The old index survives any failure."""
    live, tmp, old = _live_dir(), _tmp_dir(), _old_dir()
    shutil.rmtree(tmp, ignore_errors=True)
    index.save_local(str(tmp))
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
