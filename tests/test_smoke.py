"""Smoke tests: the app renders, and core stays free of Streamlit."""

import subprocess
import sys
import time
from pathlib import Path

import pytest
import streamlit as st
from conftest import FakeEmbeddings
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Checkbox

from core import ingest, providers, qa, registry
from core.config import Settings, get_settings
from core.errors import NoTextError, ProviderUnavailableError
from core.ingest import process_file
from core.qa import AnswerStream, ChatTurn, Source

ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def fresh_process(fake: FakeEmbeddings, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test starts like a new app process, with an empty data folder.

    The settings panel lists the pulled models. That is faked too, so the tests
    give the same result whether or not Ollama runs on this machine.
    """
    st.cache_resource.clear()
    st.cache_data.clear()

    def list_models(settings: Settings) -> list[str]:
        return []

    monkeypatch.setattr(providers, "list_models", list_models)


def run_app() -> AppTest:
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    assert not app.exception
    return app


def test_first_launch_shows_the_empty_state() -> None:
    app = run_app()
    assert app.title[0].value == "Smart Document Assistant"
    assert app.info[0].value == (
        "Upload a document in the sidebar to start asking questions."
    )
    assert app.caption[0].value == "Tap › to upload."
    assert [header.value for header in app.sidebar.subheader] == [
        "Upload documents",
        "Documents",
    ]
    assert app.sidebar.caption[0].value == "No documents yet"
    [uploader] = app.sidebar.get("file_uploader")
    assert uploader.proto.label == "Drop a PDF, DOCX, TXT or MD file"
    assert app.sidebar.expander[0].label == "Settings"


def test_empty_state_hides_once_a_document_exists() -> None:
    registry.init_db()
    process_file("note.txt", b"hello")
    app = run_app()
    assert not app.info
    assert "No documents yet" not in [caption.value for caption in app.sidebar.caption]


def test_startup_cleanup_runs_once_per_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    cleanup = ingest.cleanup_stuck

    def counted() -> int:
        calls.append("cleanup")
        return cleanup()

    monkeypatch.setattr(ingest, "cleanup_stuck", counted)
    run_app()
    run_app()  # A second browser session in the same process.
    assert calls == ["cleanup"]


def test_core_imports_without_streamlit() -> None:
    modules = [f"core.{path.stem}" for path in (ROOT / "core").glob("[!_]*.py")]
    assert modules
    code = f"import sys, {', '.join(modules)}; sys.exit('streamlit' in sys.modules)"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def doc_boxes(app: AppTest) -> list[Checkbox]:
    """The library's tick boxes, without the upload panel's confidential box."""
    return [box for box in app.sidebar.checkbox if str(box.key).startswith("select-")]


def upload(name: str, data: bytes) -> str:
    registry.init_db()
    return process_file(name, data).id


def test_library_ticks_documents_and_shows_details() -> None:
    first = upload("note.txt", b"hello")
    app = run_app()
    [box] = doc_boxes(app)
    assert (box.label, box.value) == ("note.txt", True)
    assert app.sidebar.caption[0].value.startswith("1 chunks · 20")

    box.uncheck().run()
    upload("other.md", b"more")
    app.run()
    ticks = {box.label: box.value for box in doc_boxes(app)}
    assert ticks == {"note.txt": False, "other.md": True}
    assert registry.get_document(first) is not None


def test_delete_asks_first() -> None:
    doc_id = upload("note.txt", b"hello")
    app = run_app()
    app.sidebar.button(key=f"delete-{doc_id}").click().run()
    assert app.sidebar.warning[0].value == "Delete note.txt?"

    app.sidebar.button(key=f"cancel-{doc_id}").click().run()
    assert not app.sidebar.warning
    assert registry.get_document(doc_id) is not None

    app.sidebar.button(key=f"delete-{doc_id}").click().run()
    app.sidebar.button(key=f"confirm-{doc_id}").click().run()
    assert registry.get_document(doc_id) is None
    assert app.sidebar.caption[0].value == "No documents yet"


def test_failed_upload_is_listed_without_a_checkbox() -> None:
    registry.init_db()
    with pytest.raises(NoTextError):
        process_file("scan.pdf", (ROOT / "tests/fixtures/no_text.pdf").read_bytes())
    app = run_app()
    assert not doc_boxes(app)
    assert app.sidebar.caption[0].value == "Failed: No readable text found"


class FakeAnswers:
    """Stands in for qa.answer_question and records what it was asked."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, int, list[str]]] = []
        self.fail: Exception | None = None
        self.reply = ["Two ", "years."]

    def __call__(
        self,
        question: str,
        history: list[ChatTurn],
        doc_ids: list[str],
        settings: object = None,
    ) -> AnswerStream:
        self.calls.append((question, len(history), list(doc_ids)))
        if self.fail:
            raise self.fail
        source = Source(doc_ids[0], "report.pdf", 3, "The warranty *lasts* two years.")
        return AnswerStream(iter(self.reply), [source])


@pytest.fixture
def answers(monkeypatch: pytest.MonkeyPatch) -> FakeAnswers:
    fake_answers = FakeAnswers()
    monkeypatch.setattr(qa, "answer_question", fake_answers)
    return fake_answers


def test_question_streams_an_answer_with_sources(answers: FakeAnswers) -> None:
    doc_id = upload("note.txt", b"hello")
    app = run_app()
    assert app.chat_input[0].placeholder == "Ask anything about your documents"
    app.chat_input[0].set_value("How long is the warranty?").run()
    assert [message.markdown[0].value for message in app.chat_message] == [
        "How long is the warranty?",
        "Two years.",
    ]
    expander = app.chat_message[1].expander[0]
    assert expander.label == "Sources (1)"
    assert expander.markdown[0].value == r"**report\.pdf, p\. 3**"
    assert expander.caption[0].value == r"The warranty \*lasts\* two years\."
    assert "Clear chat" in [button.label for button in app.button]

    app.chat_input[0].set_value("And after that?").run()
    assert answers.calls == [
        ("How long is the warranty?", 0, [doc_id]),
        ("And after that?", 2, [doc_id]),
    ]
    assert len(app.chat_message) == 4
    assert app.chat_message[1].expander[0].label == "Sources (1)"

    [clear] = [button for button in app.button if button.label == "Clear chat"]
    clear.click().run()
    assert not app.chat_message


def test_no_selection_warns_instead_of_asking(answers: FakeAnswers) -> None:
    upload("note.txt", b"hello")
    app = run_app()
    doc_boxes(app)[0].uncheck().run()
    app.chat_input[0].set_value("Anything?").run()
    assert app.warning[0].value == "Select at least one document to search."
    assert answers.calls == []
    assert not app.chat_message


def test_provider_error_uses_the_design_copy(answers: FakeAnswers) -> None:
    upload("note.txt", b"hello")
    answers.fail = ProviderUnavailableError(
        "Can't reach Ollama at localhost:11434. Start it with `ollama serve`."
    )
    app = run_app()
    app.chat_input[0].set_value("Anything?").run()
    assert app.error[0].value == (
        "Can't reach Ollama at localhost:11434. Start it with `ollama serve`."
    )
    app.run()
    assert not app.chat_message  # A failed question isn't kept in the history.


@pytest.mark.parametrize("already_running", [False, True])
def test_a_broken_library_offers_a_reset(already_running: bool) -> None:
    upload("note.txt", b"hello")
    if already_running:
        run_app()
    (get_settings().data_dir / "app.db").write_bytes(b"not a database" * 100)
    app = run_app()
    assert app.error[0].value.startswith("Your document library can't be read.")
    assert not app.chat_input
    [reset] = app.button
    assert reset.label == "Reset library"

    reset.click().run()
    assert not app.exception and not app.error
    assert app.sidebar.caption[0].value == "No documents yet"


def test_not_found_answer_lists_no_sources(answers: FakeAnswers) -> None:
    upload("note.txt", b"hello")
    answers.reply = ["I couldn't find ", "this in the selected documents."]
    app = run_app()
    app.chat_input[0].set_value("What is the dress code?").run()
    assert app.chat_message[1].markdown[0].value == (
        "I couldn't find this in the selected documents."
    )
    assert not app.chat_message[1].expander
    app.run()
    assert not app.chat_message[1].expander


PASSWORD = "correct horse"


@pytest.fixture
def password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_PASSWORD", PASSWORD)
    get_settings.cache_clear()


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    fake_clock = FakeClock()
    monkeypatch.setattr(time, "monotonic", fake_clock)
    return fake_clock


def upload_secret(name: str = "secret.txt", data: bytes = b"top secret") -> str:
    registry.init_db()
    return process_file(name, data, confidential=True).id


def doc_names(app: AppTest) -> set[str]:
    return {box.label for box in doc_boxes(app)}


def unlock(app: AppTest, typed: str = PASSWORD) -> AppTest:
    app.sidebar.text_input[0].input(typed)
    [submit] = [button for button in app.sidebar.button if button.label == "Unlock"]
    return submit.click().run()


def test_without_a_password_nothing_can_be_tagged() -> None:
    upload("note.txt", b"hello")
    app = run_app()
    upload_box = app.sidebar.checkbox(key="confidential-upload")
    assert upload_box.disabled
    assert upload_box.help == "Set APP_PASSWORD first to tag documents as confidential."
    assert not app.sidebar.text_input  # No unlock form when nothing is tagged.


@pytest.mark.usefixtures("password")
def test_untagged_library_asks_for_no_password() -> None:
    upload("note.txt", b"hello")
    app = run_app()
    assert not app.sidebar.checkbox(key="confidential-upload").disabled
    assert doc_names(app) == {"note.txt"}
    assert not app.sidebar.text_input
    assert app.chat_input


@pytest.mark.usefixtures("password")
def test_confidential_documents_stay_hidden_until_unlocked(
    answers: FakeAnswers,
) -> None:
    upload("note.txt", b"hello")
    secret = upload_secret()
    app = run_app()
    assert doc_names(app) == {"note.txt"}
    assert "Confidential documents are locked." in [
        caption.value for caption in app.sidebar.caption
    ]
    app.chat_input[0].set_value("Anything?").run()
    assert secret not in answers.calls[0][2]  # Locked documents are never searched.

    unlock(app, "wrong")
    assert app.sidebar.error[0].value == "That password is wrong."
    assert doc_names(app) == {"note.txt"}

    unlock(app)
    assert doc_names(app) == {"note.txt", "secret.txt"}
    assert app.sidebar.toggle(key=f"confidential-{secret}").value
    app.chat_input[0].set_value("And now?").run()
    assert secret in answers.calls[1][2]
    assert app.chat_message

    app.sidebar.button[-1].click().run()  # "Lock confidential documents"
    assert doc_names(app) == {"note.txt"}
    assert not app.chat_message  # The answers could quote the locked document.
    assert registry.get_document(secret) is not None


@pytest.mark.usefixtures("password")
def test_idle_time_locks_confidential_documents_again(clock: FakeClock) -> None:
    upload_secret()
    app = unlock(run_app())
    assert doc_names(app) == {"secret.txt"}
    clock.now += 14 * 60
    app.run()
    assert doc_names(app) == {"secret.txt"}
    clock.now += 15 * 60 + 1
    app.run()
    assert not doc_names(app)
    assert app.info[0].value == (
        "Confidential documents were locked after 15 minutes without activity."
    )


@pytest.mark.usefixtures("password")
def test_too_many_wrong_passwords_block_unlocking() -> None:
    upload_secret()
    app = run_app()
    for _ in range(5):
        unlock(app, "wrong")
    assert app.sidebar.error[0].value == (
        "Too many wrong passwords. Try again in 15 minutes."
    )
    unlock(app)
    assert app.sidebar.error[0].value.startswith("Too many wrong passwords.")
    assert not doc_names(app)


@pytest.mark.usefixtures("password")
def test_tagging_a_document_hides_it_while_locked() -> None:
    doc_id = upload("note.txt", b"hello")
    app = run_app()
    app.sidebar.toggle(key=f"confidential-{doc_id}").set_value(True).run()
    record = registry.get_document(doc_id)
    assert record is not None and record.confidential
    assert not doc_names(app)


@pytest.mark.usefixtures("password")
def test_locking_can_delete_confidential_documents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DELETE_CONFIDENTIAL_ON_END", "true")
    get_settings.cache_clear()
    kept = upload("note.txt", b"hello")
    app = run_app()
    secret = upload_secret()
    unlock(app.run())
    lock = app.sidebar.button[-1]
    assert lock.label == "Lock and delete confidential documents"
    lock.click().run()
    assert registry.get_document(secret) is None
    assert registry.get_document(kept) is not None


@pytest.mark.usefixtures("password")
def test_confidential_documents_left_from_before_are_deleted_at_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = upload_secret()
    monkeypatch.setenv("DELETE_CONFIDENTIAL_ON_END", "true")
    get_settings.cache_clear()
    run_app()
    assert registry.get_document(secret) is None
