"""
The tokens and candidate arcs of a sentence's lattice, the Java character and case
rules the normalizer follows, and the joining of the chosen words back into text.
Rust: `normalization/types.rs`. Zemberek: `NormV2Types`.
"""

import math
from dataclasses import dataclass, field
from enum import Enum

from zeyrek import tr
from zeyrek.spelling import _lower, _to_ascii, _upper
from zeyrek.tokenization import TokenType


class CasingShape(Enum):
    LOWER = 0
    TITLE = 1
    UPPER = 2
    MIXED = 3
    NON_ALPHA = 4


# Where a candidate comes from, as bits of `SpanArc.sources`.
SRC_IDENTITY = 1
SRC_PARALLEL_1TO1 = 1 << 1
SRC_PARALLEL_SPLIT = 1 << 2
SRC_PARALLEL_MERGE = 1 << 3
SRC_FORMAL_MORPH = 1 << 4
SRC_INFORMAL_MORPH = 1 << 5
SRC_DEASCIIFIER = 1 << 6
SRC_SUFFIX_RULE = 1 << 7
SRC_OOV_APOSTROPHE = 1 << 8
SRC_ELONGATION = 1 << 9
SRC_SPELLCHECK = 1 << 10
SRC_CLITIC_SPLIT = 1 << 11
SRC_COMPOUND_MERGE = 1 << 12
SRC_NUMERAL_JOIN = 1 << 13
SRC_INFORMAL_EXACT = 1 << 14
SRC_APOSTROPHE_DROP = 1 << 15
SRC_SHORTHAND = 1 << 16

# The syntactic class of the head word of a split or a merge.
HEAD_SYNTAX_OTHER = 0
HEAD_SYNTAX_FINITE_OR_CONVERB = 1
HEAD_SYNTAX_PRON_ADV_CONJ = 2
HEAD_SYNTAX_NOMINAL = 3

_TRAILING_PUNCT = ".,;:!?…)]}»”’%"
_OPENING_PUNCT = "([{«“‘"
_EMOTICON_MOUTHS = "()dDpP/\\|oO03"
_EMOTICON_EXTRAS = "()dDpP/\\|oO03><*"

# Java's `Character` predicates, by Python's rules. Strings
# are handled as characters where Java counts UTF-16 units, which differ only outside
# the Basic Multilingual Plane.


def is_letter(c: str) -> bool:
    return c.isalpha()


def is_upper(c: str) -> bool:
    return c.isupper()


def is_lower(c: str) -> bool:
    return c.islower()


def is_digit(c: str) -> bool:
    """Whether `c` is a decimal digit: what Python's `\\d` matches and `int` reads."""
    return c.isdecimal()


def tr_lower(s: str) -> str:
    """Java's `toLowerCase` in the Turkish locale, after turning "’" into "'"."""
    return _lower(s.replace("’", "'"))


def tr_upper(s: str) -> str:
    """Java's `toUpperCase` in the Turkish locale, after turning "’" into "'"."""
    return _upper(s.replace("’", "'"))


def tr_capitalize(s: str) -> str:
    """The word with its first character uppercase by the Turkish rules, and the rest
    as it is."""
    return _upper(s[:1]) + s[1:]


def to_ascii(s: str) -> str:
    """The word with each Turkish letter replaced by its ASCII letter: Zemberek's
    `TurkishAlphabet.toAscii`."""
    return _to_ascii(s)


def contains_digit(s: str) -> bool:
    return any(c.isdecimal() for c in s)


def is_all_digits(s: str) -> bool:
    return s != "" and all(c.isdecimal() for c in s)


def is_digits_or_punct_only(s: str) -> bool:
    return s != "" and not any(c.isalpha() for c in s)


def is_personal_initial(s: str) -> bool:
    return len(s) == 2 and s[1] == "." and s[0].isalpha()


def has_upper_turkish_diacritics(s: str) -> bool:
    return any(c in "İÇĞÖŞÜ" for c in s)


def is_voiceless_consonant(c: str) -> bool:
    """Zemberek's `TurkishAlphabet.isVoicelessConsonant`."""
    return c != "" and c.lower() in tr.voiceless_consonants


def clamp_lm(v: float) -> float:
    """A log probability clamped to [-20, 0], with -20 for NaN and the infinities."""
    if math.isnan(v) or math.isinf(v):
        return -20.0
    return min(max(v, -20.0), 0.0)


def detect_shape(s: str) -> CasingShape:
    upper = lower = 0
    first_upper = None
    for c in s:
        if not c.isalpha():
            continue
        up = c.isupper()
        if first_upper is None:
            first_upper = up
        if up:
            upper += 1
        else:
            lower += 1
    if first_upper is None:
        return CasingShape.NON_ALPHA
    if upper == 0:
        return CasingShape.LOWER
    if lower == 0:
        return CasingShape.UPPER if upper >= 2 else CasingShape.TITLE
    if first_upper and upper == 1:
        return CasingShape.TITLE
    apostrophe = max(s.find("'"), s.find("’"))
    if apostrophe > 0 and first_upper:
        return _apostrophe_stem_shape(s, apostrophe)
    return CasingShape.MIXED


def _apostrophe_stem_shape(s: str, apostrophe: int) -> CasingShape:
    """The shape of a word by the letters of its stem after the first one."""
    upper = lower = 0
    for c in s[1:apostrophe]:
        if not c.isalpha():
            continue
        if c.isupper():
            upper += 1
        else:
            lower += 1
    if upper == 0:
        return CasingShape.TITLE
    if lower == 0:
        return CasingShape.UPPER
    return CasingShape.MIXED


_IMMUTABLE_KINDS = frozenset(
    {
        TokenType.Punctuation,
        TokenType.Emoji,
        TokenType.Emoticon,
        TokenType.URL,
        TokenType.Email,
        TokenType.HashTag,
        TokenType.Mention,
        TokenType.Time,
        TokenType.Date,
        TokenType.PercentNumeral,
        TokenType.RomanNumeral,
    }
)


@dataclass(slots=True, eq=False)
class SpanToken:
    """A token of the sentence."""

    surface: str
    lower: str
    ascii: str
    kind: TokenType
    shape: CasingShape
    # Whether no space separates the token from the one before it.
    adjacent_to_prev: bool

    def is_immutable(self) -> bool:
        """Whether the token is kept as it is: punctuation, emoji, emoticons, URLs,
        e-mail addresses, hashtags, mentions, times, dates, percentages and Roman
        numerals."""
        return self.kind in _IMMUTABLE_KINDS

    def contains_digit(self) -> bool:
        return contains_digit(self.surface)

    def is_random_laugh(self) -> bool:
        """Whether the token is a laugh typed as random letters, such as "asdfgh" or
        "hahaha"."""
        return len(self.surface) >= 4 and _is_random_laugh(self.ascii)

    def has_upper_ascii_ambiguous_i(self) -> bool:
        """Whether an all-caps token has an ASCII "I" and no Turkish capital letter,
        so that its "I" can be an "İ" typed without the dot."""
        return (
            self.shape == CasingShape.UPPER
            and "I" in self.surface
            and not has_upper_turkish_diacritics(self.surface)
        )


_LAUGH_PAIRS = (
    ("h", "a"),
    ("h", "e"),
    ("h", "i"),
    ("h", "o"),
    ("s", "j"),
    ("j", "s"),
    ("a", "h"),
)


def _is_random_laugh(s: str) -> bool:
    """`^(?:[asjkdfghwqe]{5,}|(?:ha){2,}h?|(?:he){2,}h?|(?:hi){2,}h?|(?:ho){2,}h?|(?:sj){2,}s?|(?:js){2,}j?|(?:ah){2,}a?)$`"""
    n = len(s)
    if n >= 5 and all(c in "asjkdfghwqe" for c in s):
        return True
    pairs = n // 2
    if pairs < 2:
        return False
    for a, b in _LAUGH_PAIRS:
        if all(s[2 * i] == a and s[2 * i + 1] == b for i in range(pairs)) and (
            n % 2 == 0 or s[n - 1] == a
        ):
            return True
    return False


@dataclass(slots=True)
class ArcFields:
    """The fields of a new arc that `SpanArc.new` takes."""

    start: int
    end: int
    norm_surface: str
    norm_lower: str
    sources: int
    first_word_morph_tag: int
    coarse_morph_tag: int
    head_syntax_class: int
    verb_person: int
    is_regular_morph: bool
    is_proper_or_abbr: bool
    parallel_prob: float
    parallel_log_count: float
    suffix_precision: float
    edit_cost: float
    diacritic_diffs: int
    case_changed: bool
    apostrophe_added: bool
    apostrophe_removed: bool
    strips_explicit_diacritic: bool
    char_phonotactic_score: float
    internal_lm_bonus: float


@dataclass(slots=True, eq=False)
class SpanArc:
    """A candidate in the lattice: the words that the tokens from `start` to `end`
    become."""

    start: int
    end: int
    norm_surface: str
    norm_lower: str
    first_word_lower: str
    last_word_lower: str
    word_count: int
    sources: int
    first_word_morph_tag: int
    coarse_morph_tag: int
    head_syntax_class: int
    verb_person: int
    is_regular_morph: bool
    is_proper_or_abbr: bool
    parallel_prob: float
    parallel_log_count: float
    raw_parallel_total: int
    suffix_precision: float
    edit_cost: float
    diacritic_diffs: int
    case_changed: bool
    apostrophe_added: bool
    apostrophe_removed: bool
    strips_explicit_diacritic: bool
    char_phonotactic_score: float
    internal_lm_bonus: float
    verb_polarity: int = 0
    raw_neg_verb_cue: bool = False
    raw_clean_count: int = 0
    raw_char_phono: float = 0.0
    unary_clean_gain: float = 0.0
    next_lex_state: int = 0

    @staticmethod
    def new(f: ArcFields) -> "SpanArc":
        lower = f.norm_lower
        space = lower.find(" ")
        if space < 0:
            first, last, words = lower, lower, 1
        else:
            first = lower[:space]
            last = lower[lower.rfind(" ") + 1 :]
            words = lower.count(" ") + 1
        return SpanArc(
            start=f.start,
            end=f.end,
            norm_surface=f.norm_surface,
            norm_lower=lower,
            first_word_lower=first,
            last_word_lower=last,
            word_count=words,
            sources=f.sources,
            first_word_morph_tag=f.first_word_morph_tag,
            coarse_morph_tag=f.coarse_morph_tag,
            head_syntax_class=f.head_syntax_class,
            verb_person=f.verb_person,
            is_regular_morph=f.is_regular_morph,
            is_proper_or_abbr=f.is_proper_or_abbr,
            parallel_prob=f.parallel_prob,
            parallel_log_count=f.parallel_log_count,
            raw_parallel_total=0,
            suffix_precision=f.suffix_precision,
            edit_cost=f.edit_cost,
            diacritic_diffs=f.diacritic_diffs,
            case_changed=f.case_changed,
            apostrophe_added=f.apostrophe_added,
            apostrophe_removed=f.apostrophe_removed,
            strips_explicit_diacritic=f.strips_explicit_diacritic,
            char_phonotactic_score=f.char_phonotactic_score,
            internal_lm_bonus=f.internal_lm_bonus,
        )

    @staticmethod
    def plain(
        start: int,
        end: int,
        norm_surface: str,
        norm_lower: str,
        sources: int,
        coarse_morph_tag: int,
    ) -> "SpanArc":
        """An arc that keeps its tokens, without features of its own."""
        return SpanArc.new(
            ArcFields(
                start=start,
                end=end,
                norm_surface=norm_surface,
                norm_lower=norm_lower,
                sources=sources,
                first_word_morph_tag=coarse_morph_tag,
                coarse_morph_tag=coarse_morph_tag,
                head_syntax_class=HEAD_SYNTAX_OTHER,
                verb_person=0,
                is_regular_morph=True,
                is_proper_or_abbr=False,
                parallel_prob=1.0,
                parallel_log_count=0.0,
                suffix_precision=0.0,
                edit_cost=0.0,
                diacritic_diffs=0,
                case_changed=False,
                apostrophe_added=False,
                apostrophe_removed=False,
                strips_explicit_diacritic=False,
                char_phonotactic_score=0.0,
                internal_lm_bonus=0.0,
            )
        )


@dataclass(slots=True, eq=False)
class SentenceLattice:
    """The tokens of a sentence and the arcs that start at each of them."""

    tokens: list[SpanToken]
    outgoing: list[list[SpanArc]] = field(default_factory=list)
    sentence_ascii_ratio: float = 0.0
    overt_subject_person: int = 0
    sentence_all_caps: bool = False
    has_question_mark: bool = False


def span_tokenize(tokenizer, sentence: str) -> list[SpanToken]:
    """The tokens of a sentence, without spaces. `tokenizer` has the `tokenize` of
    `zeyrek.tokenization`, such as that module itself."""
    out = []
    prev_end = None
    for token in tokenizer.tokenize(sentence, False):
        surface = sentence[token.start : token.end]
        lower = tr_lower(surface)
        out.append(
            SpanToken(
                surface=surface,
                lower=lower,
                ascii=to_ascii(lower),
                kind=token.type,
                shape=detect_shape(surface),
                adjacent_to_prev=prev_end == token.start,
            )
        )
        prev_end = token.end
    return out


def reconstruct_text(tokens: list[SpanToken], path: list[SpanArc]) -> str:
    """The text of the words of a path of arcs, with spaces between them except where
    punctuation, quotes, decimal numbers, ranges, emoticons and emoji attach to the
    word before or after."""
    sb: list[str] = []
    prev_was_opening = False
    prev_attach_next = False
    in_double_quotes = False
    in_single_quotes = False
    prev_val = ""
    prev_type: TokenType | None = None

    for arc in path:
        val = arc.norm_surface
        if not val:
            continue
        first = tokens[arc.start]
        last = tokens[min(len(tokens) - 1, arc.end - 1)]
        kind = first.kind if arc.word_count == 1 else TokenType.Word
        raw_adjacent = first.adjacent_to_prev
        single_punct = kind == TokenType.Punctuation and len(val) == 1
        attach_to_prev = False
        next_opening = False
        next_attach = False

        if raw_adjacent and (
            val.startswith("'")
            or (kind == TokenType.Emoji and prev_type == TokenType.Emoji)
            or _is_emoticon_suffix(prev_type, prev_val, kind, val)
        ):
            attach_to_prev = True
        elif not raw_adjacent and _is_emoticon_eyes_before_mouth(tokens, arc, val):
            attach_to_prev = False
        elif raw_adjacent and _is_numeric_range_dash(prev_val, val):
            attach_to_prev = True
        elif single_punct and val == '"':
            attach_to_prev = in_double_quotes
            next_opening = not in_double_quotes
            in_double_quotes = not in_double_quotes
        elif single_punct and val in ("'", "’"):
            attach_to_prev = in_single_quotes
            next_opening = not in_single_quotes
            in_single_quotes = not in_single_quotes
        elif single_punct and val == "/":
            if raw_adjacent:
                attach_to_prev = True
                next_attach = True
        elif kind == TokenType.Punctuation and _all_chars_in(val, _TRAILING_PUNCT):
            attach_to_prev = val != "%" or raw_adjacent
            if _starts_decimal_separator(single_punct, raw_adjacent, prev_val, val) or (
                val == "%" and not attach_to_prev
            ):
                next_attach = True
        elif single_punct and val[0] in _OPENING_PUNCT:
            next_opening = True

        if (
            prev_attach_next
            and raw_adjacent
            and _continues_slash_decimal_or_percent(prev_val, val)
        ):
            attach_to_prev = True

        if not (not sb or prev_was_opening or attach_to_prev):
            sb.append(" ")
        sb.append(val)

        prev_was_opening = next_opening
        prev_attach_next = next_attach
        prev_val = val
        if prev_type == TokenType.Emoticon and attach_to_prev:
            prev_type = TokenType.Emoticon
        else:
            prev_type = last.kind
    return "".join(sb)


def _is_emoticon_suffix(
    prev_type: TokenType | None, prev_val: str, kind: TokenType, val: str
) -> bool:
    if prev_type == TokenType.Emoticon and kind == TokenType.Punctuation:
        return _all_chars_in(val, _EMOTICON_EXTRAS)
    return prev_val in (":", ";") and _all_chars_in(val, _EMOTICON_MOUTHS)


def _is_emoticon_eyes_before_mouth(
    tokens: list[SpanToken], arc: SpanArc, val: str
) -> bool:
    if val not in (":", ";"):
        return False
    if arc.end >= len(tokens):
        return False
    following = tokens[arc.end]
    return following.adjacent_to_prev and _all_chars_in(
        following.surface, _EMOTICON_MOUTHS
    )


def _is_numeric_range_dash(prev_val: str, val: str) -> bool:
    return (
        len(val) > 1
        and val[0] == "-"
        and val[1].isdecimal()
        and _ends_with_digit(prev_val)
    )


def _starts_decimal_separator(
    single_punct: bool, raw_adjacent: bool, prev_val: str, val: str
) -> bool:
    return (
        single_punct
        and raw_adjacent
        and val in (".", ",")
        and _ends_with_digit(prev_val)
    )


def _continues_slash_decimal_or_percent(prev_val: str, val: str) -> bool:
    if prev_val == "/":
        return True
    return prev_val in (".", ",", "%") and val[:1].isdecimal()


def _ends_with_digit(s: str) -> bool:
    return s[-1:].isdecimal()


def _all_chars_in(s: str, allowed: str) -> bool:
    return s != "" and all(c in allowed for c in s)
