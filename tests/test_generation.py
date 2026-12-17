import pytest

from zeyrek import MorphAnalyzer


@pytest.fixture(scope="module")
def analyzer():
    return MorphAnalyzer()


def words(parses):
    return [parse.word for parse in parses]


@pytest.mark.parametrize(
    "morphemes", [["A3pl", "P1pl"], ["Noun", "A3pl", "P1pl"]], ids=str
)
def test_a_stem_gives_its_words_with_the_morphemes(analyzer, morphemes):
    (parse,) = analyzer.generate("elma", morphemes)
    assert parse.word == "elmalarımız"
    assert parse.formatted == "[elma:Noun] elma:Noun+lar:A3pl+ımız:P1pl"
    assert parse.lemma == "elma"
    assert parse.morphemes == ["Noun", "A3pl", "P1pl"]


# The cases of Zemberek's `WordGeneratorTest`, and some more.
@pytest.mark.parametrize("pure_python", [True, False])
@pytest.mark.parametrize(
    ("stem", "morphemes", "expected"),
    [
        ("elma", ["Dat"], ["elmaya"]),
        ("kitap", ["Dat"], ["kitaba"]),
        ("kitap", ["P1sg", "Acc"], ["kitabımı"]),
        ("oku", ["Prog1", "A1sg"], ["okuyorum"]),
        ("okumak", ["Prog1", "A1sg"], ["okuyorum"]),
        ("git", ["Prog1", "A3sg"], ["gidiyor"]),
        ("gitmek", ["Prog1", "A3sg"], ["gidiyor"]),
        # A stem that a word takes before a suffix, when no item has it as its lemma.
        ("gid", ["Prog1", "A3sg"], ["gidiyor"]),
        # "yemek" is a noun, and a verb with or without "-mek".
        ("yemek", ["Noun", "Dat"], ["yemeğe"]),
        ("yemek", ["Prog1"], ["yiyor"]),
        # "Ankara" is in the dictionaries with a capital letter.
        ("Ankara", ["Loc"], ["ankarada"]),
        ("ankara", ["Loc"], ["ankarada"]),
        # The plural of a compound drops the possessive suffix of its lemma.
        ("zeytinyağı", ["A3pl"], ["zeytinyağları"]),
        # "hala" is a noun, and the adverb "hâlâ" without its circumflexes.
        ("hala", ["Adv"], ["hala"]),
        # A lowercase stem gives a name and a word with circumflexes: "Erkan" and
        # "erkân", "Kağıt" and "kâğıt".
        ("erkan", ["Acc"], ["erkanı", "erkanı"]),
        ("kağıt", ["Dat"], ["kağıda", "kağıta", "kağıda"]),
        # The analyzer reads "bıtcoın" too, but it isn't a word to generate.
        ("bitcoin", ["Loc"], ["bitcoinde"]),
        ("elmaz", ["Dat"], []),
        ("", ["Dat"], []),
    ],
)
def test_a_stem_names_the_items_to_generate_from(
    pure_python, stem, morphemes, expected
):
    analyzer = MorphAnalyzer(pure_python=pure_python)
    assert words(analyzer.generate(stem, morphemes)) == expected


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
    assert words(analyzer.generate("kitap", ["Dat"])) == ["kitaba"]
    analyzer.add_dictionary(str(path))
    parses = analyzer.generate_from_item("pırtıbık_Noun", ["A3pl", "Dat"])
    assert words(parses) == ["pırtıbıklara"]
    assert words(analyzer.generate("pırtıbık", ["Acc"])) == ["pırtıbığı"]
