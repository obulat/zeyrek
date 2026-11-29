"""Tests for `zeyrek.tokenization`, with the tokens and sentences Zemberek gives."""

import pytest

from zeyrek.tokenization import TokenType, sentences, sentences_of_paragraph, tokenize


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Ankara’da", [("Ankara’da", TokenType.WordWithSymbol)]),
        ("H.T.'nin", [("H.T.'nin", TokenType.AbbreviationWithDots)]),
        ("Prof. Dr.", [("Prof.", TokenType.Abbreviation), ("Dr.", TokenType.Abbreviation)]),
        ("2. kez", [("2.", TokenType.Number), ("kez", TokenType.Word)]),
        ("1.000.000 3,5'i -3", [
            ("1.000.000", TokenType.Number),
            ("3,5'i", TokenType.Number),
            ("-3", TokenType.Number),
        ]),
        ("10:30'da 23.59", [("10:30'da", TokenType.Time), ("23.59", TokenType.Time)]),
        ("12/05/2024", [("12/05/2024", TokenType.Date)]),
        ("%50", [("%50", TokenType.PercentNumeral)]),
        ("http://a.com/b?c=1", [("http://a.com/b?c=1", TokenType.URL)]),
        ("ali@a.com.tr", [("ali@a.com.tr", TokenType.Email)]),
        ("#etiket @ali", [("#etiket", TokenType.HashTag), ("@ali", TokenType.Mention)]),
        (":) 😀 ★", [
            (":)", TokenType.Emoticon),
            ("😀", TokenType.Emoji),
            ("★", TokenType.Emoji),
        ]),
        ("X. VI'ncı MMXXI", [
            ("X.", TokenType.RomanNumeral),
            ("VI'ncı", TokenType.RomanNumeral),
            ("MMXXI", TokenType.Word),
        ]),
        ("e-posta f16", [
            ("e-posta", TokenType.WordWithSymbol),
            ("f16", TokenType.WordAlphanumerical),
        ]),
        ('"Merhaba" “Tamam” ©', [
            ('"', TokenType.Punctuation),
            ("Merhaba", TokenType.Word),
            ('"', TokenType.Punctuation),
            ("“", TokenType.Punctuation),
            ("Tamam", TokenType.Word),
            ("”", TokenType.Punctuation),
            ("©", TokenType.Punctuation),
        ]),
        ("dün... (!)", [
            ("dün", TokenType.Word),
            ("...", TokenType.Punctuation),
            ("(!)", TokenType.Punctuation),
        ]),
        ("✓ →", [("✓", TokenType.UnknownWord), ("→", TokenType.UnknownWord)]),
    ],
)  # fmt: skip
def test_tokenize(text, expected):
    assert [(token.text, token.type) for token in tokenize(text)] == expected


def test_token_offsets():
    text = "Ali'nin  evi."
    assert [text[t.start : t.end] for t in tokenize(text)] == ["Ali'nin", "evi", "."]
    assert [t.type for t in tokenize(text, keep_spaces=True)][1] == TokenType.SpaceTab


@pytest.mark.parametrize(
    ("paragraph", "expected"),
    [
        (
            "Prof. Dr. Ali geldi. Saat 10.30'da gitti!",
            ["Prof. Dr. Ali geldi.", "Saat 10.30'da gitti!"],
        ),
        ("Saat 23.59. ABD'nin 1.000.000 doları var.", [
            "Saat 23.59.", "ABD'nin 1.000.000 doları var."
        ]),
        ('"Merhaba" dedi. Gitti.', ['"Merhaba" dedi.', "Gitti."]),
        ("Ne? Nasıl… Bilmem.", ["Ne?", "Nasıl…", "Bilmem."]),
        ("www.a.com.tr adresine bak.", ["www.a.com.tr adresine bak."]),
    ],
)  # fmt: skip
def test_sentences_of_paragraph(paragraph, expected):
    assert sentences_of_paragraph(paragraph) == expected


def test_sentences_split_paragraphs_at_line_breaks():
    assert sentences("Bir\nİki. Üç") == ["Bir", "İki.", "Üç"]
