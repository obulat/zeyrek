"""Checks that zeyrek-core, the Rust analyzer in `rust/zeyrek-core`, finds the same
paths and analyses as `RuleBasedAnalyzer`: with the formal and the informal graph, and
ignoring diacritics.

Runs when `ZEYREK_CORE_BIN` points at a built `zeyrek-analyze`:

    cargo build --release --manifest-path rust/zeyrek-core/Cargo.toml
    ZEYREK_CORE_BIN=rust/zeyrek-core/target/release/zeyrek-analyze uv run pytest tests/test_rust_core.py
"""

import os
import random
import subprocess
from pathlib import Path

import pytest

import zeyrek
from zeyrek import lexicon_cache, tr
from zeyrek.morphology import MorphAnalyzer, _normalize
from zeyrek.morphotactics import SearchPath
from zeyrek.rulebasedanalyzer import _deduplicate, parse_analysis

BINARY = os.environ.get("ZEYREK_CORE_BIN")
FIRST_10K = Path(zeyrek.__file__).parent / "resources" / "tr" / "first-10K"
SUFFIXES = (
    "lar ler ları leri dan den ten tan ımız imizden laşacak leştirilemeyecek sız "
    "siz cı ci lık lik dı di tı ti mış miş yor ıyor iyor acak ecek abil ebil ma me "
    "sı si ki ken casına dır dir yla yle nın nin da de"
)
INFORMAL_SUFFIXES = (
    "ıyom iyom uyom üyom ıyo iyo uyo ıyoz iyonuz ıor iyor cam cem ıcam icem acam "
    "ecem mıcam micem mıycak ıyim yim ak ek cak cek ıcak icek cağını ceğini ıcaz"
)

pytestmark = pytest.mark.skipif(not BINARY, reason="ZEYREK_CORE_BIN is not set")


def generated_words(
    count: int, suffixes: str, seed: int, pos: "str | None" = None
) -> list[str]:
    """Stems with random suffixes, most of which aren't words. With `pos`, only the
    stems of items with that primary part of speech."""
    cache = lexicon_cache.bundled_cache()
    item_pos = cache.columns["item_primary_pos"]
    stem_items = cache.columns["stem_item"]
    stems = [
        surface
        for surface, rows in cache.stem_rows.items()
        if pos is None or any(item_pos[stem_items[row]] == pos for row in rows)
    ]
    endings = suffixes.split()
    rng = random.Random(seed)
    words = set()
    while len(words) < count:
        word = rng.choice(stems)
        for _ in range(rng.choice([0, 1, 1, 2, 2, 3])):
            word += rng.choice(endings)
        words.add(word)
    return sorted(words)


def first_10k() -> list[str]:
    words = [line.split()[0] for line in FIRST_10K.read_text("utf8").splitlines()]
    return [w for w in (tr.normalize_circumflex(_normalize(w)) for w in words) if w]


def python_lines(analyzer, word: str) -> tuple[str, str]:
    """The paths and the analyses of a word, as `zeyrek-analyze` writes them."""
    stems = analyzer.stem_transitions.prefix_matches(word, analyzer.ignore_diacritics)
    paths = analyzer.search(
        [SearchPath.initial(s, word[len(s.surface) :]) for s in stems]
    )
    path_lines = [
        " ".join(
            [path.dict_item.id_]
            + [f"{t.surface}/{t.state.id_}" for t in path.transitions]
        )
        for path in paths
    ]
    analysis_lines = [
        " ".join(
            [analysis.dict_item.id_]
            + [f"{surface}:{morpheme.id_}" for morpheme, surface in analysis.morphemes]
        )
        for analysis in _deduplicate([parse_analysis(path) for path in paths])
    ]
    return " | ".join(path_lines), " | ".join(analysis_lines)


def rust_lines(words: list[str], *flags: str) -> list[str]:
    output = subprocess.run(
        [BINARY, *flags],
        input="\n".join(words) + "\n",
        capture_output=True,
        text=True,
        encoding="utf8",
        check=True,
    ).stdout.splitlines()
    assert len(output) == len(words)
    return output


def without_diacritics() -> list[str]:
    """Words as they're written without Turkish letters, with some letters left."""
    words = first_10k() + generated_words(10_000, SUFFIXES, seed=9)
    rng = random.Random(9)
    return [
        "".join(tr.to_ascii(c) if rng.random() < 0.8 else c for c in word)
        for word in words
    ]


@pytest.mark.parametrize(
    ("options", "words"),
    [
        ({}, lambda: first_10k() + generated_words(20_000, SUFFIXES, seed=7)),
        (
            {"informal": True},
            lambda: generated_words(10_000, INFORMAL_SUFFIXES, seed=8, pos="Verb"),
        ),
        ({"ignore_diacritics": True}, without_diacritics),
    ],
    ids=["formal", "informal", "ignore_diacritics"],
)
def test_rust_core_finds_the_same_analyses(options, words):
    words = words()
    analyzer = MorphAnalyzer(**options).analyzer
    flags = ["--" + option.replace("_", "-") for option in options]
    rust_paths = rust_lines(words, *flags, "--paths")
    rust_analyses = rust_lines(words, *flags)

    for word, paths, analyses in zip(words, rust_paths, rust_analyses, strict=True):
        expected_paths, expected_analyses = python_lines(analyzer, word)
        assert paths == f"{word}\t{expected_paths}"
        assert analyses == f"{word}\t{expected_analyses}"
