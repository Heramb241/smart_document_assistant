"""Custom exceptions raised by core and caught in ui (API.md section 4)."""


class UnsupportedFileError(Exception):
    """The file extension is not supported."""


class FileTooLargeError(Exception):
    """The file is larger than MAX_FILE_MB."""


class NoTextError(Exception):
    """No readable text was found in the file."""


class ProviderUnavailableError(Exception):
    """Ollama can't be reached, timed out, or can't run the model."""


class RegistryUnreadableError(Exception):
    """The document database is damaged."""


class EmbeddingMismatchError(Exception):
    """The index was built with a different embedding model."""


class UnlockBlockedError(Exception):
    """Too many wrong passwords. Unlocking is blocked for a while."""

    def __init__(self, minutes_left: int) -> None:
        super().__init__(f"Unlocking is blocked for {minutes_left} more minutes")
        self.minutes_left = minutes_left
