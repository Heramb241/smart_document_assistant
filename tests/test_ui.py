"""Tests for ui/components.py error copy and ui/state.py."""

import logging

import pytest
from conftest import FakeEmbeddings
from streamlit.testing.v1 import AppTest

from core.errors import (
    EmbeddingMismatchError,
    FileTooLargeError,
    NoTextError,
    ProviderUnavailableError,
    UnsupportedFileError,
)
from ui.components import error_message


@pytest.mark.parametrize(
    ("error", "copy"),
    [
        (
            UnsupportedFileError(".xlsx"),
            "file.xlsx isn't supported. Use PDF, DOCX, TXT or MD.",
        ),
        (FileTooLargeError("big"), "file.xlsx is larger than 50 MB."),
        (
            NoTextError("No readable text found"),
            "No readable text found in file.xlsx. Scanned PDFs aren't supported yet.",
        ),
        (
            ProviderUnavailableError("Can't reach Ollama at localhost:11434."),
            "Can't reach Ollama at localhost:11434.",
        ),
        (
            EmbeddingMismatchError("raw"),
            "Your documents were indexed with a different embedding model. "
            "Re-index to keep searching.",
        ),
    ],
)
def test_errors_use_the_design_copy(error: Exception, copy: str) -> None:
    assert error_message(error, "file.xlsx") == copy


def test_unknown_errors_are_hidden_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR):
        message = error_message(RuntimeError("secret provider detail"))
    assert message == "Something went wrong. Try again."
    assert "secret" not in message
    assert caplog.records[0].exc_info is not None


def state_script() -> None:
    import streamlit as st

    from core.qa import ChatTurn
    from ui import state

    state.init_state()
    if st.button("Fill"):
        state.add_turn(ChatTurn("user", "Hi?"))
        state.set_selected_doc_ids(["a", "b"])
        state.set_pending_delete("a")
    if st.button("Clear"):
        state.clear_chat()
        state.set_pending_delete(None)
    st.write(
        len(state.chat_history()), state.selected_doc_ids(), state.pending_delete()
    )


def test_state_survives_reruns_and_clears() -> None:
    app = AppTest.from_function(state_script, default_timeout=30).run()
    app.button[0].click().run()
    app.run()  # init_state again must not reset anything.
    assert app.session_state["chat_history"][0].content == "Hi?"
    assert app.session_state["selected_doc_ids"] == ["a", "b"]
    assert app.session_state["pending_delete"] == "a"
    app.button[1].click().run()
    assert app.session_state["chat_history"] == []
    assert app.session_state["pending_delete"] is None
    assert app.session_state["selected_doc_ids"] == ["a", "b"]


def upload_script() -> None:
    from core import registry
    from ui import state
    from ui.components import _process_upload

    registry.init_db()
    state.init_state()
    _process_upload("note.txt", b"hello")
    _process_upload("note.txt", b"hello")
    _process_upload("table.xlsx", b"x")
    _process_upload("scan.txt", b"   ")


def test_uploads_report_each_file_on_its_own(fake: FakeEmbeddings) -> None:
    app = AppTest.from_function(upload_script, default_timeout=30).run()
    assert not app.exception
    assert [status.label for status in app.status] == [
        "note.txt is ready",
        "note.txt is already indexed",
        "table.xlsx failed",
        "scan.txt failed",
    ]
    assert [error.value for error in app.error] == [
        "table.xlsx isn't supported. Use PDF, DOCX, TXT or MD.",
        "No readable text found in scan.txt. Scanned PDFs aren't supported yet.",
    ]
    assert [item.value for item in app.status[0].markdown] == [
        "Reading",
        "Splitting",
        "Embedding",
        "Done",
    ]
