"""Tests for `zeyrek` package."""

import copy
import importlib.util
import pickle

import pytest

from zeyrek.attributes import (
    PrimaryPos,
    SecondaryPos,
    calculate_phonetic_attributes,
)
from zeyrek.lexicon import DictionaryItem, RootLexicon
from zeyrek.morphology import MorphAnalyzer
from zeyrek.morphotactics import (
    MorphemeState,
    SearchPath,
    StemTransition,
    TurkishMorphotactics,
    root_S,
)


@pytest.fixture
def dict_item():
    word = "ev"
    lemma = word
    root = word
    primary_pos = PrimaryPos.Noun
    secondary_pos = SecondaryPos.NONE
    attrs = calculate_phonetic_attributes(word)
    pronunciation = word
    index = 0
    return DictionaryItem(
        lemma, root, primary_pos, secondary_pos, attrs, pronunciation, index
    )


def test_DictionaryItem_creation(dict_item):
    assert dict_item.lemma == "ev"


def test_rootlexicon(dict_item):
    lex = RootLexicon()
    lex.add(dict_item)
    assert dict_item in lex.item_set
    assert dict_item.id_ in lex.id_dict
    item = lex.get_item_by_id(dict_item.id_)
    assert item == dict_item
    assert len(lex) == 1


def test_initial_search_path():
    from zeyrek.attributes import calculate_phonetic_attributes

    word = "beyazlaşacak"
    attrs = calculate_phonetic_attributes(word)
    dict_item = DictionaryItem(
        "beyaz", "beyaz", PrimaryPos.Adjective, SecondaryPos.NONE, [], "beyaz", 0
    )
    transition = StemTransition(dict_item, root_S, attrs, word)
    assert transition.dict_item.lemma == "beyaz"
    p = SearchPath.initial(transition, "laşacak")
    assert p.stem_transition == transition


def test_stem_transition():
    from zeyrek.attributes import calculate_phonetic_attributes

    word_line = "beyaz [P:Adj]"
    lexicon = RootLexicon.from_lines([word_line])
    morphotactics = TurkishMorphotactics(lexicon=lexicon)
    lexicon.get_matching_items("beyaz")[0]
    transition = morphotactics.stem_transitions.prefix_matches("beyaz")[0]
    assert transition.to_ is morphotactics.adjectiveRoot_ST
    assert str(transition) == "<(Dict: beyaz [P:Adj]):beyaz → [adjectiveRoot_ST:Adj]>"
    assert transition.condition is None
    assert transition.condition_count == 0
    assert transition.dict_item.lemma == "beyaz"
    assert transition.from_ is root_S

    calculated_attrs = calculate_phonetic_attributes("beyaz")
    assert transition.attrs == calculated_attrs
    assert type(transition.to_) == MorphemeState


@pytest.fixture
def lex_from_lines():
    return RootLexicon.from_lines(["adak", "elma", "beyaz [P:Adj]", "meyve"])


def test_analysis(lex_from_lines):
    lemmer = MorphAnalyzer(lexicon=lex_from_lines, return_all_lemmas=True)
    analysis = lemmer.analyze("elma")
    assert analysis is not None
    analysis = lemmer.analyze("beyazlaştırıcı")
    assert analysis is not None
    assert "beyaz" in lemmer.lemmatize("beyazlaştı")[0][1]
    assert "elma" in lemmer.lemmatize("elmalı")[0][1]
    assert "meyve" in lemmer.lemmatize("meyvesiz")[0][1]


def test_default_lexicon():
    lex = RootLexicon.default_text_dictionaries()
    assert lex.get_item_by_id("elma_Noun") is not None
    assert len(lex) > 0


def test_sentence():
    lemmer = MorphAnalyzer(return_all_lemmas=True)
    sentence = "Bunu okuyabiliyorum"
    result = lemmer.lemmatize(sentence)
    assert "Bunu" in result[0][0]
    assert "bu" in result[0][1]


def test_compound_words():
    lemmer = MorphAnalyzer()
    compound_word = "Zeytinyağlı"
    result = lemmer.lemmatize(compound_word)
    assert "zeytinyağı" in result


def test_single_lemma():
    analyzer = MorphAnalyzer()
    res = analyzer.lemmatize("Şu dünyadaki sevilen kişi sevmeyi bilendir.")
    assert res == ["şu", "dünya", "sevmek", "kişi", "sevmek", "bilmek", "."]


in_python_and_in_rust = pytest.mark.parametrize(
    "pure_python",
    [
        True,
        pytest.param(
            False,
            marks=pytest.mark.skipif(
                importlib.util.find_spec("zeyrek_rs") is None,
                reason="needs zeyrek-rs",
            ),
        ),
    ],
)


@in_python_and_in_rust
def test_deepcopy_analyzes_like_the_analyzer_and_changes_on_its_own(
    pure_python, tmp_path
):
    added, added_to_copy = tmp_path / "added.txt", tmp_path / "added_to_copy.txt"
    added.write_text("blorgat\n", encoding="utf8")
    added_to_copy.write_text("zıpzıplamak\n", encoding="utf8")
    analyzer = MorphAnalyzer(pure_python=pure_python)
    analyzer.add_dictionary(str(added))

    copied = copy.deepcopy(analyzer)
    copied.add_dictionary(str(added_to_copy))

    assert copied.uses_rust == analyzer.uses_rust == (not pure_python)
    assert copied.analyze_word("blorgatta") == analyzer.analyze_word("blorgatta")
    assert copied.analyze_word("zıpzıpladı")[0].lemma == "zıpzıplamak"
    assert analyzer.analyze_word("zıpzıpladı")[0].lemma == "Unk"


@in_python_and_in_rust
def test_a_pickled_analyzer_analyzes_like_the_analyzer(pure_python, tmp_path):
    added = tmp_path / "added.txt"
    added.write_text("blorgat\n", encoding="utf8")
    analyzer = MorphAnalyzer(formatter="UD", informal=True, pure_python=pure_python)
    analyzer.add_dictionary(str(added))
    sentence = "Ali'nin kitabı masada, blorgatta geliyom."
    disambiguated = analyzer.disambiguate(sentence)

    unpickled = pickle.loads(pickle.dumps(analyzer))

    assert unpickled.uses_rust == analyzer.uses_rust == (not pure_python)
    assert unpickled.analyze(sentence) == analyzer.analyze(sentence)
    assert unpickled.disambiguate(sentence) == disambiguated


def test_removing_an_item_removes_its_stems():
    lexicon = RootLexicon.from_lines(["yüz [P:Num]", "yüz", "yüzmek", "elma"])
    stems = TurkishMorphotactics(lexicon=lexicon).stem_transitions
    number, noun = lexicon.get_matching_items("yüz")[:2]
    apple = lexicon.get_matching_items("elma")[0]

    stems.remove_dict_item(number)
    stems.remove_dict_item(apple)

    assert [t.dict_item for t in stems.transitions_from_stem("yüz")] == [
        noun,
        lexicon.get_matching_items("yüzmek")[0],
    ]
    assert stems.transitions_from_stem("elma") == []

    stems.remove_dict_item(noun)
    stems.remove_dict_item(lexicon.get_matching_items("yüzmek")[0])
    assert stems.transitions_from_stem("yüz") == []


@pytest.mark.parametrize(
    "pure_python",
    [
        True,
        pytest.param(
            False,
            marks=pytest.mark.skipif(
                importlib.util.find_spec("zeyrek_rs") is None,
                reason="needs zeyrek-rs",
            ),
        ),
    ],
)
@pytest.mark.parametrize(
    "word, analysis",
    [
        (
            "Muvaffakiyetsizleştiricileştiriveremeyebileceklerimizdenmişsinizcesine",
            (
                "[muvaffakiyet:Noun] muvaffakiyet:Noun+A3sg|siz:Without→Adj"
                "|leş:Become→Verb|tir:Caus→Verb|ici:Agt→Noun+A3sg|leş:Become→Verb"
                "|tir:Caus→Verb|iver:Hastily→Verb+eme:Unable|yebil:Able→Verb"
                "|ecek:FutPart→Noun+ler:A3pl+imiz:P1pl+den:Abl|Zero→Verb+miş:Narr"
                "+siniz:A2pl|cesine:AsIf→Adv"
            ),
        ),
        (
            "sağlamlaştırıcılaş",
            (
                "[sağlam:Adj] sağlam:Adj|laş:Become→Verb|tır:Caus→Verb"
                "|ıcı:Agt→Noun+A3sg|laş:Become→Verb+Imp+A2sg"
            ),
        ),
    ],
)
def test_agent_noun_becomes_a_verb_after_an_adjective(pure_python, word, analysis):
    analyzer = MorphAnalyzer(pure_python=pure_python)
    assert [p.formatted for p in analyzer.analyze_word(word)] == [analysis]
