"""Tests for `zeyrek.langid`, with the results of Zemberek 0.21.0's `LanguageIdentifier`
for its `tr_group` models."""

import json
import pickle
import shutil
import sys
from importlib import resources
from pathlib import Path

import pytest

from zeyrek.langid import LanguageIdentifier, preprocess

ZEMBEREK_OUTPUT = Path(__file__).parent / "data" / "langid-zemberek.jsonl"
TR_GROUP = resources.files("zeyrek_langid_models") / "tr_group"
ZEMBEREK_RESULTS = [
    json.loads(line)
    for line in ZEMBEREK_OUTPUT.read_text(encoding="utf-8").splitlines()
]


@pytest.fixture(scope="module")
def identifier():
    return LanguageIdentifier()


def test_languages(identifier):
    assert identifier.languages == ["az", "de", "en", "ku", "ky", "tr", "uz"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Merhaba dünya ve tüm gezegenler.", "tr"),
        ("Hello world and all the planets.", "en"),
        ("Hallo Welt und alle Planeten.", "de"),
        ("Salam dünya və bütün planetlər.", "az"),
        ("Salom dunyo va barcha sayyoralar.", "uz"),
        ("Саламатсызбы дүйнө жана бардык планеталар.", "ky"),
        ("Silav dinya û hemû gerstêrk.", "ku"),
        ("Bonjour le monde et toutes les planètes.", "unk"),
        ("İSTANBUL'DA IŞIKLAR YANDI VE IRMAK AKTI", "tr"),
        ("ok 😀 🎉 güzel 👍", "tr"),
        ("ab", "unk"),
        ("", "unk"),
        ("1234567", "unk"),
        # Zemberek scores no trigram of a three-character text, so every model scores 0
        # and the first model in its hash map wins.
        ("abc", "de"),
    ],
)
def test_identify(identifier, text, expected):
    assert identifier.identify(text) == expected


def test_identify_with_fewer_samples_can_be_wrong(identifier):
    text = "Hello world and all the planets."
    assert identifier.identify(text, max_sample_count=50) == "en"
    assert identifier.identify(text, max_sample_count=10) == "ky"


def test_identify_fast_scores_text_of_only_digits(identifier):
    assert identifier.identify("1234567") == "unk"
    assert identifier.identify_fast("1234567") == "de"


@pytest.mark.parametrize(
    ("language", "expected"), [("tr", True), ("en", False), ("de", False)]
)
def test_contains_language(identifier, language, expected):
    text = "merhaba dünya ve tüm gezegenler Hola mundo y todos los planetas"
    assert identifier.contains_language(text, language, 20) is expected


def test_contains_language_needs_slices_of_ten_characters(identifier):
    with pytest.raises(ValueError, match="less than 10"):
        identifier.contains_language("merhaba dünya", "tr", 9)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Merhaba,  Dünya! 2024", "merhaba dünya! "),
        ("tab\there\x0bvertical\x0cform", "tab here vertical form"),
        # Java's \s is only ASCII whitespace.
        ("no break", "no break"),
        ("İSTANBUL", "i̇stanbul"),
    ],
)
def test_preprocess(text, expected):
    assert preprocess(text) == expected


@pytest.mark.parametrize(
    "result", ZEMBEREK_RESULTS, ids=[r["text"][:30] for r in ZEMBEREK_RESULTS]
)
def test_matches_zemberek(identifier, result):
    text = result["text"]
    assert identifier.identify(text) == result["identify"]
    assert identifier.identify(text, 10) == result["identify_10"]
    assert identifier.identify(text, 50) == result["identify_50"]
    assert identifier.identify_fast(text) == result["identify_fast"]
    assert identifier.identify_fast(text, 10) == result["identify_fast_10"]
    assert identifier.scores(text) == [tuple(score) for score in result["scores"]]
    for key, slice_size, samples in [
        ("contains_20", 20, -1),
        ("contains_50_10", 50, 10),
    ]:
        found = [
            language
            for language in identifier.languages
            if identifier.contains_language(text, language, slice_size, samples)
        ]
        assert found == result[key]


def test_scores_fast_keeps_the_best_models(identifier):
    text = "Mektup onun tarafından yazıldı ve dün akşam postaya verildi, yarın elinde olur."
    fast = identifier.scores_fast(text)
    assert len(fast) < len(identifier.scores(text))
    assert fast[0][0] == "tr"


def test_models_dir(tmp_path):
    for model in TR_GROUP.iterdir():
        if model.name.endswith(".clm"):
            shutil.copy(model, tmp_path)
    identifier = LanguageIdentifier(tmp_path)
    assert identifier.languages == ["az", "de", "en", "ku", "ky", "tr", "uz"]
    for result in ZEMBEREK_RESULTS[:20]:
        assert identifier.identify(result["text"]) == result["identify"]


def test_without_the_models_package(tmp_path, monkeypatch):
    shutil.copy(TR_GROUP / "tr.clm", tmp_path)
    shutil.copy(TR_GROUP / "en.clm", tmp_path)
    monkeypatch.setitem(sys.modules, "zeyrek_langid_models", None)
    with pytest.raises(ImportError, match=r"zeyrek\[langid\]"):
        LanguageIdentifier()
    assert LanguageIdentifier(tmp_path).languages == ["en", "tr"]


def test_models_dir_without_models(tmp_path):
    with pytest.raises(ValueError, match="no .clm models"):
        LanguageIdentifier(tmp_path)


def test_a_pickled_identifier_identifies_like_the_identifier(identifier):
    text = "Bugün hava çok güzel"
    identifier.identify(text)

    unpickled = pickle.loads(pickle.dumps(identifier))

    assert unpickled.identify(text) == identifier.identify(text) == "tr"
