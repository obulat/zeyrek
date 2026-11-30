"""Tools for the morphotactics graph files, `morphotactics.txt` and
`morphotactics-informal.txt`.

    uv run scripts/graph_tool.py code --style python [--informal]
    uv run scripts/graph_tool.py code --style java [--informal]
    uv run scripts/graph_tool.py check
    uv run scripts/graph_tool.py dot [--informal] [--state noun_S --depth 2]

`code` writes the graph as code: in the style of zeyrek's Python code before the
graph files, or of Zemberek 0.18.0's `TurkishMorphotactics.java`, which zeyrek was
ported from, with a method for each section and the comments in place. The Python
code builds the same graph as the files. The Java code uses Zemberek's names where
zeyrek's conditions have an equivalent, such as `rootIsNone` for
`not DictionaryItemIsAny`. Some can't be told apart in the files: Zemberek's
`CURRENT_GROUP_EMPTY` and `new NoSurfaceAfterDerivation()` are both
`NoSurfaceAfterDerivation`.

`check` reports what the graph builder accepts but is probably a mistake: dictionary
items that the default lexicon doesn't have, named conditions that aren't used,
states that no path reaches, states that no path can end in, and transitions written
twice.

`dot` writes the graph for Graphviz: `... dot --state noun_S --depth 2 | dot -Tsvg`.
"""

import argparse
import re
import shutil
import subprocess
import sys
from collections import deque
from pathlib import Path
from typing import NamedTuple

from zeyrek import graph_source, tr
from zeyrek import informal_morphotactics as informal_module
from zeyrek import morphotactics as morphotactics_module
from zeyrek.attributes import PhoneticAttribute, RootAttribute
from zeyrek.conditions import CONDITION_FIELDS, ITEM, ITEMS
from zeyrek.graph_source import Condition, Copy, Remove, State, Transitions
from zeyrek.morphotactics import Morpheme

SECTION = re.compile(r"^# =+ (.+)$")
CONDITION_KINDS = {type_.__name__: kinds for type_, kinds in CONDITION_FIELDS.items()}
NO_FIELDS = {name for name, kinds in CONDITION_KINDS.items() if not kinds}
PHONETIC = set(PhoneticAttribute.__members__)
ROOT = set(RootAttribute.__members__)


class Source(NamedTuple):
    path: Path
    statements: list
    comments: dict[int, str]
    sections: dict[int, str]
    blank: set[int]


def read(path: Path) -> Source:
    lines = path.read_text(encoding="utf8").splitlines()
    comments, sections, blank = {}, {}, set()
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped:
            blank.add(number)
        elif match := SECTION.match(stripped):
            sections[number] = match[1]
        elif stripped.startswith("#"):
            comments[number] = stripped.lstrip("#").strip()
    statements = list(graph_source.read(path))
    return Source(path, statements, comments, sections, blank)


def files(informal: bool) -> list[Path]:
    paths = [graph_source.GRAPH_PATH]
    return [*paths, graph_source.INFORMAL_GRAPH_PATH] if informal else paths


def morpheme_names() -> dict[str, str]:
    """The Python variable of each morpheme, by its id."""
    names = {}
    for module in (morphotactics_module, informal_module):
        for name, value in vars(module).items():
            if isinstance(value, Morpheme):
                names.setdefault(value.id_, name)
    return names


def item_variable(id_: str) -> str:
    """A variable for a dictionary item, named as in Zemberek: "dün_Noun_Time" is
    `dun`."""
    return tr.to_ascii(id_.split("_")[0]).replace("-", "_")


def expression_items(expression, found: dict[str, None]):
    kind = expression[0]
    if kind in ("and", "or"):
        expression_items(expression[1], found)
        expression_items(expression[2], found)
    elif kind == "not":
        expression_items(expression[1], found)
    elif kind == "call" and CONDITION_KINDS.get(expression[1], {}):
        (field_kind,) = CONDITION_KINDS[expression[1]].values()
        if field_kind in (ITEM, ITEMS):
            for _, text in expression[2]:
                found[text] = None


def item_names(ids: list[str]) -> dict[str, str]:
    """A distinct variable for each item id: "o_Pron_Demons" is `o_Demons` after
    "o_Pron_Pers"."""
    names: dict[str, str] = {}
    taken: set[str] = set()
    for id_ in ids:
        name = item_variable(id_)
        if name in taken:
            name = f"{name}_{id_.split('_')[-1]}"
        taken.add(name)
        names[id_] = name
    return names


# ------------------------------------------------------------------------ code


class Writer:
    """Writes statements of a graph file as code. Subclasses choose the syntax."""

    indent = "    "

    def __init__(self, source: Source):
        self.source = source
        self.morphemes = morpheme_names()
        self.items: dict[str, str] = {}

    def comments_between(self, start: int, end: int, indent: str) -> list[str]:
        """The comments and blank lines from line `start` to before `end`."""
        lines = []
        for number in range(start, end):
            if number in self.source.comments:
                text = self.source.comments[number]
                lines.append(f"{indent}{self.comment} {text}".rstrip())
            elif number in self.source.blank and (not lines or lines[-1]):
                lines.append("")
        return lines

    def sections(self) -> list[tuple[str, int, list]]:
        """Each section's title, line, and statements."""
        result: list[tuple[str, int, list]] = []
        starts = sorted(self.source.sections.items())
        for statement in self.source.statements:
            line = statement.line
            title = next((t for n, t in reversed(starts) if n < line), "States")
            start = next((n for n, t in reversed(starts) if n < line), 0)
            if not result or result[-1][0] != title:
                result.append((title, start, []))
            result[-1][2].append(statement)
        return result

    def section_lines(self, statements: list, start: int, indent: str) -> list[str]:
        found: dict[str, None] = {}
        for statement in statements:
            if isinstance(statement, Condition):
                expression_items(statement.expression, found)
            elif isinstance(statement, Transitions):
                for transition in statement.transitions:
                    if transition.condition:
                        expression_items(transition.condition, found)
        self.items = item_names(list(found))
        lines = [
            indent + self.item_declaration(id_, name)
            for id_, name in self.items.items()
        ]
        previous = start
        for statement in statements:
            if isinstance(statement, Transitions):
                lines += self.comments_between(previous + 1, statement.line, indent)
                lines += self.transitions(statement, indent)
                previous = (
                    statement.transitions[-1].line
                    if statement.transitions
                    else statement.line
                )
                continue
            lines += self.comments_between(previous + 1, statement.line, indent)
            lines.append(indent + self.statement(statement))
            previous = statement.line
        return lines

    def transitions(self, statement: Transitions, indent: str) -> list[str]:
        lines = []
        previous = statement.line
        for source in statement.sources:
            for transition in statement.transitions:
                if source == statement.sources[0]:
                    lines += self.comments_between(
                        previous + 1, transition.line, indent
                    )
                    previous = transition.line
                lines.append(indent + self.transition(source, transition))
        return lines

    def statement(self, statement) -> str:
        if isinstance(statement, Condition):
            return self.condition(statement.name, statement.expression)
        if isinstance(statement, Copy):
            return self.copy(statement.source, statement.target)
        if isinstance(statement, Remove):
            return self.remove(statement.morpheme, statement.source)
        raise TypeError(statement)

    def argument(self, kind: str, argument: tuple[str, str]) -> str:
        argument_kind, text = argument
        if argument_kind == "string":
            return f'"{text}"'
        if kind.startswith("state"):
            return self.state_name(text)
        if kind.startswith("morpheme"):
            return self.morpheme_name(text)
        if kind.startswith("item"):
            return self.items[text]
        if kind.startswith("root_attribute"):
            return f"RootAttribute.{text}"
        if kind == "phonetic_attribute":
            return f"PhoneticAttribute.{text}"
        if kind == "secondary_pos":
            return f"SecondaryPos.{text}"
        return text

    def arguments(self, name: str, arguments: list) -> list[str]:
        (kind,) = CONDITION_KINDS[name].values()
        return [self.argument(kind, argument) for argument in arguments]

    def attribute(self, name: str) -> str:
        enum = "PhoneticAttribute" if name in PHONETIC else "RootAttribute"
        return f"{enum}.{name}"

    def is_attribute(self, expression) -> bool:
        return expression[0] == "name" and expression[1] in PHONETIC | ROOT

    def has_negative_form(self, expression) -> bool:
        """Whether `not expression` is written as one function, such as `notHave`."""
        return self.is_attribute(expression)

    def expression(self, expression) -> str:
        kind = expression[0]
        if kind in ("and", "or"):
            left, right = self.expression(expression[1]), expression[2]
            # Zemberek writes `.and(notHave(X))`, and `.andNot(y)` only when `y` has
            # no negative form of its own.
            if right[0] == "not" and not self.has_negative_form(right[1]):
                negated = self.expression(right[1])
                return f"{left}.{self.negated_method(kind)}({negated})"
            return f"{left}.{self.method(kind)}({self.expression(right)})"
        if kind == "not":
            return self.negation(expression[1])
        if kind == "name":
            return self.name(expression[1])
        return self.call(expression[1], expression[2])


class PythonWriter(Writer):
    comment = "#"

    def method(self, kind: str) -> str:
        return f"{kind}_"

    def negated_method(self, kind: str) -> str:
        return f"{kind}_not"

    def state_name(self, name: str) -> str:
        return f"self.{name}"

    def morpheme_name(self, id_: str) -> str:
        return self.morphemes[id_]

    def name(self, name: str) -> str:
        if name in PHONETIC | ROOT:
            return f"has({self.attribute(name)})"
        if name in NO_FIELDS:
            return f"{name}()"
        return name

    def negation(self, operand) -> str:
        if self.is_attribute(operand):
            return f"not_have({self.attribute(operand[1])})"
        return f"{self.expression(operand)}.not_()"

    def call(self, name: str, arguments: list) -> str:
        values = self.arguments(name, arguments)
        if name == "HasAnyRootAttribute":
            return f"{name}([{', '.join(values)}])"
        return f"{name}({', '.join(values)})"

    def item_declaration(self, id_: str, name: str) -> str:
        return f'{name} = self.lexicon.get_item_by_id("{id_}")'

    def condition(self, name: str, expression) -> str:
        return f"{name} = {self.expression(expression)}"

    def transition(self, source: str, transition) -> str:
        arguments = [f"self.{transition.target}"]
        if transition.template:
            arguments.append(f'"{transition.template}"')
        if transition.condition:
            arguments.append(self.expression(transition.condition))
        method = "add" if transition.template else "add_empty"
        return f"self.{source}.{method}({', '.join(arguments)})"

    def copy(self, source: str, target: str) -> str:
        return f"self.{target}.copy_outgoing_transitions_from(self.{source})"

    def remove(self, morpheme: str, source: str) -> str:
        return f"self.{source}.remove_transitions_to({self.morpheme_name(morpheme)})"

    def state(self, state: State) -> str:
        morpheme = self.morpheme_name(state.morpheme)
        flags = ", ".join(
            str(f) for f in (state.terminal, state.derivative, state.pos_root)
        )
        return f'self.{state.name} = MorphemeState("{state.id_}", {morpheme}, {flags})'

    def write(self, informal: bool) -> str:
        sections = self.sections()
        name = "InformalTurkishMorphotactics" if informal else "TurkishMorphotactics"
        base = "TurkishMorphotactics" if informal else "object"
        out = [f"class {name}({base}):", "    def make_states(self):"]
        if informal:
            out.append("        super().make_states()")
        for title, start, statements in sections:
            if title != "States":
                continue
            previous = start
            for state in statements:
                out += self.comments_between(previous + 1, state.line, "        ")
                out.append("        " + self.state(state))
                previous = state.line
        out += ["", "    def make_graph(self):"]
        if informal:
            out.append("        super().make_graph()")
        methods = [(t, s, st) for t, s, st in sections if t != "States"]
        out += [
            f"        self.{method_name(title, 'python')}()" for title, _, _ in methods
        ]
        for title, start, statements in methods:
            out += ["", f"    def {method_name(title, 'python')}(self):"]
            out += self.section_lines(statements, start, "        ") or ["        pass"]
        return tidy(out)


class JavaWriter(Writer):
    comment = "//"
    indent = "  "

    def has_negative_form(self, expression) -> bool:
        return (
            self.is_attribute(expression)
            or expression == ("name", "HasAnySuffixSurface")
            or (
                expression[0] == "call"
                and expression[1] in ("DictionaryItemIs", "DictionaryItemIsAny")
            )
        )

    def method(self, kind: str) -> str:
        return kind

    def negated_method(self, kind: str) -> str:
        return f"{kind}Not"

    def state_name(self, name: str) -> str:
        return name

    def morpheme_name(self, id_: str) -> str:
        return self.morphemes[id_].rstrip("_")

    def name(self, name: str) -> str:
        if name in PHONETIC | ROOT:
            return f"has({self.attribute(name)})"
        constants = {
            "HasTail": "Conditions.HAS_TAIL",
            "HasAnySuffixSurface": "Conditions.HAS_SURFACE",
        }
        if name in constants:
            return constants[name]
        if name in NO_FIELDS:
            return f"new {name}()"
        return name

    def negation(self, operand) -> str:
        if self.is_attribute(operand):
            return f"notHave({self.attribute(operand[1])})"
        if operand == ("name", "HasAnySuffixSurface"):
            return "Conditions.HAS_NO_SURFACE"
        if operand[0] == "call" and operand[1] == "DictionaryItemIs":
            return f"rootIsNot({', '.join(self.arguments(operand[1], operand[2]))})"
        if operand[0] == "call" and operand[1] == "DictionaryItemIsAny":
            return f"rootIsNone({', '.join(self.arguments(operand[1], operand[2]))})"
        return f"{self.expression(operand)}.not()"

    def call(self, name: str, arguments: list) -> str:
        values = ", ".join(self.arguments(name, arguments))
        functions = {
            "DictionaryItemIs": "rootIs",
            "DictionaryItemIsAny": "rootIsAny",
            "PreviousStateIs": "previousStateIs",
            "PreviousStateIsNot": "previousStateIsNot",
        }
        if name in functions:
            return f"{functions[name]}({values})"
        return f"new {name}({values})"

    def item_declaration(self, id_: str, name: str) -> str:
        return f'DictionaryItem {name} = lexicon.getItemById("{id_}");'

    def condition(self, name: str, expression) -> str:
        return f"Condition {name} = {self.expression(expression)};"

    def transition(self, source: str, transition) -> str:
        arguments = [transition.target]
        if transition.template:
            arguments.append(f'"{transition.template}"')
        if transition.condition:
            arguments.append(self.expression(transition.condition))
        method = "add" if transition.template else "addEmpty"
        return f"{source}.{method}({', '.join(arguments)});"

    def copy(self, source: str, target: str) -> str:
        return f"{target}.copyOutgoingTransitionsFrom({source});"

    def remove(self, morpheme: str, source: str) -> str:
        return f"{source}.removeTransitionsTo({self.morpheme_name(morpheme)});"

    def state(self, state: State) -> str:
        morpheme = self.morpheme_name(state.morpheme)
        if state.pos_root or (state.terminal and state.derivative):
            chain = "".join(
                f".{name}()"
                for name, flag in (
                    ("terminal", state.terminal),
                    ("derivative", state.derivative),
                    ("posRoot", state.pos_root),
                )
                if flag
            )
            value = f'builder("{state.id_}", {morpheme}){chain}.build()'
        elif state.terminal:
            value = f'terminal("{state.id_}", {morpheme})'
        elif state.derivative:
            value = f'nonTerminalDerivative("{state.id_}", {morpheme})'
        else:
            value = f'nonTerminal("{state.id_}", {morpheme})'
        return f"MorphemeState {state.name} = {value};"

    def write(self, informal: bool) -> str:
        sections = self.sections()
        name = "InformalTurkishMorphotactics" if informal else "TurkishMorphotactics"
        extends = " extends TurkishMorphotactics" if informal else ""
        out = [f"public class {name}{extends} {{", ""]
        for title, start, statements in sections:
            if title != "States":
                continue
            previous = start
            for state in statements:
                out += self.comments_between(previous + 1, state.line, "  ")
                out.append("  " + self.state(state))
                previous = state.line
        methods = [(t, s, st) for t, s, st in sections if t != "States"]
        out += ["", "  protected void makeGraph() {"]
        if informal:
            out.append("    super.makeGraph();")
        out += [f"    {method_name(title, 'java')}();" for title, _, _ in methods]
        out.append("  }")
        for title, start, statements in methods:
            out += ["", f"  private void {method_name(title, 'java')}() {{"]
            out += self.section_lines(statements, start, "    ")
            out.append("  }")
        out.append("}")
        return tidy(out)


def tidy(lines: list[str]) -> str:
    """Drops repeated blank lines, and blank lines that open or close a block."""
    result: list[str] = []
    for line in lines:
        opens = result and result[-1].rstrip().endswith((":", "{"))
        if not line and (not result or not result[-1] or opens):
            continue
        if line.strip() == "}" and result and not result[-1]:
            result.pop()
        result.append(line)
    return "\n".join(result).rstrip() + "\n"


def method_name(title: str, style: str) -> str:
    """The method of a section, as zeyrek and Zemberek named it: "Noun states" is
    `connect_noun_states` and `connectNounStates`."""
    words = title.lower().split()
    prefix = "handle" if title == "Post processing connections" else "connect"
    if style == "python":
        return "_".join([prefix, *words])
    return prefix + "".join(word.capitalize() for word in words)


def code(style: str, informal: bool) -> str:
    path = graph_source.INFORMAL_GRAPH_PATH if informal else graph_source.GRAPH_PATH
    if style == "java":
        return JavaWriter(read(path)).write(informal)
    text = PythonWriter(read(path)).write(informal)
    ruff = shutil.which("ruff")
    if ruff is None:
        return text
    formatted = subprocess.run(
        [ruff, "format", "-"], input=text, capture_output=True, text=True, check=False
    )
    return formatted.stdout if formatted.returncode == 0 else text


# ------------------------------------------------------------------------ check


class Finding(NamedTuple):
    path: Path
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.path.name}:{self.line}: {self.message}"


def expression_text(expression) -> str:
    """An expression as the graph files write it, for comparing and for labels."""
    kind = expression[0]
    if kind in ("and", "or"):
        return f"({expression_text(expression[1])} {kind} {expression_text(expression[2])})"
    if kind == "not":
        return f"not {expression_text(expression[1])}"
    if kind == "name":
        return expression[1]
    arguments = ", ".join(f'"{t}"' if k == "string" else t for k, t in expression[2])
    return f"{expression[1]}({arguments})"


def names_used(expression, used: set[str]):
    if expression[0] in ("and", "or"):
        names_used(expression[1], used)
        names_used(expression[2], used)
    elif expression[0] == "not":
        names_used(expression[1], used)
    elif expression[0] == "name":
        used.add(expression[1])


def python_state_names() -> set[str]:
    """States that zeyrek's Python code refers to, which can be roots of paths."""
    names = set()
    for path in Path(morphotactics_module.__file__).parent.glob("*.py"):
        names |= set(
            re.findall(
                r"(?:self|morphotactics)\.(\w+_STA?|\w+_S)\b", path.read_text("utf8")
            )
        )
    return names


class Edge(NamedTuple):
    target: str
    template: str
    condition: str


def edges(sources: list[Source]) -> tuple[dict[str, State], dict[str, list[Edge]]]:
    """The states, and the transitions from each, after `copy` and `remove`."""
    states: dict[str, State] = {}
    for source in sources:
        for statement in source.statements:
            if isinstance(statement, State):
                states[statement.name] = statement
    outgoing: dict[str, list[Edge]] = {name: [] for name in states}
    for source in sources:
        for statement in source.statements:
            if isinstance(statement, Transitions):
                for name in statement.sources:
                    for t in statement.transitions:
                        condition = expression_text(t.condition) if t.condition else ""
                        outgoing[name].append(Edge(t.target, t.template, condition))
            elif isinstance(statement, Copy):
                outgoing[statement.target] += outgoing[statement.source]
            elif isinstance(statement, Remove):
                outgoing[statement.source] = [
                    e
                    for e in outgoing[statement.source]
                    if states[e.target].morpheme != statement.morpheme
                ]
    return states, outgoing


def check_conditions(source: Source, items: set[str]) -> list[Finding]:
    """Named conditions that aren't used, items that aren't in the lexicon, and
    transitions written twice, in one graph file."""
    findings = []
    defined: dict[str, int] = {}
    used: set[str] = set()
    seen: dict[tuple, int] = {}

    def check_items(expression, line: int):
        names_used(expression, used)
        found: dict[str, None] = {}
        expression_items(expression, found)
        for item in found:
            if item not in items:
                message = f"{item} isn't in the default lexicon, so it never matches"
                findings.append(Finding(source.path, line, message))

    for statement in source.statements:
        if isinstance(statement, Condition):
            check_items(statement.expression, statement.line)
            name = statement.name
            if name in defined and name not in used:
                message = f"condition {name} isn't used before it's defined again"
                findings.append(Finding(source.path, defined[name], message))
            defined[name] = statement.line
            used.discard(name)
        elif isinstance(statement, Transitions):
            for t in statement.transitions:
                if t.condition:
                    check_items(t.condition, t.line)
                condition = expression_text(t.condition) if t.condition else ""
                for name in statement.sources:
                    key = (name, t.target, t.template, condition)
                    if key in seen:
                        message = (
                            f"this transition from {name} is also on line {seen[key]}"
                        )
                        findings.append(Finding(source.path, t.line, message))
                    seen.setdefault(key, t.line)
    for name, line in defined.items():
        if name not in used:
            findings.append(Finding(source.path, line, f"condition {name} isn't used"))
    return findings


def check() -> list[Finding]:
    from zeyrek import lexicon_cache

    cache = lexicon_cache.bundled_cache()
    sources = [read(path) for path in files(informal=True)]
    findings = []
    for source in sources:
        findings += check_conditions(source, set(cache.rows_by_id))

    states, outgoing = edges(sources)
    stem_states = set(cache.columns["stem_state"])
    by_id = {state.id_: name for name, state in states.items()}
    roots = {name for name, state in states.items() if state.pos_root}
    roots |= {by_id[id_] for id_ in stem_states if id_ in by_id}
    roots |= python_state_names() & set(states)
    reached, queue = set(roots), deque(roots)
    while queue:
        for edge in outgoing[queue.popleft()]:
            if edge.target not in reached:
                reached.add(edge.target)
                queue.append(edge.target)
    path_of = {}
    for source in sources:
        for statement in source.statements:
            if isinstance(statement, State):
                path_of[statement.name] = source.path
    for name, state in states.items():
        if name not in reached:
            findings.append(
                Finding(path_of[name], state.line, f"no path reaches {name}")
            )
        elif not state.terminal and not outgoing[name]:
            findings.append(
                Finding(
                    path_of[name],
                    state.line,
                    f"{name} isn't terminal and has no transitions, so no path can end there",
                )
            )
    return sorted(findings, key=lambda f: (f.path.name, f.line))


# ------------------------------------------------------------------------ dot


def dot(informal: bool, start: "str | None", depth: int) -> str:
    states, outgoing = edges([read(path) for path in files(informal)])
    if start is not None:
        if start not in states:
            raise SystemExit(f"unknown state {start!r}")
        shown, frontier = {start}, [start]
        for _ in range(depth):
            frontier = [
                e.target
                for name in frontier
                for e in outgoing[name]
                if e.target not in shown
            ]
            shown |= set(frontier)
    else:
        shown = set(states)

    def quote(text: str) -> str:
        escaped = text.replace("\\", "\\\\").replace('"', '\\"')
        return '"' + escaped.replace("\n", "\\n") + '"'

    lines = [
        "digraph morphotactics {",
        "  rankdir=LR;",
        '  node [fontname="Helvetica"];',
        '  edge [fontname="Helvetica", fontsize=10];',
    ]
    for name in states:
        if name in shown:
            state = states[name]
            attributes = [f"label={quote(state.id_ + chr(10) + state.morpheme)}"]
            if state.terminal:
                attributes.append("peripheries=2")
            if state.derivative:
                attributes.append("shape=box")
            if state.pos_root:
                attributes.append("style=bold")
            lines.append(f"  {quote(name)} [{', '.join(attributes)}];")
    for name in states:
        if name not in shown:
            continue
        for edge in outgoing[name]:
            if edge.target in shown:
                label = edge.template or "ε"
                if edge.condition:
                    label += "\n" + edge.condition
                lines.append(
                    f"  {quote(name)} -> {quote(edge.target)} [label={quote(label)}];"
                )
    lines.append("}")
    return "\n".join(lines) + "\n"


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    code_parser = commands.add_parser(
        "code", help="write the graph as Python or Java code"
    )
    code_parser.add_argument("--style", choices=["python", "java"], default="python")
    code_parser.add_argument(
        "--informal", action="store_true", help="the informal graph file"
    )
    commands.add_parser("check", help="report probable mistakes in the graph files")
    dot_parser = commands.add_parser("dot", help="write the graph for Graphviz")
    dot_parser.add_argument(
        "--informal", action="store_true", help="add the informal graph"
    )
    dot_parser.add_argument("--state", help="draw only the states near this one")
    dot_parser.add_argument(
        "--depth", type=int, default=2, help="how many steps from --state"
    )
    args = parser.parse_args(argv)

    if args.command == "code":
        sys.stdout.write(code(args.style, args.informal))
    elif args.command == "dot":
        sys.stdout.write(dot(args.informal, args.state, args.depth))
    else:
        findings = check()
        for finding in findings:
            print(finding)
        return 1 if findings else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
