"""Tests for `zeyrek.tokenization`, with the tokens and sentences Zemberek gives."""

import random
import re

import pytest

from zeyrek.tokenization import (
    _RULES,
    TokenType,
    is_one_token,
    sentence_spans,
    sentences,
    sentences_of_paragraph,
    tokenize,
)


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


@pytest.mark.parametrize("word", ["XIV", "Prof", "ABD", "kitaplarımızdan", "İSTANBUL"])
def test_a_word_of_only_letters_is_one_token(word):
    assert is_one_token(word)
    assert [token.text for token in tokenize(word)] == [word]


def test_words_of_only_letters_tokenize_to_themselves():
    letters = "abcçdefgğhıijklmnoöprsştuüvyzqwxâîûABCÇDEFGĞHIİJKLMNOÖPRSŞTUÜVYZQWXÂÎÛ"
    rng = random.Random(0)
    for _ in range(5000):
        word = "".join(rng.choice(letters) for _ in range(rng.randint(1, 12)))
        assert is_one_token(word)
        assert [token.text for token in tokenize(word)] == [word], word


@pytest.mark.parametrize(
    "text", ["Prof.", "kitap'ta", "10", "a-b", "kitap ve", "ж", ""]
)
def test_other_words_are_tokenized(text):
    assert not is_one_token(text)


@pytest.mark.parametrize(
    ("token_type", "start", "patterns"), _RULES, ids=[rule[0].name for rule in _RULES]
)
def test_each_rule_starts_with_its_start_characters(token_type, start, patterns):
    """The lexer tries a rule only at a character its `start` class has, so each of
    its patterns has to match only from such a character."""
    pools = [
        list("1259."),
        list("1259/:'a"),
        list("1259+-eE.,%'a"),
        list("a_5.@-"),
        list("a5_./") + ["www", "http://", "com", "tr"],
        list("aeıiouAEIİOÜçÇğĞşŞâîûXVIT0123456789 .'’-_"),
        list(
            " \t\u00a0\n\r_.,:;!?'’\"“”«»-/\\()[]{}^<>#@%+=*&$|~`°±×÷§–—₺€"
            "¯ツ\u200d\ufe0f😀👍🏽🇹🇷★→ж"
        ),
        list("oO_-:;=)(DP38|/\\<'") + ["¯\\_(ツ)_/¯"],
    ]
    rng = random.Random(0)
    compiled = [re.compile(pattern, re.DOTALL) for pattern in patterns]
    for _ in range(5000):
        pool = rng.choice(pools)
        text = "".join(rng.choices(pool, k=rng.randint(1, 12)))
        for position in range(len(text)):
            for pattern in compiled:
                if pattern.match(text, position):
                    assert re.fullmatch(start, text[position], re.DOTALL), (
                        pattern.pattern,
                        text[position:],
                    )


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


def test_sentence_spans_are_the_sentences_in_the_text():
    text = "  Bir.\r\n\nİki.  Üç!\n Dört"
    spans = sentence_spans(text)
    assert spans == [(2, 6), (9, 13), (15, 18), (20, 24)]
    assert [text[start:end] for start, end in spans] == sentences(text)


# Lexing a run like these, and splitting it into sentences, took time quadratic in its
# length.
@pytest.mark.parametrize("text", ["a." * 50_000, "a+" * 50_000])
def test_a_long_run_of_letters_and_separators_is_a_token_each(text):
    assert len(tokenize(text)) == len(text)


@pytest.mark.parametrize("text", ["!" * 100_000, "ab." * 30_000])
def test_a_long_run_of_sentence_ends_without_spaces_is_one_sentence(text):
    assert sentences(text) == [text]
