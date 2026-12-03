"""Tests for `zeyrek.numbers`, with the results of Zemberek 0.21.0's `TurkishNumbers`."""

import pytest

from zeyrek import numbers

BIGGEST = (
    "dokuz yüz doksan dokuz katrilyon dokuz yüz doksan dokuz trilyon "
    "dokuz yüz doksan dokuz milyar dokuz yüz doksan dokuz milyon "
    "dokuz yüz doksan dokuz bin dokuz yüz doksan dokuz"
)


@pytest.mark.parametrize(
    ("number", "words"),
    [
        (0, "sıfır"),
        (1, "bir"),
        (11, "on bir"),
        (60, "altmış"),
        (101, "yüz bir"),
        (111, "yüz on bir"),
        (1000, "bin"),
        (1001, "bin bir"),
        (1100, "bin yüz"),
        (2000, "iki bin"),
        (101_000, "yüz bir bin"),
        (111_000, "yüz on bir bin"),
        (1_000_000, "bir milyon"),
        (1_001_000, "bir milyon bin"),
        (1_234_567, "bir milyon iki yüz otuz dört bin beş yüz altmış yedi"),
        (
            1_234_567_890,
            "bir milyar iki yüz otuz dört milyon beş yüz altmış yedi bin sekiz yüz doksan",
        ),
        (1_000_000_000_000_000, "bir katrilyon"),
        (999_999_999_999_999_999, BIGGEST),
        (-1, "eksi bir"),
        (-105, "eksi yüz beş"),
        (-999_999_999_999_999_999, "eksi " + BIGGEST),
    ],
)
def test_to_words(number, words):
    assert numbers.to_words(number) == words


@pytest.mark.parametrize("number", [10**18, -(10**18)])
def test_to_words_out_of_bounds(number):
    with pytest.raises(ValueError):
        numbers.to_words(number)


@pytest.mark.parametrize(
    ("digits", "words"),
    [
        ("0", "sıfır"),
        ("000", "sıfır sıfır sıfır"),
        ("0001", "sıfır sıfır sıfır bir"),
        ("1000", "bin"),
        ("0111000", "sıfır yüz on bir bin"),
        ("00111000", "sıfır sıfır yüz on bir bin"),
        ("+5", "beş"),
        ("++5", "beş"),
        ("-5", "eksi beş"),
        ("0-5", "sıfır eksi beş"),
        ("", ""),
        ("+", ""),
        ("٣", "üç"),
        ("00000000000000000000001", " ".join(["sıfır"] * 22 + ["bir"])),
        ("999999999999999999", BIGGEST),
    ],
)
def test_digits_to_words(digits, words):
    assert numbers.digits_to_words(digits) == words


@pytest.mark.parametrize(
    "digits",
    [
        "abc",
        "12a",
        "1 2",
        " 5",
        "1_000",
        "1000000000000000000",
        "9223372036854775808",
    ],
)
def test_digits_to_words_errors(digits):
    with pytest.raises(ValueError):
        numbers.digits_to_words(digits)


@pytest.mark.parametrize(
    ("number", "words"),
    [
        ("0.", "sıfırıncı"),
        ("1.", "birinci"),
        ("2", "ikinci"),
        ("40.", "kırkıncı"),
        ("100.", "yüzüncü"),
        ("101.", "yüz birinci"),
        ("1000.", "bininci"),
        ("1100.", "bin yüzüncü"),
        ("1000000000.", "bir milyarıncı"),
        ("10000000000000000.", "on katrilyonuncu"),
        ("-5.", "eksi beşinci"),
        ("+3.", "üçüncü"),
        ("5..", "beşinci"),
        ("1.5.", "birinci"),
    ],
)
def test_ordinal_to_words(number, words):
    assert numbers.ordinal_to_words(number) == words


@pytest.mark.parametrize("number", ["", ".", "a.", "1000000.", "2000000."])
def test_ordinal_to_words_errors(number):
    with pytest.raises(ValueError):
        numbers.ordinal_to_words(number)


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("bir", "birinci"),
        ("on", "onuncu"),
        ("katrilyon", "katrilyonuncu"),
        ("milyonun", "milyonuncu"),
        ("milyon", None),
        ("atmış", None),
        ("İki", None),
        ("onbir", None),
    ],
)
def test_ordinal(word, expected):
    assert numbers.ordinal(word) == expected


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("on bir", 11),
        ("  on   bir  ", 11),
        ("yüz bir", 101),
        ("sıfır", 0),
        ("bin", 1000),
        ("bin bir", 1001),
        ("bin yüz", 1100),
        ("atmış", 60),
        ("iki yüz bin", 200_000),
        ("yüz bin yüz", 100_100),
        ("on bin bir", 10_001),
        ("iki bin üç yüz kırk beş", 2345),
        ("bir milyon", 1_000_000),
        ("bir milyar iki milyon", 1_002_000_000),
        ("yüz katrilyon", 100_000_000_000_000_000),
        (BIGGEST, 999_999_999_999_999_999),
        (["seksen", "iki", "milyon", "iki"], 82_000_002),
        (["bin", "on", "iki"], 1012),
        ("", -1),
        ("   ", -1),
        (None, -1),
        ([], -1),
        (["on bir"], -1),
        ("bir bin", -1),
        ("bir yüz", -1),
        ("bir armut", -1),
        ("milyon", -1),
        ("iki milyon bir milyar", -1),
        ("on on", -1),
        ("yüz yüz", -1),
        ("bin bin", -1),
        ("iki iki", -1),
        ("sıfır sıfır", -1),
        ("bir sıfır", -1),
        ("On", -1),
        ("eksi beş", -1),
    ],
)
def test_to_number(text, number):
    assert numbers.to_number(text) == number


@pytest.mark.parametrize(
    ("word", "value"),
    [("sıfır", 0), ("bir", 1), ("atmış", 60), ("milyon", 10**6), ("katrilyon", 10**15)],
)
def test_number_word_value(word, value):
    assert numbers.number_word_value(word) == value


@pytest.mark.parametrize("word", ["", "Bir", "on bir", "armut"])
def test_number_word_value_errors(word):
    with pytest.raises(ValueError):
        numbers.number_word_value(word)


@pytest.mark.parametrize(
    ("words", "separate_connected", "expected"),
    [
        (
            ["hello", "bir", "on", "iki", "nokta", "otuz", "beş", "hello"],
            False,
            ["hello", "1", "10", "2", "nokta", "30", "5", "hello"],
        ),
        (["oniki", "atmış", "Bir"], False, ["oniki", "60", "Bir"]),
        (
            ["oniki", "otuzbeş", "ikiiii"],
            True,
            ["on", "iki", "otuz", "beş", "ikiiii"],
        ),
        (["atmış", "altmışbir", "Bir"], True, ["60", "altmış", "bir", "Bir"]),
        ([""], True, [""]),
    ],
)
def test_replace_number_words(words, separate_connected, expected):
    assert numbers.replace_number_words(words, separate_connected) == expected


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("on", ["on"]),
        ("onikibinaltıyüz", ["on", "iki", "bin", "altı", "yüz"]),
        ("birikiüç", ["bir", "iki", "üç"]),
        ("atmışbir", ["atmış", "bir"]),
        ("sıfırsıfır", ["sıfır", "sıfır"]),
        ("ikiiii", ["ikiiii"]),
        ("onx", ["onx"]),
        ("xbir", ["xbir"]),
        ("onxbir", ["onxbir"]),
        ("Oniki", ["Oniki"]),
        ("", [""]),
    ],
)
def test_separate_connected_numbers(word, expected):
    assert numbers.separate_connected_numbers(word) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("H12A5", ["H", "12", "A", "5"]),
        ("F16'ya", ["F", "16", "'ya"]),
        ("  a 12 b ", ["a", "12", "b"]),
        ("1A12'ye", ["1", "A", "12", "'ye"]),
        ("-12.5", ["-", "12", ".", "5"]),
        ("٣٤x", ["٣٤x"]),
        ("   ", []),
        ("", []),
    ],
)
def test_separate_numbers(text, expected):
    assert numbers.separate_numbers(text) == expected


@pytest.mark.parametrize(
    ("text", "has_number", "has_only_number"),
    [
        ("", False, False),
        ("abc", False, False),
        ("a1b", True, False),
        ("0123456789", True, True),
        (" 1", True, False),
        ("٣", False, False),
    ],
)
def test_has_number(text, has_number, has_only_number):
    assert numbers.has_number(text) == has_number
    assert numbers.has_only_number(text) == has_only_number


@pytest.mark.parametrize(
    ("numeral", "value"),
    [
        ("I", 1),
        ("IV", 4),
        ("iv", 4),
        ("Iv", 4),
        ("xxiv", 24),
        ("MCMLXXXVII", 1987),
        ("MMMCMXCIX", 3999),
        (None, -1),
        ("", -1),
        ("foo", -1),
        ("IIII", -1),
        ("VV", -1),
        ("VX", -1),
        ("MMMM", -1),
        ("İV", -1),
        ("ıv", -1),
    ],
)
def test_roman_to_decimal(numeral, value):
    assert numbers.roman_to_decimal(numeral) == value
