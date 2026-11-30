"""Reads the files that define the morphotactics graph.

`resources/tr/morphotactics.txt` has the states of the graph and the suffixes that
lead from one state to another, and `morphotactics-informal.txt` the ones that
`MorphAnalyzer(informal=True)` adds. `TurkishMorphotactics` builds its graph from them.

`#` starts a comment. A statement is one line, or more while a parenthesis is open:

    state NAME MORPHEME [terminal] [derivative] [pos_root] [id=ID]

A state, which `TurkishMorphotactics` has as its attribute `NAME`. `MORPHEME` is a
morpheme id, such as `A3pl`. `ID` is the state's id, if it isn't `NAME`.

    condition NAME = CONDITION

Names a condition. A later definition of the same name replaces it.

    from STATE[, STATE ...]
      -> TARGET ["TEMPLATE"] [if CONDITION]

Adds a transition from `STATE` to `TARGET` for each `->` line, in order. With several
states, the first one gets all of the transitions, then the next one. `TEMPLATE` is
the suffix, such as `"lAr"`, written as `SuffixTemplateTokenizer` reads it. A
transition without one adds no letters.

    copy STATE to OTHER
    remove MORPHEME from STATE

`copy` gives `OTHER` a copy of each transition that `STATE` has so far, and `remove`
drops the transitions from `STATE` to the states of `MORPHEME`.

A condition combines others with `not`, `and` and `or`, in that order of precedence,
from left to right, and with parentheses. Each one is:

- a named condition,
- a phonetic attribute of the path or a root attribute of its dictionary item, such
  as `LastLetterVowel` or `Voicing`,
- a class of `zeyrek.conditions` with its arguments, such as `PreviousStateIs(vNeg_S)`,
  or without parentheses if it has none, such as `HasTail`. An argument is a state
  name, a morpheme id, a dictionary item id, the name of an attribute or a secondary
  part of speech, or a `"string"`, as `CONDITION_FIELDS` says.
"""

import contextlib
import functools
import inspect
import re
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from zeyrek import conditions as c
from zeyrek.attributes import PhoneticAttribute, RootAttribute, SecondaryPos
from zeyrek.conditions import (
    CONDITION_FIELDS,
    ITEM,
    ITEMS,
    MORPHEME,
    MORPHEMES,
    PHONETIC_ATTRIBUTE,
    ROOT_ATTRIBUTE,
    ROOT_ATTRIBUTES,
    SECONDARY_POS,
    STATE,
    STATES,
    STRING,
    STRINGS,
)

RESOURCES_DIR = Path(__file__).parent / "resources" / "tr"
GRAPH_PATH = RESOURCES_DIR / "morphotactics.txt"
INFORMAL_GRAPH_PATH = RESOURCES_DIR / "morphotactics-informal.txt"

# An expression is ("and" | "or", left, right), ("not", operand), ("name", name) or
# ("call", class name, [("name" | "string", text), ...]).
Expression = tuple


class State(NamedTuple):
    name: str
    morpheme: str
    terminal: bool
    derivative: bool
    pos_root: bool
    id_: str
    line: int


class Condition(NamedTuple):
    name: str
    expression: Expression
    line: int


class Transition(NamedTuple):
    target: str
    template: str
    condition: "Expression | None"
    line: int


class Transitions(NamedTuple):
    sources: tuple[str, ...]
    transitions: list[Transition]
    line: int


class Copy(NamedTuple):
    source: str
    target: str
    line: int


class Remove(NamedTuple):
    morpheme: str
    source: str
    line: int


Statement = State | Condition | Transitions | Copy | Remove


class SourceError(ValueError):
    pass


@contextlib.contextmanager
def located(path: Path, line: int):
    """Adds the file and line to a `SourceError` raised while building a statement."""
    try:
        yield
    except SourceError as e:
        raise SourceError(f"{path.name}, line {line}: {e}") from None


TOKEN = re.compile(r'\s*(?:(->|[(),=])|"([^"]*)"|(\w+))')
FLAGS = ("terminal", "derivative", "pos_root")


def _strip_comment(line: str) -> str:
    in_string = False
    for i, char in enumerate(line):
        if char == '"':
            in_string = not in_string
        elif char == "#" and not in_string:
            return line[:i]
    return line


def _logical_lines(text: str):
    """Each statement's text and line number, with continued lines joined."""
    pending, start, depth = "", 0, 0
    for number, line in enumerate(text.splitlines(), 1):
        line = _strip_comment(line)
        if not pending and not line.strip():
            continue
        if not pending:
            start = number
        pending += " " + line.strip()
        depth += line.count("(") - line.count(")")
        if depth <= 0:
            yield pending.strip(), start
            pending, depth = "", 0
    if pending:
        raise SourceError(f"line {start}: a parenthesis isn't closed")


class _Tokens:
    def __init__(self, text: str, line: int):
        self.line = line
        self.tokens: list[tuple[str, str]] = []
        position = 0
        while position < len(text):
            match = TOKEN.match(text, position)
            if match is None or match.end() == position:
                if text[position:].strip():
                    self.error(f"can't read {text[position:]!r}")
                break
            symbol, string, word = match.groups()
            if symbol:
                self.tokens.append(("symbol", symbol))
            elif string is not None:
                self.tokens.append(("string", string))
            else:
                self.tokens.append(("name", word))
            position = match.end()
        self.position = 0

    def error(self, message: str):
        raise SourceError(f"line {self.line}: {message}")

    def peek(self) -> "tuple[str, str] | None":
        return self.tokens[self.position] if self.position < len(self.tokens) else None

    def next(self) -> tuple[str, str]:
        token = self.peek()
        if token is None:
            self.error("the statement ends too early")
        self.position += 1
        return token

    def take(self, kind: str, value: "str | None" = None) -> str:
        token = self.next()
        if token[0] != kind or (value is not None and token[1] != value):
            self.error(f"expected {value or kind}, found {token[1]!r}")
        return token[1]

    def accept(self, kind: str, value: str) -> bool:
        if self.peek() == (kind, value):
            self.position += 1
            return True
        return False

    def done(self):
        if self.peek() is not None:
            self.error(f"unexpected {self.peek()[1]!r}")

    def names(self) -> list[str]:
        names = [self.take("name")]
        while self.accept("symbol", ","):
            names.append(self.take("name"))
        return names

    def expression(self) -> Expression:
        left = self.conjunction()
        while self.accept("name", "or"):
            left = ("or", left, self.conjunction())
        return left

    def conjunction(self) -> Expression:
        left = self.operand()
        while self.accept("name", "and"):
            left = ("and", left, self.operand())
        return left

    def operand(self) -> Expression:
        if self.accept("name", "not"):
            return ("not", self.operand())
        if self.accept("symbol", "("):
            inner = self.expression()
            self.take("symbol", ")")
            return inner
        name = self.take("name")
        if not self.accept("symbol", "("):
            return ("name", name)
        arguments = []
        while not self.accept("symbol", ")"):
            if arguments:
                self.take("symbol", ",")
            kind, value = self.next()
            if kind not in ("name", "string"):
                self.error(f"expected an argument, found {value!r}")
            arguments.append((kind, value))
        return ("call", name, arguments)


def parse(text: str) -> list[Statement]:
    statements: list[Statement] = []
    for line, number in _logical_lines(text):
        tokens = _Tokens(line, number)
        keyword = tokens.peek()
        if keyword == ("symbol", "->"):
            tokens.next()
            if not statements or not isinstance(statements[-1], Transitions):
                tokens.error("a transition must follow `from`")
            target = tokens.take("name")
            template = ""
            if tokens.peek() and tokens.peek()[0] == "string":
                template = tokens.take("string")
            condition = None
            if tokens.accept("name", "if"):
                condition = tokens.expression()
            tokens.done()
            statements[-1].transitions.append(
                Transition(target, template, condition, number)
            )
            continue
        word = tokens.take("name")
        if word == "state":
            name, morpheme = tokens.take("name"), tokens.take("name")
            flags, id_ = set(), name
            while tokens.peek() is not None:
                flag = tokens.take("name")
                if flag == "id":
                    tokens.take("symbol", "=")
                    id_ = tokens.take("name")
                elif flag in FLAGS:
                    flags.add(flag)
                else:
                    tokens.error(f"unknown flag {flag!r}")
            statements.append(
                State(name, morpheme, *(f in flags for f in FLAGS), id_, number)
            )
        elif word == "condition":
            name = tokens.take("name")
            tokens.take("symbol", "=")
            expression = tokens.expression()
            tokens.done()
            statements.append(Condition(name, expression, number))
        elif word == "from":
            sources = tuple(tokens.names())
            tokens.done()
            statements.append(Transitions(sources, [], number))
        elif word == "copy":
            source = tokens.take("name")
            tokens.take("name", "to")
            target = tokens.take("name")
            tokens.done()
            statements.append(Copy(source, target, number))
        elif word == "remove":
            morpheme = tokens.take("name")
            tokens.take("name", "from")
            source = tokens.take("name")
            tokens.done()
            statements.append(Remove(morpheme, source, number))
        else:
            tokens.error(f"unknown statement {word!r}")
    return statements


@functools.cache
def read(path: Path) -> tuple[Statement, ...]:
    """The statements of a graph file, read once."""
    try:
        return tuple(parse(path.read_text(encoding="utf8")))
    except SourceError as e:
        raise SourceError(f"{path.name}, {e}") from None


_CONDITION_CLASSES = {type_.__name__: type_ for type_ in CONDITION_FIELDS}
_VARIADIC = {
    type_
    for type_ in CONDITION_FIELDS
    if any(
        p.kind == p.VAR_POSITIONAL
        for p in inspect.signature(type_.__init__).parameters.values()
    )
}


class ConditionBuilder:
    """Builds the conditions of a graph file. `state`, `morpheme` and `item` find the
    object that a name or id stands for."""

    def __init__(
        self,
        state: Callable[[str], object],
        morpheme: Callable[[str], object],
        item: Callable[[str], object],
    ):
        self.find = {STATE: state, MORPHEME: morpheme, ITEM: item}
        self.named: dict[str, c.Condition] = {}

    def define(self, name: str, expression: Expression):
        self.named[name] = self.build(expression)

    def build(self, expression: Expression) -> c.Condition:
        kind = expression[0]
        if kind == "and":
            return self.build(expression[1]).and_(self.build(expression[2]))
        if kind == "or":
            return self.build(expression[1]).or_(self.build(expression[2]))
        if kind == "not":
            return self.build(expression[1]).not_()
        if kind == "name":
            return self.name(expression[1])
        return self.call(expression[1], expression[2])

    def name(self, name: str) -> c.Condition:
        if name in self.named:
            return self.named[name]
        if name in PhoneticAttribute.__members__:
            return c.has(PhoneticAttribute[name])
        if name in RootAttribute.__members__:
            return c.has(RootAttribute[name])
        type_ = _CONDITION_CLASSES.get(name)
        if type_ is not None and not CONDITION_FIELDS[type_]:
            return type_()
        raise SourceError(f"unknown condition {name!r}")

    def value(self, kind: str, argument: tuple[str, str]):
        argument_kind, text = argument
        if (argument_kind == "string") != (kind == STRING):
            raise SourceError(f"{text!r} should be a {kind.replace('_', ' ')}")
        if kind in self.find:
            return self.find[kind](text)
        if kind == ROOT_ATTRIBUTE:
            return RootAttribute[text]
        if kind == PHONETIC_ATTRIBUTE:
            return PhoneticAttribute[text]
        if kind == SECONDARY_POS:
            return SecondaryPos[text]
        return text

    def call(self, name: str, arguments: list[tuple[str, str]]) -> c.Condition:
        type_ = _CONDITION_CLASSES.get(name)
        if type_ is None:
            raise SourceError(f"unknown condition class {name!r}")
        (kind,) = CONDITION_FIELDS[type_].values() or (None,)
        if kind in (STATES, MORPHEMES, ITEMS, ROOT_ATTRIBUTES, STRINGS):
            values = [self.value(kind[:-1], argument) for argument in arguments]
            return type_(*values) if type_ in _VARIADIC else type_(values)
        if kind is None or len(arguments) != 1:
            raise SourceError(f"{name} takes {'one argument' if kind else 'none'}")
        return type_(self.value(kind, arguments[0]))
