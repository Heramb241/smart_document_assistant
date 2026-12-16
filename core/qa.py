"""Question answering over the selected documents."""

import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from langchain_core.documents import Document
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from ollama import ResponseError

from core import terms, vectorstore
from core.config import Settings, get_settings
from core.errors import ProviderUnavailableError
from core.prompts import (
    ANSWER_TEMPLATE,
    CUT_OFF_NOTE,
    DID_YOU_MEAN,
    NAME_NOT_FOUND,
    NAMES_PROMPT,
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
    standalone question before the search. If the question, or its rewrite, names
    something that isn't in the documents, the reply says so and suggests up to
    three close names, without searching. Raises ValueError for an empty question
    or no documents, EmbeddingMismatchError and ProviderUnavailableError.
    """
    if not question.strip():
        raise ValueError("The question is empty")
    if not doc_ids:
        raise ValueError("Select at least one document to search")
    settings = settings or get_settings()
    history = history[-HISTORY_LIMIT:]
    retriever = vectorstore.get_retriever(doc_ids, settings.top_k, settings)
    texts = vectorstore.document_texts(doc_ids)
    missing = _missing_name(question, texts, settings)
    llm = get_llm(settings)
    query = (
        question if missing else _standalone_question(question, history, llm, settings)
    )
    if not missing and query != question:
        missing = _missing_name(query, texts, settings)
    if missing:
        return AnswerStream(iter([name_not_found(missing)]), [])
    with provider_errors(settings):
        passages = retriever.invoke(query)
    logger.info("Found %d passages in %d documents", len(passages), len(doc_ids))
    sources = [_source(passage) for passage in passages]
    if not passages:
        return AnswerStream(iter([NOT_FOUND]), sources)
    messages = _answer_messages(question, history, passages)
    return AnswerStream(_stream(llm, messages, settings), sources)


def name_not_found(missing: terms.MissingTerm) -> str:
    """Return the reply for a name that isn't in the documents, with any guesses."""
    reply = NAME_NOT_FOUND.format(name=missing.term)
    if not missing.guesses:
        return reply
    quoted = [f'"{guess}"' for guess in missing.guesses]
    guesses = (
        quoted[0] if len(quoted) == 1 else f"{', '.join(quoted[:-1])} or {quoted[-1]}"
    )
    return reply + DID_YOU_MEAN.format(guesses=guesses)


def is_not_found(answer: str) -> bool:
    """Return True if the answer is a not-found reply, plain or naming a name.

    Ignores case, surrounding quotes, the apostrophe style the model used and a
    <think> block in front, which Ollama before 0.9 put in the answer text.
    """

    def normal(text: str) -> str:
        text = terms.THINK_BLOCK.sub("", text)
        return text.replace("\u2019", "'").strip().strip("\"'").lower()

    text = normal(answer)
    named = re.match(r'i couldn\'t find ".+?" in the selected documents\.', text)
    return text.startswith(normal(NOT_FOUND)) or named is not None


def _missing_name(
    question: str, texts: list[str], settings: Settings
) -> terms.MissingTerm | None:
    """Return a name from the question that isn't in the texts, or None.

    The model is asked for the names only when some word of the question is
    missing from the texts. It runs at temperature 0, so the same question gets
    the same result every time in a chat.
    """
    unknown = terms.unknown_words(question, texts)
    if not unknown:
        return None
    exact = settings.model_copy(update={"temperature": 0.0})
    with provider_errors(settings):
        reply = get_llm(exact, streaming=False).invoke(
            NAMES_PROMPT.format(question=question)
        )
    names = terms.parse_names(reply.text, question)
    return terms.find_missing(names, unknown, texts)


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
    # Ollama reports a crash during the answer, such as a model runner that stops,
    # as a ResponseError that provider_errors passes on unchanged.
    except (ProviderUnavailableError, ResponseError) as error:
        if not started:
            raise
        cause = error.__cause__ or error
        logger.warning("Answer stream stopped: %s", type(cause).__name__)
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
