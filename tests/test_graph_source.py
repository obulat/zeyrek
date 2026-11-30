import pytest

from zeyrek import conditions, graph_source
from zeyrek.attributes import PhoneticAttribute, RootAttribute, SecondaryPos
from zeyrek.graph_source import (
    Condition,
    ConditionBuilder,
    Copy,
    Remove,
    SourceError,
    State,
    Transition,
    Transitions,
    parse,
)
from zeyrek.informal_morphotactics import InformalTurkishMorphotactics
from zeyrek.lexicon import RootLexicon
from zeyrek.morphotactics import TurkishMorphotactics


def expression(text: str):
    (statement,) = parse(f"condition c = {text}")
    return statement.expression


def built(text: str) -> conditions.Condition:
    builder = ConditionBuilder(state=str, morpheme=str, item=str)
    return builder.build(expression(text))


def test_statements():
    text = """
# A comment.
state noun_S Noun pos_root
state vCausT_S Caus id=vCaus_S  # a comment after a statement
condition plural = ImplicitPlural or (
    CompoundP3sg
)
from noun_S, vCausT_S
  -> a3pl_S "lAr" if not plural
  -> a3sg_S
copy noun_S to vCausT_S
remove Pass from noun_S
"""
    assert parse(text) == [
        State("noun_S", "Noun", False, False, True, "noun_S", 3),
        State("vCausT_S", "Caus", False, False, False, "vCaus_S", 4),
        Condition(
            "plural", ("or", ("name", "ImplicitPlural"), ("name", "CompoundP3sg")), 5
        ),
        Transitions(
            ("noun_S", "vCausT_S"),
            [
                Transition("a3pl_S", "lAr", ("not", ("name", "plural")), 9),
                Transition("a3sg_S", "", None, 10),
            ],
            8,
        ),
        Copy("noun_S", "vCausT_S", 11),
        Remove("Pass", "noun_S", 12),
    ]


@pytest.mark.parametrize(
    ("text", "tree"),
    [
        ("a and b or c", ("or", ("and", ("name", "a"), ("name", "b")), ("name", "c"))),
        ("a or b and c", ("or", ("name", "a"), ("and", ("name", "b"), ("name", "c")))),
        ("not a and b", ("and", ("not", ("name", "a")), ("name", "b"))),
        ("not (a and b)", ("not", ("and", ("name", "a"), ("name", "b")))),
        (
            'RootSurfaceIsAny("di", "yi")',
            ("call", "RootSurfaceIsAny", [("string", "di"), ("string", "yi")]),
        ),
    ],
)
def test_precedence(text, tree):
    assert expression(text) == tree


def test_conditions_and_their_arguments():
    voicing = built("Voicing")
    assert isinstance(voicing, conditions.HasRootAttribute)
    assert voicing.attribute == RootAttribute.Voicing

    not_vowel = built("not LastLetterVowel")
    assert isinstance(not_vowel, conditions.NotCondition)
    assert not_vowel.condition.attribute == PhoneticAttribute.LastLetterVowel

    both = built("HasTail and PreviousStateIs(vNeg_S)")
    assert both.operator == "AND"
    assert isinstance(both.conditions[0], conditions.HasTail)
    assert both.conditions[1].state == "vNeg_S"

    assert built("SecondaryPosIs(Abbreviation)").pos == SecondaryPos.Abbreviation
    assert built('RootSurfaceIsAny("di", "yi")').surfaces == ("di", "yi")
    with pytest.raises(SourceError, match="should be a string"):
        built("RootSurfaceIsAny(di)")
    with pytest.raises(SourceError, match="unknown condition 'Nonsense'"):
        built("Nonsense")


def write(tmp_path, text: str):
    path = tmp_path / "graph.txt"
    path.write_text(text, encoding="utf8")

    class Morphotactics(TurkishMorphotactics):
        graph_files = (graph_source.GRAPH_PATH, path)

    return Morphotactics


def test_several_states_get_the_transitions_in_turn(tmp_path):
    morphotactics = write(
        tmp_path,
        """
state one_S Noun
state two_S Noun
from one_S, two_S
  -> a3sg_S
  -> a3pl_S "lAr"
""",
    )(RootLexicon.from_lines(["ev"]))
    for state in (morphotactics.one_S, morphotactics.two_S):
        assert [(t.to_.id_, t.surface_template) for t in state.outgoing] == [
            ("a3sg_S", ""),
            ("a3pl_S", "lAr"),
        ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("from noun_S\n  -> missing_S", "graph.txt, line 2: unknown state 'missing_S'"),
        ("state x_S Missing", "graph.txt, line 1: unknown morpheme 'Missing'"),
        ("-> noun_S", "graph.txt, line 1: a transition must follow `from`"),
        ("condition c = (HasTail", "graph.txt, line 1: a parenthesis isn't closed"),
        ("statee x_S Noun", "graph.txt, line 1: unknown statement 'statee'"),
    ],
)
def test_errors_say_where_they_are(tmp_path, text, message):
    with pytest.raises(SourceError, match=message):
        write(tmp_path, text)(RootLexicon.from_lines(["ev"]))


def test_informal_graph_adds_to_the_formal_one():
    lexicon = RootLexicon.from_lines(["gelmek"])
    informal = InformalTurkishMorphotactics(lexicon)
    formal = TurkishMorphotactics(lexicon)
    assert not hasattr(formal, "vProgYor_S_Inf")
    assert len(informal.verbRoot_S.outgoing) > len(formal.verbRoot_S.outgoing)
