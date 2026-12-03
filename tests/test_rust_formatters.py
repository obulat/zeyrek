"""Tests that zeyrek-rs's formatters write each analysis as `zeyrek.formatters`
does, with each option. The words are formal and informal words and tokens the
lexicon doesn't have.

Runs when zeyrek-rs is installed, as `uv sync` installs it.
"""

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
    SequenceFormatter,
    StemEndingFormatter,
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
        ("UniMorph", True, False, True, "leipzig", "boun", False),
    ),
]


# The arguments name each case: the id of a formatter object has its address, which
# differs between the processes of a parallel run.
FORMATTER_IDS = [repr(arguments) for _, arguments in FORMATTERS]


def check(analyzer: MorphAnalyzer, core, words: list[str], formatter, rust_formatter):
    for word in words:
        try:
            analyses = analyzer._analyze(word)
        except ValueError:
            continue
        expected = [formatter.format(a) for a in analyses]
        assert core.formatted(word, rust_formatter) == expected, repr(word)


@pytest.mark.parametrize(("formatter", "arguments"), FORMATTERS, ids=FORMATTER_IDS)
def test_rust_formatters_write_what_python_does(formatter, arguments):
    words = first_10k() + made_tokens(seed=17)
    rust_formatter = zeyrek_rs.Formatter(*arguments)
    check(
        MorphAnalyzer(pure_python=True),
        core_analyzer(),
        words,
        formatter,
        rust_formatter,
    )


@pytest.mark.parametrize(("formatter", "arguments"), FORMATTERS, ids=FORMATTER_IDS)
def test_rust_formatters_write_informal_words_as_python(formatter, arguments):
    words = generated_words(3000, INFORMAL_SUFFIXES, seed=18, pos="Verb")
    rust_formatter = zeyrek_rs.Formatter(*arguments)
    analyzer = MorphAnalyzer(informal=True, pure_python=True)
    check(analyzer, core_analyzer(informal=True), words, formatter, rust_formatter)


@pytest.mark.parametrize("name", [*MorphAnalyzer.formatters, "default"])
def test_rust_formatters_have_the_names_python_has(name):
    words = first_10k()[:2000]
    if name == "default":
        formatter = DefaultFormatter()
    else:
        formatter = MorphAnalyzer.formatters[name]()
    rust_formatter = zeyrek_rs.Formatter.named(name)
    check(
        MorphAnalyzer(pure_python=True),
        core_analyzer(),
        words,
        formatter,
        rust_formatter,
    )
