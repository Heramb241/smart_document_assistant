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

from core import qa, registry, vectorstore
from core.config import Settings, get_settings
from core.errors import EmbeddingMismatchError, ProviderUnavailableError
from core.ingest import process_file
from core.prompts import CUT_OFF_NOTE, NOT_FOUND, SYSTEM_PROMPT
from core.qa import ChatTurn, answer_question
from core.registry import DocumentRecord

FIXTURES = Path(__file__).parent / "fixtures"
WARRANTY = "The warranty lasts two years."


class FakeChat(BaseChatModel):
    """Replies with scripted text, records every prompt, can fail mid-stream."""

    replies: list[str]
    prompts: list[list[BaseMessage]] = []
    fail_after_words: int | None = None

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
    ],
)
def test_not_found_answers_are_recognised(answer: str, not_found: bool) -> None:
    assert qa.is_not_found(answer) is not_found
