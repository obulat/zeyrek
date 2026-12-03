"""Tests for `zeyrek.hyphenation`, with the results of Zemberek 0.21.0's
`TurkishSyllableExtractor` and `TurkishHyphenator`."""

import pytest

from zeyrek.hyphenation import split_index, syllable_boundaries, syllables


@pytest.mark.parametrize(
    ("word", "default", "strict"),
    [
        ("merhaba", ["mer", "ha", "ba"], ["mer", "ha", "ba"]),
        ("kitap", ["ki", "tap"], ["ki", "tap"]),
        ("saat", ["sa", "at"], ["sa", "at"]),
        ("ağaç", ["a", "ğaç"], ["a", "ğaç"]),
        ("ilkokul", ["il", "ko", "kul"], ["il", "ko", "kul"]),
        ("abba", ["ab", "ba"], ["ab", "ba"]),
        ("ae", ["a", "e"], ["a", "e"]),
        ("a", ["a"], ["a"]),
        ("ev", ["ev"], ["ev"]),
        ("İstanbul", ["İs", "tan", "bul"], ["İs", "tan", "bul"]),
        ("Ilık", ["I", "lık"], ["I", "lık"]),
        ("AYAKKABI", ["A", "YAK", "KA", "BI"], ["A", "YAK", "KA", "BI"]),
        ("kâğıt", ["kâ", "ğıt"], ["kâ", "ğıt"]),
        ("âlem", ["â", "lem"], ["â", "lem"]),
        ("kredi", ["kre", "di"], ["kre", "di"]),
        ("stetoskop", ["ste", "tos", "kop"], ["ste", "tos", "kop"]),
        ("hello", ["hel", "lo"], ["hel", "lo"]),
        # Strict mode rejects a syllable that ends in two consonants, wherever it is.
        ("kart", ["kart"], []),
        ("kartlar", ["kart", "lar"], []),
        ("türkçe", ["türk", "çe"], []),
        ("yoğurt", ["yo", "ğurt"], []),
        ("kitapt", ["ki", "tapt"], []),
        ("abbba", ["abb", "ba"], []),
        ("mavimtrak", ["ma", "vimt", "rak"], []),
        ("kontrol", ["kont", "rol"], []),
        # Neither mode splits these.
        ("tren", [], []),
        ("spor", [], []),
        ("kral", [], []),
        ("tekst", [], []),
        ("ekstra", [], []),
        ("krank", [], []),
        ("strateji", [], []),
        ("angstrom", [], []),
        ("sfinks", [], []),
        ("world", [], []),
        ("dddaddd", [], []),
        ("bb", [], []),
        ("x", [], []),
        ("", [], []),
        # Digits, punctuation and spaces are consonants.
        ("2023", [], []),
        ("abc123", [], []),
        ("kitap.", ["ki", "tap."], []),
        ("o'nun", ["o'", "nun"], ["o'", "nun"]),
        ("Ankara'da", ["An", "ka", "ra'", "da"], ["An", "ka", "ra'", "da"]),
        ("e-posta", ["e-", "pos", "ta"], ["e-", "pos", "ta"]),
        ("a-b", ["a-b"], []),
        (
            "merhaba dünya",
            ["mer", "ha", "ba ", "dün", "ya"],
            ["mer", "ha", "ba ", "dün", "ya"],
        ),
    ],
)
def test_syllables(word, default, strict):
    assert syllables(word) == default
    assert syllables(word, strict=True) == strict


@pytest.mark.parametrize(
    ("word", "strict", "boundaries"),
    [
        ("merhaba", False, [0, 3, 5]),
        ("öğretmenlerimizden", False, [0, 2, 5, 8, 10, 12, 15]),
        ("Ankara'da", False, [0, 2, 4, 7]),
        ("kart", False, [0]),
        ("kart", True, []),
        ("tren", False, []),
        ("", False, []),
    ],
)
def test_syllable_boundaries(word, strict, boundaries):
    assert syllable_boundaries(word, strict) == boundaries


@pytest.mark.parametrize(
    ("word", "strict", "indices"),
    [
        ("merhaba", False, [-1, -1, -1, -1, -1, 3, 3, 5, 7, 7]),
        ("kitapt", False, [-1, -1, -1, -1, 2, 2, 2, 6, 6]),
        ("kitapt", True, [-1, -1, -1, -1, -1, -1, -1, 6, 6]),
        ("kartlar", False, [-1, -1, -1, -1, -1, -1, 4, 4, 7, 7]),
        ("aba", False, [-1, -1, -1, 1, 3, 3]),
        ("a", False, [-1, -1, 1, 1]),
        # A word that can't be split fits only whole.
        ("tren", False, [-1, -1, -1, -1, -1, 4, 4]),
        ("x", False, [-1, -1, 1, 1]),
        ("", False, [-1, 0, 0]),
    ],
)
def test_split_index_for_each_space(word, strict, indices):
    spaces = range(-1, len(word) + 2)
    assert [split_index(word, space, strict) for space in spaces] == indices
