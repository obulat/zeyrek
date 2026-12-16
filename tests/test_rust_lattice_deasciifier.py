"""Parity tests for `zeyrek_rs.LatticeDeasciifier`.

It must restore the texts Zemberek restores, and restore any text as
`zeyrek.LatticeDeasciifier` does in Python, in each circumflex mode.

Runs when zeyrek-rs is installed, as `uv sync` installs it.
"""

import random

import pytest

from tests.test_lattice_deasciifier import assert_matches_zemberek
from tests.test_rust_deasciifier import texts
from zeyrek import CircumflexMode, LatticeDeasciifier

zeyrek_rs = pytest.importorskip("zeyrek_rs")


@pytest.fixture(scope="module")
def deasciifier():
    return LatticeDeasciifier()


def test_runs_in_rust(deasciifier):
    assert deasciifier.uses_rust


def test_rust_matches_zemberek(deasciifier):
    assert_matches_zemberek(deasciifier)


def test_rust_deasciifies_as_python(deasciifier):
    python = LatticeDeasciifier(pure_python=True)
    # Python takes a few milliseconds a text, so only some of the texts are compared.
    for text in random.Random(21).sample(texts(seed=21), 400):
        assert deasciifier.deasciify_known_words(text) == python.deasciify_known_words(
            text
        ), repr(text)
        for mode in CircumflexMode:
            expected = python.deasciify(text, mode)
            assert deasciifier.deasciify(text, mode) == expected, (repr(text), mode)


def test_rust_deasciifies_a_word_longer_than_any_turkish_word(deasciifier):
    assert deasciifier.deasciify("cocuk" * 1000) == "çocuk" * 1000


def test_rust_rejects_an_unknown_circumflex_mode():
    with pytest.raises(ValueError, match="FULL"):
        zeyrek_rs.LatticeDeasciifier().deasciify("hala", "FULL")


@pytest.mark.parametrize("text", ["cok \ud800 guzel", "cok \ud800 guzel 😀"])
def test_rust_rejects_a_lone_surrogate(deasciifier, text):
    with pytest.raises(UnicodeEncodeError):
        deasciifier.deasciify(text)
