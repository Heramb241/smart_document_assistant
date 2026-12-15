"""Tests for core/terms.py. Pure text checks, no models needed."""

import pytest

from core import terms
from core.terms import MissingTerm

RESUME = [
    "Priya Raman\nEducation\nB.E. Mechanical Engineering, Pune University, 2019.",
    "Work\nEngineer at Northwind, building Industrial Heaters for plants.",
]


@pytest.mark.parametrize(
    ("word", "form"),
    [
        ("Heaters", "heater"),
        ("heater", "heater"),
        ("Batteries", "battery"),
        ("boxes", "box"),
        ("Raman's", "raman"),
        ("Raman’s", "raman"),
        ("glass", "glass"),
        ("bus", "bus"),
    ],
)
def test_normal_word_ignores_case_plurals_and_possessives(word: str, form: str) -> None:
    assert terms.normal_word(word) == form


def test_unknown_words_skips_common_words_and_known_ones() -> None:
    question = "What education did PRIYA Ramen do at the industrial heater plant?"
    assert terms.unknown_words(question, RESUME) == ["Ramen"]


def test_unknown_words_lists_each_word_once() -> None:
    assert terms.unknown_words("Ramen or Ramen?", RESUME) == ["Ramen"]


def test_parse_names_drops_bullets_quotes_none_and_made_up_names() -> None:
    reply = '<think>hmm</think>\n- "Priya Ramen"\n2. Industrial Warmer\nAcme\nNONE\n'
    question = "Did Priya Ramen buy an industrial warmer?"
    assert terms.parse_names(reply, question) == ["Priya Ramen", "Industrial Warmer"]


def test_parse_names_of_none_is_empty() -> None:
    assert terms.parse_names("NONE", "What is this?") == []


def test_find_missing_returns_the_name_with_the_missing_word() -> None:
    names = ["Priya Raman", "Industrial Warmer"]
    missing = terms.find_missing(names, ["Warmer"], RESUME)
    assert missing == MissingTerm("Industrial Warmer", ("Industrial Heaters",))


def test_find_missing_ignores_general_words_outside_names() -> None:
    assert terms.find_missing(["Priya Raman"], ["study"], RESUME) is None


@pytest.mark.parametrize(
    ("name", "guesses"),
    [
        ("Priya Ramen", ("Priya Raman",)),
        ("Ramen", ("Raman",)),
        ("House Heater", ("Industrial Heaters",)),
        ("Toaster Oven", ()),
    ],
)
def test_close_names_suggest_spellings_from_the_document(
    name: str, guesses: tuple[str, ...]
) -> None:
    assert terms.close_names(name, RESUME) == guesses


def test_close_names_returns_at_most_three() -> None:
    texts = ["Alex Smith, Alec Smith, Alex Smyth and Alix Smith met Alex Smit."]
    assert len(terms.close_names("Alex Smiths", texts)) == 3


def test_close_names_drop_weak_guesses_and_phrases_across_lines() -> None:
    texts = [
        "Welcome\nNorthwind Outdoor Gear was founded in Tromso.",
        "Outside core hours, book travel in the TripDesk portal or the HR portal.",
    ]
    assert terms.close_names("Northwind Outdoor Supplies", texts) == (
        "Northwind Outdoor Gear",
    )
    assert terms.close_names("TripDeck portal", texts) == ("TripDesk portal",)
    assert terms.close_names("Southwind", texts) == ("Northwind",)


# QA pass 2026-12-15. Tests marked xfail show bugs found in that pass. They are
# strict, so a fix makes them pass and the run fails until the mark is removed.


@pytest.mark.parametrize(
    ("plural", "singular"),
    [
        ("Warehouses", "Warehouse"),
        ("Enterprises", "Enterprise"),
        ("Courses", "Course"),
        ("Prizes", "Prize"),
        ("Movies", "Movie"),
    ],
)
@pytest.mark.xfail(
    strict=True,
    reason="Bug: words ending in -se, -ze or -ie lose the e, so the plural and "
    "the singular get different forms (FR-12a)",
)
def test_plural_of_words_ending_in_e_matches_the_singular(
    plural: str, singular: str
) -> None:
    assert terms.normal_word(plural) == terms.normal_word(singular)


@pytest.mark.parametrize(
    ("plural", "singular"),
    [("Heaters", "Heater"), ("Services", "Service"), ("Branches", "Branch")],
)
def test_plurals_that_already_match(plural: str, singular: str) -> None:
    assert terms.normal_word(plural) == terms.normal_word(singular)


@pytest.mark.xfail(
    strict=True,
    reason="Bug: Acme Warehouses in the question is called unknown when the "
    "document says Acme Warehouse (FR-12a)",
)
def test_unknown_words_accepts_the_plural_of_a_name() -> None:
    texts = ["Acme Warehouse is in Pune."]
    assert terms.unknown_words("Where is the Acme Warehouses office?", texts) == [
        "office"
    ]


@pytest.mark.parametrize(
    ("name", "texts", "guess"),
    [
        ("E-7091", ["Error E-7090 means the fan failed."], "E-7090"),
        ("Jon-Luc Picard", ["Captain Jean-Luc Picard leads."], "Jean-Luc Picard"),
    ],
)
@pytest.mark.xfail(
    strict=True,
    reason="Bug: guesses join words with spaces, so E-7090 is suggested as E 7090",
)
def test_close_names_keep_the_spelling_of_the_document(
    name: str, texts: list[str], guess: str
) -> None:
    assert terms.close_names(name, texts) == (guess,)


@pytest.mark.parametrize(
    "reply",
    ["- **Priya Ramen**", "Priya Ramen.", "1. `Priya Ramen`"],
)
@pytest.mark.xfail(
    strict=True,
    reason="Bug: a name in bold, in backticks or with a full stop is dropped, so "
    "the name check is skipped and the question is answered",
)
def test_parse_names_reads_names_with_markdown_or_a_full_stop(reply: str) -> None:
    question = "What education did Priya Ramen do?"
    assert terms.parse_names(reply, question) == ["Priya Ramen"]


def test_unknown_words_treats_question_and_document_the_same_way() -> None:
    texts = ["HERAMB’S team at Northwind builds heaters."]
    assert (
        terms.unknown_words("What do heramb's teams at NORTHWIND build?", texts) == []
    )
