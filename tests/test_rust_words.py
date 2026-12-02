"""Checks that zeyrek-core's `WordAnalyzer` returns the analyses that
`MorphAnalyzer._analyze` returns. The words include words of the lexicon in any case,
words with suffixes after an apostrophe, Ottoman words such as "bakiye-i", and tokens
the lexicon doesn't have. Those include proper nouns, abbreviations, numbers, dates,
clock times, Roman numerals, URLs and emoticons.

Runs when zeyrek-core is installed, with `uv sync --extra fast`.
"""

import random
from importlib import resources

import pytest

from tests.test_rust_core import first_10k
from tests.test_rust_tokenization import made_texts
from zeyrek import MorphAnalyzer, lexicon_cache, tokenization
from zeyrek.rulebasedanalyzer import SingleAnalysis

zeyrek_core = pytest.importorskip("zeyrek_core")

RESOURCES = resources.files("zeyrek") / "resources"

STEMS = [
    "Ali", "Ayşe", "Ankara", "İstanbul", "Irak", "Türkiye", "Fenerbahçe", "Zeyrek",
    "ABD", "TBMM", "NATO", "BM", "THY", "T.C.", "S3", "F16", "Prof.", "Dr.", "vb.",
    "google.com", "www.meb.gov.tr", "ali@a.com.tr", "#etiket", "@ali", "Hastanesi",
    "iPhone", "Müller", "Gérard", "XIV", "IV.", "MMXXI", "10", "10.", "1.000",
    "1.000.000", "3,5", "-3", "+90", "10:30", "10.30", "10.00", "25.12.2020",
    "12/05/24", "%50", "1/2", "3-5", "2023", "0", "007", "bakiye", "Şeyh",
]  # fmt: skip
ENDINGS = [
    "", "'", "'nin", "'nın", "'da", "'de", "'ta", "'ya", "'ye", "'e", "'a", "'i",
    "'ı", "'ü", "'u", "'ncı", "'üncü", "'lar", "'ları", "'dan", "’da", "'ne", "da",
    "-i", "-ı", "-ül", "-ul", ".",
]  # fmt: skip


def core_analyzer(**options) -> "zeyrek_core.WordAnalyzer":
    tr = RESOURCES / "tr"
    graphs = [("morphotactics.txt", (tr / "morphotactics.txt").read_text("utf8"))]
    if options.get("informal"):
        name = "morphotactics-informal.txt"
        graphs.append((name, (tr / name).read_text("utf8")))
    return zeyrek_core.WordAnalyzer(
        bytes(lexicon_cache.bundled_cache().data),
        graphs,
        (tokenization._RESOURCES / "abbreviations.txt").read_text("utf8"),
        (tokenization._RESOURCES / "sentence-boundary-model.bin").read_bytes(),
        (tr / "turkish-ordinal-numbers.txt").read_text("utf8"),
        options.get("ignore_diacritics", False),
    )


def parts(analysis: SingleAnalysis) -> tuple:
    item = analysis.dict_item
    return (
        item.id_,
        item.lemma,
        item.root,
        item.primary_pos.value,
        item.secondary_pos.value or "",
        item.pronunciation,
        item.index,
        analysis.stem,
        analysis.suffix,
        [(morpheme.id_, surface) for morpheme, surface in analysis.morphemes],
        list(analysis.group_boundaries),
        getattr(analysis.pos, "value", analysis.pos),
    )


def made_tokens(seed: int) -> list[str]:
    rng = random.Random(seed)
    tokens = [stem + ending for stem in STEMS for ending in ENDINGS]
    words = first_10k()
    for _ in range(3000):
        word = rng.choice(words)
        tokens += [word.capitalize(), word.upper(), word.capitalize() + "'" + word]
    return tokens + made_texts(5000, seed=seed)


def check(analyzer: MorphAnalyzer, core, words: list[str]):
    for word in words:
        try:
            expected = [parts(a) for a in analyzer._analyze(word)]
        except ValueError:
            with pytest.raises(ValueError):
                core.analyze(word)
            continue
        assert core.analyze(word) == expected, repr(word)


def test_rust_analyzes_words_and_tokens_as_python():
    words = first_10k() + made_tokens(seed=15)
    check(MorphAnalyzer(), core_analyzer(), words)


@pytest.mark.parametrize(
    "options", [{"informal": True}, {"ignore_diacritics": True}], ids=str
)
def test_rust_analyzes_with_the_options_as_python(options):
    words = made_tokens(seed=16)
    check(MorphAnalyzer(**options), core_analyzer(**options), words)
