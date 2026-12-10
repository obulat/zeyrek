"""Tests that each method of `zeyrek.MorphAnalyzer` returns the same in Rust as in
Python, with each option, and that the analyzer runs in Python when only Python can
do what it's asked.

Runs when zeyrek-rs is installed, as `uv sync` installs it.
"""

import copy
import functools
import random
from concurrent.futures import ThreadPoolExecutor

import pytest

import zeyrek
from tests.pyodide import needs_threads
from tests.test_rust_core import INFORMAL_SUFFIXES, first_10k, generated_words
from tests.test_rust_tokenization import gold_sentences, made_texts
from tests.test_rust_words import made_tokens

zeyrek_rs = pytest.importorskip("zeyrek_rs")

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


@functools.cache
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


@functools.cache
def shared_python_analyzer(
    informal: bool = False, ignore_diacritics: bool = False
) -> zeyrek.MorphAnalyzer:
    """One analyzer in Python for each set of the options that change how words are
    analyzed. Analyzing in Python is slow, so the tests share its cache of analyses,
    which keeps every word they analyze."""
    return zeyrek.MorphAnalyzer(
        cache_size=1_000_000,
        pure_python=True,
        informal=informal,
        ignore_diacritics=ignore_diacritics,
    )


def analyzers(options: dict) -> tuple[zeyrek.MorphAnalyzer, zeyrek.MorphAnalyzer]:
    """An analyzer in Python and one in Rust with `options`. The one in Python is a
    copy of the shared analyzer for its `informal` and `ignore_diacritics`, given the
    formatter, `return_all_lemmas` and `inner_roots` of the one in Rust, which only
    change how the analyses are written. It keeps the shared cache whatever `cache_size` is: the
    size only changes how many analyses are kept, and it's the analyzer in Rust that
    is tested without a cache. The copy shares the lexicon too, so it mustn't add
    dictionaries."""
    rust = zeyrek.MorphAnalyzer(**options)
    analysis_options = {
        name: value
        for name, value in options.items()
        if name in ("informal", "ignore_diacritics")
    }
    python = copy.copy(shared_python_analyzer(**analysis_options))
    python.formatter = rust.formatter
    python.return_all_lemmas = rust.return_all_lemmas
    python.inner_roots = rust.inner_roots
    assert rust.uses_rust and not python.uses_rust
    return python, rust


def compare(options: dict, texts: list[str], words: list[str]):
    python, rust = analyzers(options)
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
        {"inner_roots": True},
        {"inner_roots": True, "return_all_lemmas": True},
    ],
    ids=str,
)
def test_rust_api_gives_what_python_does_with_its_options(options):
    compare(options, texts(seed=20)[:300], first_10k()[:3000])


def test_rust_api_analyzes_informal_turkish_as_python():
    verbs = generated_words(3000, INFORMAL_SUFFIXES, seed=21, pos="Verb")
    sentences = made_sentences(300, 21, verbs + first_10k()[:500])
    compare({"informal": True}, sentences, verbs)


def compare_generation(options: dict, words: list[str]):
    """Generates the words back from their analyses in Rust and in Python: from each
    analysis's item and morphemes, from the item and only the morphemes with letters,
    and from its stem and morphemes."""
    python, rust = analyzers(options)
    for word in words:
        for analysis in python._parse(word):
            item_id = analysis.dict_item.id_
            morphemes = [morpheme.id_ for morpheme, _ in analysis.morphemes]
            with_letters = [m.id_ for m, letters in analysis.morphemes[1:] if letters]
            for generate, key, ids in [
                ("generate_from_item", item_id, morphemes),
                ("generate_from_item", item_id, with_letters),
                ("generate", analysis.stem, morphemes),
            ]:
                expected = getattr(python, generate)(key, ids)
                assert getattr(rust, generate)(key, ids) == expected, (key, ids)


def test_rust_generates_words_as_python():
    compare_generation({}, first_10k()[:5000])


def test_rust_generates_informal_words_as_python():
    verbs = generated_words(1000, INFORMAL_SUFFIXES, seed=23, pos="Verb")
    compare_generation({"informal": True, "formatter": "UD"}, verbs)


@pytest.mark.parametrize(
    "options",
    [{"informal": True}, {"informal": True, "ignore_diacritics": True}, {}],
)
def test_rust_converts_informal_words_to_formal_as_python(options):
    words = generated_words(2000, INFORMAL_SUFFIXES, seed=29, pos="Verb")
    python, rust = analyzers(options)
    for word in [*words, *first_10k()[:500], "Zorbex'leşiyom"]:
        assert rust.to_formal(word) == python.to_formal(word), word


def test_rust_parses_are_the_named_tuples_python_has():
    parse = zeyrek.MorphAnalyzer().analyze_word("kitabımdan")[0]
    assert type(parse) is zeyrek.Parse
    assert parse == zeyrek.MorphAnalyzer(pure_python=True).analyze_word("kitabımdan")[0]
    sentence = zeyrek.MorphAnalyzer().analyze_sentences("Kitabı okudum.")[0]
    assert type(sentence) is zeyrek.SentenceAnalysis
    assert type(sentence.words[0]) is zeyrek.WordAnalysis


def test_the_formatter_can_be_set_as_in_python():
    rust, python = zeyrek.MorphAnalyzer(), zeyrek.MorphAnalyzer(pure_python=True)
    for analyzer in (rust, python):
        analyzer.formatter = zeyrek.MorphAnalyzer.formatters["UD"]()
    assert rust.analyze_word("evlerde") == python.analyze_word("evlerde")
    for analyzer in (rust, python):
        analyzer.formatter = zeyrek.formatters.OflazerFormatter(use_root=True)
    assert rust.analyze_word("kitabı") == python.analyze_word("kitabı")
    assert rust.uses_rust
    with pytest.raises(KeyError):
        zeyrek.MorphAnalyzer(formatter="yok")


class Upper(zeyrek.formatters.DefaultFormatter):
    def format(self, analysis):
        return super().format(analysis).upper()


def test_the_environment_can_ask_for_python(monkeypatch):
    monkeypatch.setenv("ZEYREK_PURE_PYTHON", "1")
    assert not zeyrek.MorphAnalyzer().uses_rust
    monkeypatch.setenv("ZEYREK_PURE_PYTHON", "0")
    assert zeyrek.MorphAnalyzer().uses_rust


@needs_threads
def test_threads_share_an_analyzer():
    """Threads analyzing with one analyzer at once get what one thread gets, as on
    free-threaded Python, where they run in parallel."""
    analyzer = zeyrek.MorphAnalyzer(cache_size=100)
    texts = [" ".join(first_10k()[i : i + 40]) for i in range(0, 4000, 40)]
    expected = [zeyrek.MorphAnalyzer().analyze_sentences(text) for text in texts]
    with ThreadPoolExecutor(8) as pool:
        for _ in range(3):
            assert list(pool.map(analyzer.analyze_sentences, texts)) == expected


def test_python_analyzes_with_what_only_python_can_use():
    assert not zeyrek.MorphAnalyzer(pure_python=True).uses_rust
    assert not zeyrek.MorphAnalyzer(formatter=Upper()).uses_rust
    lexicon = zeyrek.lexicon_cache.CachedLexicon()
    assert not zeyrek.MorphAnalyzer(lexicon=lexicon).uses_rust

    analyzer = zeyrek.MorphAnalyzer()
    analyzer.formatter = Upper()
    assert not analyzer.uses_rust
    assert analyzer.analyze_word("evde")[0].formatted == "[EV:NOUN] EV:NOUN+A3SG+DE:LOC"


def test_the_python_analyzer_has_the_dictionaries_added_before_it(tmp_path):
    path = tmp_path / "words.dict"
    path.write_text("pırtıbık\n", encoding="utf8")
    analyzer = zeyrek.MorphAnalyzer()
    analyzer.add_dictionary(str(path))
    assert "analyzer" not in vars(analyzer)
    python = zeyrek.MorphAnalyzer(pure_python=True)
    python.add_dictionary(str(path))
    assert analyzer._parse("pırtıbıklar") == python._parse("pırtıbıklar") != ()
    assert analyzer.analyze_word("pırtıbıklar") == python.analyze_word("pırtıbıklar")


def test_rust_chooses_the_analyses_of_words_as_python():
    python = shared_python_analyzer()
    rust = zeyrek_rs.MorphAnalyzer()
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
