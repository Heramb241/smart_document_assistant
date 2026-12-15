"""Answer-quality eval against your local Ollama (PRD section 13).

Usage: python -m scripts.run_eval

Indexes tests/fixtures/eval_handbook.pdf into a temporary data folder, asks every
question in tests/eval_questions.json and prints one line per question with a score.
Your own documents and index are not touched. Uses the models in your .env.
"""

import json
import os
import re
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict, cast

from core import ingest, qa, registry
from core.config import get_settings
from core.errors import ProviderUnavailableError
from core.prompts import NOT_FOUND

ROOT = Path(__file__).parent.parent
QUESTIONS = ROOT / "tests" / "eval_questions.json"
TARGET = 0.9


class Case(TypedDict):
    """An answerable question, the page that answers it and the facts to expect."""

    question: str
    page: int
    expect: list[str]


class EvalSet(TypedDict):
    """The contents of tests/eval_questions.json."""

    document: str
    answerable: list[Case]
    not_in_document: list[str]


@dataclass
class Result:
    """One question's outcome."""

    question: str
    passed: bool
    answer: str
    first_token_s: float


def is_correct(answer: str, page: int, expect: list[str]) -> bool:
    """True if the answer cites the page and holds every expected fact.

    Each entry of expect lists alternatives split by "|", matched ignoring case.
    """
    text = answer.lower()
    cites_page = re.search(rf"p\.\s*{page}\b", text) is not None
    has_facts = all(
        any(option.lower() in text for option in entry.split("|")) for entry in expect
    )
    return cites_page and has_facts


def is_refusal(answer: str) -> bool:
    """True if the answer is a not-found reply, with any apostrophe style.

    A reply that names a missing name, like 'I couldn't find "X"', counts too.
    """

    def normal(text: str) -> str:
        return text.replace("’", "'").lower()

    return normal(NOT_FOUND) in normal(answer) or qa.is_not_found(answer)


def ask(question: str, doc_id: str) -> tuple[str, float]:
    """Return the full answer and the seconds until its first token."""
    start = time.perf_counter()
    stream = qa.answer_question(question, [], [doc_id])
    first_token_s = 0.0
    parts: list[str] = []
    for token in stream.tokens:
        if not parts:
            first_token_s = time.perf_counter() - start
        parts.append(token)
    return "".join(parts), first_token_s


def index_document(path: Path) -> tuple[str, float]:
    """Index the eval document. Return its id and the seconds it took."""
    registry.init_db()
    start = time.perf_counter()
    record = ingest.process_file(path.name, path.read_bytes())
    return record.id, time.perf_counter() - start


def run_section(title: str, results: list[Result]) -> float:
    """Print one section of the report and return its pass rate."""
    passed = sum(result.passed for result in results)
    write(f"\n{title}: {passed}/{len(results)}\n")
    for result in results:
        mark = "PASS" if result.passed else "FAIL"
        answer = " ".join(result.answer.split())
        write(f"  {mark}  {result.first_token_s:5.1f}s  {result.question}\n")
        write(f"        {answer}\n")
    return passed / len(results)


def evaluate(cases: EvalSet, doc_id: str) -> bool:
    """Ask every question, print the report, return True if both targets are met."""
    answerable = []
    for case in cases["answerable"]:
        answer, seconds = ask(case["question"], doc_id)
        passed = is_correct(answer, case["page"], case["expect"])
        answerable.append(Result(case["question"], passed, answer, seconds))
    refusals = []
    for question in cases["not_in_document"]:
        answer, seconds = ask(question, doc_id)
        refusals.append(Result(question, is_refusal(answer), answer, seconds))
    correct_rate = run_section("Answered with the right fact and page", answerable)
    refusal_rate = run_section("Refused questions not in the document", refusals)
    return correct_rate >= TARGET and refusal_rate >= TARGET


def write(text: str) -> None:
    """Write report text to stdout."""
    sys.stdout.write(text)
    sys.stdout.flush()


def load_cases() -> EvalSet:
    """Read the eval questions."""
    return cast(EvalSet, json.loads(QUESTIONS.read_text(encoding="utf-8")))


def main() -> int:
    """Run the eval in a temporary data folder. Exit 0 if both targets are met."""
    cases = load_cases()
    data_dir = tempfile.mkdtemp(prefix="sda-eval-")
    os.environ["DATA_DIR"] = data_dir
    get_settings.cache_clear()
    try:
        doc_id, index_s = index_document(ROOT / cases["document"])
        write(f"Indexed {cases['document']} in {index_s:.1f}s\n")
        met = evaluate(cases, doc_id)
    except ProviderUnavailableError as error:
        write(f"{error}\n")
        return 2
    finally:
        shutil.rmtree(data_dir, ignore_errors=True)
    write(f"\nTarget {TARGET:.0%} on both: {'met' if met else 'not met'}\n")
    return 0 if met else 1


if __name__ == "__main__":
    sys.exit(main())
