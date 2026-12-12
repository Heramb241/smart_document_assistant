"""Shared fixtures. Nothing here needs Ollama."""

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding

from core import vectorstore
from core.config import Settings, get_settings


class FakeEmbeddings(DeterministicFakeEmbedding):
    """Counts batches and can fail after some of them."""

    batches: list[int] = []
    fail_after: int | None = None

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.fail_after is not None and len(self.batches) >= self.fail_after:
            raise httpx.ReadTimeout("slow")
        self.batches.append(len(texts))
        return super().embed_documents(texts)


@pytest.fixture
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
