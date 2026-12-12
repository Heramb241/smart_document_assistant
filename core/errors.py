"""Custom exceptions raised by core and caught in ui (API.md section 4)."""


class UnsupportedFileError(Exception):
    """The file extension is not supported."""


class FileTooLargeError(Exception):
    """The file is larger than MAX_FILE_MB."""


class NoTextError(Exception):
    """No readable text was found in the file."""


class ProviderUnavailableError(Exception):
    """Ollama refused the connection or timed out."""


class EmbeddingMismatchError(Exception):
    """The index was built with a different embedding model."""
