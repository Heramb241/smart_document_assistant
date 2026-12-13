"""Question answering over the selected documents."""

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from langchain_core.documents import Document
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from core import vectorstore
from core.config import Settings, get_settings
from core.errors import ProviderUnavailableError
from core.prompts import (
    ANSWER_TEMPLATE,
    CUT_OFF_NOTE,
    NOT_FOUND,
    REWRITE_PROMPT,
    SYSTEM_PROMPT,
)
from core.providers import get_llm, provider_errors

logger = logging.getLogger(__name__)

HISTORY_LIMIT = 6
SNIPPET_CHARS = 300


@dataclass(frozen=True)
class ChatTurn:
    """One message of the conversation."""

    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class Source:
    """A passage the answer was based on."""

    doc_id: str
    file_name: str
    page: int | None
    snippet: str


@dataclass
class AnswerStream:
    """The answer as a token stream, with its sources ready before the first token."""

    tokens: Iterator[str]
    sources: list[Source]


def answer_question(
    question: str,
    history: list[ChatTurn],
    doc_ids: list[str],
    settings: Settings | None = None,
) -> AnswerStream:
    """Find the passages that answer the question and stream an answer from them.

    Only the last 6 messages of history are used. A follow-up is rewritten into a
    standalone question before the search. Raises ValueError for an empty question
    or no documents, EmbeddingMismatchError and ProviderUnavailableError.
    """
    if not question.strip():
        raise ValueError("The question is empty")
    if not doc_ids:
        raise ValueError("Select at least one document to search")
    settings = settings or get_settings()
    history = history[-HISTORY_LIMIT:]
    llm = get_llm(settings)
    query = _standalone_question(question, history, llm, settings)
    retriever = vectorstore.get_retriever(doc_ids, settings.top_k, settings)
    with provider_errors(settings):
        passages = retriever.invoke(query)
    logger.info("Found %d passages in %d documents", len(passages), len(doc_ids))
    sources = [_source(passage) for passage in passages]
    if not passages:
        return AnswerStream(iter([NOT_FOUND]), sources)
    messages = _answer_messages(question, history, passages)
    return AnswerStream(_stream(llm, messages, settings), sources)


def is_not_found(answer: str) -> bool:
    """Return True if the answer is the not-found reply.

    Ignores case, surrounding quotes and the apostrophe style the model used.
    """

    def normal(text: str) -> str:
        return text.replace("\u2019", "'").strip().strip("\"'").lower()

    return normal(answer).startswith(normal(NOT_FOUND))


def _standalone_question(
    question: str, history: list[ChatTurn], llm: BaseChatModel, settings: Settings
) -> str:
    if not history:
        return question
    prompt = REWRITE_PROMPT.format(
        history="\n".join(f"{turn.role}: {turn.content}" for turn in history),
        question=question,
    )
    with provider_errors(settings):
        rewritten = llm.invoke(prompt).text.strip()
    return rewritten or question


def _answer_messages(
    question: str, history: list[ChatTurn], passages: list[Document]
) -> list[BaseMessage]:
    context = "\n\n".join(
        f"[{_label(passage)}]\n{passage.page_content}" for passage in passages
    )
    messages: list[BaseMessage] = [SystemMessage(SYSTEM_PROMPT)]
    for turn in history:
        message = HumanMessage if turn.role == "user" else AIMessage
        messages.append(message(turn.content))
    messages.append(
        HumanMessage(ANSWER_TEMPLATE.format(context=context, question=question))
    )
    return messages


def _stream(
    llm: BaseChatModel, messages: list[BaseMessage], settings: Settings
) -> Iterator[str]:
    """Yield answer tokens. If Ollama drops out midway, keep what came and say so."""
    started = False
    try:
        with provider_errors(settings):
            for chunk in llm.stream(messages):
                if chunk.text:
                    started = True
                    yield chunk.text
    except ProviderUnavailableError as error:
        if not started:
            raise
        logger.warning("Answer stream stopped: %s", type(error.__cause__).__name__)
        yield CUT_OFF_NOTE


def _source(passage: Document) -> Source:
    snippet = " ".join(passage.page_content.split())
    if len(snippet) > SNIPPET_CHARS:
        snippet = snippet[: SNIPPET_CHARS - 1].rstrip() + "…"
    return Source(
        doc_id=passage.metadata["doc_id"],
        file_name=passage.metadata["source"],
        page=passage.metadata.get("page"),
        snippet=snippet,
    )


def _label(passage: Document) -> str:
    page = passage.metadata.get("page")
    name = passage.metadata["source"]
    return f"{name}, p. {page}" if page is not None else name
