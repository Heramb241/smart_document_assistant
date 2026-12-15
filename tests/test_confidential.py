"""Tests for core/confidential.py. No Ollama and no real waiting."""

import logging
import threading

import pytest
from pydantic import SecretStr

from core import confidential
from core.confidential import EndTimer, UnlockGuard
from core.config import Settings
from core.errors import UnlockBlockedError
from core.registry import DocumentRecord

PASSWORD = "correct horse"


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def settings(**changes: object) -> Settings:
    values: dict[str, object] = {"app_password": SecretStr(PASSWORD)}
    values.update(changes)
    return Settings.model_validate(values)


def doc(doc_id: str, tagged: bool) -> DocumentRecord:
    return DocumentRecord(
        doc_id, "a.txt", ".txt", doc_id, 1, None, 1, "m", "ready", None, "t", tagged
    )


def test_tagging_needs_a_password() -> None:
    assert confidential.password_set(settings())
    assert not confidential.password_set(settings(app_password=None))


def test_locked_documents_are_hidden() -> None:
    documents = [doc("open", False), doc("secret", True)]
    assert confidential.visible_documents(documents, unlocked=False) == documents[:1]
    assert confidential.visible_documents(documents, unlocked=True) == documents
    assert confidential.has_confidential(documents)
    assert not confidential.has_confidential(documents[:1])


def test_idle_time_runs_out_after_the_set_minutes() -> None:
    config = settings(idle_lock_minutes=15)
    assert not confidential.idle_expired(0.0, config, now=15 * 60)
    assert confidential.idle_expired(0.0, config, now=15 * 60 + 1)


def test_right_password_unlocks_and_wrong_one_does_not() -> None:
    guard = UnlockGuard(FakeClock())
    assert guard.try_unlock(PASSWORD, settings())
    assert not guard.try_unlock("wrong", settings())
    assert not guard.try_unlock("", settings())


def test_no_password_set_up_never_unlocks() -> None:
    with pytest.raises(ValueError):
        UnlockGuard().try_unlock("", settings(app_password=None))


def test_wrong_passwords_block_unlocking_for_a_while() -> None:
    clock = FakeClock()
    guard = UnlockGuard(clock)
    config = settings(unlock_max_tries=5, unlock_lockout_minutes=15)
    for _ in range(4):
        assert not guard.try_unlock("wrong", config)
    with pytest.raises(UnlockBlockedError) as blocked:
        guard.try_unlock("wrong", config)
    assert blocked.value.minutes_left == 15

    clock.now += 14 * 60 + 30
    with pytest.raises(UnlockBlockedError) as blocked:
        guard.try_unlock(PASSWORD, config)  # Even the right one waits.
    assert blocked.value.minutes_left == 1

    clock.now += 31
    assert guard.try_unlock(PASSWORD, config)


def test_a_right_password_resets_the_count() -> None:
    guard = UnlockGuard(FakeClock())
    config = settings(unlock_max_tries=3)
    for _ in range(2):
        guard.try_unlock("wrong", config)
    assert guard.try_unlock(PASSWORD, config)
    for _ in range(2):
        assert not guard.try_unlock("wrong", config)


def test_the_password_is_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    guard = UnlockGuard(FakeClock())
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(UnlockBlockedError):
            guard.try_unlock("my typo", settings(unlock_max_tries=1))
    assert caplog.records
    assert "my typo" not in caplog.text and PASSWORD not in caplog.text
    assert PASSWORD not in repr(settings())


def test_end_timer_runs_once_after_the_wait() -> None:
    ran = threading.Event()
    timer = EndTimer(ran.set)
    timer.touch(60)
    timer.touch(0.01)  # Starts the wait again, so only the new wait counts.
    assert ran.wait(2)


def test_cancelled_end_timer_does_nothing() -> None:
    ran = threading.Event()
    timer = EndTimer(ran.set)
    timer.touch(0.05)
    timer.cancel()
    assert not ran.wait(0.2)


def test_end_timer_logs_a_failed_action(caplog: pytest.LogCaptureFixture) -> None:
    done = threading.Event()

    def broken() -> None:
        done.set()
        raise RuntimeError("disk full")

    with caplog.at_level(logging.ERROR):
        EndTimer(broken).touch(0.01)
        assert done.wait(2)
        for thread in threading.enumerate():
            if isinstance(thread, threading.Timer):
                thread.join(2)
    assert "Ending the confidential session failed" in caplog.text
