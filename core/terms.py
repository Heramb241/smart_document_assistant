"""Names in a question, checked word by word against the text of the documents.

Meaning-based search treats "Sonambekar" and "Somthankar" as close enough, so a
question about the wrong name can still get an answer. This module finds the words
of a question that never appear in the documents, and suggests close names instead.
"""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher, get_close_matches

# Letters and digits, with apostrophes inside a word ("doctor's").
WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")

# How alike a guess must be, from 0 to 1. "Somthankar" vs "Sonambekar" is 0.6.
GUESS_CUTOFF = 0.6
MAX_GUESSES = 3
# A second or third guess must be almost as alike as the best one, so a weak
# match like "Outside" for "Southwind" isn't shown next to "Northwind".
GUESS_MARGIN = 0.1

# The reasoning an older Ollama puts in front of a thinking model's reply.
THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL)
# Bullets and numbering at the start of a line of the model's reply.
LIST_MARKER = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s*")
# Quotes and markdown around a name, and punctuation after it: "**Priya Ramen.**"
NAME_WRAPPING = re.compile(r"^[\s*_`\"'“”]+|[\s*_`\"'“”.,;:!?]+$")

# Words that say nothing about which name or thing the question is about.
STOP_WORDS = frozenset(
    """a about above after again all also am an and any are as at be been before
    being below between both but by can could did do does doing done down during
    each few for from had has have having he her here hers him his how i if in into
    is it its just me more most my no nor not now of off on once only or other our
    out over own same she should so some such than that the their them then there
    these they this those through to too under until up very was we were what when
    where which while who whom why will with would you your
    tell show give find list explain describe know say said get got please
    document documents file files page pages""".split()
)


@dataclass(frozen=True)
class MissingTerm:
    """A name from the question that is not in the documents."""

    term: str
    guesses: tuple[str, ...]


def normal_word(word: str) -> str:
    """Return the form used to compare words: lower case, no plural or possessive.

    "Heaters" and "heater" give the same form, and so do "Heramb's" and "heramb".
    """
    word = word.lower().replace("’", "'")
    word = word.removesuffix("'s").removesuffix("'")
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("ses", "xes", "zes", "ches", "shes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def unknown_words(question: str, texts: list[str]) -> list[str]:
    """Return the words of the question that appear nowhere in the texts.

    Letter case, plurals and common words such as "what" or "the" are ignored.
    """
    known = {
        form for text in texts for word in WORD.findall(text) for form in _forms(word)
    }
    unknown: list[str] = []
    for word in WORD.findall(question):
        common = normal_word(word) in STOP_WORDS
        if known.isdisjoint(_forms(word)) and not common and word not in unknown:
            unknown.append(word)
    return unknown


def _forms(word: str) -> set[str]:
    """Return the forms a word could have in the singular.

    normal_word can't tell "boxes" (box) from "warehouses" (warehouse) or
    "batteries" (battery) from "movies" (movie), so the plural with only the "s"
    dropped counts too.
    """
    forms = {normal_word(word)}
    word = word.lower().replace("’", "'").removesuffix("'s").removesuffix("'")
    if len(word) > 3 and word.endswith("es"):
        forms.add(word[:-1])
    return forms


def parse_names(reply: str, question: str) -> list[str]:
    """Return the names from the model's reply that really are in the question.

    The reply has one name per line, or NONE. Bullets, numbering, quotes, bold,
    italics, backticks, a full stop at the end and a thinking block are dropped.
    A name the model made up is ignored.
    """
    reply = THINK_BLOCK.sub("", reply)
    names: list[str] = []
    for line in reply.splitlines():
        name = NAME_WRAPPING.sub("", LIST_MARKER.sub("", line))
        if name and name.upper() != "NONE" and name.lower() in question.lower():
            if name not in names:
                names.append(name)
    return names


def find_missing(
    names: list[str], unknown: list[str], texts: list[str]
) -> MissingTerm | None:
    """Return the first name that holds a word missing from the texts, or None.

    A general word the documents don't use, like "study", is not a name and so
    never blocks an answer. Only words inside a name count.
    """
    missing = {normal_word(word) for word in unknown}
    for name in names:
        if any(normal_word(word) in missing for word in WORD.findall(name)):
            return MissingTerm(name, close_names(name, texts))
    return None


def close_names(name: str, texts: list[str]) -> tuple[str, ...]:
    """Return up to three phrases from the texts that look like the name.

    Phrases have as many words as the name, stay within one line, and don't
    start or end with a common word. Guesses much weaker than the best one are
    dropped. Each is returned as the documents spell it.
    """
    size = len(WORD.findall(name))
    spelled: dict[str, str] = {}
    for line in (line for text in texts for line in text.splitlines()):
        words = list(WORD.finditer(line))
        for start in range(len(words) - size + 1):
            first, last = words[start], words[start + size - 1]
            if {first[0].lower(), last[0].lower()} & STOP_WORDS:
                continue
            phrase = line[first.start() : last.end()]
            spelled.setdefault(phrase.lower(), phrase)
    spelled.pop(name.lower(), None)
    matches = get_close_matches(
        name.lower(), spelled.keys(), n=MAX_GUESSES, cutoff=GUESS_CUTOFF
    )
    if not matches:
        return ()
    best = _likeness(name, matches[0])
    close = [m for m in matches if _likeness(name, m) >= best - GUESS_MARGIN]
    return tuple(spelled[match] for match in close)


def _likeness(name: str, phrase: str) -> float:
    return SequenceMatcher(None, name.lower(), phrase).ratio()
