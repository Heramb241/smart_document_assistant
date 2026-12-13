"""Streamlit entry point. Wires the UI to core."""

import logging

import streamlit as st

from core import ingest, registry
from core.errors import RegistryUnreadableError
from ui import state
from ui.components import (
    CHAT_PLACEHOLDER,
    ask,
    chat_history_view,
    clear_chat_button,
    doc_list,
    no_documents,
    reindex_prompt,
    reset_prompt,
    settings_panel,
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


st.set_page_config(layout="wide", page_title="Smart Document Assistant")
state.init_state()
st.title("Smart Document Assistant")
try:
    start_once()
    registry.list_documents()  # start_once is cached, so check again on every run.
except RegistryUnreadableError as error:
    reset_prompt(error)
    st.stop()

with st.sidebar:
    st.subheader("Upload documents")
    upload_panel()
    st.divider()
    st.subheader("Documents")
    # Read after the upload panel, so a file that just finished is listed.
    documents = registry.list_documents()
    doc_list(documents)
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
