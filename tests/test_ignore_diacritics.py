"""Analysis of words written without Turkish letters, compared with Zemberek 0.20.1
built with `ignoreDiacriticsInAnalysis`."""

import itertools

import pytest

from zeyrek import tr
from zeyrek.lexicon import RootLexicon
from zeyrek.morphology import MorphAnalyzer


@pytest.fixture(scope="module")
def analyzer():
    return MorphAnalyzer(ignore_diacritics=True)


def formatted(analyzer, word):
    return sorted(parse.formatted for parse in analyzer.analyze_word(word))


@pytest.mark.parametrize(
    ("word", "analyses"),
    [
        (
            "cocuk",
            [
                "[Çocuk:Noun,Prop] çocuk:Noun+A3sg",
                "[Çoçuk:Noun,Prop] çoçuk:Noun+A3sg",
                "[çocuk:Adj] çocuk:Adj",
                "[çocuk:Noun] çocuk:Noun+A3sg",
            ],
        ),
        (
            "kitabim",
            [
                "[Kitab:Noun,Prop] kitab:Noun+A3sg+ım:P1sg",
                "[Kitab:Noun,Prop] kitab:Noun+A3sg|Zero→Verb+Pres+ım:A1sg",
                "[kitabî:Noun] kitabi:Noun+A3sg+m:P1sg",
                "[kitap:Noun] kitab:Noun+A3sg+ım:P1sg",
                "[kitap:Noun] kitab:Noun+A3sg|Zero→Verb+Pres+ım:A1sg",
            ],
        ),
        (
            "gozluk",
            [
                "[göz:Noun] göz:Noun+A3sg|lük:Ness→Noun+A3sg",
                "[gözlük:Noun] gözlük:Noun+A3sg",
            ],
        ),
        (
            "isik",
            ["[Işık:Noun,Prop] ışık:Noun+A3sg", "[ışık:Noun] ışık:Noun+A3sg"],
        ),
        ("sigir", ["[sığır:Noun] sığır:Noun+A3sg"]),
        (
            "Istanbul",
            [
                "[Istanbul:Noun,Prop] ıstanbul:Noun+A3sg",
                "[İstanbul:Noun,Prop] istanbul:Noun+A3sg",
            ],
        ),
        (
            "ogretmenlerimizden",
            ["[öğretmen:Noun] öğretmen:Noun+ler:A3pl+imiz:P1pl+den:Abl"],
        ),
    ],
)
def test_words_without_turkish_letters(analyzer, word, analyses):
    assert formatted(analyzer, word) == analyses


@pytest.mark.parametrize("word", ["siraci", "şıraçi"])
def test_letters_with_and_without_diacritics_match_each_other(analyzer, word):
    assert formatted(analyzer, word) == [
        "[Sira:Noun,Prop] sira:Noun+A3sg|cı:Agt→Noun+A3sg",
        "[Sirac:Noun,Prop] sirac:Noun+A3sg+ı:Acc",
        "[Sirac:Noun,Prop] sirac:Noun+A3sg+ı:P3sg",
        "[Siraç:Noun,Prop] siraç:Noun+A3sg+ı:Acc",
        "[Siraç:Noun,Prop] siraç:Noun+A3sg+ı:P3sg",
        "[Sıraç:Noun,Prop] sıraç:Noun+A3sg+ı:Acc",
        "[Sıraç:Noun,Prop] sıraç:Noun+A3sg+ı:P3sg",
        "[sıra:Noun] sıra:Noun+A3sg|cı:Agt→Noun+A3sg",
        "[şıra:Noun] şıra:Noun+A3sg|cı:Agt→Noun+A3sg",
    ]


def test_words_with_turkish_letters_are_still_analyzed(analyzer):
    assert "[çocuk:Noun] çocuk:Noun+lar:A3pl+ın:Gen" in formatted(
        analyzer, "çocukların"
    )


def test_diacritics_are_not_ignored_by_default():
    assert formatted(MorphAnalyzer(), "cocuk") == ["Unk"]


def test_words_added_after_an_analysis_are_found_without_diacritics(tmp_path):
    analyzer = MorphAnalyzer(ignore_diacritics=True)
    analyzer.analyze_word("cocuk")
    dictionary = tmp_path / "words.txt"
    dictionary.write_text("şögülamak [P:Verb]\n", encoding="utf8")
    analyzer.add_dictionary(str(dictionary))
    assert "[şögülamak:Verb] şögüla:Verb+ma:Neg+dı:Past+m:A1sg" in formatted(
        analyzer, "sogulamadim"
    )


@pytest.mark.parametrize(
    ("word", "prefix", "expected"),
    [
        ("kışı", "kis", True),
        ("kis", "kış", True),
        ("kışı", "kış", True),
        ("kışı", "kas", False),
        ("kı", "kış", False),
    ],
)
def test_starts_with_ignore_diacritics(word, prefix, expected):
    assert tr.starts_with_ignore_diacritics(word, prefix) is expected


def test_to_ascii():
    assert tr.to_ascii("Çağrı ŞÜKRÜ öğün âşık") == "Cagri SUKRU ogun asik"


def lemmas(analyzer, word):
    return [parse.lemma for parse in analyzer.analyze_word(word)]


def test_added_items_order_stems_as_an_analyzer_made_with_them(tmp_path):
    # 20 items make Zemberek's stem map 64 entries wide, and 40 make it 128 wide,
    # which orders "akşin" and "akşın" the other way.
    words = (f"zab{c}ek" for c in "bdfhjklmnprtvyz")
    lines = ["akşin", "akşın", "aksın", *words, "ev", "el"]
    more = [f"zeb{c}ak" for c in "bdfhjklmnprtvyz"] + ["ad", "an", "ay", "at", "al"]
    small = MorphAnalyzer(lexicon=RootLexicon.from_lines(lines), ignore_diacritics=True)
    before = lemmas(small, "aksin")
    dictionary = tmp_path / "more.dict"
    dictionary.write_text("\n".join(more), encoding="utf8")
    small.add_dictionary(str(dictionary))
    made_with_all = MorphAnalyzer(
        lexicon=RootLexicon.from_lines(lines + more), ignore_diacritics=True
    )
    assert lemmas(small, "aksin") == lemmas(made_with_all, "aksin") != before


def test_rust_orders_added_stems_as_an_analyzer_made_with_them(tmp_path):
    pytest.importorskip("zeyrek_rs")
    # The bundled lexicon's 68,456 items and 62,700 more make Zemberek's stem map
    # twice as wide, which orders "kaşık" and "kasık" the other way.
    syllables = ["".join(s) for s in itertools.product("bdfhjklmnprtvyz", "ae")]
    words = itertools.product(syllables, syllables, syllables, "bdfhjklmnprtvyz")
    lines = ("zz" + "".join(word) for word in itertools.islice(words, 62_700))
    dictionary = tmp_path / "many.dict"
    dictionary.write_text("\n".join(lines), encoding="utf8")
    analyzed_first = MorphAnalyzer(ignore_diacritics=True)
    before = lemmas(analyzed_first, "kasik")
    analyzed_first.add_dictionary(str(dictionary))
    added_first = MorphAnalyzer(ignore_diacritics=True)
    added_first.add_dictionary(str(dictionary))
    assert lemmas(analyzed_first, "kasik") == lemmas(added_first, "kasik") != before


def test_stems_are_ordered_by_the_lexicon_items_not_its_lemmas():
    # 33 items make Zemberek's stem map 128 entries wide, and their 18 lemmas would
    # make it 64 wide.
    words = [f"zab{c}ek" for c in "bdfhjklmnprtvyz"]
    lines = ["akşin", "akşın", "aksın", *words, *(f"{w} [P:Adj]" for w in words)]
    analyzer = MorphAnalyzer(
        lexicon=RootLexicon.from_lines(lines), ignore_diacritics=True
    )
    assert lemmas(analyzer, "aksin") == ["akşın", "akşin", "aksın"]
