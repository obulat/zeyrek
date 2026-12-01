"""Tests for `zeyrek.deasciifier`, with the text Zemberek's `Deasciifier` gives."""

from pathlib import Path

import pytest

from zeyrek.deasciifier import deasciify

ZEMBEREK_OUTPUT = Path(__file__).parent / "data" / "deasciifier-zemberek.tsv"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Ogretmenlerimizden ogrendiklerimizi unutmayacagiz.",
            "Öğretmenlerimizden öğrendiklerimizi unutmayacağız.",
        ),
        (
            "Kitabimizdaymis, ogretmenimiz soyledi.",
            "Kitabımızdaymış, öğretmenimiz söyledi.",
        ),
        ("Gozluklerimi kaybettim.", "Gözlüklerimi kaybettim."),
        ("ISTANBUL karanliga gomuldu", "İSTANBUL karanlığa gömüldü"),
        ("Sisli", "Şişli"),
        ("ışık ve cocuk", "ışık ve çocuk"),
        ("", ""),
        ("123 -- :)", "123 -- :)"),
    ],
)
def test_deasciify(text, expected):
    assert deasciify(text) == expected


def test_deasciify_reads_fewer_letters_with_a_smaller_context():
    assert deasciify("cocuk") == "çocuk"
    assert deasciify("cocuk", context_size=0) == "çoçuk"


def test_deasciify_matches_zemberek():
    for line in ZEMBEREK_OUTPUT.read_text(encoding="utf-8").splitlines():
        text, expected = line.split("\t")
        assert deasciify(text) == expected
