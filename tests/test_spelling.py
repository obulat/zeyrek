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
