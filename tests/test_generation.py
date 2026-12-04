import pytest

from zeyrek import MorphAnalyzer


@pytest.fixture(scope="module")
def analyzer():
    return MorphAnalyzer()


def words(parses):
    return [parse.word for parse in parses]


# The cases of Zemberek's `WordGeneratorTest`. Its lexicon has only the one item, so
# the stem "elma" doesn't also give the words of "el" there.
@pytest.mark.parametrize(
    "morphemes", [["A3pl", "P1pl"], ["Noun", "A3pl", "P1pl"]], ids=str
)
def test_a_stem_gives_the_words_of_each_stem_it_starts_with(analyzer, morphemes):
    parses = analyzer.generate("elma", morphemes)
    assert words(parses) == ["ellerimiz", "elmalarımız"]
    assert parses[1].formatted == "[elma:Noun] elma:Noun+lar:A3pl+ımız:P1pl"
    assert parses[1].lemma == "elma"
    assert parses[1].morphemes == ["Noun", "A3pl", "P1pl"]


def test_a_derivation_ends_with_the_part_of_speech_it_makes(analyzer):
    parses = analyzer.generate("elma", ["Noun", "With"])
    assert words(parses)[-1] == "elmalı"
    assert parses[-1].pos == "Adj"


@pytest.mark.parametrize(
    ("item_id", "morphemes", "expected"),
    [
        ("elma_Noun", ["Noun", "A3pl", "P1pl"], ["elmalarımız"]),
        ("yapmak_Verb", ["Verb", "Opt", "A1pl"], ["yapalım"]),
        ("yapmak_Verb", ["Opt", "A1pl"], ["yapalım"]),
        # Morphemes without letters are found without being named.
        ("elma_Noun", ["Dat"], ["elmaya"]),
        ("armut_Noun", ["A3pl", "P3sg", "Abl"], ["armutlarından"]),
        # The item's stems include those its attributes change it to.
        ("kitap_Noun", ["P1sg", "Acc"], ["kitabımı"]),
        ("ben_Pron_Pers", ["Dat"], ["bana"]),
        ("demek_Verb", ["Fut", "A1sg"], ["diyeceğim"]),
        ("gitmek_Verb", ["Caus", "Pass", "Past"], ["gittirildi"]),
        ("çocuk_Noun", ["Dim", "P1sg"], ["çocukçuğum", "çocukcağızım"]),
        ("ev_Noun", ["Loc", "Rel"], ["evdeki"]),
        # This variant of "avuç", which drops no vowel, has only its voiced stem.
        ("avuç_Noun_1", ["Acc"], ["avucu"]),
        ("avuç_Noun_1", ["A3sg"], []),
        # A suffix with letters has to add a morpheme of the list.
        ("ev_Noun", ["Rel"], []),
    ],
)
def test_an_item_gives_the_words_of_its_stems(analyzer, item_id, morphemes, expected):
    assert words(analyzer.generate_from_item(item_id, morphemes)) == expected


def test_a_stem_gives_no_word_its_stems_cannot_make(analyzer):
    # "kitap" isn't the stem of "kitabımı", which is "kitab".
    assert "kitabımı" not in words(analyzer.generate("kitap", ["P1sg", "Acc"]))
    assert analyzer.generate("", ["Dat"]) == []


def test_the_morphemes_of_zemberek_generate_words_example(analyzer):
    expected = {
        ("Prog1", "A1sg"): ["okuyorum"],
        ("Neg", "Prog1", "A1sg"): ["okumuyorum"],
        ("Neg", "Imp", "A2sg"): ["okuma", "okumasana"],
        ("Fut", "A3pl"): ["okuyacaklar"],
        ("Aor", "A1pl"): ["okuruz"],
    }
    for morphemes, generated in expected.items():
        assert words(analyzer.generate("oku", morphemes)) == generated


def test_empty_morpheme_ids_are_skipped(analyzer):
    parses = analyzer.generate_from_item("okumak_Verb", ["", "Past", "A1sg"])
    assert words(parses) == ["okudum"]


def test_unknown_morphemes_and_items_are_errors(analyzer):
    with pytest.raises(ValueError, match='Unknown morpheme "Xyz"'):
        analyzer.generate("elma", ["Xyz"])
    with pytest.raises(ValueError, match='Unknown dictionary item "elma_Verb"'):
        analyzer.generate_from_item("elma_Verb", ["Dat"])


def test_the_formatter_writes_the_generated_analyses():
    analyzer = MorphAnalyzer(formatter="UD")
    parse = analyzer.generate_from_item("kitap_Noun", ["A3pl", "Abl"])[0]
    assert parse.word == "kitaplardan"
    assert parse.formatted == "Case=Abl|Number=Plur|Person=3"


def test_informal_morphemes_need_the_informal_analyzer():
    morphemes = ["Prog1_Informal", "A1sg"]
    with pytest.raises(ValueError, match="Prog1_Informal"):
        MorphAnalyzer().generate_from_item("gelmek_Verb", morphemes)
    informal = MorphAnalyzer(informal=True)
    parses = informal.generate_from_item("gelmek_Verb", morphemes)
    assert words(parses) == ["geliyom", "geliom", "geliorum"]


def test_words_of_added_dictionaries_are_generated(tmp_path):
    path = tmp_path / "words.dict"
    path.write_text("pırtıbık\n", encoding="utf8")
    analyzer = MorphAnalyzer()
    # Words of items added after a first generation are generated too.
    assert words(analyzer.generate_from_item("kitap_Noun", ["Dat"])) == ["kitaba"]
    analyzer.add_dictionary(str(path))
    parses = analyzer.generate_from_item("pırtıbık_Noun", ["A3pl", "Dat"])
    assert words(parses) == ["pırtıbıklara"]
