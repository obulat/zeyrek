from collections import Counter, defaultdict
from pathlib import Path

import pytest

from zeyrek.formatters import (
    ApertiumFormatter,
    ConlluFormatter,
    SegmentedFormatter,
    StrictOflazerFormatter,
    UniMorphFormatter,
)
from zeyrek.morphology import MorphAnalyzer


@pytest.fixture(scope="module")
def analyzer():
    return MorphAnalyzer(formatter="UD")


def adjective_features(analyzer, word):
    return [
        parse.formatted
        for parse in analyzer.analyze_word(word)
        if parse.morphemes[0] == "Adj"
    ]


@pytest.mark.parametrize(
    ("word", "features"),
    [
        ("ek", "_"),
        ("kırmızıya", "Case=Dat|Number=Sing|Person=3"),
        (
            "güzeldi",
            "Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Polarity=Pos|Tense=Past",
        ),
    ],
)
def test_ud_features_of_adjectives(analyzer, word, features):
    assert features in adjective_features(analyzer, word)


def test_ud_formatter_does_not_fall_back_to_default_format(analyzer):
    # https://github.com/obulat/zeyrek/issues/41
    sentence = (
        "Ek olarak yaşlılar birbirleriyle sosyalleşebilsin ve Amerikan hayatının "
        "aktif üyeleri olarak kalabilsinler diye birçok topluluk kurulmuştur."
    )
    for word in sentence.rstrip(".").split():
        for parse in analyzer.analyze_word(word):
            if parse.morphemes[0] == "Adj":
                assert not parse.formatted.startswith("["), (word, parse.formatted)


def ud_features(analyzer, word, morphemes):
    return [
        parse.formatted
        for parse in analyzer.analyze_word(word)
        if parse.morphemes == morphemes
    ]


@pytest.mark.parametrize(
    ("word", "morphemes", "features"),
    [
        (
            "güzeldi",
            ["Noun", "A3sg", "Zero", "Verb", "Past", "A3sg"],
            "Aspect=Perf|Mood=Ind|Number=Sing|Person=3|Polarity=Pos|Tense=Past",
        ),
        (
            "evdeyim",
            ["Noun", "A3sg", "Loc", "Zero", "Verb", "Pres", "A1sg"],
            "Aspect=Perf|Case=Loc|Mood=Ind|Number=Sing|Person=1|Polarity=Pos|Tense=Pres",
        ),
    ],
)
def test_ud_features_of_a_noun_that_becomes_a_verb(analyzer, word, morphemes, features):
    assert ud_features(analyzer, word, morphemes) == [features]


@pytest.mark.parametrize(
    ("morphemes", "features"),
    [
        (
            ["Noun", "A3sg", "Loc", "Rel", "Adj", "Zero", "Noun", "A3pl"],
            "Case=Nom|Number=Plur|Person=3",
        ),
        (
            ["Noun", "A3sg", "Loc", "Rel", "Adj", "Zero", "Verb", "Pres", "A3pl"],
            "Aspect=Perf|Mood=Ind|Number=Plur|Person=3|Polarity=Pos|Tense=Pres",
        ),
    ],
)
def test_ud_case_before_a_derivation_is_dropped(analyzer, morphemes, features):
    assert ud_features(analyzer, "evdekiler", morphemes) == [features]


def test_ud_future_tense_with_evidential(analyzer):
    assert ud_features(analyzer, "okuyacakmışsın", ["Verb", "Fut", "Narr", "A2sg"]) == [
        "Aspect=Perf|Evident=Nfh|Mood=Ind|Number=Sing|Person=2|Polarity=Pos|Tense=Fut"
    ]


# The outputs of Zemberek's AnalysisFormatterTest.
@pytest.mark.parametrize(
    ("formatter", "word", "formatted"),
    [
        ("lexical", "kitaplarda", "[kitap:Noun] Noun+A3pl+Loc"),
        ("lexical", "kitapsız", "[kitap:Noun] Noun+A3sg|Without→Adj"),
        ("lexical", "kitaplardaymış", "[kitap:Noun] Noun+A3pl+Loc|Zero→Verb+Narr+A3sg"),
        ("lexical", "okut", "[okumak:Verb] Verb|Caus→Verb+Imp+A2sg"),
        ("morphemes", "okut", "Verb|Caus→Verb+Imp+A2sg"),
        ("oflazer", "kitaplarda", "kitap+Noun+A3pl+Loc"),
        ("oflazer", "kitapsız", "kitap+Noun+A3sg^DB+Adj+Without"),
        ("oflazer", "kitaplardaymış", "kitap+Noun+A3pl+Loc^DB+Verb+Zero+Narr+A3sg"),
        ("oflazer", "okut", "oku+Verb^DB+Verb+Caus+Imp+A2sg"),
        ("oflazer", "ankara", "ankara+Noun+Prop+A3sg"),
        ("oflazer", "hızla", "hızla+Adverb"),
        ("surface_sequence", "kitaplarda", "kitap lar da"),
        ("surface_sequence", "kitaplardaymış", "kitap lar da ymış"),
        ("surface_sequence", "okut", "oku t"),
        ("lexical_sequence", "kitaba", "Noun + A3sg + Dat"),
        ("sequence", "kitaba", "kitab:Noun + A3sg + a:Dat"),
        ("stem_ending", "kitabımdaki", "kitab-ımdaki"),
        ("stem_ending", "kitap", "kitap-"),
        (
            "conllu",
            "kitaplarımızdan",
            (
                "kitap\tNOUN\t_\t"
                "Case=Abl|Number=Plur|Number[psor]=Plur|Person=3|Person[psor]=1"
            ),
        ),
        (
            "conllu",
            "gidiyor",
            "git\tVERB\t_\tAspect=Prog|Number=Sing|Person=3|Polarity=Pos|Tense=Pres",
        ),
        ("apertium", "kitaplarımızdan", "kitap<n><pl><px1pl><abl>"),
        ("apertium", "gidiyor", "git<v><prog><p3><sg>"),
        ("unimorph", "kitaplarımızdan", "kitap\tkitaplarımızdan\tN;ABL;PL;PSS1P"),
        ("unimorph", "gidiyor", "gitmek\tgidiyor\tV;IND;PRS;PROG;3;SG;POS;DECL"),
        ("oflazer_strict", "kitaplarımızdan", "kitap+Noun+A3pl+P1pl+Abl"),
        ("oflazer_strict", "gidiyor", "git+Verb+Pos+Prog1+A3sg"),
        ("canonical_surface_sequence", "kitaplarımızdan", "kitap lar ımız dan"),
        ("canonical_surface_sequence", "gidiyor", "git iyor"),
    ],
)
def test_zemberek_formats(formatter, word, formatted):
    analyzer = MorphAnalyzer(formatter=formatter)
    assert analyzer.analyze_word(word)[0].formatted == formatted


# Zemberek 0.22.0's output for every analysis of words that between them have every
# feature, tag and tag pair that Zemberek writes for the 10,000 most frequent words.
# Each line is a word, then CoNLL-U for BOUN and for IMST, Apertium and UniMorph.
ZEMBEREK_FORMATS = Path(__file__).parent / "data" / "formats-zemberek.tsv"
ZEMBEREK_COLUMNS = {
    "boun": (1, 5),
    "imst": (5, 9),
    "apertium": (9, 10),
    "unimorph": (10, 13),
}


# The start of the Apertium output of readings that zeyrek leaves out: "iki" as an abbreviation and
# "onunla" as a demonstrative; see docs/zemberek.md. "yanısıra" has another tag.
DIFFERENT_IN_ZEYREK = {
    ("iki", "Iki"),
    ("ikili", "Iki"),
    ("ikisi", "Iki"),
    ("ikiye", "Iki"),
    ("onunla", "o<prn><dem>"),
    ("yanısıra", "yanısıra"),
}


def zemberek_formats(column: str) -> dict[str, list[str]]:
    start, end = ZEMBEREK_COLUMNS[column]
    formats = defaultdict(list)
    for line in ZEMBEREK_FORMATS.read_text("utf8").splitlines():
        columns = line.split("\t")
        if not any(
            word == columns[0] and columns[9].startswith(start)
            for word, start in DIFFERENT_IN_ZEYREK
        ):
            formats[columns[0]].append("\t".join(columns[start:end]))
    return formats


@pytest.mark.parametrize("pure_python", [True, False])
@pytest.mark.parametrize(
    ("column", "formatter"),
    [
        ("boun", ConlluFormatter()),
        ("imst", ConlluFormatter("imst")),
        ("apertium", ApertiumFormatter()),
        ("unimorph", UniMorphFormatter()),
    ],
)
def test_formats_write_what_zemberek_does(column, formatter, pure_python):
    analyzer = MorphAnalyzer(formatter=formatter, pure_python=pure_python)
    for word, expected in zemberek_formats(column).items():
        formatted = [parse.formatted for parse in analyzer.analyze_word(word)]
        # Zeyrek has a few analyses that Zemberek doesn't, such as the demonstrative
        # "o" in "onunkiler"; see "onsuz" in docs/zemberek.md.
        assert not Counter(expected) - Counter(formatted), word


def test_unimorph_without_lemma_and_surface():
    analyzer = MorphAnalyzer(formatter=UniMorphFormatter(add_lemma_and_surface=False))
    assert analyzer.analyze_word("kitaplarımızdan")[0].formatted == "N;ABL;PL;PSS1P"


def test_conllu_formatter_rejects_an_unknown_dialect():
    with pytest.raises(ValueError, match="dialect"):
        ConlluFormatter("ud")


# Zemberek 0.21.0's output for every analysis of words that between them have every
# tag and tag pair that its strict Oflazer formatter writes, in each dialect, for the
# 10,000 most frequent words and for tokens such as emails, dates and numbers. Each
# line is a word, the four dialects, then the two segmented formats.
ZEMBEREK_OFLAZER = Path(__file__).parent / "data" / "oflazer-zemberek.tsv"
OFLAZER_FORMATTERS = [
    StrictOflazerFormatter("oflazer94"),
    StrictOflazerFormatter("metu_sabanci"),
    StrictOflazerFormatter("sak2008"),
    StrictOflazerFormatter("starlang"),
    SegmentedFormatter(),
    SegmentedFormatter(" + "),
]


@pytest.mark.parametrize("pure_python", [True, False])
@pytest.mark.parametrize(
    ("column", "formatter"),
    enumerate(OFLAZER_FORMATTERS, start=1),
    ids=["oflazer94", "metu_sabanci", "sak2008", "starlang", "space", "plus"],
)
def test_oflazer_and_segmented_write_what_zemberek_does(column, formatter, pure_python):
    expected = defaultdict(list)
    for line in ZEMBEREK_OFLAZER.read_text("utf8").splitlines():
        columns = line.split("\t")
        expected[columns[0]].append(columns[column])
    analyzer = MorphAnalyzer(formatter=formatter, pure_python=pure_python)
    for word, formats in expected.items():
        formatted = [parse.formatted for parse in analyzer.analyze_word(word)]
        assert not Counter(formats) - Counter(formatted), word


def test_strict_oflazer_formatter_rejects_an_unknown_dialect():
    with pytest.raises(ValueError, match="dialect"):
        StrictOflazerFormatter("boun")


def test_segmented_formatter_rejects_an_unknown_separator():
    with pytest.raises(ValueError, match="separator"):
        SegmentedFormatter("-")


@pytest.mark.parametrize("pure_python", [True, False])
@pytest.mark.parametrize(
    ("word", "boun", "imst"),
    [
        (",", "Comma", "Punc"),
        ("?", "Ques", "Punc"),
        (";", "Punc", "Punc"),
        ("bir", "Indef", "Det"),
        ("bu", "Det", "Det"),
        ("ve", "Conj", "Conj"),
    ],
)
def test_conllu_xpos_follows_the_treebank(word, boun, imst, pure_python):
    for dialect, xpos in (("boun", boun), ("imst", imst)):
        analyzer = MorphAnalyzer(
            formatter=ConlluFormatter(dialect), pure_python=pure_python
        )
        formatted = [parse.formatted for parse in analyzer.analyze_word(word)]
        assert xpos in [columns.split("\t")[2] for columns in formatted]


@pytest.mark.parametrize("pure_python", [True, False])
def test_conllu_participle_used_as_a_noun_has_a_case_in_boun(pure_python):
    noun = (
        "gel\tVERB\tPtcp\tAspect=Perf|Case=Nom|Number=Sing|Number[psor]=Sing"
        "|Person=3|Person[psor]=1|Polarity=Pos|Tense=Past|VerbForm=Part"
    )
    adjective = noun.replace("Case=Nom|Number=Sing|", "").replace("|Person=3", "")
    boun, imst = (
        [
            parse.formatted
            for parse in MorphAnalyzer(
                formatter=ConlluFormatter(dialect), pure_python=pure_python
            ).analyze_word("geldiğim")
        ]
        for dialect in ("boun", "imst")
    )
    assert set(boun) == {noun, adjective}
    assert not any("Case=" in columns for columns in imst)
