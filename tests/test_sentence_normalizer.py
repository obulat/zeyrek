"""Tests for `zeyrek.SentenceNormalizer` in Python, with the sentences Zemberek's
`TurkishSentenceNormalizer` gives.

Each line of `sentence-normalizer-zemberek.tsv` is a sentence and what Zemberek
0.21.0 makes of it, or 0.22.0 where its dictionaries change that. The sentences are those of Zemberek's normalizer tests and
examples, and sentences of Zemberek's sentence boundary test text, as they are and
typed without Turkish letters, informally, with typos, with words split and joined,
in other casings and as on social media.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from tests.pyodide import needs_threads
from zeyrek import SentenceNormalizer, normalization

ZEMBEREK_OUTPUT = Path(__file__).parent / "data" / "sentence-normalizer-zemberek.tsv"


def zemberek_output() -> list[list[str]]:
    lines = ZEMBEREK_OUTPUT.read_text(encoding="utf-8").removesuffix("\n").split("\n")
    return [line.split("\t") for line in lines]


def assert_matches_zemberek(normalizer: SentenceNormalizer):
    for sentence, normalized in zemberek_output():
        assert normalizer.normalize(sentence) == normalized, repr(sentence)


# The sentences of Zemberek's `TurkishSentenceNormalizerTest` and of the tests of
# `SpanLatticePerceptronNormalizerTest` that use the bundled model.
ZEMBEREK_TESTS = [
    ("", ""),
    ("   ", "   "),
    (" ", " "),
    ("merhaba dünya", "merhaba dünya"),
    ("Slm bugun geliyomusun?", "Selam bugün geliyor musun?"),
    ("hediyye ettimm🥰", "hediye ettim 🥰"),
    ("hediyye etdim🥰", "hediye ettim 🥰"),
    ("güzel👍teşekkürler🙏", "güzel 👍 teşekkürler 🙏"),
    ("kötü😡ama ucuz", "kötü 😡 ama ucuz"),
    ("iyi❤", "iyi ❤"),
    ("iyi❤️", "iyi ❤️"),
    ("😂😂😂 cok guzel olmus", "😂😂😂 çok güzel olmuş"),
    (
        "Tmm, yarin havuza giricem ve aksama kadar yaticam :)",
        "Tamam, yarın havuza gireceğim ve akşama kadar yatacağım :)",
    ),
    ("evett", "evet"),
    ("saat 3 de", "saat 3'te"),
    ("saat 3 de.", "saat 3'te."),
    ("2007 den", "2007'den"),
    ("4 den", "4'ten"),
    ("5 inci", "5'inci"),
    ("2 inci", "2'nci"),
    ("3 ile 5", "3 ile 5"),
    ("2 ya da 3", "2 ya da 3"),
    ("5kg elma aldım", "5 kg elma aldım"),
    ("10km yol", "10 km yol"),
    (
        "Yüküm Tunis limanından Jeddah ve Rades üzerinden gidecek",
        "Yüküm Tunis limanından Jeddah ve Rades üzerinden gidecek",
    ),
    ("iki palet Goods hazır", "iki palet Goods hazır"),
    ("Yüküm Izmir limanından gidecek", "Yüküm İzmir limanından gidecek"),
    ("msajı geldi", "mesajı geldi"),
    ("yınede", "yine de"),
    ("ankra geldi", "Ankara geldi"),
    ("dökuyorsunuz", "döküyorsunuz"),
    ("söküooo", "söküyor"),
    (
        "gercek mı bu? Yuh! Artık unutulması bile beklenmiyo",
        "Gerçek mi bu? Yuh! Artık unutulması bile beklenmiyor",
    ),
    (
        "yok hocam kesınlıkle oyle birşey yok",
        "yok hocam kesinlikle öyle bir şey yok",
    ),
    ("Slm bugun geliyomusun :)", "Selam bugün geliyor musun :)"),
    ("Bu sistem alınır mi?", "Bu sistem alınır mı?"),
    (
        "yarın bende gelicem ama saat 7 de orda olurmusun bilmiyom",
        "yarın ben de geleceğim ama saat 7'de orada olur musun bilmiyorum",
    ),
    (
        "Slm bugun geliyomusun? yarin 14te gorusuruz.",
        "Selam bugün geliyor musun? Yarın 14'te görüşürüz.",
    ),
    ("urun harika. cok begendim.", "Ürün harika. Çok beğendim."),
    ("elmanin suyunu sik.", "elmanın suyunu sık."),
    ("elbise cok sik duruyor.", "elbise çok şık duruyor."),
    ("cok canim sikildi.", "çok canım sıkıldı."),
    ("asansorde sikistik.", "asansörde sıkıştık."),
    ("Çocuğun kemerini sik.", "Çocuğun kemerini sık."),
    ("bok gibi olmus.", "bok gibi olmuş."),
]


@pytest.fixture(scope="module")
def normalizer():
    return SentenceNormalizer(pure_python=True)


def test_matches_zemberek(normalizer):
    assert_matches_zemberek(normalizer)


@pytest.mark.parametrize(("sentence", "expected"), ZEMBEREK_TESTS)
def test_normalize(normalizer, sentence, expected):
    assert normalizer.normalize(sentence) == expected


def test_normalize_writes_no_vulgar_word_that_isnt_there(normalizer):
    normalized = normalizer.normalize("orosp pezevnk sikmk gotun tasak boook.")
    for vulgar in ["orospu", "pezevenk", "sikmek", "götün", "taşak", "bok"]:
        assert vulgar not in normalized.lower()


def test_pure_python_environment_variable_turns_rust_off(monkeypatch):
    monkeypatch.setenv("ZEYREK_PURE_PYTHON", "1")
    assert not SentenceNormalizer().uses_rust


@needs_threads
def test_threads_load_the_python_models_once(monkeypatch):
    loads = []

    class Normalizer:
        def __init__(self):
            loads.append(self)
            time.sleep(0.05)

        def normalize(self, sentence):
            return sentence

    monkeypatch.setattr(normalization, "_Normalizer", Normalizer)
    monkeypatch.setattr(SentenceNormalizer, "_python", None)
    normalizer = SentenceNormalizer(pure_python=True)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(normalizer.normalize, ["bir", "iki"] * 4))
    assert len(loads) == 1
