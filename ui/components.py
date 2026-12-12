"""Reusable Streamlit components (DESIGN.md section 5)."""

import logging

import streamlit as st

from core.config import get_settings
from core.errors import (
    EmbeddingMismatchError,
    FileTooLargeError,
    NoTextError,
    ProviderUnavailableError,
    UnsupportedFileError,
)

logger = logging.getLogger(__name__)

NO_DOCUMENTS = "Upload a document in the sidebar to start asking questions."
MOBILE_HINT = "Tap › to upload."
MISMATCH = (
    "Your documents were indexed with a different embedding model. "
    "Re-index to keep searching."
)
SOMETHING_WRONG = "Something went wrong. Try again."


def empty_state(msg: str) -> None:
    """Show one short sentence that tells the user what to do next."""
    st.info(msg)


def no_documents() -> None:
    """Main-area empty state, with a hint for phones where the sidebar is hidden."""
    empty_state(NO_DOCUMENTS)
    st.caption(MOBILE_HINT)


def error_message(error: Exception, file_name: str = "This file") -> str:
    """Return the DESIGN.md section 7 copy for an error. Never the raw error text.

    Errors without their own copy are logged with their traceback.
    """
    if isinstance(error, UnsupportedFileError):
        return f"{file_name} isn't supported. Use PDF, DOCX, TXT or MD."
    if isinstance(error, FileTooLargeError):
        return f"{file_name} is larger than {get_settings().max_file_mb} MB."
    if isinstance(error, NoTextError):
        return (
            f"No readable text found in {file_name}. Scanned PDFs aren't supported yet."
        )
    if isinstance(error, ProviderUnavailableError):
        # core writes these messages for users: "Can't reach Ollama at ...".
        return str(error)
    if isinstance(error, EmbeddingMismatchError):
        return MISMATCH
    logger.exception("Unexpected error", exc_info=error)
    return SOMETHING_WRONG


def show_error(error: Exception, file_name: str = "This file") -> None:
    """Show an error with the DESIGN.md copy."""
    st.error(error_message(error, file_name))
