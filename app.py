"""Streamlit entry point. Wires the UI to core."""

import streamlit as st

from ui.components import empty_state

st.set_page_config(layout="wide", page_title="Smart Document Assistant")
st.title("Smart Document Assistant")
empty_state("Upload a document in the sidebar to start asking questions.")
