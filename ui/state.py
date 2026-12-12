"""Helpers for st.session_state. The only place that reads or writes it."""

from typing import cast

import streamlit as st

from core.config import Settings
from core.qa import ChatTurn

_HISTORY = "chat_history"
_SELECTED = "selected_doc_ids"
_PENDING_DELETE = "pending_delete"
_SETTINGS = "settings_override"


def init_state() -> None:
    """Give every key its starting value once per browser session."""
    st.session_state.setdefault(_HISTORY, [])
    st.session_state.setdefault(_SELECTED, [])
    st.session_state.setdefault(_PENDING_DELETE, None)
    st.session_state.setdefault(_SETTINGS, None)


def chat_history() -> list[ChatTurn]:
    """Return the conversation so far, oldest first."""
    return cast(list[ChatTurn], st.session_state[_HISTORY])


def add_turn(turn: ChatTurn) -> None:
    """Append one message to the conversation."""
    chat_history().append(turn)


def clear_chat() -> None:
    """Forget the conversation."""
    st.session_state[_HISTORY] = []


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
