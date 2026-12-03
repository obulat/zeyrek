"""Parity tests for `zeyrek_core.deasciify`.

It must restore the same letters as `zeyrek.deasciifier.deasciify` at each context size
tested.

Runs when zeyrek-core is installed, with `uv sync --extra fast`.
"""

import random
from pathlib import Path

import pytest

from tests.test_rust_core import first_10k
from tests.test_rust_tokenization import gold_sentences, made_texts
from zeyrek.deasciifier import deasciify

zeyrek_core = pytest.importorskip("zeyrek_core")

ZEMBEREK_OUTPUT = Path(__file__).parent / "data" / "deasciifier-zemberek.tsv"
ASCII = str.maketrans("çÇğĞöÖıİşŞüÜ", "cCgGoOiIsSuU")


def texts(seed: int) -> list[str]:
    """Texts to deasciify. They're the inputs of Zemberek's deasciifier output file,
    Turkish sentences as they are, in ASCII and in uppercase ASCII, and random strings.
    The random strings mix ASCII and Turkish letters with other scripts, digits and
    punctuation. `made_texts` adds texts with any characters."""
    rng = random.Random(seed)
    zemberek = [
        line.split("\t")[0]
        for line in ZEMBEREK_OUTPUT.read_text(encoding="utf-8").splitlines()
    ]
    words = first_10k()
    sentences = [" ".join(rng.choices(words, k=rng.randint(1, 20))) for _ in range(500)]
    turkish = [*gold_sentences(), *sentences]
    letters = "cCgGoOuUiIsSçÇğĞöÖüÜıİşŞaeAEkKlLmMnNrRtTyYzZxXwW éÉßЖж1234.,;:'\"-!?\t\n"
    noise = ["".join(rng.choices(letters, k=rng.randint(0, 60))) for _ in range(2000)]
    return [
        *zemberek,
        *turkish,
        *[text.translate(ASCII) for text in turkish],
        *[text.upper().translate(ASCII) for text in turkish[:200]],
        *noise,
        *made_texts(500, seed),
    ]


@pytest.mark.parametrize("context_size", [10, 0, 1, 3, 20])
def test_rust_deasciifies_as_python(context_size):
    for text in texts(seed=26):
        expected = deasciify(text, context_size)
        assert zeyrek_core.deasciify(text, context_size) == expected, repr(text)


def test_rust_deasciifies_with_python_defaults():
    text = "Kitabimizdaymis, ogretmenimiz soyledi."
    assert zeyrek_core.deasciify(text) == deasciify(text)
