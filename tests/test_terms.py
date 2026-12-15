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
