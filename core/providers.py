"""Factory for Ollama chat models and embeddings."""

import time
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from langchain_ollama import ChatOllama, OllamaEmbeddings

from core.config import Settings
from core.errors import ProviderUnavailableError

# A 7B model on a laptop CPU can take over a minute to send its first token.
REQUEST_TIMEOUT_S = 300
CHECK_TIMEOUT_S = 5
RETRY_DELAYS_S = (1, 2)


class RetryTransport(httpx.HTTPTransport):
    """Sends a request again when Ollama answers with a server error."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Send the request, with up to two retries on a 5xx answer."""
        for delay in RETRY_DELAYS_S:
            response = super().handle_request(request)
            if response.status_code < 500:
                return response
            response.close()
            time.sleep(delay)
        return super().handle_request(request)


def get_llm(settings: Settings, streaming: bool = True) -> BaseChatModel:
    """Build the Ollama chat model."""
    return ChatOllama(
        model=_require_model(settings.ollama_chat_model, "OLLAMA_CHAT_MODEL"),
        base_url=settings.ollama_base_url,
        temperature=settings.temperature,
        disable_streaming=not streaming,
        client_kwargs={"timeout": REQUEST_TIMEOUT_S},
        sync_client_kwargs={"transport": RetryTransport()},
    )


def get_embeddings(settings: Settings) -> Embeddings:
    """Build the Ollama embedding model."""
    return OllamaEmbeddings(
        model=_require_model(settings.ollama_embed_model, "OLLAMA_EMBED_MODEL"),
        base_url=settings.ollama_base_url,
        client_kwargs={"timeout": REQUEST_TIMEOUT_S},
        sync_client_kwargs={"transport": RetryTransport()},
    )


def embed_model_id(settings: Settings) -> str:
    """Return the id stored with the index, e.g. "ollama:bge-m3"."""
    model = _require_model(settings.ollama_embed_model, "OLLAMA_EMBED_MODEL")
    return f"ollama:{model}"


def check_provider(settings: Settings) -> None:
    """Raise ProviderUnavailableError unless Ollama runs and has both models."""
    models = (
        _require_model(settings.ollama_chat_model, "OLLAMA_CHAT_MODEL"),
        _require_model(settings.ollama_embed_model, "OLLAMA_EMBED_MODEL"),
    )
    with provider_errors(settings):
        response = httpx.get(
            f"{settings.ollama_base_url.rstrip('/')}/api/tags",
            timeout=CHECK_TIMEOUT_S,
        )
        response.raise_for_status()
    pulled = {model["name"] for model in response.json()["models"]}
    for model in models:
        # Ollama lists "bge-m3" as "bge-m3:latest".
        if not pulled & {model, f"{model}:latest"}:
            raise ProviderUnavailableError(
                f"Ollama doesn't have the model {model}. "
                f"Pull it with `ollama pull {model}`."
            )


@contextmanager
def provider_errors(settings: Settings) -> Iterator[None]:
    """Turn connection errors and timeouts into ProviderUnavailableError.

    Wrap every call to the chat model or embeddings in this.
    """
    try:
        yield
    except httpx.ReadTimeout as error:
        raise ProviderUnavailableError(
            "Ollama took too long to answer. Try again or use a smaller model."
        ) from error
    # The ollama client raises ConnectionError when refused, httpx errors otherwise.
    except (ConnectionError, httpx.HTTPError) as error:
        host = settings.ollama_base_url.split("://")[-1].rstrip("/")
        raise ProviderUnavailableError(
            f"Can't reach Ollama at {host}. Start it with `ollama serve`."
        ) from error


def _require_model(name: str, env_var: str) -> str:
    if not name:
        raise ProviderUnavailableError(f"Set {env_var} in your .env file.")
    return name
