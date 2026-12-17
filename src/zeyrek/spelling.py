"""
Spell checking: whether a word is spelled right, and the words it may be a misspelling
of.

This is a port of Zemberek's `TurkishSpellChecker`. A word is spelled right if one of
its analyses, written out with the word's case and apostrophe, is the word itself.
To suggest corrections, the checker walks a letter graph of every stem followed by
every ending in `resources/tr/endings.gz`, and finds the words one edit away from the
misspelling: a letter deleted, added, replaced, or swapped with the next one. The
words the analyzer accepts are ranked by how often they appear in Zemberek's corpus,
from its unigram language model in `resources/tr/lm-unigram.gz`, and by how far they
are from the misspelling. `SpellChecker.suggest_in_context` ranks them instead by how
often they follow the word before and precede the word after, from Zemberek's bigram
model in `resources/tr/lm-bigram.gz`.
"""

import bisect
import functools
import gzip
import math
from array import array
from enum import Enum, auto
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, TypeVar

from zeyrek import tr
from zeyrek.attributes import PrimaryPos, RootAttribute, SecondaryPos
from zeyrek.binary import f32
from zeyrek.rulebasedanalyzer import SingleAnalysis

if TYPE_CHECKING:
    from collections.abc import Iterable

    from zeyrek.morphology import MorphAnalyzer

RESOURCES_DIR = Path(__file__).parent / "resources" / "tr"
UNIGRAM_PATH = RESOURCES_DIR / "lm-unigram.gz"
BIGRAM_PATH = RESOURCES_DIR / "lm-bigram.gz"
ENDINGS_PATH = RESOURCES_DIR / "endings.gz"

EDIT_DISTANCE_WEIGHT = 2.4
DIACRITIC_DIFF_WEIGHT = 0.65
MAX_PENALTY = 1.0

APOSTROPHES = "′´`’‘'"
LETTERS = "abcçdefgğhıijklmnoöprsştuüvyzxwqâîû"
_STRIP_APOSTROPHES = str.maketrans("", "", APOSTROPHES)
_STRAIGHTEN_APOSTROPHES = str.maketrans(APOSTROPHES, "'" * len(APOSTROPHES))
_DOTTED_LOWER = str.maketrans("Iİ", "ıi")
_DOTTED_UPPER = str.maketrans("ıi", "Iİ")

_T = TypeVar("_T")

_EMPTY, _STEM, _ENDING = range(3)
# Shared by the nodes without children, to save memory. It is never changed.
_NO_CHILDREN: dict = {}


class _Node:
    """A letter in the graph. The node of a word's last letter has the word."""

    __slots__ = ("children", "epsilons", "kind", "letter", "word")

    def __init__(self, letter: str, kind: int = _EMPTY, word: "str | None" = None):
        self.letter = letter
        self.kind = kind
        self.word = word
        self.children: dict[str, _Node] = _NO_CHILDREN
        # The roots of other graphs that can follow this node, like endings after a stem.
        self.epsilons: list[_Node] | None = None

    def add_word(self, word: str, kind: int) -> None:
        node = self
        for letter in word[:-1]:
            child = node.children.get(letter)
            if child is None:
                child = node._add_child(_Node(letter))
            node = child
        child = node.children.get(word[-1])
        if child is None:
            node._add_child(_Node(word[-1], kind, word))
        else:
            child.kind, child.word = kind, word

    def _add_child(self, child: "_Node") -> "_Node":
        if self.children is _NO_CHILDREN:
            self.children = {}
        self.children[child.letter] = child
        return child

    def matching_children(self, letter: str) -> list["_Node"]:
        """The children for a letter, here and at the roots this node connects to."""
        found = [child] if (child := self.children.get(letter)) else []
        for root in self.epsilons or ():
            if child := root.children.get(letter):
                found.append(child)
        return found

    def all_children(self) -> list["_Node"]:
        found = list(self.children.values())
        for root in self.epsilons or ():
            found.extend(root.children.values())
        return found

    def nodes_with_words(self) -> list["_Node"]:
        found = []
        stack = [self]
        while stack:
            node = stack.pop()
            if node.word is not None:
                found.append(node)
            stack.extend(node.children.values())
        return found


class _Hypothesis(NamedTuple):
    """A path through the graph: the node it reached, its penalty, the index of the
    last letter of the input it read, and the stem and ending it went through."""

    node: _Node
    penalty: float
    index: int
    word: "str | None"
    ending: "str | None"

    def to(
        self, node: _Node, penalty: float, index: int, word_node: "_Node | None" = None
    ) -> "_Hypothesis":
        word, ending = self.word, self.ending
        if word_node is not None and word_node.word is not None:
            if word_node.kind == _STEM:
                word = word_node.word
            elif word_node.kind == _ENDING:
                ending = word_node.word
        return _Hypothesis(node, self.penalty + penalty, index, word, ending)


class _Decoder:
    """Finds the words of a letter graph at most `MAX_PENALTY` edits from the input.

    A deletion, an insertion, a substitution and a transposition of two letters cost
    one edit each. This is Zemberek's `CharacterGraphDecoder`.
    """

    def __init__(self, root: _Node):
        self.root = root

    def suggestions(self, text: str) -> dict[str, float]:
        """The words and their penalties, lowest penalty first, then in alphabetical
        order, so that the suggestions come in the same order on every run."""
        finished: dict[str, float] = {}
        current = self._expand(
            _Hypothesis(self.root, 0.0, -1, None, None), text, finished
        )
        while current:
            following: set[_Hypothesis] = set()
            for hypothesis in current:
                following |= self._expand(hypothesis, text, finished)
            current = following
        return dict(sorted(finished.items(), key=lambda item: (item[1], item[0])))

    @staticmethod
    def _finish(hypothesis: _Hypothesis, finished: dict[str, float]) -> None:
        word = (hypothesis.word or "") + (hypothesis.ending or "")
        if word not in finished or finished[word] > hypothesis.penalty:
            finished[word] = hypothesis.penalty

    def _expand(
        self, hyp: _Hypothesis, text: str, finished: dict[str, float]
    ) -> set[_Hypothesis]:
        following: set[_Hypothesis] = set()
        next_index = hyp.index + 1
        in_bounds = next_index < len(text)
        at_end = next_index == len(text) - 1
        node = hyp.node

        if in_bounds:
            for child in node.matching_children(text[next_index]):
                new = hyp.to(child, 0, next_index, child)
                following.add(new)
                if at_end and child.word is not None:
                    self._finish(new, finished)
        elif node.word is not None:
            self._finish(hyp, finished)

        if hyp.penalty >= MAX_PENALTY:
            return following
        children = node.all_children() if node.epsilons else node.children.values()

        if in_bounds and hyp.penalty + 1 <= MAX_PENALTY:
            # A substitution costs an edit even for the same letter, as in Zemberek.
            for child in children:
                new = hyp.to(child, 1, next_index, child)
                if not at_end:
                    following.add(new)
                elif child.word is not None:
                    self._finish(new, finished)

        if hyp.penalty + 1 > MAX_PENALTY:
            return following
        if in_bounds:
            following.add(hyp.to(node, 1, next_index))
        for child in children:
            following.add(hyp.to(child, 1, hyp.index, child))
        if in_bounds and len(text) > 2 and next_index < len(text) - 1:
            self._transpose(hyp, text, next_index, following, finished)
        return following

    def _transpose(
        self,
        hyp: _Hypothesis,
        text: str,
        index: int,
        following: set[_Hypothesis],
        finished: dict[str, float],
    ) -> None:
        at_end = index + 1 == len(text) - 1
        for first in hyp.node.matching_children(text[index + 1]):
            for second in first.matching_children(text[index]):
                new = hyp.to(
                    second, 1, index + 1, first if first.kind == _STEM else None
                )
                new = new.to(second, 0, index + 1, second)
                if at_end:
                    if second.word is not None:
                        self._finish(new, finished)
                    if new.penalty < MAX_PENALTY:
                        following.add(new)
                else:
                    following.add(new)


class _Case(Enum):
    DEFAULT = auto()
    LOWER = auto()
    UPPER = auto()
    TITLE = auto()
    UPPER_ROOT_LOWER_ENDING = auto()
    MIXED = auto()


def _guess_case(word: str) -> _Case:
    """The case a word is written in: "Ankara'ya" is in title case, and "ANKARA'ya"
    has an uppercase root and a lowercase ending."""
    first_upper = False
    lower = upper = letters = 0
    for i, char in enumerate(word):
        if not char.isalpha():
            continue
        if i == 0:
            first_upper = char.isupper()
            upper += first_upper
            lower += not first_upper
        elif char.isupper():
            upper += 1
        elif char.islower():
            lower += 1
        letters += 1
    if letters == 0:
        return _Case.DEFAULT
    if letters == lower:
        return _Case.LOWER
    if letters == upper:
        return _Case.UPPER
    if first_upper and letters == lower + 1:
        return _Case.TITLE
    apostrophe = word.find("'")
    if (
        0 < apostrophe < len(word) - 1
        and _guess_case(word[:apostrophe]) == _Case.UPPER
        and _guess_case(word[apostrophe + 1 :]) == _Case.LOWER
    ):
        return _Case.UPPER_ROOT_LOWER_ENDING
    return _Case.MIXED


def _is_vulgar(analysis: SingleAnalysis) -> bool:
    """Whether the analysis's item, or the item it refers to, is a vulgar word."""
    item = analysis.dict_item
    ref = item.ref_item
    return RootAttribute.Vulgar in item.attributes or (
        ref is not None and RootAttribute.Vulgar in ref.attributes
    )


_WITH_APOSTROPHE = {
    SecondaryPos.ProperNoun,
    SecondaryPos.Abbreviation,
    SecondaryPos.Date,
    SecondaryPos.Clock,
    SecondaryPos.Email,
    SecondaryPos.Url,
    SecondaryPos.Mention,
    SecondaryPos.HashTag,
}


def _apostrophe_required(analysis: SingleAnalysis) -> bool:
    item = analysis.dict_item
    if item.has_attribute(RootAttribute.NoQuote):
        return False
    return item.secondary_pos in _WITH_APOSTROPHE or (
        item.primary_pos == PrimaryPos.Numeral
        and item.has_attribute(RootAttribute.Runtime)
    )


def _base(analysis: SingleAnalysis) -> str:
    """The word without its suffixes: the lemma of a name or an abbreviation, which has
    its capital letters, and the stem of another word, such as "kitab" of "kitabı"."""
    item = analysis.dict_item
    if _apostrophe_required(analysis) or item.has_attribute(RootAttribute.NoQuote):
        return item.normalized_lemma
    return analysis.stem


def _join(
    analysis: SingleAnalysis, base: str, suffix: str, apostrophe: "str | None"
) -> str:
    """A name or an abbreviation has an apostrophe before its suffixes: "Ankara'ya"."""
    if suffix and _apostrophe_required(analysis):
        return base + (apostrophe or "'") + suffix
    return base + suffix


def _lower(word: str) -> str:
    """Lowercases any letter, with the Turkish dotted and dotless i."""
    return word.translate(_DOTTED_LOWER).lower()


def _upper(word: str) -> str:
    return word.translate(_DOTTED_UPPER).upper()


def _normalize(word: str) -> str:
    """The word in lowercase with each character that isn't a letter, "." or "-" as
    "?": Zemberek's `TurkishAlphabet.normalize`."""
    return "".join(c if c in LETTERS or c in ".-" else "?" for c in _lower(word))


def _capitalize(word: str) -> str:
    return _upper(word[:1]) + _lower(word[1:])


def _surface_in_case(
    analysis: SingleAnalysis, case: _Case, apostrophe: "str | None"
) -> str:
    """The word of an analysis written in `case`, or an empty string when it can't be:
    only a word with an apostrophe has an uppercase root and a lowercase ending."""
    # Suffixes are Turkish after an English word too: "Twitter'ın" is "TWITTER'IN".
    english = analysis.dict_item.has_attribute(RootAttribute.LocaleEn)
    to_lower = str.lower if english else _lower
    to_upper = str.upper if english else _upper
    base, suffix = _base(analysis), analysis.suffix
    if case == _Case.DEFAULT:
        return _join(analysis, base, suffix, apostrophe)
    if case == _Case.LOWER:
        return _join(analysis, to_lower(base), _lower(suffix), apostrophe)
    if case == _Case.UPPER:
        return _join(analysis, to_upper(base), _upper(suffix), apostrophe)
    if case == _Case.TITLE:
        return _capitalize(_join(analysis, base, suffix, apostrophe))
    if case == _Case.UPPER_ROOT_LOWER_ENDING:
        if suffix and not _apostrophe_required(analysis):
            return ""
        root = to_upper(analysis.dict_item.normalized_lemma)
        return _join(analysis, root, suffix, apostrophe)
    return ""


def _can_be_written_in(analysis: SingleAnalysis, case: _Case) -> bool:
    proper = analysis.dict_item.secondary_pos in (
        SecondaryPos.ProperNoun,
        SecondaryPos.Abbreviation,
    )
    if case == _Case.LOWER:
        return not proper
    if case == _Case.UPPER_ROOT_LOWER_ENDING:
        return proper
    return case != _Case.MIXED


def _apostrophe_of(word: str) -> "str | None":
    if word.find("’") > 0:
        return "’"
    if word.find("'") > 0:
        return "'"
    return None


def _diacritic_differences(source: str, target: str) -> int:
    """The letters that differ only in their marks, like "ı" and "i", in the parts of
    the two words that match apart from those marks."""
    a = _lower(source.translate(_STRIP_APOSTROPHES))
    b = _lower(target.translate(_STRIP_APOSTROPHES))
    if len(a) == len(b):
        return sum(
            x != y and tr.to_ascii(x) == tr.to_ascii(y)
            for x, y in zip(a, b, strict=True)
        )
    differences = 0
    left = 0
    for x, y in zip(a, b, strict=False):
        if tr.to_ascii(x) != tr.to_ascii(y):
            break
        differences += x != y
        left += 1
    right_a, right_b = len(a), len(b)
    while right_a > left and right_b > left:
        x, y = a[right_a - 1], b[right_b - 1]
        if tr.to_ascii(x) != tr.to_ascii(y):
            break
        differences += x != y
        right_a -= 1
        right_b -= 1
    return differences


def _look_up(table: dict[str, _T], word: str, unknown: _T) -> _T:
    """A word's entry in a language model's vocabulary. A word with an apostrophe after
    its first letter is a proper noun, so it is looked up capitalized first, then in
    lowercase. Other words are looked up in lowercase."""
    word = word.translate(_STRAIGHTEN_APOSTROPHES)
    if word.find("'") > 0:
        found = table.get(_capitalize(word))
        if found is not None:
            return found
    return table.get(_lower(word), unknown)


def _log_scale(log_base: float) -> float:
    """Converts a natural logarithm to a model's base."""
    return 1 / math.log(log_base) if log_base > 1.0001 else 1.0


class _UnigramModel:
    """How often each word appears in Zemberek's corpus, as a log probability."""

    def __init__(self, path: Path = UNIGRAM_PATH):
        self.probabilities: dict[str, float] = {}
        with gzip.open(path, "rt", encoding="utf-8") as f:
            self.scale = _log_scale(float(f.readline().split("\t")[1]))
            for line in f:
                probability, words = line.rstrip("\n").split("\t")
                value = float(probability)
                self.probabilities.update(dict.fromkeys(words.split(" "), value))
        self.unknown = self.probabilities["<unk>"]

    def probability(self, word: str) -> float:
        return _look_up(self.probabilities, word, self.unknown)


class _BigramModel:
    """Zemberek's back-off bigram model: the log probability of a word after another.

    A pair the model doesn't have gets the first word's back-off weight plus the
    second word's own log probability. The format is in `scripts/build_bigram_lm.py`.
    """

    def __init__(self, path: Path = BIGRAM_PATH):
        self.ids: dict[str, int] = {}
        self.unigrams = array("d")
        self.backoffs = array("d")
        # A pair is `left * size + right`, sorted for a binary search: a dict of the
        # 800,000 pairs would take several times the memory.
        self.pairs = array("q")
        self.probabilities = array("d")
        with gzip.open(path, "rt", encoding="utf-8") as f:
            header = f.readline().rstrip("\n").split("\t")
            base = float(header[1])
            self.scale = _log_scale(base)
            # The factor that converts the model's `f32` values to natural logarithms,
            # as Zemberek's normalizer does when it loads the model with the base
            # `(float) Math.E`.
            self.to_natural = f32(math.log(base) / math.log(f32(math.e)))
            self.size = int(header[3])
            for i in range(self.size):
                word, probability, backoff = f.readline().rstrip("\n").split("\t")
                self.ids[word] = i
                self.unigrams.append(float(probability))
                self.backoffs.append(float(backoff))
            for line in f:
                left, following = line.rstrip("\n").split("\t")
                pair = int(left) * self.size
                for entry in following.split(" "):
                    difference, probability = entry.split(":")
                    pair += int(difference)
                    if self.pairs and self.pairs[-1] >= pair:
                        raise ValueError(
                            f"The bigram model's pairs aren't sorted: {line}"
                        )
                    self.pairs.append(pair)
                    self.probabilities.append(float(probability))
        self.unknown = self.ids["<unk>"]
        self.start = self.ids["<s>"]
        self.end = self.ids["</s>"]

    def index(self, word: str) -> int:
        return _look_up(self.ids, word, self.unknown)

    def contains_word(self, word: str) -> bool:
        """Whether the model has the word, exactly as it's written."""
        return word in self.ids

    def natural_log_probability(self, prev: str | None, cur: str | None) -> float:
        """The natural log probability of `cur` after `prev` in `f32`, as Zemberek's
        normalizer computes it: each stored value is converted before they're added.
        `None` is the start or the end of the sentence."""
        left = self.start if prev is None else self.index(prev)
        right = self.end if cur is None else self.index(cur)
        m = self.to_natural
        pair = left * self.size + right
        i = bisect.bisect_left(self.pairs, pair)
        if i < len(self.pairs) and self.pairs[i] == pair:
            return f32(f32(self.probabilities[i]) * m)
        return f32(
            f32(f32(self.backoffs[left]) * m) + f32(f32(self.unigrams[right]) * m)
        )

    def probability(self, left: int, right: int) -> float:
        pair = left * self.size + right
        i = bisect.bisect_left(self.pairs, pair)
        if i < len(self.pairs) and self.pairs[i] == pair:
            return self.probabilities[i]
        return self.backoffs[left] + self.unigrams[right]


@functools.cache
def _unigram_model() -> _UnigramModel:
    return _UnigramModel()


@functools.cache
def _bigram_model() -> _BigramModel:
    return _BigramModel()


def _ranked(scored: "Iterable[tuple[str, float]]") -> list[str]:
    """The words, highest score first. Words with the same score keep their order."""
    return [
        surface for surface, _ in sorted(scored, key=lambda item: item[1], reverse=True)
    ]


@functools.cache
def _endings() -> tuple[str, ...]:
    with gzip.open(ENDINGS_PATH, "rt", encoding="utf-8") as f:
        return tuple(line.rstrip("\n") for line in f if line.strip())


class SpellChecker:
    """
    Checks the spelling of Turkish words and suggests corrections.

    >>> import zeyrek
    >>> checker = zeyrek.SpellChecker(analyzer)
    >>> checker.check("kitabımızdaymış")
    True
    >>> checker.check("gelmiyrum")
    False
    >>> checker.suggest("gelmiyrum")
    ['gelmiyorum']

    Creating a checker builds a letter graph of the analyzer's stems, which takes
    under a second and about 60 MB of memory. The first `suggest` loads the language
    model, another 45 MB, and the first `suggest_in_context` the bigram model, another
    20 MB, or 35 MB without zeyrek-rs. Create one checker and reuse it.

    Args:
        analyzer: The analyzer whose dictionary the words are checked against.
            Defaults to a new `MorphAnalyzer`.
    """

    def __init__(self, analyzer: "MorphAnalyzer | None" = None):
        if analyzer is None:
            from zeyrek.morphology import MorphAnalyzer

            analyzer = MorphAnalyzer()
        self.analyzer = analyzer
        # The checker of zeyrek-rs, when the analyzer runs in Rust.
        self._rust = None
        if analyzer.uses_rust:
            import zeyrek_rs

            self._rust = zeyrek_rs.SpellChecker(analyzer._rust)
        else:
            self._decoder = _Decoder(self._stem_ending_graph())

    def __getstate__(self) -> dict:
        """What a pickle or a copy of the checker keeps: everything but the checker
        in Rust, which the copy makes again from its analyzer."""
        return {name: value for name, value in vars(self).items() if name != "_rust"}

    def __setstate__(self, state: dict):
        vars(self).update(state)
        self._rust = None
        if self.analyzer.uses_rust:
            import zeyrek_rs

            self._rust = zeyrek_rs.SpellChecker(self.analyzer._rust)
        elif "_decoder" not in state:
            # It was pickled where zeyrek-rs is installed, and is read where it isn't.
            self._decoder = _Decoder(self._stem_ending_graph())

    def _stem_ending_graph(self) -> _Node:
        stems = _Node("")
        transitions = self.analyzer.morphotactics.stem_transitions
        for surface, primary_pos, secondary_pos in transitions.surfaces_with_pos():
            if (
                surface
                and primary_pos != PrimaryPos.Punctuation
                and secondary_pos != SecondaryPos.Abbreviation
            ):
                stems.add_word(surface, _STEM)
        endings = _Node("")
        for ending in _endings():
            endings.add_word(ending, _ENDING)
        for node in stems.nodes_with_words():
            node.epsilons = [endings]
        return stems

    def check(self, word: str) -> bool:
        """
        Whether a word is spelled right: whether one of its analyses, written in the
        word's case and with its apostrophe, is the word itself.

        A proper noun needs its capital letter and its apostrophe.

        >>> checker.check("Ankara'dan")
        True
        >>> checker.check("ankaradan")
        False

        Args:
            word: The word to check.

        Returns:
            Whether the word is spelled right.
        """
        if self._rust is not None:
            return self._rust.check(word)
        case = _guess_case(word)
        apostrophe = _apostrophe_of(word)
        return any(
            _can_be_written_in(analysis, case)
            and _surface_in_case(analysis, case, apostrophe) == word
            for analysis in self.analyzer._parse(word)
        )

    def suggest(self, word: str) -> list[str]:
        """
        Words one edit away from a word, most likely first.

        An edit deletes, adds or replaces a letter, or swaps two letters next to each
        other. Swapping a letter for the same letter with or without its marks, like
        "s" for "ş", costs less than other edits. The suggestions are ranked by how
        many edits they need, and by how often they appear in Zemberek's corpus. A
        word that is spelled right is suggested too.

        >>> checker.suggest("öğretmenlerimizdn")
        ['öğretmenlerimizin', 'öğretmenlerimizden', 'öğretmenlerimizde', 'öğretmenlerimizdi']
        >>> checker.suggest("yapiyorum")
        ['yapıyorum']

        Args:
            word: The word to correct.

        Returns:
            The suggestions, most likely first.
        """
        if self._rust is not None:
            return self._rust.suggest(word)
        model = _unigram_model()
        return _ranked(
            (surface, model.probability(surface) - model.scale * penalty)
            for surface, penalty in self._candidates(word).items()
        )

    def suggest_in_context(
        self, word: str, left: "str | None" = None, right: "str | None" = None
    ) -> list[str]:
        """
        Words one edit away from a word, most likely first between `left` and `right`.

        The suggestions are those of `suggest`, ranked by how often they follow the
        word on the left and precede the word on the right in Zemberek's corpus,
        and by how far they are from the misspelling. A neighbour with an apostrophe
        is looked up capitalized first, as a proper noun; otherwise its case doesn't
        matter.

        >>> checker.suggest("kr")[:3]
        ['ki', 'kar', 'kur']
        >>> checker.suggest_in_context("kr", None, "yağıyor")[:3]
        ['kar', 'ki', 'kur']

        Before "yağıyor", is falling, "kar", snow, comes first.

        Args:
            word: The word to correct.
            left: The word before it, or `None` if it starts a sentence.
            right: The word after it, or `None` if it ends a sentence.

        Returns:
            The suggestions, most likely first.
        """
        if self._rust is not None:
            return self._rust.suggest_in_context(word, left, right)
        model = _bigram_model()
        left_id = model.start if left is None else model.index(left)
        right_id = model.end if right is None else model.index(right)
        scored = []
        for surface, penalty in self._candidates(word).items():
            i = model.index(surface)
            probability = model.probability(left_id, i) + model.probability(i, right_id)
            scored.append((surface, probability - model.scale * penalty))
        return _ranked(scored)

    def _candidates(self, word: str) -> dict[str, float]:
        """The words the analyzer accepts near a word, with their edit penalties."""
        stripped = word.translate(_STRIP_APOSTROPHES)
        normalized = _normalize(stripped)
        case = _guess_case(word)
        if case in (_Case.MIXED, _Case.LOWER):
            case = _Case.DEFAULT
        apostrophe = _apostrophe_of(word)
        penalties: dict[str, float] = {}
        for candidate, edits in self._decoder.suggestions(normalized).items():
            for analysis in self.analyzer._parse(candidate):
                # Vulgar words pass `check`, but aren't suggested.
                if _is_vulgar(analysis):
                    continue
                surface = _surface_in_case(analysis, case, apostrophe)
                if not surface:
                    continue
                differences = _diacritic_differences(stripped, surface)
                penalty = (
                    EDIT_DISTANCE_WEIGHT * max(0.0, edits - differences)
                    + DIACRITIC_DIFF_WEIGHT * differences
                )
                if surface not in penalties or penalty < penalties[surface]:
                    penalties[surface] = penalty
        return penalties
