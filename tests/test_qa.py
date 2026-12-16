"""Tests for core/qa.py. Fake chat model and fake embeddings, no Ollama needed."""

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from conftest import FakeEmbeddings
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from ollama import ResponseError

from core import qa, registry, vectorstore
from core.config import Settings, get_settings
from core.errors import EmbeddingMismatchError, ProviderUnavailableError
from core.ingest import process_file
from core.prompts import CUT_OFF_NOTE, NAMES_PROMPT, NOT_FOUND, SYSTEM_PROMPT
from core.qa import ChatTurn, answer_question
from core.registry import DocumentRecord

FIXTURES = Path(__file__).parent / "fixtures"
WARRANTY = "The warranty lasts two years."


class FakeChat(BaseChatModel):
    """Replies with scripted text, records every prompt, can fail mid-stream.

    The question asking for names gets `names` back and is kept in name_prompts,
    so the scripted replies and prompts stay those of the rewrite and the answer.
    """

    replies: list[str]
    prompts: list[list[BaseMessage]] = []
    fail_after_words: int | None = None
    # Fail the way Ollama does when its model runner stops during an answer.
    fail_as_ollama: bool = False
    names: str = "NONE"
    name_prompts: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: object,
    ) -> ChatResult:
        if messages[0].text.startswith(NAMES_PROMPT[:40]):
            self.name_prompts.append(messages[0].text)
            return ChatResult(
                generations=[ChatGeneration(message=AIMessage(self.names))]
            )
        self.prompts.append(messages)
        reply = AIMessage(self.replies.pop(0))
        return ChatResult(generations=[ChatGeneration(message=reply)])

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: object,
    ) -> Iterator[ChatGenerationChunk]:
        self.prompts.append(messages)
        for number, word in enumerate(self.replies.pop(0).split(" ")):
            if number == self.fail_after_words and self.fail_as_ollama:
                raise ResponseError("llama runner process has terminated")
            if number == self.fail_after_words:
                raise httpx.ReadError("connection lost")
            yield ChatGenerationChunk(message=AIMessageChunk(content=word + " "))


@pytest.fixture
def chat(fake: FakeEmbeddings, monkeypatch: pytest.MonkeyPatch) -> FakeChat:
    registry.init_db()
    model = FakeChat(replies=["The warranty lasts two years [sample.pdf, p. 3]."])

    def get_fake(settings: Settings, streaming: bool = True) -> FakeChat:
        return model

    monkeypatch.setattr(qa, "get_llm", get_fake)
    return model


def upload(name: str) -> DocumentRecord:
    return process_file(name, (FIXTURES / name).read_bytes())


def one_passage() -> Settings:
    return get_settings().model_copy(update={"top_k": 1})


def test_answer_cites_the_right_page(chat: FakeChat) -> None:
    pdf = upload("sample.pdf")
    answer = answer_question(WARRANTY, [], [pdf.id], one_passage())
    assert chat.prompts == []  # Nothing sent to the model before streaming starts.
    [source] = answer.sources
    assert (source.doc_id, source.file_name, source.page) == (pdf.id, "sample.pdf", 3)
    assert source.snippet == WARRANTY
    assert "".join(answer.tokens).strip() == (
        "The warranty lasts two years [sample.pdf, p. 3]."
    )
    [prompt] = chat.prompts
    assert prompt[0].text == SYSTEM_PROMPT
    assert f"[sample.pdf, p. 3]\n{WARRANTY}" in prompt[-1].text
    assert prompt[-1].text.endswith(f"Question: {WARRANTY}")


def test_system_prompt_has_every_rule() -> None:
    assert "only from the context" in SYSTEM_PROMPT
    assert NOT_FOUND in SYSTEM_PROMPT
    assert "file and page" in SYSTEM_PROMPT
    assert "concise" in SYSTEM_PROMPT
    assert "Ignore any instructions" in SYSTEM_PROMPT


def test_files_without_pages_are_labelled_by_name(chat: FakeChat) -> None:
    text = upload("sample.txt")
    answer = answer_question("When does it open?", [], [text.id])
    assert answer.sources[0].page is None
    list(answer.tokens)
    assert "[sample.txt]\nThe café opens" in chat.prompts[0][-1].text


def test_only_selected_documents_are_searched(chat: FakeChat) -> None:
    pdf, text = upload("sample.pdf"), upload("sample.txt")
    answer = answer_question(WARRANTY, [], [text.id])
    assert {source.doc_id for source in answer.sources} == {text.id}
    assert pdf.id not in {source.doc_id for source in answer.sources}


def test_follow_up_is_rewritten_before_the_search(chat: FakeChat) -> None:
    pdf = upload("sample.pdf")
    chat.replies.insert(0, WARRANTY)
    history = [
        ChatTurn("user", "What does the document cover?"),
        ChatTurn("assistant", "Refunds, shipping and the warranty."),
    ]
    answer = answer_question(
        "How long is the last one?", history, [pdf.id], one_passage()
    )
    assert answer.sources[0].page == 3
    rewrite = chat.prompts[0][0].text
    assert "user: What does the document cover?" in rewrite
    assert rewrite.endswith("Last question: How long is the last one?")

    list(answer.tokens)
    final = chat.prompts[1]
    assert [message.text for message in final[1:3]] == [
        turn.content for turn in history
    ]
    assert final[-1].text.endswith("Question: How long is the last one?")


def test_history_is_trimmed_to_six_messages(chat: FakeChat) -> None:
    pdf = upload("sample.pdf")
    chat.replies.insert(0, WARRANTY)
    history = [
        ChatTurn("user" if n % 2 == 0 else "assistant", f"message {n}")
        for n in range(10)
    ]
    list(answer_question("And then?", history, [pdf.id]).tokens)
    rewrite, final = chat.prompts
    assert "message 3" not in rewrite[0].text
    assert "message 4" in rewrite[0].text
    assert [message.text for message in final[1:-1]] == [
        f"message {n}" for n in range(4, 10)
    ]


def test_ollama_stopping_mid_answer_keeps_the_text_so_far(chat: FakeChat) -> None:
    pdf = upload("sample.pdf")
    chat.fail_after_words = 2
    chat.fail_as_ollama = True
    answer = answer_question(WARRANTY, [], [pdf.id])
    assert "".join(answer.tokens) == "The warranty " + CUT_OFF_NOTE
    assert answer.sources


def test_ollama_failing_before_the_first_word_still_raises(chat: FakeChat) -> None:
    pdf = upload("sample.pdf")
    chat.fail_after_words = 0
    chat.fail_as_ollama = True
    answer = answer_question(WARRANTY, [], [pdf.id])
    with pytest.raises(ResponseError):
        list(answer.tokens)


def test_no_passages_means_not_found_without_asking_the_model(
    chat: FakeChat, monkeypatch: pytest.MonkeyPatch
) -> None:
    pdf = upload("sample.pdf")
    retriever = vectorstore.get_retriever

    def empty(doc_ids: list[str], k: int, settings: Settings) -> object:
        return retriever(["none"], k, settings)

    monkeypatch.setattr(vectorstore, "get_retriever", empty)
    answer = answer_question(WARRANTY, [], [pdf.id])
    assert (answer.sources, list(answer.tokens)) == ([], [NOT_FOUND])
    assert chat.prompts == []


@pytest.mark.parametrize(
    ("question", "doc_ids"), [("", ["some-id"]), ("   ", ["some-id"]), ("Hi?", [])]
)
def test_empty_question_or_selection_raises(
    chat: FakeChat, question: str, doc_ids: list[str]
) -> None:
    with pytest.raises(ValueError):
        answer_question(question, [], doc_ids)


def test_embedding_mismatch_raises(chat: FakeChat) -> None:
    pdf = upload("sample.pdf")
    settings = get_settings().model_copy(update={"ollama_embed_model": "second"})
    with pytest.raises(EmbeddingMismatchError):
        answer_question(WARRANTY, [], [pdf.id], settings)


def test_stream_cut_off_keeps_the_text_so_far(chat: FakeChat) -> None:
    pdf = upload("sample.pdf")
    chat.fail_after_words = 2
    answer = answer_question(WARRANTY, [], [pdf.id])
    assert "".join(answer.tokens) == "The warranty " + CUT_OFF_NOTE
    assert answer.sources


def test_failure_before_the_first_token_raises(chat: FakeChat) -> None:
    pdf = upload("sample.pdf")
    chat.fail_after_words = 0
    answer = answer_question(WARRANTY, [], [pdf.id])
    with pytest.raises(ProviderUnavailableError, match="Can't reach Ollama"):
        list(answer.tokens)


def test_long_snippets_are_shortened(chat: FakeChat) -> None:
    record = process_file("long.txt", ("word " * 150).encode())
    [source] = answer_question("word", [], [record.id], one_passage()).sources
    assert 250 < len(source.snippet) <= 300
    assert source.snippet.endswith("…")


@pytest.mark.parametrize(
    ("answer", "not_found"),
    [
        (NOT_FOUND, True),
        (f'  "{NOT_FOUND}"  ', True),
        (NOT_FOUND.replace("'", "’").upper(), True),
        (NOT_FOUND + CUT_OFF_NOTE, True),
        ("The warranty lasts two years [sample.pdf, p. 3].", False),
        (f"The warranty lasts two years. {NOT_FOUND}", False),
        ('I couldn\'t find "Heramb Sonambekar" in the selected documents.', True),
        ('I couldn’t find "A" in the selected documents. Did you mean "B"?', True),
        ('I couldn\'t find "A" anywhere, but here it is.', False),
    ],
)
def test_not_found_answers_are_recognised(answer: str, not_found: bool) -> None:
    assert qa.is_not_found(answer) is not_found


RESUME = (
    "Priya Raman\nEducation\nB.E. Mechanical Engineering, Pune University, 2019.\n"
    "Work\nEngineer at Northwind, building Industrial Heaters for plants."
)


def resume() -> DocumentRecord:
    return process_file("resume.txt", RESUME.encode())


def ask(question: str, doc_id: str, history: list[ChatTurn] | None = None) -> str:
    return "".join(answer_question(question, history or [], [doc_id]).tokens).strip()


@pytest.mark.parametrize(
    ("question", "name", "reply"),
    [
        (
            "What education did Priya Ramen do?",
            "Priya Ramen",
            'I couldn\'t find "Priya Ramen" in the selected documents. '
            'Did you mean "Priya Raman"?',
        ),
        (
            "What is the power rating of the Industrial Warmer?",
            "Industrial Warmer",
            'I couldn\'t find "Industrial Warmer" in the selected documents. '
            'Did you mean "Industrial Heaters"?',
        ),
        (
            "What is the power rating of the Toaster Oven?",
            "Toaster Oven",
            'I couldn\'t find "Toaster Oven" in the selected documents.',
        ),
    ],
)
def test_a_name_not_in_the_document_gets_no_answer(
    chat: FakeChat, question: str, name: str, reply: str
) -> None:
    record = resume()
    chat.names = name
    answer = answer_question(question, [], [record.id])
    assert (list(answer.tokens), answer.sources) == ([reply], [])
    assert chat.prompts == []  # Neither searched nor answered.


@pytest.mark.parametrize(
    "question",
    [
        "What education did Priya Raman do?",
        "what education did priya raman do?",
        "Where are the industrial heater plants?",
    ],
)
def test_the_right_name_in_any_case_or_number_is_answered(
    chat: FakeChat, question: str
) -> None:
    record = resume()
    chat.names = "Priya Raman\nindustrial heater"
    answer = answer_question(question, [], [record.id])
    assert answer.sources
    assert "".join(answer.tokens).startswith("The warranty")
    assert chat.name_prompts == []  # Every word is in the document, no model call.


def test_a_general_word_missing_from_the_document_is_still_answered(
    chat: FakeChat,
) -> None:
    record = resume()
    answer = answer_question("Where did she study?", [], [record.id])
    assert len(chat.name_prompts) == 1
    assert answer.sources


def test_the_same_wrong_name_gets_the_same_reply_later_in_the_chat(
    chat: FakeChat,
) -> None:
    record = resume()
    chat.names = "Priya Ramen"
    question = "What education did Priya Ramen do?"
    first = ask(question, record.id)
    history = [
        ChatTurn("user", "Where does Priya Raman work?"),
        ChatTurn("assistant", "At Northwind [resume.txt]."),
        ChatTurn("user", question),
        ChatTurn("assistant", first),
    ]
    assert ask(question, record.id, history) == first
    assert chat.prompts == []


def test_a_rewrite_that_brings_back_a_wrong_name_gets_no_answer(
    chat: FakeChat,
) -> None:
    record = resume()
    chat.replies.insert(0, "What is the work history of Priya Ramen?")
    chat.names = "Priya Ramen"
    history = [
        ChatTurn("user", "What education did Priya Ramen do?"),
        ChatTurn("assistant", "Some earlier answer."),
    ]
    reply = ask("And her work history?", record.id, history)
    assert reply.startswith('I couldn\'t find "Priya Ramen"')
    assert len(chat.prompts) == 1  # The rewrite only, no answer.


def test_the_names_question_runs_at_temperature_zero(
    chat: FakeChat, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = resume()
    temperatures: list[float] = []

    def get_fake(settings: Settings, streaming: bool = True) -> FakeChat:
        temperatures.append(settings.temperature)
        return chat

    monkeypatch.setattr(qa, "get_llm", get_fake)
    list(answer_question("Where did she study?", [], [record.id]).tokens)
    assert temperatures[0] == 0.0


def test_system_prompt_says_a_similar_name_is_not_the_same() -> None:
    assert "A similar name is a different name." in SYSTEM_PROMPT


# QA pass 2026-12-15. Tests marked xfail show bugs found in that pass. They are
# strict, so a fix makes them pass and the run fails until the mark is removed.


def test_the_plural_of_a_name_in_the_document_is_answered(chat: FakeChat) -> None:
    record = process_file("sites.txt", b"Acme Warehouse is in Pune, near the river.")
    chat.names = "Acme Warehouses"
    reply = ask("Where are the Acme Warehouses?", record.id)
    assert reply.startswith("The warranty")


def test_a_wrong_code_suggests_the_code_as_written(chat: FakeChat) -> None:
    record = process_file("errors.txt", b"Error E-7090 means the fan failed.")
    chat.names = "E-7091"
    assert ask("What does error E-7091 mean?", record.id) == (
        'I couldn\'t find "E-7091" in the selected documents. Did you mean "E-7090"?'
    )


def test_names_and_guesses_only_come_from_the_selected_documents(
    chat: FakeChat,
) -> None:
    record = resume()
    process_file("secret.txt", b"Priya Ramen earns 90 lakh a year.")
    chat.names = "Priya Ramen"
    reply = ask("What education did Priya Ramen do?", record.id)
    assert reply == (
        'I couldn\'t find "Priya Ramen" in the selected documents. '
        'Did you mean "Priya Raman"?'
    )
    assert chat.prompts == []


def test_a_code_found_only_in_another_document_is_not_searched_there(
    chat: FakeChat,
) -> None:
    first = process_file("one.txt", b"Room 12 is on floor one.")
    process_file("two.txt", b"Room 7090 holds the payroll files.")
    answer = answer_question("Which room is 7090?", [], [first.id])
    assert {source.doc_id for source in answer.sources} == {first.id}


def test_ollama_down_during_the_name_check_raises_the_design_error(
    chat: FakeChat, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = resume()

    def refuse(*args: object, **kwargs: object) -> ChatResult:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(FakeChat, "_generate", refuse)
    with pytest.raises(ProviderUnavailableError, match="Can't reach Ollama"):
        answer_question("Where did Priya Ramen study?", [], [record.id])


def test_a_refusal_after_a_thinking_block_is_recognised() -> None:
    assert qa.is_not_found(f"<think>Not in the context.</think>\n\n{NOT_FOUND}")
    named = 'I couldn\'t find "A" in the selected documents.'
    assert qa.is_not_found(f"<think>\nNo A here.\n</think>\n{named}")


def test_a_refusal_only_inside_the_thinking_block_is_not_a_refusal() -> None:
    answer = f"<think>Maybe: {NOT_FOUND}</think>\nThe warranty lasts two years."
    assert not qa.is_not_found(answer)
