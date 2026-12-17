"""
A spell checker that finds the words within one weighted edit of a word: a stem from
the lexicon followed by an ending from a list of endings. Stems and endings are kept
in two letter tries. A path through them is cut off when the letters left can't fit
the shortest or longest word below it, or when the first letter of an ending doesn't
suit the stem's last vowel and letter. Edits near on the keyboard or in sound cost
less than others, and a letter that differs only by its marks costs no edit but is
counted.

Rust: `normalization/spell.rs`. Zemberek: `CompactStemEndingSpellChecker`.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from zeyrek import tr
from zeyrek.attributes import PhoneticAttribute, PrimaryPos
from zeyrek.binary import f32
from zeyrek.lexicon_cache import CachedStemTransitions
from zeyrek.normalization.morph import is_front_vowel
from zeyrek.spelling import (
    _apostrophe_of,
    _Case,
    _guess_case,
    _normalize,
    _surface_in_case,
)

if TYPE_CHECKING:
    from zeyrek.morphology import MorphAnalyzer
    from zeyrek.normalization.morph import MorphSupport

_FLAG_CAN_TERMINATE = 1
_FLAG_ALLOWS_VOWEL_ENDING = 1 << 1
_FLAG_ALLOWS_CONSONANT_ENDING = 1 << 2
_FLAG_HAS_STEM = 1 << 3
_FLAG_FRONT_HARMONY = 1 << 4
_FLAG_BACK_HARMONY = 1 << 5
_FLAG_ALLOWS_VOICED_D = 1 << 6

# Endings starting with these follow a stem of either vowel harmony.
_INVARIANT_HARMONY_PREFIXES = (
    "yor", "ken", "yken", "ki", "leyin", "gil", "mtırak", "daş", "taş",
)  # fmt: skip

# Letters and the letters near them on the keyboard or in sound. The relation is
# symmetric.
_NEAR_OR_PHONETIC = (
    ("a", "s"),
    ("b", "vnp"),
    ("c", "vxçj"),
    ("ç", "öcş"),
    ("d", "sft"),
    ("e", "wri"),
    ("f", "gdv"),
    ("g", "fhğk"),
    ("ğ", "pügy"),
    ("h", "gj"),
    ("ı", "oui"),
    ("i", "şıe"),
    ("j", "hkşc"),
    ("k", "jlg"),
    ("l", "kşr"),
    ("m", "nö"),
    ("n", "bm"),
    ("o", "ıpöu"),
    ("ö", "mçoü"),
    ("p", "oğb"),
    ("r", "etl"),
    ("s", "adşz"),
    ("ş", "lisçj"),
    ("t", "ryd"),
    ("u", "yıüo"),
    ("ü", "ğuoö"),
    ("v", "cbfğ"),
    ("y", "tuğ"),
    ("z", "xs"),
)
_NEAR_PAIRS = frozenset(
    pair
    for c, neighbors in _NEAR_OR_PHONETIC
    for n in neighbors
    for pair in ((c, n), (n, c))
)

_RANK_DIACRITIC_WEIGHT = f32(0.20)
_DISTANCE_DIACRITIC_WEIGHT = f32(0.28)
_NEAR_COST = f32(0.55)
_DOUBLED_DELETION_COST = f32(0.65)
_TRANSPOSITION_COST = f32(0.70)
_OMITTED_SOFT_COST = f32(0.75)

# The bits of the phonetic attributes in a lexicon cache's `stem_attributes`.
_PHONETIC_BITS = {a: 1 << i for i, a in enumerate(PhoneticAttribute)}
_CANNOT_TERMINATE = _PHONETIC_BITS[PhoneticAttribute.CannotTerminate]
_EXPECTS_CONSONANT = _PHONETIC_BITS[PhoneticAttribute.ExpectsConsonant]
_EXPECTS_VOWEL = _PHONETIC_BITS[PhoneticAttribute.ExpectsVowel]
_HAS_NO_VOWEL = _PHONETIC_BITS[PhoneticAttribute.HasNoVowel]
_LAST_LETTER_VOICELESS = _PHONETIC_BITS[PhoneticAttribute.LastLetterVoiceless]
_LAST_LETTER_VOWEL = _PHONETIC_BITS[PhoneticAttribute.LastLetterVowel]
_LAST_VOWEL_BACK = _PHONETIC_BITS[PhoneticAttribute.LastVowelBack]
_LAST_VOWEL_FRONTAL = _PHONETIC_BITS[PhoneticAttribute.LastVowelFrontal]

_MAX_RAW_CANDIDATES = 120
# Past 18 suggestions, the raw candidates above this score and half an edit worse
# than the best valid one are dropped.
_STOP_SCORE = f32(0.85)


@dataclass
class ScoredCandidate:
    """A suggestion with its weighted edit cost and the number of letters that
    differ from the word only by their marks."""

    surface: str
    edit_cost: float
    diacritic_diffs: int

    def _raw_rank_score(self) -> float:
        return _raw_rank_score(self.edit_cost, self.diacritic_diffs)

    def _total_distance_cost(self) -> float:
        return f32(
            self.edit_cost + f32(_DISTANCE_DIACRITIC_WEIGHT * self.diacritic_diffs)
        )


def _raw_rank_score(edit_cost: float, diacritic_diffs: int) -> float:
    return f32(edit_cost + f32(_RANK_DIACRITIC_WEIGHT * diacritic_diffs))


class _FlatTrie:
    """A letter trie with its nodes numbered in pre-order, so that each node's
    children come after it. `children[i]` maps each letter after node `i` to its
    node, in the order of the letters. `min_rem` and `max_rem` are the fewest and
    most letters a word can have after each node."""

    def __init__(self, words: dict[str, int], max_ending_length: int):
        """Builds the trie of the words, each with the flags of its last node. A
        node with a stem can be followed by an ending of up to `max_ending_length`
        letters."""
        children: list[dict[str, int]] = [{}]
        flags = [0]
        terminals: list[str | None] = [None]
        # Adding the words in order makes the nodes in pre-order, with the children
        # of each node in the order of their letters.
        path = [0]
        prev = ""
        for word in sorted(words):
            shared = 0
            limit = min(len(prev), len(word))
            while shared < limit and prev[shared] == word[shared]:
                shared += 1
            del path[shared + 1 :]
            cur = path[-1]
            for c in word[shared:]:
                created = len(flags)
                children[cur][c] = created
                children.append({})
                flags.append(0)
                terminals.append(None)
                path.append(created)
                cur = created
            flags[cur] |= words[word]
            terminals[cur] = word
            prev = word
        self.children = children
        self.flags = flags
        self.terminals = terminals
        self.min_rem = [0] * len(flags)
        self.max_rem = [0] * len(flags)
        self._compute_remaining_bounds(max_ending_length)

    def _compute_remaining_bounds(self, max_ending_length: int) -> None:
        children, flags = self.children, self.flags
        min_rem, max_rem = self.min_rem, self.max_rem
        for i in range(len(flags) - 1, -1, -1):
            min_r = 127
            max_r = 0
            f = flags[i]
            if f & _FLAG_CAN_TERMINATE:
                min_r = 0
            if f & _FLAG_HAS_STEM and max_ending_length > 0:
                min_r = min(min_r, 1)
                max_r = max(max_r, max_ending_length)
            for child in children[i].values():
                min_r = min(min_r, 1 + min_rem[child])
                max_r = max(max_r, 1 + max_rem[child])
            min_rem[i] = min(min_r, 126)
            max_rem[i] = min(max_r, 126)

    def out_of_bounds(self, node: int, rem: int, budget: int) -> bool:
        """Whether `rem` letters left can't reach a word below `node` with the edits
        left in `budget`."""
        return rem < self.min_rem[node] - budget or rem > self.max_rem[node] + budget


def _lines(text: str) -> Iterator[str]:
    """The lines of a text as Rust's `str::lines` splits them: at each "\\n",
    without a trailing "\\r", and with no empty line after a final "\\n"."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for line in lines:
        yield line.removesuffix("\r")


def _lexicon_stems(strict: "MorphAnalyzer") -> Iterator[tuple[str, int]]:
    """The surface and phonetic attribute bits of each stem of the analyzer's
    lexicon, without the stems of punctuation."""
    transitions = strict.morphotactics.stem_transitions
    if isinstance(transitions, CachedStemTransitions):
        columns = transitions.cache.columns
        item_pos = columns["item_primary_pos"]
        punctuation = PrimaryPos.Punctuation.value
        for surface, item, attributes in zip(
            columns["stem_surface"],
            columns["stem_item"],
            columns["stem_attributes"],
            strict=True,
        ):
            if surface and item_pos[item] != punctuation:
                yield surface, attributes
    # The stems not in the cache: those of the items added to it, or every stem of
    # another lexicon.
    added = [*transitions.single_stems.values()]
    for stems in transitions.multi_stems.values():
        added.extend(stems)
    for t in added:
        if t.surface and t.dict_item.primary_pos != PrimaryPos.Punctuation:
            yield t.surface, sum(_PHONETIC_BITS[a] for a in set(t.attrs))


class StemEndingSpellChecker:
    def __init__(self, strict: "MorphAnalyzer", endings: str):
        """Builds the checker from the stems of the analyzer's lexicon, without
        punctuation, and the endings, one per line (Zemberek's `endings` resource,
        `resources/tr/endings.gz`)."""
        ending_words: dict[str, int] = {}
        for line in _lines(endings):
            if all(c <= " " for c in line):
                continue
            ending_words[line] = _FLAG_CAN_TERMINATE
        self.endings = _FlatTrie(ending_words, 0)

        stem_words: dict[str, int] = {}
        flags_of: dict[int, int] = {}
        for surface, attributes in _lexicon_stems(strict):
            f = flags_of.get(attributes)
            if f is None:
                f = flags_of[attributes] = _stem_flags(attributes)
            stem_words[surface] = stem_words.get(surface, 0) | f
        self.stems = _FlatTrie(stem_words, self.endings.max_rem[0])

    def suggest_scored(self, morph: "MorphSupport", word: str) -> list[ScoredCandidate]:
        """The words the strict analyzer accepts within one weighted edit of `word`,
        written in its case and with its apostrophe, best first."""
        input_ = _normalize(_strip_standard_apostrophes(word))
        if not input_:
            return []
        search = _Search(self.stems, self.endings, input_)
        search.stem(0, 0, 0, 0.0, 0)
        return self._format_and_filter(morph, word, search.sorted())

    def _format_and_filter(
        self, morph: "MorphSupport", word: str, raw: list[ScoredCandidate]
    ) -> list[ScoredCandidate]:
        case = _guess_case(word)
        if case in (_Case.MIXED, _Case.LOWER):
            case = _Case.DEFAULT
        apostrophe = _apostrophe_of(word)
        valid: list[ScoredCandidate] = []
        places: dict[str, int] = {}
        best_valid_score = float("inf")
        for rc in raw[:_MAX_RAW_CANDIDATES]:
            rc_score = rc._raw_rank_score()
            if (
                len(valid) >= 18
                and rc_score > _STOP_SCORE
                and rc_score > f32(best_valid_score + 0.50)
            ):
                break
            for analysis in morph.strict.analyze(rc.surface):
                if morph.is_vulgar_analysis(analysis):
                    continue
                formatted = _surface_in_case(analysis, case, apostrophe)
                if not formatted:
                    continue
                best_valid_score = min(best_valid_score, rc_score)
                candidate = ScoredCandidate(formatted, rc.edit_cost, rc.diacritic_diffs)
                i = places.get(candidate.surface)
                if i is not None:
                    if rc._total_distance_cost() < valid[i]._total_distance_cost():
                        valid[i] = candidate
                else:
                    places[candidate.surface] = len(valid)
                    valid.append(candidate)
        return valid


def _stem_flags(attrs: int) -> int:
    """The flags of a stem node from the phonetic attributes of its stem."""
    flags = _FLAG_HAS_STEM
    if not attrs & _CANNOT_TERMINATE:
        flags |= _FLAG_CAN_TERMINATE
    if not attrs & _EXPECTS_CONSONANT and not attrs & _LAST_LETTER_VOWEL:
        flags |= _FLAG_ALLOWS_VOWEL_ENDING
    if not attrs & _EXPECTS_VOWEL:
        flags |= _FLAG_ALLOWS_CONSONANT_ENDING
    if attrs & _LAST_VOWEL_FRONTAL or attrs & _HAS_NO_VOWEL:
        flags |= _FLAG_FRONT_HARMONY
    if attrs & _LAST_VOWEL_BACK or attrs & _HAS_NO_VOWEL:
        flags |= _FLAG_BACK_HARMONY
    if not attrs & _LAST_LETTER_VOICELESS:
        flags |= _FLAG_ALLOWS_VOICED_D
    return flags


class _Search:
    """The bounded search of one input word through the stem and ending tries."""

    def __init__(self, stems: _FlatTrie, endings: _FlatTrie, input_: str):
        self.stems = stems
        self.endings = endings
        self.input = input_
        self.len = len(input_)
        # The best edit cost and diacritic count of each word found.
        self.found: dict[str, tuple[float, int]] = {}

    def record(self, word: str, edit_cost: float, diacritic_diffs: int) -> None:
        old = self.found.get(word)
        if old is None or _raw_rank_score(edit_cost, diacritic_diffs) < _raw_rank_score(
            *old
        ):
            self.found[word] = (edit_cost, diacritic_diffs)

    def sorted(self) -> list[ScoredCandidate]:
        """The words found, by rank score and then by word."""
        found = [ScoredCandidate(w, c, d) for w, (c, d) in self.found.items()]
        found.sort(key=lambda sc: (sc._raw_rank_score(), sc.surface))
        return found

    def stem(self, node: int, pos: int, edits: int, cost: float, dd: int) -> None:
        stems = self.stems
        n = self.len
        if stems.out_of_bounds(node, n - pos, 1 - edits):
            return
        f = stems.flags[node]
        term = stems.terminals[node]
        if pos == n and f & _FLAG_CAN_TERMINATE and term is not None:
            self.record(term, cost, dd)
        if f & _FLAG_HAS_STEM and term is not None:
            self.ending(f, term, 0, pos, edits, cost, dd)

        children = stems.children[node]
        if edits >= 1:
            if pos < n:
                ch = self.input[pos]
                for mc in _match_or_self(ch):
                    child = children.get(mc)
                    if child is not None:
                        self.stem(child, pos + 1, 1, cost, dd + (mc != ch))
            return

        if pos < n:
            ch = self.input[pos]
            for ec, child in children.items():
                if ec == ch:
                    self.stem(child, pos + 1, 0, cost, dd)
                elif _is_diacritic_match(ch, ec):
                    self.stem(child, pos + 1, 0, cost, dd + 1)
                else:
                    self.stem(
                        child, pos + 1, 1, f32(cost + _substitution_cost(ch, ec)), dd
                    )
            deletion = _deletion_from_input_cost(self.input, pos)
            self.stem(node, pos + 1, 1, f32(cost + deletion), dd)
            if n > 2 and pos + 1 < n and ch != self.input[pos + 1]:
                self._transposition_in_stem(
                    node, ch, self.input[pos + 1], pos, cost, dd
                )

        for ec, child in children.items():
            self.stem(child, pos, 1, f32(cost + _omitted_char_cost(ec)), dd)

    def _transposition_in_stem(
        self, node: int, c0: str, c1: str, pos: int, cost: float, dd: int
    ) -> None:
        stems = self.stems
        cost = f32(cost + _TRANSPOSITION_COST)
        for x1 in _match_or_self(c1):
            d1 = int(x1 != c1)
            mid = stems.children[node].get(x1)
            if mid is None:
                continue
            for x0 in _match_or_self(c0):
                d0 = int(x0 != c0)
                dst = stems.children[mid].get(x0)
                if dst is not None:
                    self.stem(dst, pos + 2, 1, cost, dd + d1 + d0)
                mf = stems.flags[mid]
                mid_term = stems.terminals[mid]
                if mf & _FLAG_HAS_STEM and mid_term is not None:
                    self._step_ending_exact(
                        mf, mid_term, 0, x0, d1 + d0, pos + 2, 1, cost, dd
                    )

    def _step_ending_exact(
        self,
        stem_flags: int,
        stem_term: str,
        ending_node: int,
        ec: str,
        extra_diacritic: int,
        next_pos: int,
        edits: int,
        cost: float,
        dd: int,
    ) -> None:
        """Reads `ec` in the ending trie from `ending_node`, if the stem allows it
        there."""
        if ending_node == 0 and not _is_first_ending_char_compatible(ec, stem_flags):
            return
        child = self.endings.children[ending_node].get(ec)
        if child is not None:
            self.ending(
                stem_flags,
                stem_term,
                child,
                next_pos,
                edits,
                cost,
                dd + extra_diacritic,
            )

    def ending(
        self,
        stem_flags: int,
        stem_term: str,
        node: int,
        pos: int,
        edits: int,
        cost: float,
        dd: int,
    ) -> None:
        if node == 0 and not stem_flags & (
            _FLAG_ALLOWS_VOWEL_ENDING | _FLAG_ALLOWS_CONSONANT_ENDING
        ):
            return
        endings = self.endings
        n = self.len
        if endings.out_of_bounds(node, n - pos, 1 - edits):
            return
        if pos == n:
            ending = endings.terminals[node]
            if ending is not None and _is_ending_harmonious_with_stem(
                stem_flags, ending
            ):
                self.record(stem_term + ending, cost, dd)

        if edits >= 1:
            if pos < n:
                ch = self.input[pos]
                for mc in _match_or_self(ch):
                    self._step_ending_exact(
                        stem_flags,
                        stem_term,
                        node,
                        mc,
                        int(mc != ch),
                        pos + 1,
                        1,
                        cost,
                        dd,
                    )
            return

        children = endings.children[node]
        if pos < n:
            ch = self.input[pos]
            for ec, child in children.items():
                if node == 0 and not _is_first_ending_char_compatible(ec, stem_flags):
                    continue
                if ec == ch:
                    self.ending(stem_flags, stem_term, child, pos + 1, 0, cost, dd)
                elif _is_diacritic_match(ch, ec):
                    self.ending(stem_flags, stem_term, child, pos + 1, 0, cost, dd + 1)
                else:
                    c = f32(cost + _substitution_cost(ch, ec))
                    self.ending(stem_flags, stem_term, child, pos + 1, 1, c, dd)
            if node != 0:
                c = f32(cost + _deletion_from_input_cost(self.input, pos))
                self.ending(stem_flags, stem_term, node, pos + 1, 1, c, dd)
            if n > 2 and pos + 1 < n and ch != self.input[pos + 1]:
                self._transposition_in_ending(
                    node, stem_flags, stem_term, ch, self.input[pos + 1], pos, cost, dd
                )

        for ec, child in children.items():
            if node == 0 and not _is_first_ending_char_compatible(ec, stem_flags):
                continue
            c = f32(cost + _omitted_char_cost(ec))
            self.ending(stem_flags, stem_term, child, pos, 1, c, dd)

    def _transposition_in_ending(
        self,
        node: int,
        stem_flags: int,
        stem_term: str,
        c0: str,
        c1: str,
        pos: int,
        cost: float,
        dd: int,
    ) -> None:
        endings = self.endings
        cost = f32(cost + _TRANSPOSITION_COST)
        for x1 in _match_or_self(c1):
            if node == 0 and not _is_first_ending_char_compatible(x1, stem_flags):
                continue
            d1 = int(x1 != c1)
            mid = endings.children[node].get(x1)
            if mid is None:
                continue
            for x0 in _match_or_self(c0):
                d0 = int(x0 != c0)
                dst = endings.children[mid].get(x0)
                if dst is not None:
                    self.ending(
                        stem_flags, stem_term, dst, pos + 2, 1, cost, dd + d1 + d0
                    )


def _is_first_ending_char_compatible(ec: str, stem_flags: int) -> bool:
    """Whether an ending can start with `ec` after a stem with these flags."""
    if tr.is_vowel(ec):
        if not stem_flags & _FLAG_ALLOWS_VOWEL_ENDING:
            return False
        if is_front_vowel(ec):
            return bool(stem_flags & _FLAG_FRONT_HARMONY)
        if _is_back_vowel(ec):
            return bool(stem_flags & _FLAG_BACK_HARMONY)
        return True
    return bool(stem_flags & _FLAG_ALLOWS_CONSONANT_ENDING) and (
        ec != "d" or bool(stem_flags & _FLAG_ALLOWS_VOICED_D)
    )


def _is_ending_harmonious_with_stem(stem_flags: int, ending: str) -> bool:
    """Whether the first vowel of an ending suits the stem's last vowel."""
    if ending.startswith(_INVARIANT_HARMONY_PREFIXES):
        return True
    for c in ending:
        if tr.is_vowel(c):
            if is_front_vowel(c):
                return bool(stem_flags & _FLAG_FRONT_HARMONY)
            if _is_back_vowel(c):
                return bool(stem_flags & _FLAG_BACK_HARMONY)
            return True
    return True


def _is_back_vowel(c: str) -> bool:
    return c in ("a", "ı", "o", "u", "â", "û")


# The letters an input letter matches without an edit: itself, and the letters that
# differ from it only by their marks.
_DIACRITIC_MATCHES = {
    "a": ("a", "â"),
    "c": ("c", "ç"),
    "g": ("g", "ğ"),
    "ı": ("ı", "i"),
    "i": ("i", "ı", "î"),
    "o": ("o", "ö"),
    "s": ("s", "ş"),
    "u": ("u", "ü", "û"),
    "A": ("A", "Â"),
    "C": ("C", "Ç"),
    "G": ("G", "Ğ"),
    "I": ("I", "İ"),
    "İ": ("İ", "I", "Î"),
    "O": ("O", "Ö"),
    "S": ("S", "Ş"),
    "U": ("U", "Ü", "Û"),
}


def _match_or_self(c: str) -> tuple[str, ...]:
    return _DIACRITIC_MATCHES.get(c) or (c,)


def _is_diacritic_match(input_: str, edge: str) -> bool:
    m = _DIACRITIC_MATCHES.get(input_)
    return m is not None and edge in m


def _substitution_cost(input_: str, target: str) -> float:
    return _NEAR_COST if (input_, target) in _NEAR_PAIRS else 1.0


def _omitted_char_cost(omitted: str) -> float:
    if tr.is_vowel(omitted) or omitted in ("ğ", "y", "h"):
        return _OMITTED_SOFT_COST
    return 1.0


def _deletion_from_input_cost(input_: str, pos: int) -> float:
    """Dropping a doubled input letter costs less."""
    c = input_[pos]
    if (pos > 0 and input_[pos - 1] == c) or (
        pos + 1 < len(input_) and input_[pos + 1] == c
    ):
        return _DOUBLED_DELETION_COST
    return 1.0


def _strip_standard_apostrophes(s: str) -> str:
    return s.replace("'", "").replace("’", "")
