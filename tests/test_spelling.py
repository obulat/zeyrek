import pickle
from pathlib import Path

import pytest

from zeyrek import MorphAnalyzer, SpellChecker


@pytest.fixture(scope="module")
def checker():
    return SpellChecker(MorphAnalyzer())


@pytest.mark.parametrize(
    "word",
    [
        "kitabımızdaymış",
        "çocuklarımızın",
        "Kitabımızdaymış",
        "Ankara'dan",
        "Ankara’dan",
        "ANKARA'DAN",
        "ANKARA'dan",
    ],
)
def test_check_accepts_words_spelled_right(checker, word):
    assert checker.check(word)


@pytest.mark.parametrize(
    "word",
    [
        "kitabımızdaymş",
        "kitabimizdaymis",
        # A proper noun needs its capital letter and its apostrophe.
        "ankaradan",
        "Ankaradan",
        "AnKaRa'dan",
    ],
)
def test_check_rejects_misspellings(checker, word):
    assert not checker.check(word)


@pytest.mark.parametrize(
    ("misspelling", "correction"),
    [
        ("kitabımızdaymş", "kitabımızdaymış"),
        ("kitabbımızdaymış", "kitabımızdaymış"),
        ("kitabımızdeymış", "kitabımızdaymış"),
        ("kitabımızdaymşı", "kitabımızdaymış"),
        ("kitabımızdaymıs", "kitabımızdaymış"),
        ("yapiyorum", "yapıyorum"),
        ("gelmiyrum", "gelmiyorum"),
    ],
)
def test_suggest_corrects_one_edit(checker, misspelling, correction):
    assert checker.suggest(misspelling)[0] == correction


def test_suggest_keeps_the_case_and_the_apostrophe(checker):
    assert checker.suggest("Gelmiyrum")[0] == "Gelmiyorum"
    assert checker.suggest("İstanbul’dn")[:3] == [
        "İstanbul’da",
        "İstanbul’un",
        "İstanbul’dan",
    ]


def test_suggest_writes_proper_nouns_with_a_capital_and_an_apostrophe(checker):
    assert checker.suggest("istanbulda")[0] == "İstanbul'da"


@pytest.mark.parametrize(
    ("misspelling", "correction"),
    [
        ("yde", "Y'de"),
        ("ABDD'nin", "ABD'nin"),
        ("kitap'ıı", "Kitap'ın"),
        ("TWİTTER'N", "TWİTTER'IN"),
    ],
)
def test_suggest_writes_abbreviations_and_english_names(
    checker, misspelling, correction
):
    assert correction in checker.suggest(misspelling)


def test_suggest_writes_no_apostrophe_in_a_common_word(checker):
    assert "kitap'lı" not in checker.suggest("kitap'ıı")


@pytest.mark.parametrize("pure_python", [True, False])
def test_suggest_keeps_an_uppercase_root_only_before_an_apostrophe(pure_python):
    checker = SpellChecker(MorphAnalyzer(pure_python=pure_python))
    assert checker.suggest("KİTAP'tta") == ["KİTAP'ta"]


@pytest.mark.parametrize("pure_python", [True, False])
def test_check_accepts_suffixes_after_addresses_and_tags(pure_python):
    checker = SpellChecker(MorphAnalyzer(pure_python=pure_python))
    words = ["google.com'da", "ali@x.com'a", "@ali'ye", "#deprem'de"]
    assert [word for word in words if not checker.check(word)] == []


@pytest.mark.parametrize(
    ("with_apostrophe", "without"),
    [("80'i", "80i"), ("14.30'da", "14.30da"), ("%5'i", "%5i"), ("ABD'nin", "ABDnin")],
)
def test_numbers_and_abbreviations_need_an_apostrophe(
    checker, with_apostrophe, without
):
    assert checker.check(with_apostrophe)
    assert not checker.check(without)


def test_suggest_ranks_frequent_words_first(checker):
    assert checker.suggest("öğretmenlerimizdn") == [
        "öğretmenlerimizin",
        "öğretmenlerimizden",
        "öğretmenlerimizde",
        "öğretmenlerimizdi",
    ]


def test_suggest_includes_a_word_spelled_right(checker):
    assert checker.suggest("çocuklarımızın")[0] == "çocuklarımızın"


def test_suggest_skips_words_two_edits_away(checker):
    assert checker.suggest("gelmyrum") == []


def test_suggest_leaves_out_vulgar_words(checker):
    # "am" is one edit from "cam", and passes the check, but isn't suggested.
    assert checker.check("am")
    assert "cam" in checker.suggest("cam")
    assert "am" not in checker.suggest("cam")


def test_suggestions_are_spelled_right(checker):
    suggestions = checker.suggest("kitaplarımızdn")
    assert suggestions
    assert all(checker.check(suggestion) for suggestion in suggestions)


def test_suggests_words_of_added_dictionaries(tmp_path):
    analyzer = MorphAnalyzer()
    assert analyzer.analyze_word("fışfışlarımızda")[0].lemma == "Unk"
    dictionary = tmp_path / "words.txt"
    dictionary.write_text("fışfış\n", encoding="utf-8")
    analyzer.add_dictionary(str(dictionary))

    checker = SpellChecker(analyzer)

    assert checker.check("fışfışlarımızda")
    assert "fışfışlarımızda" in checker.suggest("fışfışlarımzda")


@pytest.mark.parametrize(
    ("misspelling", "left", "right", "alone", "in_context"),
    [
        # "benim adım", my name, rather than "adam", a man.
        ("adm", "benim", None, "adam", "adım"),
        # "kar yağıyor", it's snowing, rather than "ki", that.
        ("kr", None, "yağıyor", "ki", "kar"),
        ("okudm", "kitap", None, "okudu", "okudum"),
    ],
)
def test_suggest_in_context_ranks_by_the_words_around(
    checker, misspelling, left, right, alone, in_context
):
    assert checker.suggest(misspelling)[0] == alone
    assert checker.suggest_in_context(misspelling, left, right)[0] == in_context


def test_suggest_in_context_ranks_the_suggestions_of_suggest(checker):
    for word, left, right in [("kitp", "bir", "okudum"), ("istanbulda", None, None)]:
        in_context = checker.suggest_in_context(word, left, right)
        assert sorted(in_context) == sorted(checker.suggest(word))


def test_suggest_in_context_looks_up_neighbours_like_suggestions(checker):
    assert checker.suggest_in_context("kr", None, "YAĞIYOR") == (
        checker.suggest_in_context("kr", None, "yağıyor")
    )
    assert checker.suggest_in_context("adm", "ANKARA’DA", None) == (
        checker.suggest_in_context("adm", "Ankara'da", None)
    )


def test_suggest_in_context_treats_words_it_does_not_know_alike(checker):
    assert checker.suggest_in_context("adm", "xqzw", "wqzx") == (
        checker.suggest_in_context("adm", "zzqx", "qxzz")
    )


def zemberek_context_suggestions():
    """Zemberek's `suggestForWord(word, left, right, lm)` with its bigram model, for
    the words of sentences from its spell checker tests, each with a random edit as
    those tests make. A missing neighbour is the start or end of a sentence. Words
    with the same score are joined by commas, as their order depends on how each
    implementation finds them. The suggestions are those of Zemberek 0.22.0."""
    path = Path(__file__).parent / "data" / "spelling-context-zemberek.tsv"
    with path.open(encoding="utf-8") as f:
        for line in f:
            left, word, right, suggestions = line.rstrip("\n").split("\t")
            groups = [group.split(",") for group in suggestions.split(" ") if group]
            yield word, left or None, right or None, groups


# Names of person-names.dict that Zemberek doesn't have.
ADDED_NAMES = {
    "Akça",
    "Ata",
    "Ayvaz",
    "Baki",
    "Berk",
    "Bilge",
    "Cem",
    "Duru",
    "Ece",
    "Efe",
    "Eğin",
    "Ela",
    "Esen",
    "Eser",
    "Gökçe",
    "Gökçen",
    "Kani",
    "Kaya",
    "Kutan",
    "Onur",
    "Oya",
    "Saki",
    "Sidre",
    "Uslu",
    "Zeki",
    "Şah",
    "Şen",
}
# English words of Zemberek that zeyrek leaves out, since Turkish words would be read
# as them.
ENGLISH_WORDS = {"I", "Iki", "Il", "Ilk", "In", "Ip", "Ir", "It"}


def test_suggest_in_context_ranks_as_zemberek(checker):
    for word, left, right, groups in zemberek_context_suggestions():
        groups = [
            [word for word in group if word.split("'")[0] not in ENGLISH_WORDS]
            for group in groups
        ]
        expected = [sorted(group) for group in groups if group]
        suggestions = [
            suggestion
            for suggestion in checker.suggest_in_context(word, left, right)
            if suggestion.split("'")[0] not in ADDED_NAMES | ENGLISH_WORDS
        ]
        ranked = []
        start = 0
        for group in expected:
            ranked.append(sorted(suggestions[start : start + len(group)]))
            start += len(group)
        assert (ranked, suggestions[start:]) == (expected, []), (left, word, right)


@pytest.mark.parametrize("pure_python", [True, False])
def test_a_pickled_checker_checks_like_the_checker(pure_python):
    checker = SpellChecker(MorphAnalyzer(pure_python=pure_python))

    unpickled = pickle.loads(pickle.dumps(checker))

    assert unpickled.check("kitap") and not unpickled.check("kitapp")
    assert unpickled.suggest("kitapp") == checker.suggest("kitapp")
