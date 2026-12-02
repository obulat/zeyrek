"""Tests that each method of `zeyrek_core.MorphAnalyzer`, the Rust analyzer, returns
what `zeyrek.MorphAnalyzer` returns, with each option.

Runs when zeyrek-core is installed, with `uv sync --extra fast`.
"""

import random

import pytest

import zeyrek
from tests.test_rust_core import INFORMAL_SUFFIXES, first_10k, generated_words
from tests.test_rust_tokenization import gold_sentences, made_texts
from tests.test_rust_words import made_tokens

zeyrek_core = pytest.importorskip("zeyrek_core")

PUNCTUATION = [".", ",", "!", "?", ":", ";", "...", "'", '"', "(", ")"]


def made_sentences(count: int, seed: int, words: list[str]) -> list[str]:
    """Makes `count` sentences of random `words`. Random words are capitalized or
    followed by a mark from `PUNCTUATION`."""
    rng = random.Random(seed)
    sentences = []
    for _ in range(count):
        chosen = rng.choices(words, k=rng.randint(1, 15))
        chosen = [w.capitalize() if rng.random() < 0.15 else w for w in chosen]
        chosen = [
            w + rng.choice(PUNCTUATION) if rng.random() < 0.1 else w for w in chosen
        ]
        sentences.append(" ".join(chosen) + rng.choice([".", "!", "?", ""]))
    return sentences


def texts(seed: int) -> list[str]:
    gold = gold_sentences()
    rng = random.Random(seed)
    paragraphs = [" ".join(rng.sample(gold, rng.randint(1, 4))) for _ in range(50)]
    words = first_10k() + made_tokens(seed)[:3000]
    sentences = made_sentences(1500, seed, words)
    joined = [" ".join(sentences[i : i + 5]) for i in range(0, len(sentences), 5)]
    return [
        *gold,
        *paragraphs,
        *joined,
        "\n".join(paragraphs[:10]),
        *made_texts(500, seed),
    ]


def compare(options: dict, texts: list[str], words: list[str]):
    python = zeyrek.MorphAnalyzer(**options)
    rust = zeyrek_core.MorphAnalyzer(**options)
    for text in texts:
        assert rust.analyze(text) == python.analyze(text), repr(text)
        assert rust.disambiguate(text) == python.disambiguate(text), repr(text)
        assert rust.lemmatize(text) == python.lemmatize(text), repr(text)
        sentences = python.analyze_sentences(text)
        assert rust.analyze_sentences(text) == sentences, repr(text)
    for word in words:
        assert rust.analyze_word(word) == python.analyze_word(word), repr(word)
        assert rust.derived_lemmas(word) == python.derived_lemmas(word), repr(word)


def test_rust_api_gives_what_python_does():
    compare({}, texts(seed=19), first_10k() + made_tokens(seed=19))


@pytest.mark.parametrize(
    "options",
    [
        {"formatter": "UD"},
        {"formatter": "leipzig"},
        {"formatter": "oflazer"},
        {"return_all_lemmas": True},
        {"ignore_diacritics": True},
        {"cache_size": 0},
    ],
    ids=str,
)
def test_rust_api_gives_what_python_does_with_its_options(options):
    compare(options, texts(seed=20)[:300], first_10k()[:3000])


def test_rust_api_analyzes_informal_turkish_as_python():
    verbs = generated_words(3000, INFORMAL_SUFFIXES, seed=21, pos="Verb")
    sentences = made_sentences(300, 21, verbs + first_10k()[:500])
    compare({"informal": True}, sentences, verbs)


def test_rust_parses_are_the_named_tuples_python_has():
    parse = zeyrek_core.MorphAnalyzer().analyze_word("kitabımdan")[0]
    assert parse == zeyrek.MorphAnalyzer().analyze_word("kitabımdan")[0]
    assert parse.lemma == "kitap"
    assert "P1sg" in parse
    assert len(parse) == 4
    assert parse._fields == zeyrek.Parse._fields


def test_the_formatter_can_be_set_as_in_python():
    rust, python = zeyrek_core.MorphAnalyzer(), zeyrek.MorphAnalyzer()
    rust.formatter = "UD"
    python.formatter = zeyrek.MorphAnalyzer.formatters["UD"]()
    assert rust.analyze_word("evlerde") == python.analyze_word("evlerde")
    rust.formatter = zeyrek_core.Formatter("Oflazer", use_root=True)
    python.formatter = zeyrek.formatters.OflazerFormatter(use_root=True)
    assert rust.analyze_word("kitabı") == python.analyze_word("kitabı")
    with pytest.raises(KeyError):
        zeyrek_core.MorphAnalyzer(formatter="yok")


def test_rust_chooses_the_analyses_of_words_as_python():
    python, rust = zeyrek.MorphAnalyzer(), zeyrek_core.MorphAnalyzer()
    words = first_10k() + made_tokens(seed=22)[:2000]
    rng = random.Random(22)
    for _ in range(500):
        sentence = rng.choices(words, k=rng.randint(1, 15))
        best = python._best_analyses(sentence)
        expected = [
            python._to_parse(word, a) if a else None
            for word, a in zip(sentence, best, strict=True)
        ]
        assert rust._best_analyses(sentence) == expected, sentence
