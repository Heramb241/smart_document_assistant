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
        {"UNLOCK_MAX_TRIES": "0"},
        {"IDLE_LOCK_MINUTES": "0"},
    ],
)
def test_bad_values_are_rejected(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str]
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings()


def test_confidential_settings_default_to_the_story_values() -> None:
    settings = Settings()
    assert settings.app_password is None
    assert (settings.unlock_max_tries, settings.unlock_lockout_minutes) == (5, 15)
    assert settings.idle_lock_minutes == 15
    assert settings.delete_confidential_on_end is False


def test_blank_password_means_none_and_a_set_one_is_hidden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_PASSWORD", "")
    assert Settings().app_password is None
    monkeypatch.setenv("APP_PASSWORD", "hunter22")
    settings = Settings()
    assert settings.app_password is not None
    assert settings.app_password.get_secret_value() == "hunter22"
    assert "hunter22" not in repr(settings) and "hunter22" not in str(settings)


@pytest.mark.parametrize("value", ["   ", "\t", " \n "])
def test_a_password_of_only_spaces_means_none(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("APP_PASSWORD", value)
    assert Settings().app_password is None


def test_spaces_around_a_real_password_are_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_PASSWORD", " hunter22 ")
    settings = Settings()
    assert settings.app_password is not None
    assert settings.app_password.get_secret_value() == " hunter22 "
