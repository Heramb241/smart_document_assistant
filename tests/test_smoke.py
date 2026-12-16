"""Smoke tests: the app renders, and core stays free of Streamlit."""

import subprocess
import sys
import time
from pathlib import Path

import pytest
import streamlit as st
from conftest import FakeEmbeddings
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Checkbox

from core import ingest, providers, qa, registry, vectorstore
from core.config import Settings, get_settings
from core.errors import NoTextError, ProviderUnavailableError
from core.ingest import process_file
from core.prompts import NAMES_PROMPT, REWRITE_PROMPT
from core.qa import AnswerStream, ChatTurn, Source
from ui.components import _escape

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
def test_unlocking_again_ticks_confidential_documents_again() -> None:
    upload("note.txt", b"hello")
    upload_secret()
    app = unlock(run_app())
    [lock] = [b for b in app.sidebar.button if b.label.startswith("Lock")]
    lock.click().run()
    unlock(app)
    assert {box.label: box.value for box in doc_boxes(app)} == {
        "note.txt": True,
        "secret.txt": True,
    }


@pytest.mark.usefixtures("password")
def test_unlocking_after_idle_lock_ticks_confidential_documents(
    clock: FakeClock,
) -> None:
    upload("note.txt", b"hello")
    upload_secret()
    app = unlock(run_app())
    clock.now += 15 * 60 + 1
    app.run()
    unlock(app)
    assert {box.label: box.value for box in doc_boxes(app)} == {
        "note.txt": True,
        "secret.txt": True,
    }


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


# QA pass 2026-12-15. Tests marked xfail show bugs found in that pass. They are
# strict, so a fix makes them pass and the run fails until the mark is removed.


def all_parts_gone(doc_id: str, path: Path) -> bool:
    """True if the document has no row, no vectors and no stored file."""
    chunk_ids = {f"{doc_id}-0"}
    index = vectorstore.load_index()
    in_index = index is not None and bool(index.ids() & chunk_ids)
    return registry.get_document(doc_id) is None and not in_index and not path.exists()


@pytest.mark.usefixtures("password")
def test_a_new_tab_does_not_reset_the_wrong_password_count() -> None:
    upload_secret()
    first = run_app()
    for _ in range(5):
        unlock(first, "wrong")
    second = unlock(run_app())  # Another browser session, right password.
    assert second.sidebar.error[0].value == (
        "Too many wrong passwords. Try again in 15 minutes."
    )
    assert not doc_names(second)


@pytest.mark.usefixtures("password")
def test_a_library_of_only_locked_documents_shows_the_empty_state(
    answers: FakeAnswers,
) -> None:
    upload_secret()
    app = run_app()
    assert app.info[0].value == (
        "Upload a document in the sidebar to start asking questions."
    )
    assert not app.chat_input
    assert not doc_boxes(app)


@pytest.mark.usefixtures("password")
def test_a_locked_document_offers_no_way_to_remove_its_tag() -> None:
    upload("note.txt", b"hello")
    secret = upload_secret()
    app = run_app()
    keys = {str(toggle.key) for toggle in app.sidebar.toggle}
    assert f"confidential-{secret}" not in keys
    assert f"delete-{secret}" not in {str(button.key) for button in app.sidebar.button}


@pytest.mark.usefixtures("password")
def test_idle_lock_clears_the_chat_and_stops_searching_the_secret(
    answers: FakeAnswers, clock: FakeClock
) -> None:
    upload("note.txt", b"hello")
    secret = upload_secret()
    app = unlock(run_app())
    app.chat_input[0].set_value("What is secret?").run()
    assert secret in answers.calls[0][2]
    assert app.chat_message

    clock.now += 15 * 60 + 1
    app.run()
    assert not app.chat_message
    app.chat_input[0].set_value("And now?").run()
    assert secret not in answers.calls[1][2]


@pytest.mark.usefixtures("password")
def test_idle_lock_can_delete_every_part_of_confidential_documents(
    monkeypatch: pytest.MonkeyPatch, clock: FakeClock
) -> None:
    monkeypatch.setenv("DELETE_CONFIDENTIAL_ON_END", "true")
    get_settings.cache_clear()
    kept = upload("note.txt", b"hello")
    app = run_app()  # Startup deletes leftovers, so the secret comes after it.
    secret = upload_secret("later.txt", b"later secret")
    record = registry.get_document(secret)
    assert record is not None
    path = ingest.upload_path(record)
    unlock(app.run())
    assert doc_names(app) == {"note.txt", "later.txt"}

    clock.now += 15 * 60 + 1
    app.run()
    assert all_parts_gone(secret, path)
    assert registry.get_document(kept) is not None
    assert doc_names(app) == {"note.txt"}


@pytest.mark.usefixtures("password")
def test_deleting_an_unlocked_confidential_document_removes_every_part() -> None:
    secret = upload_secret()
    record = registry.get_document(secret)
    assert record is not None
    path = ingest.upload_path(record)
    app = unlock(run_app())
    app.sidebar.button(key=f"delete-{secret}").click().run()
    app.sidebar.button(key=f"confirm-{secret}").click().run()
    assert not app.exception
    assert all_parts_gone(secret, path)


def failing_upload_script() -> None:
    from core import registry
    from ui import state
    from ui.components import _process_upload

    registry.init_db()
    state.init_state()
    _process_upload("note.txt", b"hello")


def test_ollama_failing_during_upload_shows_the_copy_and_a_failed_row(
    fake: FakeEmbeddings,
) -> None:
    fake.fail_after = 0
    app = AppTest.from_function(failing_upload_script, default_timeout=30).run()
    assert not app.exception
    assert app.status[0].label == "note.txt failed"
    message = "Ollama took too long to answer. Try again or use a smaller model."
    assert app.error[0].value == message
    library = run_app()
    assert library.sidebar.caption[0].value == f"Failed: {message}"
    assert not doc_boxes(library)


def duplicate_upload_script() -> None:
    from ui import state
    from ui.components import _process_upload

    state.init_state()
    _process_upload("copy.txt", b"top secret")


@pytest.mark.usefixtures("password")
def test_a_copy_of_a_locked_document_does_not_reveal_it() -> None:
    upload_secret()
    app = AppTest.from_function(duplicate_upload_script, default_timeout=30).run()
    assert app.status[0].label == "copy.txt is ready"


def unlocked_duplicate_upload_script() -> None:
    from ui import state
    from ui.components import _process_upload

    state.init_state()
    state.set_unlocked(True)
    _process_upload("copy.txt", b"top secret")


@pytest.mark.usefixtures("password")
def test_a_copy_of_an_unlocked_document_says_it_is_already_indexed() -> None:
    upload_secret()
    app = AppTest.from_function(
        unlocked_duplicate_upload_script, default_timeout=30
    ).run()
    assert app.status[0].label == "copy.txt is already indexed"


# QA pass 2, 2026-12-15.


class ScriptedChat(BaseChatModel):
    """Answers like Ollama would, chosen by the kind of prompt it gets."""

    names: str = "NONE"
    answer: str = ""

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: object,
    ) -> ChatResult:
        prompt = messages[-1].text
        if prompt.startswith(NAMES_PROMPT[:40]):
            text = self.names
        elif prompt.startswith(REWRITE_PROMPT[:40]):
            text = prompt.rsplit("Last question:", 1)[-1].strip()
        else:
            text = self.answer
        return ChatResult(generations=[ChatGeneration(message=AIMessage(text))])


@pytest.fixture
def scripted(monkeypatch: pytest.MonkeyPatch) -> ScriptedChat:
    """Run the real qa module with a scripted chat model instead of Ollama."""
    model = ScriptedChat()

    def get_llm(settings: Settings, streaming: bool = True) -> ScriptedChat:
        return model

    monkeypatch.setattr(qa, "get_llm", get_llm)
    return model


def test_journey_two_documents_answer_name_check_and_not_found(
    scripted: ScriptedChat,
) -> None:
    upload("warranty.txt", b"The warranty for the Industrial Heaters lasts two years.")
    upload("people.txt", b"Priya Raman leads the support team in Pune.")
    app = run_app()

    scripted.answer = "The warranty lasts two years [warranty.txt]."
    app.chat_input[0].set_value("How long does the heater warranty last?").run()
    assert not app.exception and not app.error
    answer = app.chat_message[1]
    assert answer.markdown[0].value.startswith("The warranty lasts two years")
    sources = answer.expander[0]
    assert sources.label.startswith("Sources (")
    assert r"**warranty\.txt**" in [item.value for item in sources.markdown]

    scripted.names = "Priya Ramen"
    app.chat_input[0].set_value("Which team does Priya Ramen lead?").run()
    reply = app.chat_message[3]
    assert reply.markdown[0].value == (
        'I couldn\'t find "Priya Ramen" in the selected documents. '
        'Did you mean "Priya Raman"?'
    )
    assert not reply.expander  # No sources under a not-found reply.


# QA pass 3, 2026-12-16. Tests marked xfail show bugs found in that pass. They are
# strict, so a fix makes them pass and the run fails until the mark is removed.


def test_a_temperature_above_one_from_env_still_shows_the_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEMPERATURE", "1.5")
    get_settings.cache_clear()
    app = run_app()
    [temperature] = [s for s in app.sidebar.slider if s.label == "Temperature"]
    assert temperature.value == 1.5
    assert app.session_state["settings_override"] is None


@pytest.mark.xfail(
    strict=True,
    reason="Tagging a document confidential while locked hides it from the library "
    "but leaves answers and sources quoting it in the chat",
)
@pytest.mark.usefixtures("password")
def test_tagging_a_document_while_locked_clears_answers_that_quote_it(
    answers: FakeAnswers,
) -> None:
    upload("other.txt", b"other")
    doc_id = upload("note.txt", b"hello")
    app = run_app()
    app.chat_input[0].set_value("What is in the note?").run()
    assert doc_id in answers.calls[0][2]

    app.sidebar.toggle(key=f"confidential-{doc_id}").set_value(True).run()
    assert doc_names(app) == {"other.txt"}
    assert not app.chat_message


@pytest.mark.xfail(
    strict=True,
    reason="Tagging a document while locked keeps its answers in the history that "
    "is sent with the next question",
)
@pytest.mark.usefixtures("password")
def test_tagging_a_document_while_locked_drops_it_from_the_history(
    answers: FakeAnswers,
) -> None:
    upload("other.txt", b"other")
    doc_id = upload("note.txt", b"hello")
    app = run_app()
    app.chat_input[0].set_value("What is in the note?").run()
    app.sidebar.toggle(key=f"confidential-{doc_id}").set_value(True).run()
    app.chat_input[0].set_value("And the other one?").run()
    assert answers.calls[1][1] == 0


@pytest.mark.xfail(
    strict=True,
    reason="A question of only spaces shows an empty bubble and 'Something went "
    "wrong', and logs a traceback",
)
def test_a_question_of_only_spaces_is_ignored() -> None:
    upload("note.txt", b"hello")
    app = run_app()
    app.chat_input[0].set_value("   ").run()
    assert not app.chat_message
    assert not app.error


@pytest.mark.xfail(
    strict=True, reason='The library says "1 chunks" for a document with one chunk'
)
def test_one_chunk_reads_naturally() -> None:
    upload("note.txt", b"hello")
    app = run_app()
    details = [caption.value for caption in app.sidebar.caption]
    assert details[0].startswith("1 chunk · ")


@pytest.mark.xfail(
    strict=True,
    reason="File names are drawn as markdown, so __draft__ shows bold and [v2](x) "
    "becomes a link",
)
def test_file_names_are_shown_as_written() -> None:
    name = "Price __draft__ [v2](x).txt"
    upload(name, b"The price went up.")
    app = run_app()
    [box] = doc_boxes(app)
    assert box.label == _escape(name)
