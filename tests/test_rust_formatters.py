"""Checks that the formatters of zeyrek-core write each analysis as the formatters of
`zeyrek.formatters` do, with each of their options, for formal and informal words
and the tokens the lexicon doesn't have.

Runs when zeyrek-core is installed, with `uv sync --extra fast`.
"""

import pytest

from tests.test_rust_core import INFORMAL_SUFFIXES, first_10k, generated_words
from tests.test_rust_words import core_analyzer, made_tokens
from zeyrek import MorphAnalyzer
from zeyrek.formatters import (
    DefaultFormatter,
    MorphemesFormatter,
    OflazerFormatter,
    ReadableFormatter,
    SequenceFormatter,
    StemEndingFormatter,
    UDFormatter,
)

zeyrek_core = pytest.importorskip("zeyrek_core")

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
]


def check(analyzer: MorphAnalyzer, core, words: list[str], formatter, rust_formatter):
    for word in words:
        try:
            analyses = analyzer._analyze(word)
        except ValueError:
            continue
        expected = [formatter.format(a) for a in analyses]
        assert core.formatted(word, rust_formatter) == expected, repr(word)


@pytest.mark.parametrize(("formatter", "arguments"), FORMATTERS, ids=lambda x: repr(x))
def test_rust_formatters_write_what_python_does(formatter, arguments):
    words = first_10k() + made_tokens(seed=17)
    rust_formatter = zeyrek_core.Formatter(*arguments)
    check(MorphAnalyzer(), core_analyzer(), words, formatter, rust_formatter)


@pytest.mark.parametrize(("formatter", "arguments"), FORMATTERS, ids=lambda x: repr(x))
def test_rust_formatters_write_informal_words_as_python(formatter, arguments):
    words = generated_words(3000, INFORMAL_SUFFIXES, seed=18, pos="Verb")
    rust_formatter = zeyrek_core.Formatter(*arguments)
    analyzer = MorphAnalyzer(informal=True)
    check(analyzer, core_analyzer(informal=True), words, formatter, rust_formatter)


@pytest.mark.parametrize("name", [*MorphAnalyzer.formatters, "default"])
def test_rust_formatters_have_the_names_python_has(name):
    words = first_10k()[:2000]
    if name == "default":
        formatter = DefaultFormatter()
    else:
        formatter = MorphAnalyzer.formatters[name]()
    rust_formatter = zeyrek_core.Formatter.named(name)
    check(MorphAnalyzer(), core_analyzer(), words, formatter, rust_formatter)
