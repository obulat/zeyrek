"""Informal analysis, ported from Zemberek's InformalTurkishAnalysisTest."""

import pytest

from zeyrek.lexicon import RootLexicon
from zeyrek.morphology import MorphAnalyzer


def informal_analyzer(*lines):
    return MorphAnalyzer(lexicon=RootLexicon.from_lines(list(lines)), informal=True)


def tails(analyzer, word):
    return [" + ".join(parse.morphemes) for parse in analyzer.analyze_word(word)]


def ends_with(tail, morphemes):
    return tail == morphemes or tail.endswith(f" + {morphemes}")


@pytest.mark.parametrize(
    ("lines", "word", "morphemes"),
    [
        (["yazmak"], "yazıyom", "Verb + Prog1_Informal + A1sg"),
        (["yazmak"], "yazıyon", "Verb + Prog1_Informal + A2sg"),
        (["yazmak"], "yazıyosun", "Verb + Prog1_Informal + A2sg"),
        (["yazmak"], "yazıyo", "Verb + Prog1_Informal + A3sg"),
        (["yazmak"], "yazıyoz", "Verb + Prog1_Informal + A1pl"),
        (["yazmak"], "yazıyosunuz", "Verb + Prog1_Informal + A2pl"),
        (["yazmak"], "yazıyonuz", "Verb + Prog1_Informal + A2pl"),
        (["yazmak"], "yazıyolar", "Verb + Prog1_Informal + A3pl"),
        (["yazmak"], "yazıyosa", "Verb + Prog1_Informal + Cond + A3sg"),
        (["yazmak"], "yazıyomuş", "Verb + Prog1_Informal + Narr + A3sg"),
        (["bilmek [A:Aorist_I]"], "biliyosun", "Verb + Prog1_Informal + A2sg"),
        (["okumak"], "okuyom", "Verb + Prog1_Informal + A1sg"),
        (["okumak"], "okuyosun", "Verb + Prog1_Informal + A2sg"),
        (["aramak"], "arıyom", "Verb + Prog1_Informal + A1sg"),
        (["yürümek"], "yürüyo", "Verb + Prog1_Informal + A3sg"),
        (["denemek"], "deniyom", "Verb + Prog1_Informal + A1sg"),
        (["yazmak"], "yazmıyom", "Verb + Neg + Prog1_Informal + A1sg"),
        (["yazmak"], "yazamıyosun", "Verb + Unable + Prog1_Informal + A2sg"),
        (["aramak"], "aramıyolar", "Verb + Neg + Prog1_Informal + A3pl"),
        (["aramak"], "arayamıyoz", "Verb + Unable + Prog1_Informal + A1pl"),
        (["affetmek [A:Voicing]"], "affetmiyo", "Verb + Neg + Prog1_Informal + A3sg"),
        (
            ["affetmek [A:Voicing]"],
            "affedemiyo",
            "Verb + Unable + Prog1_Informal + A3sg",
        ),
        (["demek"], "diyo", "Verb + Prog1_Informal + A3sg"),
        (["yazmak"], "yazak", "Verb + Opt + A1pl_Informal"),
        (["yazmak"], "yazmayak", "Verb + Neg + Opt + A1pl_Informal"),
        (["yazmak"], "yazamayak", "Verb + Unable + Opt + A1pl_Informal"),
        (["etmek [A:Voicing]"], "edek", "Verb + Opt + A1pl_Informal"),
        (["yazmak"], "yazıom", "Verb + Prog1_Informal + A1sg"),
        (["yazmak"], "yazıo", "Verb + Prog1_Informal + A3sg"),
        (["yazmak"], "yazıorum", "Verb + Prog1_Informal + A1sg"),
        (["aramak"], "aramıoz", "Verb + Neg + Prog1_Informal + A1pl"),
        (["affetmek [A:Voicing]"], "affetmio", "Verb + Neg + Prog1_Informal + A3sg"),
        (["demek"], "dio", "Verb + Prog1_Informal + A3sg"),
        (["demek"], "dior", "Verb + Prog1_Informal + A3sg"),
    ],
)
def test_single_informal_analysis(lines, word, morphemes):
    [tail] = tails(informal_analyzer(*lines), word)
    assert ends_with(tail, morphemes)


@pytest.mark.parametrize(
    ("lines", "word", "morphemes"),
    [
        (["etmek [A:Voicing]"], "etmeyek", "Verb + Neg + Opt + A1pl_Informal"),
        (["etmek [A:Voicing]"], "edemeyek", "Verb + Unable + Opt + A1pl_Informal"),
        (["yazmak"], "yazacam", "Verb + Fut_Informal + A1sg"),
        (["yazmak"], "yazcam", "Verb + Fut_Informal + A1sg"),
        (["yazmak"], "yazcanız", "Verb + Fut_Informal + A2pl"),
        (["yazmak"], "yazıcam", "Verb + Fut_Informal + A1sg"),
        (["yazmak"], "yazmıycam", "Verb + Neg_Informal + Fut_Informal + A1sg"),
        (["yazmak"], "yazamıycam", "Verb + Unable_Informal + Fut_Informal + A1sg"),
        (["eğlenmek"], "eğlenicem", "Verb + Fut_Informal + A1sg"),
        (["etmek [A:Voicing]"], "edicem", "Verb + Fut_Informal + A1sg"),
        (["gitmek [A:Voicing]"], "gidicem", "Verb + Fut_Informal + A1sg"),
        (
            ["dinlemek", "dinlenmek"],
            "dinleniormuş",
            "Verb + Prog1_Informal + Narr + A3sg",
        ),
        (
            ["kalkmak"],
            "kalkcağını",
            "Verb + FutPart_Informal + Noun + A3sg + P3sg + Acc",
        ),
        (
            ["buluşmak"],
            "buluşabilceğimiz",
            "Verb + Able + Verb + FutPart_Informal + Adj + P1pl",
        ),
        (
            ["yapmak"],
            "yapmıycağını",
            "Verb + Neg_Informal + FutPart_Informal + Noun + A3sg + P3sg + Acc",
        ),
        (["gitmek [A:Voicing]"], "gidiceğim", "Verb + FutPart_Informal + Adj + P1sg"),
        (["demek"], "diyceği", "Verb + FutPart_Informal + Adj + P3sg"),
    ],
)
def test_informal_analysis(lines, word, morphemes):
    assert any(
        ends_with(tail, morphemes) for tail in tails(informal_analyzer(*lines), word)
    )


@pytest.mark.parametrize(
    ("lines", "word"),
    [
        (["bilmek [A:Aorist_I]"], "gitiyo"),
        (["bilmek [A:Aorist_I]"], "gidyo"),
        (["aramak"], "arayom"),
        (["aramak"], "ar"),
        (["aramak"], "ardım"),
    ],
)
def test_wrong_informal_forms_are_rejected(lines, word):
    assert tails(informal_analyzer(*lines), word) == ["Unk"]


@pytest.fixture(scope="module")
def analyzer():
    return MorphAnalyzer(informal=True)


# The analyses of Zemberek 0.20.1 with useInformalAnalysis.
@pytest.mark.parametrize(
    ("word", "formatted"),
    [
        ("geliyom", ["[gelmek:Verb] gel:Verb+iyo:Prog1_Informal+m:A1sg"]),
        ("okuyacam", ["[okumak:Verb] oku:Verb+yaca:Fut_Informal+m:A1sg"]),
        ("yapcaz", ["[yapmak:Verb] yap:Verb+ca:Fut_Informal+z:A1pl"]),
        (
            "gidicem",
            [
                "[gitmek:Verb] gid:Verb+ice:Fut_Informal+m:A1sg",
                "[gidi:Adj] gidi:Adj|ce:AsIf→Adj|Zero→Noun+A3sg+m:P1sg",
            ],
        ),
    ],
)
def test_informal_analysis_matches_zemberek(analyzer, word, formatted):
    assert [parse.formatted for parse in analyzer.analyze_word(word)] == formatted


def test_informal_analysis_is_off_by_default():
    analyzer = MorphAnalyzer(lexicon=RootLexicon.from_lines(["gelmek"]))
    assert analyzer.analyze_word("geliyom")[0].formatted == "Unk"


def test_informal_words_get_the_ud_features_of_formal_ones():
    lines = ["gelmek", "yazmak"]
    informal = MorphAnalyzer(
        lexicon=RootLexicon.from_lines(lines), informal=True, formatter="UD"
    )
    formal = MorphAnalyzer(lexicon=RootLexicon.from_lines(lines), formatter="UD")
    for informal_word, formal_word in [("geliyom", "geliyorum"), ("yazak", "yazalım")]:
        assert (
            informal.analyze_word(informal_word)[0].formatted
            == formal.analyze_word(formal_word)[0].formatted
        )


# The lexicon and words of Zemberek's `testInformalSurfaceConversion`.
CONVERSION_LEXICON = [
    "yazmak",
    "dinlenmek",
    "demek",
    "kalkmak",
    "buluşmak",
    "yapmak",
    "gitmek [A:Voicing]",
    "olmak [A:Aorist_I]",
    "görmek [A:Aorist_I]",
    "izlemek",
    "beklemek",
]


@pytest.mark.parametrize(
    ("ignore_diacritics", "word", "formal"),
    [
        (False, "yazıom", "yazıyorum"),
        (False, "dinleniormuş", "dinleniyormuş"),
        (False, "dio", "diyor"),
        (False, "kalkcağını", "kalkacağını"),
        (False, "buluşabilceğimiz", "buluşabileceğimiz"),
        (False, "yapmıycağını", "yapmayacağını"),
        (False, "olmucağını", "olmayacağını"),
        (False, "gidiceğim", "gideceğim"),
        (False, "diyceği", "diyeceği"),
        (False, "olmucak", "olmayacak"),
        (False, "olmıcak", "olmayacak"),
        (False, "görmicek", "görmeyecek"),
        (False, "görüceksin", "göreceksin"),
        (False, "olucak", "olacak"),
        (False, "izlemicek", "izlemeyecek"),
        (False, "izlicek", "izleyecek"),
        (False, "beklicem", "bekleyeceğim"),
        (False, "yapmıcam", "yapmayacağım"),
        (False, "yapamıcam", "yapamayacağım"),
        (True, "olmucaksiniz", "olmayacaksınız"),
        (True, "olmicak", "olmayacak"),
        (True, "ızlemıcek", "izlemeyecek"),
    ],
)
def test_an_analysis_of_an_informal_word_converts_to_the_formal_word(
    ignore_diacritics, word, formal
):
    analyzer = MorphAnalyzer(
        lexicon=RootLexicon.from_lines(CONVERSION_LEXICON),
        informal=True,
        ignore_diacritics=ignore_diacritics,
    )
    assert formal in [parse.word for parse in analyzer.to_formal(word) if parse]


def test_converted_analyses_have_the_formal_morphemes(analyzer):
    [parse] = analyzer.to_formal("yazmıycam")
    assert parse.word == "yazmayacağım"
    assert parse.morphemes == ["Verb", "Neg", "Fut", "A1sg"]
    assert parse.formatted == "[yazmak:Verb] yaz:Verb+ma:Neg+yacağ:Fut+ım:A1sg"


def test_formal_analyses_are_not_converted(analyzer):
    # "Gidicem" also has the formal analysis "gidi-ce-m", which keeps its parse.
    converted, formal = analyzer.to_formal("Gidicem")
    assert converted.word == "gideceğim"
    assert formal == analyzer.analyze_word("Gidicem")[1]
    assert analyzer.to_formal("xqz") == analyzer.analyze_word("xqz")


def test_an_analysis_whose_formal_morphemes_make_no_word_converts_to_none(analyzer):
    # The participle "-iceğ" made a verb has no formal word, as in Zemberek.
    assert analyzer.to_formal("gidiceğim")[-1] is None
    # Nor has a word whose item isn't in the lexicon.
    assert analyzer.to_formal("Zorbex'leşiyom") == [None]


def test_a_formal_analyzer_converts_nothing():
    analyzer = MorphAnalyzer()
    for word in ["yapıcam", "kitabı", "geliyorum"]:
        assert analyzer.to_formal(word) == analyzer.analyze_word(word)


@pytest.mark.parametrize(
    ("word", "formal"),
    [
        ("gidiceğim", "gideceğim"),
        ("yapmaycam", "yapmayacağım"),
        ("yapamaycağım", "yapamayacağım"),
        ("diycem", "diyeceğim"),
        ("yiycek", "yiyecek"),
        ("demiycem", "demeyeceğim"),
        ("diyim", "diyeyim"),
        ("kavurcam", "kavuracağım"),
    ],
)
def test_informal_futures_and_optatives(analyzer, word, formal):
    assert formal in [parse.word for parse in analyzer.to_formal(word) if parse]


def test_an_informal_negative_after_ability(analyzer):
    assert [parse.formatted for parse in analyzer.analyze_word("yapabilmiycem")] == [
        "[yapmak:Verb] yap:Verb|abil:Able→Verb+mi:Neg_Informal+yce:Fut_Informal+m:A1sg"
    ]
