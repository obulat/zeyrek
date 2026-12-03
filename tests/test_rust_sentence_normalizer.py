"""Parity tests for `zeyrek_rs.SentenceNormalizer`.

It must normalize the sentences as Zemberek does, and as `zeyrek.SentenceNormalizer`
does in Python.

Runs when zeyrek-rs is installed, as `uv sync` installs it.
"""

import random

import pytest

from tests.test_sentence_normalizer import ZEMBEREK_TESTS, assert_matches_zemberek
from zeyrek import SentenceNormalizer

pytest.importorskip("zeyrek_rs")


def test_runs_in_rust():
    assert SentenceNormalizer().uses_rust


def test_rust_matches_zemberek():
    assert_matches_zemberek(SentenceNormalizer())


@pytest.mark.parametrize(("sentence", "expected"), ZEMBEREK_TESTS)
def test_rust_normalize(sentence, expected):
    assert SentenceNormalizer().normalize(sentence) == expected


def noisy_sentences(seed: int, count: int) -> list[str]:
    """Sentences made of words of the test sentences, with letters dropped, doubled,
    swapped and stripped of their marks, and with spaces dropped and added."""
    rng = random.Random(seed)
    words = " ".join(sentence for sentence, _ in ZEMBEREK_TESTS).split()
    plain = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    sentences = []
    for _ in range(count):
        text = " ".join(rng.choices(words, k=rng.randint(1, 12)))
        chars = list(text)
        for _ in range(rng.randint(0, 4)):
            i = rng.randrange(len(chars))
            edit = rng.choice(["drop", "double", "swap", "space", "plain"])
            if edit == "drop":
                del chars[i]
            elif edit == "double":
                chars.insert(i, chars[i])
            elif edit == "swap" and i + 1 < len(chars):
                chars[i], chars[i + 1] = chars[i + 1], chars[i]
            elif edit == "space":
                chars.insert(i, " ")
            else:
                chars[i] = chars[i].translate(plain)
            if not chars:
                break
        sentences.append("".join(chars))
    return sentences


def test_rust_normalizes_as_python():
    rust = SentenceNormalizer()
    python = SentenceNormalizer(pure_python=True)
    for sentence in noisy_sentences(seed=5, count=300):
        assert rust.normalize(sentence) == python.normalize(sentence), repr(sentence)
