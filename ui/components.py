"""Reusable Streamlit components (DESIGN.md section 5)."""

import logging

import streamlit as st

from core import docs, ingest
from core.config import get_settings
from core.errors import (
    EmbeddingMismatchError,
    FileTooLargeError,
    NoTextError,
    ProviderUnavailableError,
    UnsupportedFileError,
)
from core.registry import DocumentRecord
from ui import state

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


def upload_panel() -> None:
    """File drop zone. Each new file is processed once, with its own status box."""
    files = st.file_uploader(
        "Upload documents",
        accept_multiple_files=True,
        help="PDF, DOCX, TXT or MD, up to 50 MB each.",
        label_visibility="collapsed",
    )
    for file in files or []:
        if not state.is_processed(file.file_id):
            state.mark_processed(file.file_id)
            _process_upload(file.name, file.getvalue())


def _process_upload(name: str, data: bytes) -> None:
    with st.status(f"Processing {name}…") as status:

        def report(step: str, fraction: float) -> None:
            if fraction == 0.0 or step == "Done":
                status.write(step)

        try:
            record = ingest.process_file(name, data, report, state.settings_override())
        except Exception as error:
            status.update(label=f"{name} failed", state="error", expanded=True)
            show_error(error, name)
            return
    if record.duplicate:
        status.update(label=f"{name} is already indexed", state="complete")
    else:
        status.update(label=f"{name} is ready", state="complete")


def doc_list(documents: list[DocumentRecord]) -> None:
    """One row per document: a checkbox to search it, details and a delete button."""
    if not documents:
        st.caption("No documents yet")
        return
    state.select_new_documents([doc.id for doc in documents if doc.status == "ready"])
    selected = []
    for doc in documents:
        if _doc_row(doc, doc.id in state.selected_doc_ids()):
            selected.append(doc.id)
        if state.pending_delete() == doc.id:
            _confirm_delete(doc)
    state.set_selected_doc_ids(selected)


def _doc_row(doc: DocumentRecord, selected: bool) -> bool:
    """Show one document. Return True if it is ticked."""
    left, right = st.columns([3, 2], vertical_alignment="center")
    with left:
        if doc.status == "ready":
            ticked = st.checkbox(doc.file_name, value=selected, key=f"select-{doc.id}")
        else:
            ticked = False
            st.markdown(doc.file_name)
        st.caption(_doc_details(doc))
    with right:
        if st.button("Delete", key=f"delete-{doc.id}", type="tertiary"):
            state.set_pending_delete(doc.id)
            st.rerun()
    return ticked


def _doc_details(doc: DocumentRecord) -> str:
    if doc.status == "failed":
        return f"Failed: {doc.error_message or SOMETHING_WRONG}"
    if doc.status == "processing":
        return "Processing…"
    parts = [f"{doc.chunk_count} chunks", doc.created_at[:10]]
    if doc.page_count is not None:
        parts.insert(0, f"{doc.page_count} pages")
    return " · ".join(parts)


def _confirm_delete(doc: DocumentRecord) -> None:
    st.warning(f"Delete {doc.file_name}?")
    yes, cancel = st.columns(2)
    if yes.button("Yes", key=f"confirm-{doc.id}", type="primary"):
        try:
            docs.delete(doc.id)
        except Exception as error:
            show_error(error, doc.file_name)
            return
        finally:
            state.set_pending_delete(None)
        st.rerun()
    if cancel.button("Cancel", key=f"cancel-{doc.id}"):
        state.set_pending_delete(None)
        st.rerun()
