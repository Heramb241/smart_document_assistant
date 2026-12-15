"""Password, lockout and idle rules for documents tagged confidential."""

import hmac
import logging
import math
import time
from collections.abc import Callable
from threading import Lock, Timer

from core.config import Settings
from core.errors import UnlockBlockedError
from core.registry import DocumentRecord

logger = logging.getLogger(__name__)

Clock = Callable[[], float]


def password_set(settings: Settings) -> bool:
    """Return True if a password is set up, so documents can be tagged."""
    return settings.app_password is not None


def visible_documents(
    documents: list[DocumentRecord], unlocked: bool
) -> list[DocumentRecord]:
    """Return the documents that may be shown. Confidential ones need an unlock."""
    return [doc for doc in documents if unlocked or not doc.confidential]


def has_confidential(documents: list[DocumentRecord]) -> bool:
    """Return True if any document is tagged confidential."""
    return any(doc.confidential for doc in documents)


def idle_expired(last_activity: float, settings: Settings, now: float) -> bool:
    """Return True if more than IDLE_LOCK_MINUTES passed since the last activity."""
    return now - last_activity > settings.idle_lock_minutes * 60


class UnlockGuard:
    """Checks the password and blocks unlocking after too many wrong ones in a row.

    One guard is shared by every browser session, so a new tab doesn't reset the
    count.
    """

    def __init__(self, clock: Clock = time.monotonic) -> None:
        self._clock = clock
        self._lock = Lock()
        self._failures = 0
        self._blocked_until = 0.0

    def try_unlock(self, password: str, settings: Settings) -> bool:
        """Return True if the password is right.

        Raises UnlockBlockedError while unlocking is blocked, and right after the
        wrong password that starts the block. Raises ValueError if no password is
        set up.
        """
        if settings.app_password is None:
            raise ValueError("No password is set up")
        with self._lock:
            self._raise_if_blocked()
            expected = settings.app_password.get_secret_value().encode()
            if hmac.compare_digest(password.encode(), expected):
                self._failures = 0
                return True
            self._failures += 1
            logger.warning("Wrong password for confidential documents")
            if self._failures >= settings.unlock_max_tries:
                self._failures = 0
                self._blocked_until = (
                    self._clock() + settings.unlock_lockout_minutes * 60
                )
                logger.warning("Unlocking blocked after too many wrong passwords")
                self._raise_if_blocked()
            return False

    def _raise_if_blocked(self) -> None:
        seconds_left = self._blocked_until - self._clock()
        if seconds_left > 0:
            raise UnlockBlockedError(math.ceil(seconds_left / 60))


class EndTimer:
    """Runs an action once nobody has used the unlocked documents for a while.

    Covers a closed browser tab, which never gets to lock itself.
    """

    def __init__(self, action: Callable[[], object]) -> None:
        self._action = action
        self._lock = Lock()
        self._timer: Timer | None = None

    def touch(self, delay_s: float) -> None:
        """Start the wait again from now."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = Timer(delay_s, self._run)
            self._timer.daemon = True
            self._timer.start()

    def cancel(self) -> None:
        """Stop waiting. The action doesn't run."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = None

    def _run(self) -> None:
        with self._lock:
            self._timer = None
        try:
            self._action()
        except Exception:
            # A timer thread has nobody to show the error to, so it is only logged.
            logger.exception("Ending the confidential session failed")
