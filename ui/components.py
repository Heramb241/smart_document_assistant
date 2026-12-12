"""Reusable Streamlit components (DESIGN.md section 5)."""

import streamlit as st


def empty_state(msg: str) -> None:
    """Show one short sentence that tells the user what to do next."""
    st.info(msg)
