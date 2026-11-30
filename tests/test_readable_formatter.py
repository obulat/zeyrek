import pytest

from zeyrek.formatters import ReadableFormatter
from zeyrek.morphology import MorphAnalyzer
from zeyrek.morphotactics import morphemes
from zeyrek.terms import TERMS


@pytest.fixture(scope="module")
def analyzer():
    return MorphAnalyzer()


def formatted(analyzer, word, style):
    analyzer.formatter = ReadableFormatter(style)
    return [parse.formatted for parse in analyzer.analyze_word(word)]


@pytest.mark.parametrize(
    "id_", sorted(id_ for id_, morpheme in morphemes.items() if not morpheme.informal)
)
def test_every_morpheme_has_a_term_in_every_style(id_):
    term = TERMS.get(id_)
    assert term is not None, f"{id_} has no terms"
    for style, name in term._asdict().items():
        assert name, f"{id_} has no {style} term"


@pytest.mark.parametrize(
    ("word", "gloss"),
    [
        ("kitaplarımdan", "kitap-lar-ım-dan\nkitap-PL-1SG.POSS-ABL"),
        ("evdekiler", "ev-de-ki-ler\nev-LOC-REL-PL"),
        ("evdekiler", "ev-de-ki-ler\nev-LOC-REL-3PL"),
        ("geliyorum", "gel-iyor-um\ngel-PROG-1SG"),
        ("okuyacakmışsın", "oku-yacak-mış-sın\noku-FUT-EVID-2SG"),
        ("gelmişti", "gel-miş-ti\ngel-EVID-PST"),
        ("güzeldi", "güzel-di\ngüzel-PST"),
        ("evdeyim", "ev-de-yim\nev-LOC-1SG"),
        ("yazdırıldı", "yaz-dır-ıl-dı\nyaz-CAUS-PASS-PST"),
        ("gelsin", "gel-sin\ngel.IMP-3SG"),
        ("mısın", "mı-sın\nQ-2SG"),
    ],
)
def test_leipzig(analyzer, word, gloss):
    assert gloss in formatted(analyzer, word, "leipzig")


@pytest.mark.parametrize(
    ("word", "description"),
    [
        (
            "kitaplarımdan",
            (
                "kitap (isim) + -lar çokluk eki + -ım 1. tekil kişi iyelik eki"
                " + -dan ayrılma hâli eki"
            ),
        ),
        (
            "evdekiler",
            (
                "ev (isim) + -de bulunma hâli eki + -ki aitlik eki → sıfat → isim"
                " + -ler çokluk eki"
            ),
        ),
        (
            "evdekiler",
            (
                "ev (isim) + -de bulunma hâli eki + -ki aitlik eki → sıfat + ek-fiil"
                " + -ler 3. çoğul kişi eki"
            ),
        ),
        (
            "geliyorum",
            "gel (gelmek, fiil) + -iyor şimdiki zaman eki + -um 1. tekil kişi eki",
        ),
        (
            "okuyacakmışsın",
            (
                "oku (okumak, fiil) + -yacak gelecek zaman eki"
                " + -mış rivayet birleşik zamanı + -sın 2. tekil kişi eki"
            ),
        ),
        (
            "gelmişti",
            (
                "gel (gelmek, fiil) + -miş öğrenilen geçmiş zaman eki"
                " + -ti hikâye birleşik zamanı"
            ),
        ),
        ("güzeldi", "güzel (sıfat) + -di ek-fiilin görülen geçmiş zamanı"),
        (
            "evdeyim",
            "ev (isim) + -de bulunma hâli eki + ek-fiil + -yim 1. tekil kişi eki",
        ),
        (
            "yazdırıldı",
            (
                "yaz (yazmak, fiil) + -dır ettirgen çatı eki + -ıl edilgen çatı eki"
                " + -dı görülen geçmiş zaman eki"
            ),
        ),
        ("gelsin", "gel (gelmek, fiil) + emir kipi + -sin 3. tekil kişi eki"),
    ],
)
def test_turkish(analyzer, word, description):
    assert description in formatted(analyzer, word, "turkish")


@pytest.mark.parametrize(
    ("word", "description"),
    [
        (
            "kitaplarımdan",
            (
                "kitap (сущ.) + -lar аффикс мн. ч. + -ım аффикс принадлежности 1 л. ед. ч."
                " + -dan исходный падеж"
            ),
        ),
        (
            "evdekiler",
            (
                "ev (сущ.) + -de местный падеж + -ki аффикс отношения → прил. → сущ."
                " + -ler аффикс мн. ч."
            ),
        ),
        (
            "geliyorum",
            (
                "gel (gelmek, гл.) + -iyor настоящее время на -yor"
                " + -um аффикс сказуемости 1 л. ед. ч."
            ),
        ),
        (
            "okuyacakmışsın",
            (
                "oku (okumak, гл.) + -yacak будущее категорическое время"
                " + -mış связка imiş + -sın аффикс сказуемости 2 л. ед. ч."
            ),
        ),
        (
            "gelmişti",
            "gel (gelmek, гл.) + -miş прошедшее время на -mış + -ti связка idi",
        ),
        ("güzeldi", "güzel (прил.) + -di связка idi"),
        (
            "evdeyim",
            "ev (сущ.) + -de местный падеж + -yim аффикс сказуемости 1 л. ед. ч.",
        ),
        (
            "yazdırıldı",
            (
                "yaz (yazmak, гл.) + -dır понудительный залог + -ıl страдательный залог"
                " + -dı прошедшее категорическое время"
            ),
        ),
        (
            "geldik",
            (
                "gel (gelmek, гл.) + -di прошедшее категорическое время"
                " + -k личный аффикс 1 л. мн. ч."
            ),
        ),
    ],
)
def test_russian(analyzer, word, description):
    assert description in formatted(analyzer, word, "russian")


@pytest.mark.parametrize("style", ["leipzig", "turkish", "russian"])
def test_analyzer_formatter_names(style):
    formatter = MorphAnalyzer.formatters[style]()
    assert isinstance(formatter, ReadableFormatter)
    assert formatter.style == style


def test_analyzer_takes_a_style_name():
    parse = MorphAnalyzer(formatter="russian").analyze_word("evdeyim")[0]
    assert parse.formatted.startswith("ev (сущ.) + -de местный падеж")


def test_unknown_style():
    with pytest.raises(ValueError, match="Unknown style"):
        ReadableFormatter("latin")


@pytest.mark.parametrize(
    ("informal", "formal"), [("geliyom", "geliyorum"), ("yapcaz", "yapacağız")]
)
@pytest.mark.parametrize("style", ["leipzig", "turkish", "russian"])
def test_informal_morphemes_get_the_terms_of_formal_ones(informal, formal, style):
    analyzer = MorphAnalyzer(informal=True, formatter=style)
    informal_parts = analyzer.analyze_word(informal)[0].formatted
    formal_parts = analyzer.analyze_word(formal)[0].formatted

    def terms(text):
        # Drop the letters each morpheme adds, which differ, and keep the terms.
        if style == "leipzig":
            return text.split("\n")[1].split("-")[1:]
        return [part.split(" ", 1)[1] for part in text.split(" + ")[1:]]

    assert terms(informal_parts) == terms(formal_parts)
