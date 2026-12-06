import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from tests.pyodide import needs_processes
from zeyrek import conditions
from zeyrek import informal_morphotactics as informal_module
from zeyrek import morphotactics as morphotactics_module
from zeyrek.attributes import PhoneticAttribute, RootAttribute, SecondaryPos
from zeyrek.conditions import CONDITION_FIELDS
from zeyrek.informal_morphotactics import InformalTurkishMorphotactics
from zeyrek.lexicon_cache import CachedLexicon
from zeyrek.morphotactics import MorphemeState, TurkishMorphotactics

SCRIPT = Path(__file__).parent.parent / "scripts" / "graph_tool.py"
spec = importlib.util.spec_from_file_location("graph_tool", SCRIPT)
graph_tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(graph_tool)


def condition_signature(condition):
    if condition is None:
        return None
    if isinstance(condition, conditions.NotCondition):
        return ("Not", condition_signature(condition.condition))
    if isinstance(condition, conditions.CombinedCondition):
        parts = tuple(condition_signature(c) for c in condition.conditions)
        return (condition.operator, parts)
    values = []
    for name in CONDITION_FIELDS[type(condition)]:
        value = getattr(condition, name)
        items = value if isinstance(value, list | tuple | set) else [value]
        values.append(tuple(sorted(str(getattr(v, "id_", v)) for v in items)))
    return (type(condition).__name__, tuple(values))


def graph_signature(morphotactics) -> list:
    """Each state, its flags and its transitions, with their whole conditions."""
    return [
        (
            name,
            state.id_,
            state.morpheme.id_,
            state.terminal,
            state.derivative,
            state.pos_root,
            [
                (t.to_.id_, t.surface_template, condition_signature(t.condition))
                for t in state.outgoing
            ],
        )
        for name, state in vars(morphotactics).items()
        if isinstance(state, MorphemeState)
    ]


@pytest.fixture(scope="module")
def lexicon():
    return CachedLexicon()


def generated_classes() -> dict:
    """The classes that `code --style python` writes, run on top of zeyrek's."""
    namespace = {
        **vars(conditions),
        **vars(morphotactics_module),
        **vars(informal_module),
        "RootAttribute": RootAttribute,
        "PhoneticAttribute": PhoneticAttribute,
        "SecondaryPos": SecondaryPos,
    }
    formal = graph_tool.code("python", informal=False)
    formal = formal.replace(
        "class TurkishMorphotactics(object):",
        "class Generated(TurkishMorphotactics):",
        1,
    )
    exec(formal, namespace)  # noqa: S102 - the code this repo's script writes
    informal = graph_tool.code("python", informal=True)
    informal = informal.replace(
        "class InformalTurkishMorphotactics(TurkishMorphotactics):",
        "class GeneratedInformal(Generated):",
        1,
    )
    exec(informal, namespace)  # noqa: S102
    return namespace


def test_python_code_builds_the_same_graph(lexicon):
    namespace = generated_classes()
    assert graph_signature(namespace["Generated"](lexicon)) == graph_signature(
        TurkishMorphotactics(lexicon)
    )
    assert graph_signature(namespace["GeneratedInformal"](lexicon)) == graph_signature(
        InformalTurkishMorphotactics(lexicon)
    )


def test_python_code_keeps_comments_and_sections():
    text = graph_tool.code("python", informal=False)
    assert "    def connect_noun_states(self):" in text
    assert "        self.connect_noun_states()" in text
    assert "    def handle_post_processing_connections(self):" in text
    assert "        # ev-ler-?-?." in text
    assert '        dun = self.lexicon.get_item_by_id("dün_Noun_Time")' in text


@pytest.mark.parametrize(
    "line",
    [
        '  MorphemeState noun_S = builder("noun_S", noun).posRoot().build();',
        '  MorphemeState nom_ST = terminal("nom_ST", nom);',
        '  MorphemeState become_S = nonTerminalDerivative("become_S", become);',
        '  MorphemeState nounNomNoSuffix_ST = terminal("nounNomNoSuffix_S", nom);',
        "    noun_S.addEmpty(a3sg_S, notHave(RootAttribute.ImplicitPlural));",
        '    nom_S.add(with_S, "lI", new ContainsMorpheme(with, without).not());',
        "    nNeg_S.copyOutgoingTransitionsFrom(nVerb_S);",
        "    verbLastVowelDropUnmodRoot_S.removeTransitionsTo(pass);",
        "  private void connectNounStates() {",
        "  private void handlePostProcessingConnections() {",
    ],
)
def test_java_code_reads_like_zemberek(line):
    """Lines that are the same in Zemberek 0.18.0's TurkishMorphotactics.java, apart
    from `private`, and the state and item names it declares elsewhere."""
    assert line in graph_tool.code("java", informal=False).splitlines()


def test_check_finds_items_that_are_not_in_the_lexicon(tmp_path, monkeypatch):
    path = tmp_path / "graph.txt"
    path.write_text(
        "condition unused = HasTail\n"
        "from noun_S\n  -> a3sg_S if DictionaryItemIs(nonexistent_Noun)\n"
        "  -> a3sg_S if DictionaryItemIs(nonexistent_Noun)\n",
        encoding="utf8",
    )
    source = graph_tool.read(path)
    messages = [f.message for f in graph_tool.check_conditions(source, set())]
    assert messages == [
        "nonexistent_Noun isn't in the default lexicon, so it never matches",
        "nonexistent_Noun isn't in the default lexicon, so it never matches",
        "this transition from noun_S is also on line 3",
        "condition unused isn't used",
    ]


def test_dot_draws_the_states_near_one():
    text = graph_tool.dot(informal=False, start="nom_ST", depth=1)
    assert text.startswith("digraph morphotactics {")
    assert '"nom_ST" [label="nom_ST\\nNom", peripheries=2];' in text
    assert '"nom_ST" -> "nounZeroDeriv_S"' in text
    assert '"noun_S"' not in text


@needs_processes
def test_the_script_runs():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "dot", "--state", "noun_S", "--depth", "1"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.startswith("digraph")
