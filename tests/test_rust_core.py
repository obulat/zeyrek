"""Checks that zeyrek-core, the Rust search of `zeyrek[fast]`, finds the same paths
and analyses as the search in Python: with the formal and the informal graph, and
ignoring diacritics. The parts of the disambiguation features it makes for its
analyses have to be the ones Python makes, and its disambiguation has to choose the
same analyses too.

Runs when zeyrek-core is installed, with `uv sync --extra fast`.
"""

import copy
import random
from pathlib import Path

import pytest

import zeyrek
from zeyrek import lexicon_cache, rust_search, tr
from zeyrek.attributes import SecondaryPos
from zeyrek.disambiguation import Disambiguator, _word, default_weights
from zeyrek.morphology import MorphAnalyzer, _normalize
from zeyrek.morphotactics import SearchPath
from zeyrek.rulebasedanalyzer import RuleBasedAnalyzer, SingleAnalysis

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

zeyrek_core = pytest.importorskip("zeyrek_core")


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


def python_paths(analyzer: RuleBasedAnalyzer, word: str) -> list:
    stems = analyzer.stem_transitions.prefix_matches(word, analyzer.ignore_diacritics)
    paths = analyzer.search(
        [SearchPath.initial(s, word[len(s.surface) :]) for s in stems]
    )
    return [
        (path.dict_item, [(t.state, t.surface) for t in path.transitions])
        for path in paths
    ]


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
def test_rust_search_finds_the_same_paths_and_analyses(options, words):
    words = words()
    rust = MorphAnalyzer(**options).analyzer
    assert rust.rust is not None
    python = RuleBasedAnalyzer(rust.morphotactics, rust.ignore_diacritics)
    python.rust = None

    for word in words:
        assert rust.rust.paths(word) == python_paths(python, word), word
        analyses = rust.analyze(word)
        assert analyses == python.analyze(word), word
        for analysis in analyses:
            assert features(analysis.core_word) == _word(analysis), word
            assert rule_parts(analysis.core_word) == python_rule_parts(analysis), word


def features(word: "zeyrek_core.Word") -> tuple:
    return (
        word.lemma,
        tuple(word.groups),
        word.lemma_and_groups,
        word.is_verb,
        word.ends_sentence,
        word.upper_proper,
        word.lower_proper,
    )


def rule_parts(word: "zeyrek_core.Word") -> tuple:
    return (word.item, word.proper_noun, word.pos, tuple(word.morphemes))


def python_rule_parts(analysis: SingleAnalysis) -> tuple:
    """The item, proper-noun flag, part of speech and morpheme ids of an analysis,
    which the disambiguation rules use. They are in the order of `rule_parts`."""
    item = analysis.dict_item
    return (
        item.id_,
        item.secondary_pos == SecondaryPos.ProperNoun,
        getattr(analysis.pos, "value", analysis.pos),
        tuple(morpheme.id_ for morpheme, _ in analysis.morphemes),
    )


# Sentences where zeyrek's disambiguation rules change the model's choices.
RULE_SENTENCES = [
    "Polis memurumuzun olay yerinde kalbi durdu .",
    "Vatandaşların yardımı ile olay yerinde kalbi durdu .",
    "Dolandırıcılık yaptıkları iddia edilen kişiler yakalandı .",
    "Onun orada olduğu görüldü .",
    "Piyade er ile Er geldi .",
    "H.T.'nin evi yandı .",
    "Hareketinin sonucunu gördü .",
]


def test_rust_rules_choose_the_same_analyses():
    """zeyrek-core's disambiguator, with the rules applied before and after its
    search, chooses the same analyses as the Python one. The sentences are
    `RULE_SENTENCES` and random sentences of common words, some capitalized."""
    analyzer = MorphAnalyzer()
    weights = default_weights()
    python_weights = copy.copy(weights)
    python_weights.rust = None
    python = Disambiguator(python_weights)

    words = [line.split()[0] for line in FIRST_10K.read_text("utf8").splitlines()]
    rng = random.Random(11)
    sentences = [sentence.split() for sentence in RULE_SENTENCES]
    for _ in range(3000):
        sentences.append(
            [
                word.capitalize() if rng.random() < 0.1 else word
                for word in rng.choices(words, k=rng.randint(1, 25))
            ]
        )
    for tokens in sentences:
        analyses = [list(analyzer._parse(token)) for token in tokens]
        expected = python.best_analyses(tokens, analyses)
        core_words = [
            [zeyrek_core.Word(*_word(a), *python_rule_parts(a)) for a in word]
            for word in analyses
        ]
        indexes = weights.rust.best_analyses(tokens, core_words)
        chosen = [
            word[k] if k is not None else None
            for word, k in zip(analyses, indexes, strict=True)
        ]
        assert chosen == expected, tokens


def test_rust_disambiguation_chooses_the_same_analyses():
    analyzer = MorphAnalyzer()
    weights = default_weights()
    assert weights.rust is not None
    python_weights = copy.copy(weights)
    python_weights.rust = None
    rust, python = Disambiguator(weights), Disambiguator(python_weights)

    words = [line.split()[0] for line in FIRST_10K.read_text("utf8").splitlines()]
    rng = random.Random(10)
    for _ in range(3000):
        tokens = [
            word.capitalize() if rng.random() < 0.1 else word
            for word in rng.choices(words, k=rng.randint(1, 25))
        ]
        analyses = [list(analyzer._parse(token)) for token in tokens]
        expected = python.best_analyses(tokens, analyses)
        assert rust.best_analyses(tokens, analyses) == expected, tokens


def python_analyzer(monkeypatch) -> MorphAnalyzer:
    with monkeypatch.context() as patch:
        patch.setattr(rust_search, "zeyrek_core", None)
        return MorphAnalyzer()


def test_analyzer_searches_in_python_when_zeyrek_core_cant_read_its_files(
    monkeypatch,
):
    expected = python_analyzer(monkeypatch).analyze_word("kitabımdan")

    def unreadable(*args):
        raise ValueError("Unknown statement in the graph files")

    monkeypatch.setattr(zeyrek_core, "Analyzer", unreadable)

    assert MorphAnalyzer().analyze_word("kitabımdan") == expected


def test_words_with_a_lone_surrogate_are_searched_in_python(monkeypatch):
    word = "kitap\ud800"
    expected = python_analyzer(monkeypatch).analyze_word(word)
    assert MorphAnalyzer().analyze_word(word) == expected
