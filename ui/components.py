"""Reusable Streamlit components (DESIGN.md section 5)."""

import logging
import re
import time
from collections.abc import Iterable

import streamlit as st

from core import confidential, docs, ingest, providers, qa, registry
from core.config import Settings, get_settings
from core.errors import (
    EmbeddingMismatchError,
    FileTooLargeError,
    NoTextError,
    ProviderUnavailableError,
    RegistryUnreadableError,
    UnlockBlockedError,
    UnsupportedFileError,
)
from core.qa import ChatTurn, Source
from core.registry import DocumentRecord
from ui import state

logger = logging.getLogger(__name__)

NO_DOCUMENTS = "Upload a document in the sidebar to start asking questions."
MOBILE_HINT = "Tap › to upload."
MISMATCH = (
    "Your documents were indexed with a different embedding model. "
    "Re-index to keep searching."
)
UPLOAD_LABEL = "Drop a PDF, DOCX, TXT or MD file"
LIBRARY_UNREADABLE = (
    "Your document library can't be read. Reset it to start with an empty library. "
    "Your old files are kept in a backup folder inside the data folder."
)
SOMETHING_WRONG = "Something went wrong. Try again."
NO_SELECTION = "Select at least one document to search."
CHAT_PLACEHOLDER = "Ask anything about your documents"
MARKDOWN_CHARS = set("\\`*_{}[]<>()#+-.!|~$&")
# Answers can repeat text a document planted. These characters start links, images
# and character references, so they are always shown as plain text.
LINK_CHARS = set("\\[]<>&")
# Streamlit also turns bare addresses into links after it removes backslashes, so an
# invisible word joiner is put inside "://", around "@" and before the dot of "www.".
WORD_JOINER = "\u2060"
AUTOLINK_STARTS = (
    (re.compile("://"), f":{WORD_JOINER}//"),
    (re.compile("@"), f"{WORD_JOINER}@{WORD_JOINER}"),
    (re.compile(r"\b(www)\.", re.IGNORECASE), rf"\1{WORD_JOINER}."),
)
MAX_TOP_K = 10
MODEL_LIST_TTL_S = 30
CONFIDENTIAL_LABEL = "Confidential"
CONFIDENTIAL_UPLOAD_LABEL = "Mark new uploads as confidential"
CONFIDENTIAL_HELP = "Only shown after you unlock them with the password."
NO_PASSWORD_HELP = "Set APP_PASSWORD first to tag documents as confidential."
LOCKED = "Confidential documents are locked."
PASSWORD_LABEL = "Password"
NO_PASSWORD_UNLOCK = "Set APP_PASSWORD to unlock them."
WRONG_PASSWORD = "That password is wrong."
LOCK_LABEL = "Lock confidential documents"
LOCK_AND_DELETE_LABEL = "Lock and delete confidential documents"
IDLE_CHECK_S = 30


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
    if isinstance(error, RegistryUnreadableError):
        return LIBRARY_UNREADABLE
    if isinstance(error, UnlockBlockedError):
        unit = "minute" if error.minutes_left == 1 else "minutes"
        return f"Too many wrong passwords. Try again in {error.minutes_left} {unit}."
    logger.exception("Unexpected error", exc_info=error)
    return SOMETHING_WRONG


def show_error(error: Exception, file_name: str = "This file") -> None:
    """Show an error with the DESIGN.md copy."""
    st.error(error_message(error, file_name))


def reset_prompt(error: RegistryUnreadableError) -> None:
    """Explain that the library can't be read, and offer to start an empty one."""
    show_error(error)
    if not st.button("Reset library", type="primary"):
        return
    try:
        docs.reset_library()
    except Exception as failure:
        show_error(failure)
        return
    st.rerun()


def upload_panel() -> None:
    """File drop zone. Each new file is processed once, with its own status box."""
    files = st.file_uploader(
        UPLOAD_LABEL,
        accept_multiple_files=True,
        help=f"Up to {get_settings().max_file_mb} MB each.",
    )
    tag = st.checkbox(
        CONFIDENTIAL_UPLOAD_LABEL,
        key="confidential-upload",
        disabled=_tag_disabled(),
        help=_tag_help(),
    )
    for file in files or []:
        if not state.is_processed(file.file_id):
            state.mark_processed(file.file_id)
            _process_upload(file.name, file.getvalue(), tag)


def _tag_disabled() -> bool:
    """Tagging is off when no password is set up to protect the document."""
    return not confidential.password_set(get_settings())


def _tag_help() -> str:
    return NO_PASSWORD_HELP if _tag_disabled() else CONFIDENTIAL_HELP


def _process_upload(name: str, data: bytes, tag: bool = False) -> None:
    label = _escape(name)
    with st.status(f"Processing {label}…") as status:

        def report(step: str, fraction: float) -> None:
            if fraction == 0.0 or step == "Done":
                status.write(step)

        try:
            record = ingest.process_file(
                name, data, report, state.settings_override(), confidential=tag
            )
        except Exception as error:
            status.update(label=f"{label} failed", state="error", expanded=True)
            show_error(error, name)
            return
    # A copy of a locked confidential document must not reveal that it exists.
    if record.duplicate and confidential.visible_documents(
        [record], state.is_unlocked()
    ):
        status.update(label=f"{label} is already indexed", state="complete")
    else:
        status.update(label=f"{label} is ready", state="complete")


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
            ticked = st.checkbox(
                _escape(doc.file_name), value=selected, key=f"select-{doc.id}"
            )
        else:
            ticked = False
            st.markdown(_escape(doc.file_name))
        st.caption(_doc_details(doc))
        if doc.status == "ready":
            _tag_toggle(doc)
    with right:
        if st.button("Delete", key=f"delete-{doc.id}", type="tertiary"):
            state.set_pending_delete(doc.id)
            st.rerun()
    return ticked


def _tag_toggle(doc: DocumentRecord) -> None:
    """Turn the confidential tag on or off. Tagged rows only show when unlocked."""
    tagged = st.toggle(
        CONFIDENTIAL_LABEL,
        value=doc.confidential,
        key=f"confidential-{doc.id}",
        disabled=_tag_disabled(),
        help=_tag_help(),
    )
    if tagged == doc.confidential:
        return
    try:
        registry.set_confidential(doc.id, tagged)
    except Exception as error:
        show_error(error, doc.file_name)
        return
    if tagged and not state.is_unlocked():
        # The document leaves the screen now, so answers that quote it must too.
        state.clear_chat()
        state.forget_documents([doc.id])
    st.rerun()


def _doc_details(doc: DocumentRecord) -> str:
    if doc.status == "failed":
        return f"Failed: {doc.error_message or SOMETHING_WRONG}"
    if doc.status == "processing":
        return "Processing…"
    parts = [_count(doc.chunk_count, "chunk"), doc.created_at[:10]]
    if doc.page_count is not None:
        parts.insert(0, _count(doc.page_count, "page"))
    return " · ".join(parts)


def _count(number: int, noun: str) -> str:
    """Return "1 page" or "3 pages"."""
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _confirm_delete(doc: DocumentRecord) -> None:
    st.warning(f"Delete {_escape(doc.file_name)}?")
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


def chat_history_view() -> None:
    """Show the conversation so far, with sources under each answer."""
    for index, turn in enumerate(state.chat_history()):
        chat_message(turn, state.turn_sources(index))


def chat_message(turn: ChatTurn, sources: list[Source]) -> None:
    """One chat bubble. Answers show their sources underneath."""
    with st.chat_message(turn.role):
        st.markdown(
            safe_answer(turn.content) if turn.role == "assistant" else turn.content
        )
        source_list(sources)


def source_list(sources: list[Source]) -> None:
    """Collapsed list of the passages an answer came from."""
    if not sources:
        return
    with st.expander(f"Sources ({len(sources)})"):
        for source in sources:
            label = source.file_name
            if source.page is not None:
                label += f", p. {source.page}"
            st.markdown(f"**{_escape(label)}**")
            st.caption(_escape(source.snippet))


def ask(question: str) -> None:
    """Answer a question about the ticked documents and add it to the chat."""
    if not question.strip():
        return
    doc_ids = state.selected_doc_ids()
    if not doc_ids:
        st.warning(NO_SELECTION)
        return
    chat_message(ChatTurn("user", question), [])
    with st.chat_message("assistant"):
        try:
            with st.spinner("Searching documents…"):
                answer = qa.answer_question(
                    question, state.chat_history(), doc_ids, state.settings_override()
                )
            text = _stream_answer(answer.tokens)
        except Exception as error:
            show_error(error)
            return
        # Sources under "I couldn't find this" would suggest the answer is there.
        sources = [] if qa.is_not_found(text) else answer.sources
        source_list(sources)
    state.add_turn(ChatTurn("user", question))
    state.add_turn(ChatTurn("assistant", str(text)), sources)
    st.rerun()  # Shows the "Clear chat" button, which sits above the first answer.


def _stream_answer(tokens: Iterable[str]) -> str:
    """Show the answer as it arrives. Return the whole text."""
    placeholder = st.empty()
    text = ""
    for token in tokens:
        text += token
        # The whole text each time, so a link split across tokens is caught too.
        placeholder.markdown(safe_answer(text))
    return text


def safe_answer(text: str) -> str:
    """Keep the answer's formatting but drop links, images and autolinks.

    A document could make the model write a link that leaks data, or an image that
    loads from another site as soon as the answer is shown.
    """
    text = _break_autolinks(text)
    return "".join(f"\\{char}" if char in LINK_CHARS else char for char in text)


def _break_autolinks(text: str) -> str:
    """Stop bare web and email addresses from becoming links. They look the same."""
    for pattern, replacement in AUTOLINK_STARTS:
        text = pattern.sub(replacement, text)
    return text


def clear_chat_button() -> None:
    """Small button that forgets the conversation."""
    if state.chat_history() and st.button("Clear chat", type="tertiary"):
        state.clear_chat()
        st.rerun()


def _escape(text: str) -> str:
    """Show document text as plain text, so it can't add links or images."""
    text = _break_autolinks(text)
    return "".join(f"\\{char}" if char in MARKDOWN_CHARS else char for char in text)


def settings_panel() -> None:
    """Pick the models, top-k and temperature. Applies to this browser session."""
    current = state.settings_override() or get_settings()
    with st.expander("Settings"):
        pulled = _pulled_models(current.ollama_base_url)
        chat_model = _model_select("Chat model", current.ollama_chat_model, pulled)
        embed_model = _model_select(
            "Embedding model", current.ollama_embed_model, pulled
        )
        top_k = st.slider(
            "Passages per answer (top-k)",
            min_value=1,
            max_value=max(MAX_TOP_K, current.top_k),
            value=current.top_k,
        )
        temperature = st.slider(
            "Temperature", min_value=0.0, max_value=1.0, value=current.temperature
        )
        chosen = current.model_copy(
            update={
                "ollama_chat_model": chat_model,
                "ollama_embed_model": embed_model,
                "top_k": top_k,
                "temperature": temperature,
            }
        )
        if chosen != current:
            state.set_settings_override(chosen)
            _check_models(chosen)


def _pulled_models(base_url: str) -> list[str]:
    """Return the pulled models, or show an error and return an empty list."""
    try:
        return _cached_models(base_url)
    except ProviderUnavailableError as error:
        show_error(error)
        return []


@st.cache_data(ttl=MODEL_LIST_TTL_S, show_spinner=False)
def _cached_models(base_url: str) -> list[str]:
    return providers.list_models(
        get_settings().model_copy(update={"ollama_base_url": base_url})
    )


def _model_select(label: str, current: str, pulled: list[str]) -> str:
    """Selectbox of pulled models. Other names can be typed in."""
    short = providers.short_model_name(current)
    options = pulled if short in pulled or not short else [short, *pulled]
    choice = st.selectbox(
        label,
        options,
        index=options.index(short) if short else None,
        accept_new_options=True,
        placeholder="Pick or type a model name",
    )
    # Keep "model:latest" from .env as it was, so it doesn't count as a change.
    return current if choice == short else choice or ""


def _check_models(settings: Settings) -> None:
    """Show an error if Ollama is down or a chosen model isn't pulled."""
    _cached_models.clear()
    try:
        providers.check_provider(settings)
    except Exception as error:
        show_error(error)


def reindex_prompt() -> None:
    """Warn when the index doesn't match the embedding model, and offer a re-index."""
    settings = state.settings_override() or get_settings()
    try:
        if not ingest.needs_reindex(settings):
            return
    except Exception as error:
        show_error(error)
        return
    st.warning(MISMATCH)
    if st.button("Re-index all", type="primary"):
        _reindex(settings)


def _reindex(settings: Settings) -> None:
    bar = st.progress(0.0, text="Re-indexing…")

    def report(step: str, fraction: float) -> None:
        bar.progress(min(fraction, 1.0), text=f"Re-indexing: {step}")

    try:
        ingest.reindex_all(report, settings)
    except Exception as error:
        bar.empty()
        show_error(error)
        return
    st.rerun()


def confidential_panel(documents: list[DocumentRecord]) -> None:
    """Unlock confidential documents with the password, or lock them again."""
    if not confidential.has_confidential(documents):
        return
    if state.is_unlocked():
        settings = get_settings()
        label = (
            LOCK_AND_DELETE_LABEL if settings.delete_confidential_on_end else LOCK_LABEL
        )
        if st.button(label, type="secondary"):
            lock_confidential()
            st.rerun()
        return
    st.caption(LOCKED)
    if not confidential.password_set(get_settings()):
        st.caption(NO_PASSWORD_UNLOCK)
        return
    _unlock_form()


def _unlock_form() -> None:
    with st.form("unlock", clear_on_submit=True, border=False):
        password = st.text_input(PASSWORD_LABEL, type="password")
        submitted = st.form_submit_button("Unlock")
    if not submitted:
        return
    try:
        unlocked = _unlock_guard().try_unlock(password, get_settings())
    except Exception as error:
        show_error(error)
        return
    if not unlocked:
        st.error(WRONG_PASSWORD)
        return
    state.set_unlocked(True)
    state.set_last_activity(time.monotonic())
    st.rerun()


def lock_confidential() -> None:
    """Hide confidential documents again, clear the chat and maybe delete them."""
    state.set_unlocked(False)
    state.clear_chat()  # Answers and sources can quote confidential documents.
    # Their checkboxes vanish while locked, so tick them again on the next unlock.
    state.forget_documents(
        [doc.id for doc in registry.list_documents() if doc.confidential]
    )
    _end_timer().cancel()
    if not get_settings().delete_confidential_on_end:
        return
    try:
        docs.delete_confidential()
    except Exception as error:
        show_error(error)


def track_activity() -> None:
    """Lock confidential documents after IDLE_LOCK_MINUTES, then note this rerun.

    Call once at the top of every rerun, before anything is drawn.
    """
    settings = get_settings()
    now = time.monotonic()
    if state.is_unlocked() and confidential.idle_expired(
        state.last_activity(), settings, now
    ):
        lock_confidential()
        st.info(
            "Confidential documents were locked after "
            f"{settings.idle_lock_minutes:g} minutes without activity."
        )
    state.set_last_activity(now)
    if state.is_unlocked() and settings.delete_confidential_on_end:
        # Deletes them even if this tab is closed and never reruns again.
        _end_timer().touch(settings.idle_lock_minutes * 60)


@st.fragment(run_every=IDLE_CHECK_S)
def idle_watch() -> None:
    """Rerun the page when the idle time is up, so locked documents leave the screen.

    A fragment rerun isn't activity, so it doesn't reset the idle time.
    """
    if state.is_unlocked() and confidential.idle_expired(
        state.last_activity(), get_settings(), time.monotonic()
    ):
        st.rerun(scope="app")


@st.cache_resource
def _unlock_guard() -> confidential.UnlockGuard:
    """One guard for every session, so a new tab doesn't reset the wrong-try count."""
    return confidential.UnlockGuard()


@st.cache_resource
def _end_timer() -> confidential.EndTimer:
    return confidential.EndTimer(docs.delete_confidential)
