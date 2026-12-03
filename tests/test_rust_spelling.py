"""Parity tests for `SpellChecker` in Rust.

A checker whose analyzer runs in Rust must accept the same words as one whose analyzer
runs in Python, and suggest the same corrections in the same order.

Runs when zeyrek-rs is installed, as `uv sync` installs it.
"""

import random

import pytest

import zeyrek
from tests.test_rust_core import first_10k
from tests.test_rust_dictionary import MADE_UP
from tests.test_rust_words import made_tokens

zeyrek_rs = pytest.importorskip("zeyrek_rs")

TURKISH = "abcçdefgğhıijklmnoöprsştuüvyz"


def misspelled(word: str, rng: random.Random) -> str:
    """The word with one or two random edits. An edit deletes, adds or replaces a
    letter, swaps two letters, or removes the marks of the word's letters and swaps
    "i" and "ı"."""
    for _ in range(rng.choice([1, 1, 1, 2])):
        if not word:
            break
        i = rng.randrange(len(word))
        edit = rng.choice(["delete", "add", "replace", "swap", "marks"])
        if edit == "delete":
            word = word[:i] + word[i + 1 :]
        elif edit == "add":
            word = word[:i] + rng.choice(TURKISH) + word[i:]
        elif edit == "replace":
            word = word[:i] + rng.choice(TURKISH) + word[i + 1 :]
        elif edit == "swap" and i + 1 < len(word):
            word = word[:i] + word[i + 1] + word[i] + word[i + 2 :]
        else:
            word = word.translate(str.maketrans("çğıöşüi", "cgiosuı"))
    return word


def words(count: int, seed: int) -> list[str]:
    """Frequent words and made-up tokens, some capitalized or in uppercase, with
    straight and typographic apostrophes, and a misspelling of each."""
    rng = random.Random(seed)
    frequent = first_10k()
    proper = ["Ankara'dan", "İstanbul’da", "ANKARA'DAN", "ANKARA'dan", "Ali'nin"]
    chosen = rng.sample(frequent, count) + rng.sample(made_tokens(seed), count // 4)
    chosen += proper
    variants = [w.capitalize() for w in chosen[:200]]
    variants += [w.upper() for w in chosen[:100]]
    variants += [w.replace("'", "’") for w in chosen if "'" in w]
    return [*chosen, *variants, *[misspelled(w, rng) for w in chosen + variants]]


def checkers(**options):
    python = zeyrek.SpellChecker(zeyrek.MorphAnalyzer(pure_python=True, **options))
    rust = zeyrek.SpellChecker(zeyrek.MorphAnalyzer(**options))
    assert rust.analyzer.uses_rust
    return python, rust


def test_rust_checks_spelling_as_python():
    python, rust = checkers()
    for word in words(3000, seed=27):
        assert rust.check(word) == python.check(word), repr(word)


def test_rust_suggests_what_python_does():
    python, rust = checkers()
    for word in words(600, seed=28):
        assert rust.suggest(word) == python.suggest(word), repr(word)


def test_rust_suggests_in_context_what_python_does():
    python, rust = checkers()
    rng = random.Random(31)
    chosen = words(100, seed=31)
    neighbours = [None, *chosen]
    for word in chosen:
        left, right = rng.choice(neighbours), rng.choice(neighbours)
        assert rust.suggest_in_context(word, left, right) == (
            python.suggest_in_context(word, left, right)
        ), (left, word, right)


@pytest.mark.parametrize("options", [{"informal": True}, {"ignore_diacritics": True}])
def test_rust_spell_checks_with_the_options_of_the_analyzer(options):
    python, rust = checkers(**options)
    for word in words(200, seed=29):
        assert rust.check(word) == python.check(word), repr(word)
        assert rust.suggest(word) == python.suggest(word), repr(word)


def test_rust_spell_checks_the_words_of_added_dictionaries(tmp_path):
    path = tmp_path / "words.dict"
    path.write_text(MADE_UP, encoding="utf8")
    python_analyzer = zeyrek.MorphAnalyzer(pure_python=True)
    rust_analyzer = zeyrek.MorphAnalyzer()
    python_analyzer.add_dictionary(str(path))
    rust_analyzer.add_dictionary(path)
    python = zeyrek.SpellChecker(python_analyzer)
    rust = zeyrek.SpellChecker(rust_analyzer)
    assert rust.analyzer is rust_analyzer
    rng = random.Random(30)
    entries = [line.split(" ")[0] for line in MADE_UP.split("\n") if line.strip()]
    for word in entries + [misspelled(w, rng) for w in entries * 3]:
        assert rust.check(word) == python.check(word), repr(word)
        assert rust.suggest(word) == python.suggest(word), repr(word)


def test_rust_spell_checker_has_a_default_analyzer():
    assert zeyrek.SpellChecker().suggest("gelmiyrum") == ["gelmiyorum"]
