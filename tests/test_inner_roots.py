"""Tests of `MorphAnalyzer(inner_roots=True)`, in Rust and in Python."""

import copy
import pickle

import pytest

from zeyrek import MorphAnalyzer


@pytest.fixture(scope="module", params=[False, True], ids=["rust", "python"])
def analyzer(request):
    return MorphAnalyzer(inner_roots=True, pure_python=request.param)


@pytest.mark.parametrize(
    ("text", "lemmas"),
    [
        ("Projeyi yürüttü.", ["proje", "yürümek", "."]),
        ("ilgili", ["ilgi"]),
        ("Gözlüklerini taktı.", ["göz", "takmak", "."]),
        # "yapılandırmak" is "yapılanmak" with -dır, which is "yapı" with -lan.
        ("yapılandırılmış", ["yapı"]),
        # A step at a time: "beklenmedik" is "bekle" with the passive -n, not "bek"
        # with -len, and "olasılık" is "olası" with -lık, not "ol" with -ası.
        ("beklenmedik", ["beklemek"]),
        ("olasılık", ["olası"]),
        ("dokunulmaz", ["dokunmak"]),
    ],
)
def test_lemmas_are_inner_roots(analyzer, text, lemmas):
    assert analyzer.lemmatize(text) == lemmas


def test_the_reading_stays_the_one_the_model_chooses(analyzer):
    plain = MorphAnalyzer(pure_python=not analyzer.uses_rust)
    text = "Gözlüklerini yürüttü."
    inner, chosen = analyzer.disambiguate(text), plain.disambiguate(text)
    assert [p.lemma for p in chosen] == ["gözlük", "yürütmek", "."]
    assert [p.lemma for p in inner] == ["göz", "yürümek", "."]
    for derived, listed in zip(inner, chosen, strict=True):
        assert derived.morphemes[-len(listed.morphemes) :] == listed.morphemes


def test_a_derivation_without_letters_doesnt_count(analyzer):
    # "çıkardı" isn't the noun "çıkar" made a verb.
    assert analyzer.lemmatize("Kitabı çıkardı.")[1] == "çıkarmak"


def test_proper_nouns_keep_their_analyses(analyzer):
    lemmas = [p.lemma for p in analyzer.analyze_word("ilgili")]
    assert lemmas == ["ilgi", "İlgi"]


def test_replaced_analyses_are_left_out(analyzer):
    assert [p.formatted for p in analyzer.analyze_word("yürüttü")] == [
        "[yürümek:Verb] yürü:Verb|t:Caus→Verb+tü:Past+A3sg"
    ]
    analyzer.return_all_lemmas = True
    try:
        assert analyzer.lemmatize("yürüttü") == [("yürüttü", ["yürümek"])]
    finally:
        analyzer.return_all_lemmas = False


@pytest.mark.parametrize("pure_python", [False, True], ids=["rust", "python"])
def test_the_option_can_be_set_and_is_kept_in_copies(pure_python):
    analyzer = MorphAnalyzer(pure_python=pure_python)
    assert analyzer.lemmatize("yürüttü") == ["yürütmek"]
    analyzer.inner_roots = True
    assert analyzer.lemmatize("yürüttü") == ["yürümek"]
    for copied in (pickle.loads(pickle.dumps(analyzer)), copy.deepcopy(analyzer)):
        assert copied.inner_roots
        assert copied.lemmatize("yürüttü") == ["yürümek"]
