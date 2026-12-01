"""Checks that the tokenizer and the sentence extractor of zeyrek-core give the
tokens and sentences of `zeyrek.tokenization`, on news sentences and on texts made
of pieces that each rule of the lexer matches, with the characters around them.

Runs when zeyrek-core is installed, with `uv sync --extra fast`.
"""

import random
from pathlib import Path

import pytest

from zeyrek.tokenization import _RESOURCES, sentence_spans, tokenize

zeyrek_core = pytest.importorskip("zeyrek_core")

GOLD = Path(__file__).parent / "data" / "disambiguation-gold.txt"

# Pieces of text that the rules of the lexer match, and the characters that end
# their matches or make them longer.
PIECES = [
    *"abcçğıöşüâîûxwqABCÇĞIİÖŞÜÂÎÛXWQ0123456789",
    *" \t\u00a0\n\r\x1c\u2007\u202f",
    *".,;:!?…'’\"“”«»‘-–—/\\()[]{}^<>=%$&*+@#~`|_°±×÷§©®™℠₺€£¥",
    *"²٣½Ⅳ✓→★☀❤😀👍🏽🇹🇷\u200d\ufe0f",
    "Prof", "Dr", "vb", "bkz", "Av", "T.C", "ABD", "İst", "Ltd", "Şti", "sn", "No",
    "ali", "Ali", "kitap", "Ankara", "İstanbul", "ev", "geldi", "nin", "'nin", "’da",
    "'ı", "XIV", "VI", "MMXXI", "IV.", "H.T.", "A.Ş.", "f16", "e-posta", "3,5", "-3",
    "+90", "1.000.000", "10:30", "23.59", "12/05/2024", "1.5.1999", "3/4", "1e5",
    "%50", "http://", "https://", "www.", ".com", ".com.tr", ".org", "/a?b=1",
    "a@b.com", "#etiket", "@ali", "<meta>", ":)", ":-D", "<3", ";‑)", "¯\\_(ツ)_/¯",
    "\\o/", "O_o", "...", "(!)", "(?)", "...!", "?!", "2.", "3.'ü", "  ", ". ", "! ",
]  # fmt: skip


def core_tokenizer() -> "zeyrek_core.Tokenizer":
    return zeyrek_core.Tokenizer(
        (_RESOURCES / "abbreviations.txt").read_text("utf8"),
        (_RESOURCES / "sentence-boundary-model.bin").read_bytes(),
    )


def gold_sentences() -> list[str]:
    lines = GOLD.read_text("utf8").splitlines()
    return [line[2:] for line in lines if line.startswith("S:")]


def made_texts(count: int, seed: int) -> list[str]:
    rng = random.Random(seed)
    return ["".join(rng.choices(PIECES, k=rng.randint(1, 30))) for _ in range(count)]


def python_tokens(text: str, keep_spaces: bool) -> list[tuple]:
    return [
        (token.text, token.type.value, token.start, token.end)
        for token in tokenize(text, keep_spaces)
    ]


def test_rust_tokenizer_gives_the_same_tokens():
    tokenizer = core_tokenizer()
    for text in gold_sentences() + made_texts(30_000, seed=12):
        for keep_spaces in (False, True):
            expected = python_tokens(text, keep_spaces)
            assert tokenizer.tokenize(text, keep_spaces) == expected, repr(text)


def test_rust_sentence_extractor_gives_the_same_sentences():
    tokenizer = core_tokenizer()
    gold = gold_sentences()
    rng = random.Random(13)
    paragraphs = [" ".join(rng.sample(gold, rng.randint(1, 5))) for _ in range(200)]
    texts = ["\n".join(paragraphs), *made_texts(30_000, seed=14)]
    for text in texts:
        assert tokenizer.sentence_spans(text) == sentence_spans(text), repr(text)
