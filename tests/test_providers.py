"""Tests for core/providers.py. No Ollama needed."""

import time

import httpx
import pytest
from langchain_ollama import ChatOllama, OllamaEmbeddings
from ollama import ResponseError

from core import providers
from core.config import Settings
from core.errors import ProviderUnavailableError


@pytest.fixture
def settings() -> Settings:
    return Settings(
        ollama_base_url="http://localhost:11434/",
        ollama_chat_model="chat:7b",
        ollama_embed_model="embed",
        temperature=0.3,
    )


def fake_get(
    monkeypatch: pytest.MonkeyPatch, result: httpx.Response | Exception
) -> None:
    def get(url: str, timeout: float) -> httpx.Response:
        assert url == "http://localhost:11434/api/tags"
        if isinstance(result, Exception):
            raise result
        result.request = httpx.Request("GET", url)
        return result

    monkeypatch.setattr(httpx, "get", get)


def tags(*names: str) -> httpx.Response:
    return httpx.Response(200, json={"models": [{"name": name} for name in names]})


def test_factories_apply_settings(settings: Settings) -> None:
    llm = providers.get_llm(settings, streaming=False)
    assert isinstance(llm, ChatOllama)
    assert (llm.model, llm.temperature) == ("chat:7b", 0.3)
    assert llm.disable_streaming is True
    assert providers.get_llm(settings).disable_streaming is False

    embeddings = providers.get_embeddings(settings)
    assert isinstance(embeddings, OllamaEmbeddings)
    assert embeddings.model == "embed"
    assert providers.embed_model_id(settings) == "ollama:embed"


def test_blank_model_names_the_env_var(settings: Settings) -> None:
    blank = settings.model_copy(
        update={"ollama_chat_model": "", "ollama_embed_model": ""}
    )
    with pytest.raises(ProviderUnavailableError, match="OLLAMA_CHAT_MODEL"):
        providers.get_llm(blank)
    with pytest.raises(ProviderUnavailableError, match="OLLAMA_EMBED_MODEL"):
        providers.get_embeddings(blank)


def test_check_passes_when_both_models_are_pulled(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    fake_get(monkeypatch, tags("chat:7b", "embed:latest"))
    providers.check_provider(settings)


@pytest.mark.parametrize(
    ("result", "message"),
    [
        (httpx.ConnectError("raw detail"), "Can't reach Ollama at localhost:11434"),
        (httpx.ReadTimeout("raw detail"), "took too long"),
        (httpx.Response(500, text="raw detail"), "Can't reach Ollama"),
        (tags("chat:7b"), "ollama pull embed"),
        (tags("chat:13b", "embed:latest"), "ollama pull chat:7b"),
    ],
)
def test_check_failures_are_mapped(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    result: httpx.Response | Exception,
    message: str,
) -> None:
    fake_get(monkeypatch, result)
    with pytest.raises(ProviderUnavailableError, match=message) as error:
        providers.check_provider(settings)
    assert "raw detail" not in str(error.value)


def test_refused_model_call_is_mapped(settings: Settings) -> None:
    offline = settings.model_copy(update={"ollama_base_url": "http://127.0.0.1:1"})
    with (
        pytest.raises(ProviderUnavailableError, match="127.0.0.1:1"),
        providers.provider_errors(offline),
    ):
        providers.get_embeddings(offline).embed_query("hello")


@pytest.mark.parametrize(
    ("answers", "expected", "waits"),
    [([500, 503, 200], 200, [1, 2]), ([500] * 3, 500, [1, 2]), ([404], 404, [])],
)
def test_server_errors_are_retried_twice(
    monkeypatch: pytest.MonkeyPatch, answers: list[int], expected: int, waits: list[int]
) -> None:
    left = iter(answers)
    slept: list[int] = []

    def answer(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        return httpx.Response(next(left))

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", answer)
    monkeypatch.setattr(time, "sleep", slept.append)
    with httpx.Client(transport=providers.RetryTransport()) as client:
        assert client.get("http://localhost").status_code == expected
    assert slept == waits
    assert next(left, None) is None


def test_list_models_drops_the_default_tag(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    fake_get(monkeypatch, tags("llama3:latest", "bge-m3", "qwen2.5:7b"))
    assert providers.list_models(settings) == ["bge-m3", "llama3", "qwen2.5:7b"]


def test_embed_model_id_ignores_the_default_tag(settings: Settings) -> None:
    tagged = settings.model_copy(update={"ollama_embed_model": "embed:latest"})
    assert providers.embed_model_id(tagged) == providers.embed_model_id(settings)


@pytest.mark.parametrize(
    "raw",
    [
        "error loading model: unable to allocate CPU buffer",
        "model requires more system memory (5.5 GiB) than is available (2.1 GiB)",
    ],
)
def test_low_memory_is_mapped(settings: Settings, raw: str) -> None:
    with (
        pytest.raises(ProviderUnavailableError, match="enough free memory") as error,
        providers.provider_errors(settings),
    ):
        raise ResponseError(raw, 500)
    assert raw not in str(error.value)


def test_other_ollama_errors_are_not_called_low_memory(settings: Settings) -> None:
    with pytest.raises(ResponseError), providers.provider_errors(settings):
        raise ResponseError("bad request", 400)


def test_using_a_model_that_is_not_pulled_is_mapped(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    fake_get(monkeypatch, tags("embed:latest"))
    with (
        pytest.raises(ProviderUnavailableError, match="ollama pull chat:7b"),
        providers.provider_errors(settings),
    ):
        raise ResponseError("model 'chat:7b' not found", 404)
