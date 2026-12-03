"""
Picks the best path through a sentence's lattice: an averaged perceptron scores each
arc with 20 dense features and hashed sparse ones, and a beam search over the arcs
keeps the 4 best histories at each token.
Rust: `normalization/decoder.rs`. Zemberek: `SpanLatticePerceptronNormalizer`.
"""

import gzip
import math
from typing import TYPE_CHECKING

from zeyrek.binary import M64, Reader, WeightTable, f32, fnv1a64, mix64, utf16_units
from zeyrek.normalization.generator import (
    advance_lexical_history,
    has_ascii_ambiguous_chars,
    has_explicit_turkish_diacritics,
    is_sentence_boundary_punct,
    is_standalone_question_clitic,
    next_lexical_word,
)
from zeyrek.normalization.types import (
    SRC_DEASCIIFIER,
    SRC_FORMAL_MORPH,
    SRC_INFORMAL_EXACT,
    CasingShape,
    SentenceLattice,
    SpanArc,
    SpanToken,
    clamp_lm,
)

if TYPE_CHECKING:
    from zeyrek.normalization.generator import Generator

DENSE_DIM = 20
BEAM_WIDTH = 4

_F_SMOOTH_FWD2 = 0
_F_SMOOTH_RIGHT2 = 1
_F_SMOOTH_INTERNAL = 2
_F_SMOOTH_SPAN_LLR = 3
_F_CLEAN_FWD3 = 4
_F_CLEAN_RIGHT3 = 5
_F_CLEAN_SPAN_LLR = 6
_F_PARALLEL_PROB = 7
_F_PARALLEL_LOG_CNT = 8
_F_SUFFIX_PRECISION = 9
_F_EDIT_COST = 10
_F_DIACRITIC_DIFFS = 11
_F_IS_IDENTITY_LOWER = 12
_F_IS_REGULAR_MORPH = 13
_F_CHAR_PHONOTACTICS = 14
_F_ASCII_SENT_RATIO = 16
_F_INFORMAL_EXACT_VS_STRIP = 17
_F_CLITIC_SKIP_LLR = 18
_F_QUESTION_VOWEL_HARMONY = 19

# The templates of the sparse features.
_T_LEX_LOWER_PAIR = 1
_T_LEX_SURF_PAIR = 2
_T_ID_OOV_MORPH_SRC = 3
_T_SRC_ASCII_DIAC = 4
_T_RIGHT_LEX_BIGRAM = 5
_T_LEX_PAIR_NEXT = 6
_T_PREV_LEX_PAIR = 7
_T_SPLIT_TAIL_HEAD_NEXT = 8
_T_SPLIT_TAIL_QMARK = 9
_T_MERGE_RAW_NEXT = 10
_T_MERGE_PREV_NORM = 11
_T_SUBJ_VERB_AGREE = 12
_T_CASING_TRANSITION = 13
_T_APOSTROPHE_ADD = 14
_T_MORPH_NEXT_SHAPE = 15
_T_SPLIT_TAIL_HEAD = 16
_T_APOSTROPHE_DROP = 17
_T_MERGE_SRC_PROP = 18
_T_MERGE_MORPH_NEXT = 19
_T_TRANS_LEX_BIGRAM = 20
_T_TRANS_MORPH_BIGRAM = 21
_T_TRANS_WORD_TAG = 22
_T_TRANS_TAG_WORD = 23
_T_POLARITY_MATCH = 24
_T_SRC_LEN_COST_GAIN = 25
_T_SRC_PHONO_GAIN = 26
_T_SRC_RAW_CLEAN_ATTEST = 27
_T_PRON_LOC_RIGHT = 28
_T_TRANS_PRON_LOC_LEFT = 29
_T_TRANS_QUESTION_HARMONY = 30

# The `f32` constants of the features and buckets.
_F32_0_20 = f32(0.20)
_F32_0_35 = f32(0.35)
_F32_0_10 = f32(0.10)
_F32_0_45 = f32(0.45)
_F32_0_85 = f32(0.85)
_F32_1_25 = f32(1.25)
_F32_MINUS_0_15 = f32(-0.15)


class Perceptron:
    """The weights of the perceptron."""

    def __init__(self, dense: list[float], sparse: WeightTable):
        self.dense = dense
        self.sparse = sparse

    @staticmethod
    def read(gzipped: bytes) -> "Perceptron":
        """Reads the gzipped model, `perceptron.bin.gz`."""
        reader = Reader(gzip.decompress(gzipped), "normalization model")
        magic, version = reader.int(), reader.int()
        if magic != 0x5A4E5632 or version not in (3, 5):
            raise ValueError("Not a file of the normalization model")
        count = reader.count()
        if count != DENSE_DIM:
            raise ValueError(
                f"The normalization model has {count} dense weights instead of "
                f"{DENSE_DIM}"
            )
        dense = [reader.float() for _ in range(DENSE_DIM)]
        return Perceptron(dense, WeightTable(reader))

    def decode(self, g: "Generator", lattice: SentenceLattice) -> list[SpanArc]:
        """The arcs of the best path through the lattice."""
        n = len(lattice.tokens)
        nodes = [_BackPointer(None, None, None, None, -1, 0.0)]
        chart: list[list[int]] = [[] for _ in range(n + 1)]
        chart[0].append(0)
        features: list[int] = []
        for i in range(n):
            if not chart[i]:
                continue
            for arc in lattice.outgoing[i]:
                features.clear()
                _unary_sparse_features(lattice, g, arc, features)
                unary = self.sparse.sum(features)
                best = None
                best_total = -math.inf
                for p in chart[i]:
                    prev = nodes[p]
                    dense = _dense_features(lattice, prev.prev2, prev.prev1, arc, g)
                    dense_score = 0.0
                    for w, v in zip(self.dense, dense, strict=True):
                        dense_score = f32(dense_score + f32(w * v))
                    features.clear()
                    _transition_sparse_features(
                        lattice, g, prev.prev1, prev.morph_tag, arc, features
                    )
                    total = f32(
                        f32(f32(prev.score + unary) + dense_score)
                        + self.sparse.sum(features)
                    )
                    if total > best_total:
                        best_total = total
                        best = p
                if best is None:
                    continue
                if arc.end > n:
                    continue
                prev = nodes[best]
                morph_tag = _advance_morph_tag(lattice, prev.morph_tag, arc)
                prev2, prev1 = advance_lexical_history(
                    lattice, prev.prev2, prev.prev1, arc
                )
                nodes.append(
                    _BackPointer(arc, best, prev2, prev1, morph_tag, best_total)
                )
                _insert_top_k(chart[arc.end], nodes, len(nodes) - 1)
        finals = chart[n]
        if not finals:
            return [arcs[0] for arcs in lattice.outgoing]
        best = finals[0]
        for f in finals[1:]:
            if nodes[f].score > nodes[best].score:
                best = f
        path = []
        cur = best
        while cur is not None:
            arc = nodes[cur].arc
            if arc is None:
                break
            path.append(arc)
            cur = nodes[cur].prev
        path.reverse()
        return path


class _BackPointer:
    """A path through the lattice up to a token: its last arc, the path before it,
    the last two words and the morphological tag of the last word."""

    __slots__ = ("arc", "morph_tag", "prev", "prev1", "prev2", "score")

    def __init__(
        self,
        arc: SpanArc | None,
        prev: int | None,
        prev2: str | None,
        prev1: str | None,
        morph_tag: int,
        score: float,
    ):
        self.arc = arc
        self.prev = prev
        self.prev2 = prev2
        self.prev1 = prev1
        self.morph_tag = morph_tag
        self.score = score


def _advance_morph_tag(lattice: SentenceLattice, prev: int, arc: SpanArc) -> int:
    if arc.word_count == 1 and arc.end == arc.start + 1:
        t = lattice.tokens[arc.start]
        if t.is_immutable():
            return -1 if is_sentence_boundary_punct(t) else prev
    return arc.coarse_morph_tag


def _insert_top_k(beam: list[int], nodes: list[_BackPointer], item: int):
    """Adds a path to the beam of a token. A path with the same history as one in
    the beam replaces it if it scores higher. Otherwise it joins the beam, or
    replaces the lowest path of a full beam that it outscores."""
    new = nodes[item]
    for i, slot in enumerate(beam):
        old = nodes[slot]
        if (
            old.morph_tag == new.morph_tag
            and old.prev1 == new.prev1
            and old.prev2 == new.prev2
        ):
            if new.score > old.score:
                beam[i] = item
            return
    if len(beam) < BEAM_WIDTH:
        beam.append(item)
        return
    min_index = 0
    min_score = nodes[beam[0]].score
    for i in range(1, len(beam)):
        score = nodes[beam[i]].score
        if score < min_score:
            min_score = score
            min_index = i
    if new.score > min_score:
        beam[min_index] = item


def _is_identity_lower(lattice: SentenceLattice, arc: SpanArc) -> bool:
    return (
        arc.end == arc.start + 1 and arc.norm_lower == lattice.tokens[arc.start].lower
    )


def _dense_features(
    lattice: SentenceLattice,
    prev2: str | None,
    prev1: str | None,
    arc: SpanArc,
    g: "Generator",
) -> list[float]:
    next_lex = next_lexical_word(lattice.tokens, arc.end)
    lm = g.span_lm_comparison(lattice, prev2, prev1, arc)
    fwd_smooth2 = clamp_lm(g.lm_bigram(prev1, arc.first_word_lower))
    right_smooth2 = clamp_lm(g.lm_bigram(arc.last_word_lower, next_lex))
    internal_smooth = clamp_lm(arc.internal_lm_bonus) if arc.word_count >= 2 else 0.0
    clitic_skip_llr = g.clitic_transparency_llr(lattice, arc)
    out = [0.0] * DENSE_DIM
    out[_F_SMOOTH_FWD2] = f32(fwd_smooth2 * _F32_0_20)
    out[_F_SMOOTH_RIGHT2] = f32(right_smooth2 * _F32_0_20)
    out[_F_SMOOTH_INTERNAL] = f32(internal_smooth * _F32_0_20)
    out[_F_SMOOTH_SPAN_LLR] = f32(f32(lm.cand_smooth - lm.raw_smooth) * _F32_0_20)
    out[_F_CLEAN_FWD3] = f32(lm.clean_fwd3 * _F32_0_20)
    out[_F_CLEAN_RIGHT3] = f32(lm.clean_right3 * _F32_0_20)
    out[_F_CLEAN_SPAN_LLR] = f32(f32(lm.cand_clean3 - lm.raw_clean3) * _F32_0_20)
    out[_F_PARALLEL_PROB] = arc.parallel_prob
    out[_F_PARALLEL_LOG_CNT] = f32(arc.parallel_log_count * 0.25)
    out[_F_SUFFIX_PRECISION] = arc.suffix_precision
    out[_F_EDIT_COST] = arc.edit_cost
    out[_F_DIACRITIC_DIFFS] = f32(f32(arc.diacritic_diffs) * _F32_0_35)
    out[_F_IS_IDENTITY_LOWER] = 1.0 if _is_identity_lower(lattice, arc) else 0.0
    out[_F_IS_REGULAR_MORPH] = 1.0 if arc.is_regular_morph else 0.0
    out[_F_CHAR_PHONOTACTICS] = f32(
        _clamp_phonotactics(arc.char_phonotactic_score) * 0.25
    )
    if arc.sources & (SRC_DEASCIIFIER | SRC_FORMAL_MORPH) and arc.diacritic_diffs > 0:
        out[_F_ASCII_SENT_RATIO] = lattice.sentence_ascii_ratio
    if arc.sources & SRC_INFORMAL_EXACT:
        out[_F_INFORMAL_EXACT_VS_STRIP] = 1.0
    elif arc.strips_explicit_diacritic:
        out[_F_INFORMAL_EXACT_VS_STRIP] = -1.0
    out[_F_CLITIC_SKIP_LLR] = f32(clitic_skip_llr * _F32_0_20)
    out[_F_QUESTION_VOWEL_HARMONY] = f32(
        g.question_clitic_harmony(lattice, prev1, arc) * 1.5
    )
    return out


def _clamp_phonotactics(v: float) -> float:
    if math.isnan(v) or math.isinf(v):
        return -4.5
    return min(max(v, -6.0), 0.0)


def _unary_sparse_features(
    lattice: SentenceLattice, g: "Generator", arc: SpanArc, out: list[int]
):
    tokens = lattice.tokens
    t0 = tokens[arc.start]
    raw_span = _raw_span_key(tokens, arc)
    prev_raw = tokens[arc.start - 1].lower if arc.start > 0 else "^"
    next_lex = next_lexical_word(tokens, arc.end)
    if next_lex is None:
        next_lex = "$"
    identity_lower = _is_identity_lower(lattice, arc)
    ascii_bucket = _bucket_ascii_ratio(lattice.sentence_ascii_ratio)

    if arc.raw_parallel_total >= 3:
        raw_dotless_i = "ı" in raw_span
        prev_pure_ambiguous_ascii = not has_explicit_turkish_diacritics(
            prev_raw
        ) and has_ascii_ambiguous_chars(prev_raw)
        context_governed_question_twin = (
            arc.word_count == 1
            and arc.start > 0
            and not (raw_dotless_i and prev_pure_ambiguous_ascii)
            and is_standalone_question_clitic(raw_span)
            and is_standalone_question_clitic(arc.norm_lower)
            and g.question_clitic_harmony(lattice, prev_raw, arc) != 0.0
        )
        if not context_governed_question_twin:
            out.append(
                _hash2(
                    _T_LEX_LOWER_PAIR, _str_hash(raw_span), _str_hash(arc.norm_lower)
                )
            )
            out.append(
                _hash2(
                    _T_LEX_SURF_PAIR, _str_hash(t0.surface), _str_hash(arc.norm_surface)
                )
            )
        out.append(
            _hash3(
                _T_LEX_PAIR_NEXT,
                _str_hash(raw_span),
                _str_hash(arc.norm_lower),
                _str_hash(next_lex),
            )
        )
        out.append(
            _hash3(
                _T_PREV_LEX_PAIR,
                _str_hash(prev_raw),
                _str_hash(raw_span),
                _str_hash(arc.norm_lower),
            )
        )

    outgoing = lattice.outgoing[arc.start]
    raw_regular = bool(outgoing) and outgoing[0].is_regular_morph
    src = arc.sources & 0x1FFFF
    out.append(
        _hash3(
            _T_ID_OOV_MORPH_SRC,
            int(identity_lower) * 2 | int(raw_regular),
            int(arc.is_regular_morph),
            src,
        )
    )
    out.append(
        _hash3(
            _T_SRC_ASCII_DIAC,
            src,
            (ascii_bucket << 1) | int(raw_regular),
            int(arc.diacritic_diffs > 0),
        )
    )
    out.append(
        _hash2(_T_RIGHT_LEX_BIGRAM, _str_hash(arc.last_word_lower), _str_hash(next_lex))
    )

    if arc.word_count >= 2:
        head_state = ((arc.first_word_morph_tag & 0xFFFF) << 3) | (
            arc.head_syntax_class & 0x7
        )
        tail = _str_hash(arc.last_word_lower)
        out.append(
            _hash3(_T_SPLIT_TAIL_HEAD_NEXT, tail, head_state, _str_hash(next_lex))
        )
        out.append(_hash2(_T_SPLIT_TAIL_HEAD, tail, head_state))
        out.append(_hash2(_T_SPLIT_TAIL_QMARK, tail, int(lattice.has_question_mark)))
    if arc.end - arc.start >= 2:
        out.append(_hash2(_T_MERGE_RAW_NEXT, _str_hash(raw_span), _str_hash(next_lex)))
        out.append(
            _hash2(_T_MERGE_PREV_NORM, _str_hash(prev_raw), _str_hash(arc.norm_lower))
        )
        out.append(_hash2(_T_MERGE_SRC_PROP, src, int(arc.is_proper_or_abbr)))
        out.append(
            _hash3(
                _T_MERGE_MORPH_NEXT,
                arc.coarse_morph_tag & 0xFFFF,
                src,
                _str_hash(next_lex),
            )
        )

    if lattice.overt_subject_person != 0 and arc.verb_person != 0:
        out.append(
            _hash3(
                _T_SUBJ_VERB_AGREE,
                lattice.overt_subject_person,
                arc.verb_person,
                int(identity_lower),
            )
        )

    if (
        arc.case_changed
        or arc.apostrophe_added
        or arc.apostrophe_removed
        or t0.shape != CasingShape.LOWER
    ):
        out.append(
            _hash3(
                _T_CASING_TRANSITION,
                _shape_ordinal(t0.shape),
                int(arc.case_changed),
                int(arc.start == 0) * 2 | int(arc.is_proper_or_abbr),
            )
        )
        if arc.apostrophe_added:
            out.append(_hash2(_T_APOSTROPHE_ADD, int(arc.is_proper_or_abbr), src))
        if arc.apostrophe_removed:
            out.append(_hash2(_T_APOSTROPHE_DROP, int(arc.is_proper_or_abbr), src))

    next_shape = _shape_ordinal(tokens[arc.end].shape) if arc.end < len(tokens) else 5
    out.append(_hash2(_T_MORPH_NEXT_SHAPE, arc.coarse_morph_tag, next_shape))

    if not identity_lower and (arc.raw_neg_verb_cue or arc.verb_polarity < 0):
        out.append(
            _hash3(
                _T_POLARITY_MATCH,
                int(arc.raw_neg_verb_cue),
                arc.verb_polarity + 2,
                src,
            )
        )

    if arc.end == arc.start + 1:
        if not identity_lower:
            length = _bucket_word_length(len(t0.lower))
            cost = _bucket_edit_cost(arc.edit_cost)
            gain = _bucket_clean_gain(arc.unary_clean_gain)
            phonotactics = _bucket_phonotactic_gain(
                f32(arc.char_phonotactic_score - arc.raw_char_phono)
            )
            clean_count = _bucket_clean_count(arc.raw_clean_count)
            out.append(_hash3(_T_SRC_LEN_COST_GAIN, src, (length << 3) | cost, gain))
            out.append(_hash3(_T_SRC_PHONO_GAIN, src, length, phonotactics))
            out.append(
                _hash3(
                    _T_SRC_RAW_CLEAN_ATTEST, src, clean_count, _shape_ordinal(t0.shape)
                )
            )
        pronoun = _locative_pronoun_code(t0.lower)
        if pronoun != 0:
            out.append(
                _hash3(_T_PRON_LOC_RIGHT, pronoun, arc.word_count, arc.next_lex_state)
            )
        elif arc.word_count == 2 and arc.last_word_lower in ("de", "da"):
            out.append(
                _hash3(_T_PRON_LOC_RIGHT, 7, arc.head_syntax_class, arc.next_lex_state)
            )


def _transition_sparse_features(
    lattice: SentenceLattice,
    g: "Generator",
    prev1: str | None,
    prev_tag: int,
    arc: SpanArc,
    out: list[int],
):
    prev_word = 0x1111 if prev1 is None else _str_hash(prev1)
    first = _str_hash(arc.first_word_lower)
    first_tag = arc.first_word_morph_tag
    out.append(_hash2(_T_TRANS_LEX_BIGRAM, prev_word, first))
    out.append(_hash2(_T_TRANS_MORPH_BIGRAM, prev_tag, first_tag))
    out.append(_hash2(_T_TRANS_WORD_TAG, prev_word, first_tag))
    out.append(_hash2(_T_TRANS_TAG_WORD, prev_tag, first))
    if arc.end == arc.start + 1:
        if (
            arc.next_lex_state != 0
            and len(arc.norm_lower) <= 6
            and _is_pronoun_or_locative_pronoun(arc.first_word_lower)
        ):
            out.append(
                _hash3(
                    _T_TRANS_PRON_LOC_LEFT, prev_tag, arc.word_count, arc.next_lex_state
                )
            )
        harmony = g.question_clitic_harmony(lattice, prev1, arc)
        if harmony != 0.0:
            out.append(
                _hash2(
                    _T_TRANS_QUESTION_HARMONY,
                    1 if harmony > 0.0 else -1,
                    int(_is_identity_lower(lattice, arc)),
                )
            )


def _raw_span_key(tokens: list[SpanToken], arc: SpanArc) -> str:
    """The raw tokens an arc spans, as a feature key."""
    t0 = tokens[arc.start].lower
    span = arc.end - arc.start
    if span == 1:
        return t0
    if span == 2:
        return f"{t0}+{tokens[arc.start + 1].lower}"
    return f"{t0}+3"


def _shape_ordinal(shape: CasingShape) -> int:
    return shape.value


def _bucket_ascii_ratio(ratio: float) -> int:
    if ratio > _F32_0_45:
        return 2
    if ratio > _F32_0_10:
        return 1
    return 0


def _bucket_word_length(length: int) -> int:
    if length >= 8:
        return 3
    if length >= 6:
        return 2
    if length == 5:
        return 1
    return 0


def _bucket_edit_cost(cost: float) -> int:
    if cost <= _F32_0_35:
        return 0
    if cost <= _F32_0_85:
        return 1
    if cost <= _F32_1_25:
        return 2
    return 3


def _bucket_clean_gain(gain: float) -> int:
    if gain >= 8.0:
        return 4
    if gain >= 4.0:
        return 3
    if gain >= 1.5:
        return 2
    if gain >= -0.5:
        return 1
    return 0


def _bucket_phonotactic_gain(gain: float) -> int:
    if gain >= 1.0:
        return 3
    if gain >= _F32_0_35:
        return 2
    if gain >= _F32_MINUS_0_15:
        return 1
    return 0


def _bucket_clean_count(count: int) -> int:
    if count >= 80:
        return 4
    if count >= 20:
        return 3
    if count >= 5:
        return 2
    if count >= 1:
        return 1
    return 0


def _locative_pronoun_code(raw_lower: str) -> int:
    return _LOCATIVE_PRONOUNS.get(raw_lower, 0)


_LOCATIVE_PRONOUNS = {
    "bende": 1,
    "sende": 2,
    "onda": 3,
    "oda": 3,
    "bizde": 4,
    "sizde": 5,
}

_PRONOUNS_OR_LOCATIVE_PRONOUNS = frozenset(
    ("ben", "bende", "sen", "sende", "o", "onda", "oda", "biz", "bizde", "siz", "sizde")
)


def _is_pronoun_or_locative_pronoun(word: str) -> bool:
    return word in _PRONOUNS_OR_LOCATIVE_PRONOUNS


def _str_hash(s: str) -> int:
    """FNV-1a over the UTF-16 code units of a string, Java's `char`s, as a signed
    64-bit number."""
    h = fnv1a64(utf16_units(s))
    return h - (1 << 64) if h >> 63 else h


def _hash2(template: int, a: int, b: int) -> int:
    """The key of a sparse feature with two values. Java widens `int` values to
    `long` with their sign, so the values are signed 64-bit numbers."""
    h = (0x9E3779B97F4A7C15 * (template + 17)) & M64
    h = mix64(h ^ (a & M64))
    h = mix64(h ^ (b & M64))
    return h or 1


def _hash3(template: int, a: int, b: int, c: int) -> int:
    h = (0x9E3779B97F4A7C15 * (template + 31)) & M64
    h = mix64(h ^ (a & M64))
    h = mix64(h ^ (b & M64))
    h = mix64(h ^ (c & M64))
    return h or 1
