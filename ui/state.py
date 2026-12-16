"""Helpers for st.session_state. The only place that reads or writes it."""

from typing import cast

import streamlit as st

from core.config import Settings
from core.qa import ChatTurn, Source

_HISTORY = "chat_history"
_SELECTED = "selected_doc_ids"
_PENDING_DELETE = "pending_delete"
_SETTINGS = "settings_override"
_PROCESSED = "processed_uploads"
_KNOWN = "known_doc_ids"
_SOURCES = "answer_sources"
_UNLOCKED = "confidential_unlocked"
_LAST_ACTIVITY = "last_activity"


def init_state() -> None:
    """Give every key its starting value once per browser session."""
    st.session_state.setdefault(_HISTORY, [])
    st.session_state.setdefault(_SELECTED, [])
    st.session_state.setdefault(_PENDING_DELETE, None)
    st.session_state.setdefault(_SETTINGS, None)
    st.session_state.setdefault(_PROCESSED, set())
    st.session_state.setdefault(_KNOWN, set())
    st.session_state.setdefault(_SOURCES, {})
    st.session_state.setdefault(_UNLOCKED, False)
    st.session_state.setdefault(_LAST_ACTIVITY, 0.0)


def chat_history() -> list[ChatTurn]:
    """Return the conversation so far, oldest first."""
    return cast(list[ChatTurn], st.session_state[_HISTORY])


def add_turn(turn: ChatTurn, sources: list[Source] | None = None) -> None:
    """Append one message to the conversation, with the sources of an answer."""
    if sources:
        _sources_by_turn()[len(chat_history())] = sources
    chat_history().append(turn)


def turn_sources(index: int) -> list[Source]:
    """Return the sources stored with a message, or an empty list."""
    return _sources_by_turn().get(index, [])


def clear_chat() -> None:
    """Forget the conversation."""
    st.session_state[_HISTORY] = []
    st.session_state[_SOURCES] = {}


def _sources_by_turn() -> dict[int, list[Source]]:
    return cast(dict[int, list[Source]], st.session_state[_SOURCES])


def selected_doc_ids() -> list[str]:
    """Return the ids of the documents ticked in the library."""
    return cast(list[str], st.session_state[_SELECTED])


def set_selected_doc_ids(doc_ids: list[str]) -> None:
    """Replace the set of ticked documents."""
    st.session_state[_SELECTED] = list(doc_ids)


def pending_delete() -> str | None:
    """Return the id of the document waiting for delete confirmation, if any."""
    return cast(str | None, st.session_state[_PENDING_DELETE])


def set_pending_delete(doc_id: str | None) -> None:
    """Ask for delete confirmation on a document, or None to cancel."""
    st.session_state[_PENDING_DELETE] = doc_id


def settings_override() -> Settings | None:
    """Return the settings chosen in the settings panel, or None for the defaults."""
    return cast(Settings | None, st.session_state[_SETTINGS])


def set_settings_override(settings: Settings | None) -> None:
    """Store settings from the settings panel, or None to go back to the defaults."""
    st.session_state[_SETTINGS] = settings


def is_processed(upload_id: str) -> bool:
    """Return True if this upload was already handled in an earlier rerun."""
    return upload_id in cast(set[str], st.session_state[_PROCESSED])


def mark_processed(upload_id: str) -> None:
    """Remember an upload so a rerun doesn't process it again."""
    cast(set[str], st.session_state[_PROCESSED]).add(upload_id)


def select_new_documents(ready_ids: list[str]) -> None:
    """Tick documents this session hasn't seen yet. Leave the user's choices alone."""
    known = cast(set[str], st.session_state[_KNOWN])
    new = [doc_id for doc_id in ready_ids if doc_id not in known]
    known.update(new)
    set_selected_doc_ids(selected_doc_ids() + new)


def forget_documents(doc_ids: list[str]) -> None:
    """Treat these documents as unseen, so they are ticked when they show again."""
    known = cast(set[str], st.session_state[_KNOWN])
    known.difference_update(doc_ids)


def is_unlocked() -> bool:
    """Return True if confidential documents are unlocked in this session."""
    return cast(bool, st.session_state[_UNLOCKED])


def set_unlocked(unlocked: bool) -> None:
    """Unlock or lock confidential documents for this session."""
    st.session_state[_UNLOCKED] = unlocked


def last_activity() -> float:
    """Return the time.monotonic() value of the last rerun the user caused."""
    return cast(float, st.session_state[_LAST_ACTIVITY])


def set_last_activity(now: float) -> None:
    """Remember when the user last did something."""
    st.session_state[_LAST_ACTIVITY] = now
