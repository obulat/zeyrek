import functools

import pytest

from zeyrek import lexicon_cache
from zeyrek.lexicon import RootLexicon
from zeyrek.lexicon_cache import CachedLexicon, CachedStemTransitions
from zeyrek.morphology import MorphAnalyzer
from zeyrek.morphotactics import TurkishMorphotactics

FORMAL_WORDS = [
    "evlerimizden",
    "kitabımdan",
    "keşfi",
    "atkuyruğu",
    "zeytinyağı",
    "bana",
    "diyor",
    "değilim",
    "öbürüne",
    "İstanbul'da",
    "AIDS'e",
    "xyzlerde",
]
INFORMAL_WORDS = ["geliyom", "okuyacam", "yazmıycam", "gidiceğim", "yazak", "okuyim"]
ASCII_WORDS = ["Cocuk", "Gunes", "isik", "ogretmenlerimizden"]


@pytest.fixture(scope="module")
def text_lexicon():
    return RootLexicon.default_text_dictionaries()


@pytest.fixture(scope="module")
def text_morphotactics(text_lexicon):
    return TurkishMorphotactics(text_lexicon)


def test_cache_is_current(text_lexicon, text_morphotactics):
    """Fails when the dictionaries or the code that reads them changed: run
    `uv run scripts/build_lexicon_cache.py` and commit the cache."""
    built = lexicon_cache.dump(text_lexicon, text_morphotactics.stem_transitions)
    assert built == lexicon_cache.CACHE_PATH.read_bytes()


def test_cached_items_match_the_text_dictionaries(text_lexicon):
    cached = CachedLexicon()
    items = text_lexicon.items
    assert len(cached) == len(text_lexicon)
    for expected, item in zip(items, cached.items, strict=True):
        assert vars(item).keys() == vars(expected).keys()
        for name, value in vars(expected).items():
            if name != "ref_item":
                assert getattr(item, name) == value, (expected, name)
        assert item.ref_item == expected.ref_item


def test_cached_stems_match_generated_stems(text_morphotactics):
    stems = TurkishMorphotactics(CachedLexicon()).stem_transitions
    assert isinstance(stems, CachedStemTransitions)
    generated = text_morphotactics.stem_transitions
    for surface in {*generated.single_stems, *generated.multi_stems}:
        expected = generated.transitions_from_stem(surface)
        actual = stems.transitions_from_stem(surface)
        assert [(t.dict_item, t.to_.id_, t.attrs) for t in actual] == [
            (t.dict_item, t.to_.id_, t.attrs) for t in expected
        ]
    for item in [*generated.different_stem_items][:200]:
        assert stems.transitions_from_item(item) == generated.transitions_from_item(
            item
        )


@pytest.fixture(scope="module")
def analyzers(text_lexicon):
    """Gives an analyzer with the lexicon cache, and one whose stems are generated
    from the text dictionaries, both with the analysis option named by `mode`."""

    @functools.cache
    def build(mode):
        options = {} if mode == "formal" else {mode: True}
        return MorphAnalyzer(**options), MorphAnalyzer(lexicon=text_lexicon, **options)

    return build


@pytest.mark.parametrize(
    ("mode", "word"),
    [
        *[("formal", word) for word in FORMAL_WORDS],
        *[("informal", word) for word in INFORMAL_WORDS],
        *[("ignore_diacritics", word) for word in ASCII_WORDS],
    ],
)
def test_cached_lexicon_analyzes_words_the_same(analyzers, mode, word):
    cached, from_text = analyzers(mode)
    assert isinstance(cached.lexicon, CachedLexicon)
    assert cached.analyze_word(word) == from_text.analyze_word(word)


def test_cached_items_are_created_once():
    lexicon = CachedLexicon()
    item = lexicon.get_item_by_id("kitap_Noun")
    assert lexicon.get_item_by_id("kitap_Noun") is item
    assert lexicon.get_matching_items("kitap")[0] is item


def test_items_can_be_added_to_a_cached_lexicon(tmp_path):
    dictionary = tmp_path / "extra.dict"
    dictionary.write_text("pırtıbık [P:Noun]\nkitap\n", encoding="utf8")
    analyzer = MorphAnalyzer()
    assert analyzer.analyze_word("pırtıbıklardan")[0].lemma == "Unk"

    analyzer.add_dictionary(str(dictionary))

    assert analyzer.analyze_word("pırtıbıklardan")[0].lemma == "pırtıbık"
    assert len(analyzer.lexicon.get_matching_items("kitap")) == 1
    with pytest.raises(ValueError, match="can't be removed"):
        analyzer.lexicon.remove(analyzer.lexicon.get_item_by_id("kitap_Noun"))


def test_cache_rejects_other_files():
    with pytest.raises(ValueError, match="Not a zeyrek lexicon cache"):
        lexicon_cache.LexiconCache(b"PK\x03\x04")
