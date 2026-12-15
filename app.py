"""Streamlit entry point. Wires the UI to core."""

import logging

import streamlit as st

from core import confidential, docs, ingest, registry
from core.config import get_settings
from core.errors import RegistryUnreadableError
from ui import state
from ui.components import (
    CHAT_PLACEHOLDER,
    ask,
    chat_history_view,
    clear_chat_button,
    confidential_panel,
    doc_list,
    idle_watch,
    no_documents,
    reindex_prompt,
    reset_prompt,
    settings_panel,
    track_activity,
    upload_panel,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@st.cache_resource
def start_once() -> None:
    """Prepare the database once per app process, never per browser session.

    cleanup_stuck would otherwise cancel an upload running in another tab.
    """
    registry.init_db()
    cleaned = ingest.cleanup_stuck()
    if cleaned:
        logger.info("Cleaned up %d interrupted uploads", cleaned)
    # A session that ended with the app (closed, crashed) never deleted its files.
    if get_settings().delete_confidential_on_end:
        deleted = docs.delete_confidential()
        if deleted:
            logger.info("Deleted %d confidential documents left from before", deleted)


# Puts APP_PASSWORD from .streamlit/secrets.toml into the environment, where
# core/config.py reads it. Must run before the settings are first read.
st.secrets.load_if_toml_exists()
st.set_page_config(layout="wide", page_title="Smart Document Assistant")
state.init_state()
st.title("Smart Document Assistant")
try:
    start_once()
    registry.list_documents()  # start_once is cached, so check again on every run.
except RegistryUnreadableError as error:
    reset_prompt(error)
    st.stop()

track_activity()
idle_watch()
with st.sidebar:
    st.subheader("Upload documents")
    upload_panel()
    st.divider()
    st.subheader("Documents")
    # Read after the upload panel, so a file that just finished is listed.
    library = registry.list_documents()
    documents = confidential.visible_documents(library, state.is_unlocked())
    doc_list(documents)
    confidential_panel(library)
    st.divider()
    settings_panel()

if not any(doc.status == "ready" for doc in documents):
    no_documents()
else:
    reindex_prompt()
    clear_chat_button()
    chat_history_view()
    if question := st.chat_input(CHAT_PLACEHOLDER):
        ask(question)
