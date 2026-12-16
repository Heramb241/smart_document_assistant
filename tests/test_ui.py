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
    RegistryUnreadableError,
    UnlockBlockedError,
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
        (
            RegistryUnreadableError("raw"),
            "Your document library can't be read. Reset it to start with an empty "
            "library. Your old files are kept in a backup folder inside the data "
            "folder.",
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
    assert [status.label.replace("\\", "") for status in app.status] == [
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


def settings_script() -> None:
    import streamlit as st

    from core import registry
    from ui import state
    from ui.components import reindex_prompt, settings_panel

    registry.init_db()
    state.init_state()
    settings_panel()
    reindex_prompt()
    override = state.settings_override()
    st.write(override.ollama_embed_model if override else "default")


@pytest.fixture
def ollama(monkeypatch: pytest.MonkeyPatch, fake: FakeEmbeddings) -> list[str]:
    """Pretend Ollama runs and has the models in the returned list."""
    import streamlit as st

    from core import providers

    st.cache_data.clear()
    pulled = ["chat", "first", "second"]
    monkeypatch.setenv("OLLAMA_CHAT_MODEL", "chat")

    def list_models(settings: object) -> list[str]:
        return pulled

    monkeypatch.setattr(providers, "list_models", list_models)
    return pulled


def test_settings_panel_keeps_the_defaults_until_changed(ollama: list[str]) -> None:
    app = AppTest.from_function(settings_script, default_timeout=30).run()
    assert not app.exception and not app.error and not app.warning
    assert [box.value for box in app.selectbox] == ["chat", "first"]
    assert app.markdown[-1].value == "default"


def test_changing_the_embedding_model_offers_a_reindex(ollama: list[str]) -> None:
    from core import registry
    from core.ingest import process_file

    registry.init_db()
    process_file("note.txt", b"hello there")
    app = AppTest.from_function(settings_script, default_timeout=30).run()
    app.selectbox[1].select("second").run()
    assert app.markdown[-1].value == "second"
    assert not app.error
    assert app.warning[0].value.startswith("Your documents were indexed")
    app.button[0].click().run()
    assert not app.exception and not app.error and not app.warning
    assert app.markdown[-1].value == "second"


def test_reindex_with_a_missing_file_reindexes_the_rest(ollama: list[str]) -> None:
    from core import registry
    from core.ingest import process_file, upload_path

    registry.init_db()
    gone = process_file("gone.txt", b"hello there")
    process_file("kept.txt", b"still here")
    upload_path(gone).unlink()
    app = AppTest.from_function(settings_script, default_timeout=30).run()
    app.selectbox[1].select("second").run()
    app.button[0].click().run()
    assert not app.exception and not app.error and not app.warning
    saved = registry.get_document(gone.id)
    assert saved is not None and saved.status == "failed"


def test_a_model_that_is_not_pulled_shows_the_error(ollama: list[str]) -> None:
    app = AppTest.from_function(settings_script, default_timeout=30).run()
    ollama.remove("second")
    app.selectbox[0].select("second").run()
    assert [error.value for error in app.error] == [
        "Ollama doesn't have the model second. Pull it with `ollama pull second`."
    ]


WJ = "\u2060"


@pytest.mark.parametrize(
    ("answer", "shown"),
    [
        ("![x](http://e.com/a.png?d=1)", f"!\\[x\\](http:{WJ}//e.com/a.png?d=1)"),
        ("[click](https://e.com)", f"\\[click\\](https:{WJ}//e.com)"),
        ("<https://e.com>", f"\\<https:{WJ}//e.com\\>"),
        ("see http://e.com/?d=SECRET", f"see http:{WJ}//e.com/?d=SECRET"),
        ("see www.e.com or WWW.e.com", f"see www{WJ}.e.com or WWW{WJ}.e.com"),
        ("mail a@e.com", f"mail a{WJ}@{WJ}e.com"),
        ("http&#58;//e.com", "http\\&#58;//e.com"),
        ("\\[x](y)", "\\\\\\[x\\](y)"),
        ("**Total:** 3\n\n- one\n- two", "**Total:** 3\n\n- one\n- two"),
    ],
)
def test_answers_cannot_render_links_or_images(answer: str, shown: str) -> None:
    from ui.components import safe_answer

    assert safe_answer(answer) == shown


def test_source_snippets_cannot_render_links() -> None:
    from ui.components import _escape

    assert _escape("www.e.com a@e.com https://e.com &amp;") == (
        f"www{WJ}\\.e\\.com a{WJ}@{WJ}e\\.com https:{WJ}//e\\.com \\&amp;"
    )


def history_script() -> None:
    from core.qa import ChatTurn
    from ui.components import chat_message

    chat_message(ChatTurn("user", "Where is https://e.com?"), [])
    chat_message(ChatTurn("assistant", "![x](https://e.com/a.png)"), [])


def test_only_answers_are_escaped_in_the_history() -> None:
    app = AppTest.from_function(history_script, default_timeout=30).run()
    assert [item.value for item in app.markdown] == [
        "Where is https://e.com?",
        f"!\\[x\\](https:{WJ}//e.com/a.png)",
    ]


def test_the_last_minute_of_a_lockout_reads_naturally() -> None:
    assert error_message(UnlockBlockedError(1)) == (
        "Too many wrong passwords. Try again in 1 minute."
    )


def upload_panel_script() -> None:
    from ui.components import upload_panel

    upload_panel()


def test_upload_help_follows_max_file_mb(
    fake: FakeEmbeddings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.config import get_settings

    monkeypatch.setenv("MAX_FILE_MB", "120")
    get_settings.cache_clear()
    app = AppTest.from_function(upload_panel_script, default_timeout=30).run()
    assert not app.exception
    assert app.get("file_uploader")[0].proto.help == "Up to 120 MB each."
