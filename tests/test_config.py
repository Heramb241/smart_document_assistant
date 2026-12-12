"""Tests for core/config.py."""

from pathlib import Path

import pytest
from dotenv import dotenv_values
from pydantic import ValidationError

from core.config import Settings

ENV_EXAMPLE = Path(__file__).parent.parent / ".env.example"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep the developer's own .env and environment out of the tests."""
    monkeypatch.chdir(tmp_path)
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


def test_env_example_loads_and_lists_every_setting() -> None:
    names = {name.lower() for name in dotenv_values(ENV_EXAMPLE)}
    assert names == set(Settings.model_fields)
    Path(".env").write_bytes(ENV_EXAMPLE.read_bytes())
    settings = Settings()
    assert settings.ollama_chat_model == ""
    assert settings.max_file_mb == 50


@pytest.mark.parametrize(
    "env",
    [
        {"CHUNK_SIZE": "100", "CHUNK_OVERLAP": "100"},
        {"TOP_K": "0"},
    ],
)
def test_bad_values_are_rejected(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str]
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings()
