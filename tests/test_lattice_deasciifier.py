"""Tests for `zeyrek.lattice_deasciifier` in Python, with the text Zemberek's
`LatticeDeasciifier` gives.

Each line of `lattice-deasciifier-zemberek.tsv` is a text and what Zemberek 0.21.0
makes of it: with `deasciify`, with `deasciifyKnownWords`, and with `deasciify` without
new circumflexes and with all of them. Line breaks and tabs in the texts are written
as "␤", "␍" and "␉".
"""

from pathlib import Path

import pytest

from zeyrek import CircumflexMode, LatticeDeasciifier

ZEMBEREK_OUTPUT = Path(__file__).parent / "data" / "lattice-deasciifier-zemberek.tsv"


def unescape(text: str) -> str:
    return text.replace("␤", "\n").replace("␍", "\r").replace("␉", "\t")


def zemberek_output() -> list[list[str]]:
    # Some texts have characters that `str.splitlines` splits at, such as U+2028.
    lines = ZEMBEREK_OUTPUT.read_text(encoding="utf-8").removesuffix("\n").split("\n")
    return [[unescape(column) for column in line.split("\t")] for line in lines]


def assert_matches_zemberek(deasciifier: LatticeDeasciifier):
    for (
        text,
        restored,
        known,
        without_circumflexes,
        with_circumflexes,
    ) in zemberek_output():
        assert deasciifier.deasciify(text) == restored, repr(text)
        assert deasciifier.deasciify_known_words(text) == known, repr(text)
        none = deasciifier.deasciify(text, CircumflexMode.NONE)
        assert none == without_circumflexes, repr(text)
        full = deasciifier.deasciify(text, CircumflexMode.FULL)
        assert full == with_circumflexes, repr(text)


@pytest.fixture(scope="module")
def deasciifier():
    return LatticeDeasciifier(pure_python=True)


def test_matches_zemberek(deasciifier):
    assert_matches_zemberek(deasciifier)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ISTANBUL karanliga gomuldu", "İSTANBUL karanlığa gömüldü"),
        ("ıstanbul ıyı mı", "istanbul iyi mi"),
        (
            "TUIK'in verilerine gore ODTU ve ITU'de ogrenciler artti.",
            "TÜİK'in verilerine göre ODTÜ ve İTÜ'de öğrenciler arttı.",
        ),
        ("3'uncu kez geldi, 6'sar elma aldik", "3'üncü kez geldi, 6'şar elma aldık"),
        ("coooook guzel olmus", "çoooook güzel olmuş"),
        (
            "covid19 ve mp3 dosyalari, @kullanici ve http://ornek.com/sayfa",
            "covid19 ve mp3 dosyaları, @kullanici ve http://ornek.com/sayfa",
        ),
        ("Emoji 😀 cok guzel 👍🏽 dedi", "Emoji 😀 çok güzel 👍🏽 dedi"),
        ("", ""),
        ("123 -- :)", "123 -- :)"),
    ],
)
def test_deasciify(deasciifier, text, expected):
    assert deasciifier.deasciify(text) == expected


def test_deasciify_writes_the_circumflexes_asked_for(deasciifier):
    text = "Ruzgar sert esiyor ama hala disarida"
    assert deasciifier.deasciify(text) == "Rüzgar sert esiyor ama hâlâ dışarıda"
    none = deasciifier.deasciify(text, CircumflexMode.NONE)
    assert none == "Rüzgar sert esiyor ama hala dışarıda"
    full = deasciifier.deasciify(text, CircumflexMode.FULL)
    assert full == "Rüzgâr sert esiyor ama hâlâ dışarıda"


def test_deasciify_known_words_keeps_the_other_words(deasciifier):
    text = "gelemiyom bugun, yapcam yarin, napiyosun"
    assert deasciifier.deasciify(text) == "gelemiyom bugün, yapcam yarın, napıyosun"
    known = deasciifier.deasciify_known_words(text)
    assert known == "gelemiyom bugün, yapcam yarın, napiyosun"


def test_deasciify_rejects_an_unknown_circumflex_mode(deasciifier):
    with pytest.raises(ValueError, match="FULL"):
        deasciifier.deasciify("hala", "FULL")


def test_pure_python_environment_variable_turns_rust_off(monkeypatch):
    monkeypatch.setenv("ZEYREK_PURE_PYTHON", "1")
    assert not LatticeDeasciifier().uses_rust


@pytest.mark.parametrize("text", ["cok \ud800 guzel", "cok \ud800 guzel 😀"])
def test_deasciify_rejects_a_lone_surrogate(deasciifier, text):
    with pytest.raises(UnicodeEncodeError):
        deasciifier.deasciify(text)


# Trying each one-letter change of a word like this took time quadratic in its length.
def test_a_word_longer_than_any_turkish_word_is_deasciified(deasciifier):
    assert deasciifier.deasciify("cocuk" * 1000) == "çocuk" * 1000
