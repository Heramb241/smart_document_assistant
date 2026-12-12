"""Streamlit entry point. Wires the UI to core."""

import logging

import streamlit as st

from core import ingest, registry
from ui import state
from ui.components import no_documents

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
start_once()
state.init_state()

documents = registry.list_documents()

with st.sidebar:
    st.subheader("Upload documents")
    st.divider()
    st.subheader("Documents")
    if not documents:
        st.caption("No documents yet")
    st.divider()
    st.expander("Settings")

st.title("Smart Document Assistant")
if not documents:
    no_documents()
