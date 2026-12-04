"""Tests that zeyrek-rs's formatters write each analysis as `zeyrek.formatters`
does, with each option. The words are formal and informal words and tokens the
lexicon doesn't have.

Runs when zeyrek-rs is installed, as `uv sync` installs it.
"""

import functools

import pytest

from tests.test_rust_core import INFORMAL_SUFFIXES, first_10k, generated_words
from tests.test_rust_words import core_analyzer, made_tokens
from zeyrek import MorphAnalyzer
from zeyrek.formatters import (
    ApertiumFormatter,
    ConlluFormatter,
    DefaultFormatter,
    MorphemesFormatter,
    OflazerFormatter,
    ReadableFormatter,
    SegmentedFormatter,
    SequenceFormatter,
    StemEndingFormatter,
    StrictOflazerFormatter,
    UDFormatter,
    UniMorphFormatter,
)

zeyrek_rs = pytest.importorskip("zeyrek_rs")

FORMATTERS = [
    (DefaultFormatter(), ("Default",)),
    (DefaultFormatter(add_surface=False), ("Default", False)),
    (MorphemesFormatter(), ("Morphemes",)),
    (MorphemesFormatter(add_surface=False), ("Morphemes", False)),
    (OflazerFormatter(), ("Oflazer",)),
    (OflazerFormatter(use_root=True), ("Oflazer", True, True)),
    (SequenceFormatter(), ("Sequence",)),
    (SequenceFormatter(add_surface=False), ("Sequence", False)),
    (SequenceFormatter(add_morphemes=False), ("Sequence", True, False, False)),
    (StemEndingFormatter(), ("StemEnding",)),
    (UDFormatter(), ("UD",)),
    (UDFormatter(add_surface=False), ("UD", False)),
    *[
        (ReadableFormatter(style), ("Readable", True, False, True, style))
        for style in ("leipzig", "turkish", "russian")
    ],
    (ConlluFormatter(), ("Conllu",)),
    (ConlluFormatter("imst"), ("Conllu", True, False, True, "leipzig", "imst")),
    (ApertiumFormatter(), ("Apertium",)),
    (UniMorphFormatter(), ("UniMorph",)),
    (
        UniMorphFormatter(add_lemma_and_surface=False),
        ("UniMorph", True, False, True, "leipzig", None, False),
    ),
    *[
        (
            StrictOflazerFormatter(dialect),
            ("StrictOflazer", True, False, True, "leipzig", dialect),
        )
        for dialect in ("metu_sabanci", "oflazer94", "sak2008", "starlang")
    ],
    (SegmentedFormatter(), ("Segmented",)),
    (
        SegmentedFormatter(" + "),
        ("Segmented", True, False, True, "leipzig", None, True, " + "),
    ),
]


# The arguments name each case: the id of a formatter object has its address, which
# differs between the processes of a parallel run.
FORMATTER_IDS = [repr(arguments) for _, arguments in FORMATTERS]


@functools.cache
def python_analyses(informal: bool) -> list[tuple[str, list]]:
    """Each word the analyzer in Python can analyze, with its analyses. Analyzing in
    Python is slow and formatting isn't, so every formatter writes the same ones."""
    if informal:
        words = generated_words(3000, INFORMAL_SUFFIXES, seed=18, pos="Verb")
    else:
        words = first_10k() + made_tokens(seed=17)
    analyzer = MorphAnalyzer(informal=informal, pure_python=True)
    analyses = []
    for word in words:
        try:
            analyses.append((word, analyzer._analyze(word)))
        except ValueError:
            continue
    return analyses


def check(core, analyses: list[tuple[str, list]], formatter, rust_formatter):
    for word, word_analyses in analyses:
        expected = [formatter.format(a) for a in word_analyses]
        assert core.formatted(word, rust_formatter) == expected, repr(word)


@pytest.mark.parametrize(("formatter", "arguments"), FORMATTERS, ids=FORMATTER_IDS)
def test_rust_formatters_write_what_python_does(formatter, arguments):
    rust_formatter = zeyrek_rs.Formatter(*arguments)
    check(core_analyzer(), python_analyses(False), formatter, rust_formatter)


@pytest.mark.parametrize(("formatter", "arguments"), FORMATTERS, ids=FORMATTER_IDS)
def test_rust_formatters_write_informal_words_as_python(formatter, arguments):
    rust_formatter = zeyrek_rs.Formatter(*arguments)
    analyses = python_analyses(True)
    check(core_analyzer(informal=True), analyses, formatter, rust_formatter)


@pytest.mark.parametrize("name", [*MorphAnalyzer.formatters, "default"])
def test_rust_formatters_have_the_names_python_has(name):
    if name == "default":
        formatter = DefaultFormatter()
    else:
        formatter = MorphAnalyzer.formatters[name]()
    rust_formatter = zeyrek_rs.Formatter.named(name)
    check(core_analyzer(), python_analyses(False), formatter, rust_formatter)
