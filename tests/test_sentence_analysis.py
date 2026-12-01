import pytest

from zeyrek import MorphAnalyzer, SentenceAnalysis

TEXT = "Prof. Dr. Ali'nin  kitabını okudum.\nSaat 10.30'da xqzt geldi!  Güzeldi."


@pytest.fixture(scope="module")
def analyzer():
    return MorphAnalyzer()


@pytest.fixture(scope="module")
def sentences(analyzer) -> list[SentenceAnalysis]:
    return analyzer.analyze_sentences(TEXT)


def test_sentences_and_words_are_where_they_are_in_the_text(sentences):
    assert [sentence.text for sentence in sentences] == [
        "Prof. Dr. Ali'nin  kitabını okudum.",
        "Saat 10.30'da xqzt geldi!",
        "Güzeldi.",
    ]
    for sentence in sentences:
        assert TEXT[sentence.start : sentence.end] == sentence.text
        for word in sentence.words:
            assert TEXT[word.start : word.end] == word.word
    assert [word.word for word in sentences[0].words] == [
        "Prof.", "Dr.", "Ali'nin", "kitabını", "okudum", ".",
    ]  # fmt: skip


def test_best_analyses_are_the_ones_disambiguate_chooses(analyzer, sentences):
    best = [word.best for sentence in sentences for word in sentence.words]
    assert best == analyzer.disambiguate(TEXT)


def test_every_analysis_of_each_word_is_kept(analyzer, sentences):
    for sentence in sentences:
        for word in sentence.words:
            assert word.analyses == analyzer.analyze_word(word.word)
            assert word.best in word.analyses


def test_an_unknown_word_has_an_unknown_analysis(sentences):
    [unknown] = [word for word in sentences[1].words if word.word == "xqzt"]
    assert unknown.best.lemma == "Unk"
    assert unknown.analyses == [unknown.best]


def test_a_text_without_sentences_has_no_analyses(analyzer):
    assert analyzer.analyze_sentences(" \n ") == []
