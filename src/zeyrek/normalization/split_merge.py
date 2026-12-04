"""Candidates that split one token into two words, such as a glued clitic ("bende"
to "ben de") or an open compound, and arcs that merge two or three tokens into one
word. Rust: `normalization/split_merge.rs`. Zemberek: `SplitMergeSpanGenerator`.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from zeyrek.binary import f32
from zeyrek.normalization import rewrite
from zeyrek.normalization.generator import (
    count_diacritic_diffs,
    has_ascii_ambiguous_chars,
    has_explicit_turkish_diacritics,
)
from zeyrek.normalization.knowledge import CTX_SENT_TITLE_NOISY
from zeyrek.normalization.morph import (
    DETACHED_NUM_SUFFIXES,
    DETACHED_WORD_APOSTROPHE_SUFFIXES,
    is_abbreviation,
    is_front_vowel,
    is_proper_noun,
    last_turkish_vowel,
    strips_explicit_stem_diacritic,
)
from zeyrek.normalization.types import (
    HEAD_SYNTAX_FINITE_OR_CONVERB,
    SRC_APOSTROPHE_DROP,
    SRC_CLITIC_SPLIT,
    SRC_COMPOUND_MERGE,
    SRC_DEASCIIFIER,
    SRC_INFORMAL_MORPH,
    SRC_NUMERAL_JOIN,
    SRC_OOV_APOSTROPHE,
    SRC_PARALLEL_MERGE,
    CasingShape,
    is_all_digits,
    is_digit,
    is_letter,
    is_lower,
    is_upper,
    is_voiceless_consonant,
    tr_capitalize,
    tr_lower,
    tr_upper,
)
from zeyrek.tokenization import TokenType
from zeyrek.tr import to_ascii

if TYPE_CHECKING:
    from zeyrek.normalization.generator import Generator, SlotDraftBuilder
    from zeyrek.normalization.types import SpanArc, SpanToken

# The question clitic and its personal and past forms. Some callers return on the
# first tail that matches, so the order matters.
QUESTION_TAILS: tuple[str, ...] = (
    "mı",
    "mi",
    "mu",
    "mü",
    "mıyım",
    "miyim",
    "muyum",
    "müyüm",
    "mısın",
    "misin",
    "musun",
    "müsün",
    "mıyız",
    "miyiz",
    "muyuz",
    "müyüz",
    "mısınız",
    "misiniz",
    "musunuz",
    "müsünüz",
    "mıydı",
    "miydi",
    "muydu",
    "müydü",
    "mıydım",
    "miydim",
    "muydum",
    "müydüm",
    "mıydın",
    "miydin",
    "muydun",
    "müydün",
    "mıydık",
    "miydik",
    "muyduk",
    "müydük",
    "mıydınız",
    "miydiniz",
    "muydunuz",
    "müydünüz",
    "mıymış",
    "miymiş",
    "muymuş",
    "müymüş",
)

LOC_OR_ABL_PARTICLES: tuple[str, ...] = (
    "de",
    "da",
    "te",
    "ta",
    "den",
    "dan",
    "ten",
    "tan",
)

_LOCATIVE_CLITIC_TAILS: tuple[str, ...] = ("de", "da", "te", "ta")

# Words that end in "ki" without a conjunction "ki" in them.
_LEXICAL_KI_WORDS: tuple[str, ...] = (
    "sanki",
    "oysaki",
    "mademki",
    "belki",
    "halbuki",
    "çünkü",
    "meğerki",
    "illaki",
    "benimki",
    "seninki",
    "onunki",
    "bizimki",
    "sizinki",
    "onlarınki",
    "dünkü",
    "bugünkü",
    "yarınki",
    "akşamki",
    "sabahki",
    "önceki",
    "sonraki",
    "öteki",
    "beriki",
    "karşıki",
    "yukarıki",
    "aşağıki",
)

_NON_SPLITTABLE_LOC_ADVERBS: tuple[str, ...] = ("işte", "elbette", "adeta", "birlikte")

_BLOCKED_LOCATIVE_MERGES: tuple[str, ...] = ("yada", "bide", "birde", "hemde")

_CLOSED_COMPOUND_PREFIXES: tuple[str, ...] = (
    "hiçbir",
    "birkaç",
    "birçok",
    "herhangi",
    "birbiri",
    "vazgeç",
    "başvur",
    "öngör",
    "varsay",
)

# Suffixes other than the locative and ablative that a proper noun takes after an
# apostrophe, or without one for the derivational ones.
_DETACHED_PROPER_NONLOC_SUFFIXES: tuple[str, ...] = (
    "ya",
    "ye",
    "a",
    "e",
    "yı",
    "yi",
    "yu",
    "yü",
    "nın",
    "nin",
    "nun",
    "nün",
    "ın",
    "in",
    "un",
    "ün",
    "yla",
    "yle",
    "la",
    "le",
    "lı",
    "li",
    "lu",
    "lü",
    "lık",
    "lik",
    "luk",
    "lük",
    "lar",
    "ler",
    "ları",
    "leri",
    "ların",
    "lerin",
    "lisini",
    "lısını",
    "lusunu",
    "lüsünü",
    "cılar",
    "ciler",
    "cular",
    "cüler",
    "çılar",
    "çiler",
    "çular",
    "çüler",
)

# Past, evidential and conditional copulas written apart from their word.
_SPLIT_COPULA_TAILS: tuple[str, ...] = (
    "dı", "di", "du", "dü", "tı", "ti", "tu", "tü", "dım", "dim", "dum", "düm", "tım", "tim",
    "tum", "tüm", "dın", "din", "dun", "dün", "tın", "tin", "tun", "tün", "dık", "dik", "duk",
    "dük", "tık", "tik", "tuk", "tük", "mış", "miş", "muş", "müş", "ydı", "ydi", "ydu", "ydü",
    "sa", "se", "ysa", "yse",
)  # fmt: skip

# Case suffixes after which an unknown head can be a proper noun or an acronym.
_SPLIT_HEAD_PROPER_SUFS: tuple[str, ...] = (
    "nın", "nin", "nun", "nün", "ın", "in", "un", "ün", "ya", "ye", "yı", "yi", "yu", "yü", "da",
    "de", "ta", "te", "dan", "den", "tan", "ten", "yla", "yle", "la", "le", "a", "e", "ı", "i",
    "u", "ü",
)  # fmt: skip

_SEY_PREFIXES: tuple[str, ...] = (
    "hiçbirşey",
    "hicbirsey",
    "hiçbişey",
    "hicbisey",
    "herşey",
    "hersey",
    "birşey",
    "birsey",
    "bişey",
    "bisey",
    "bişi",
    "bisi",
)

_BIR_YER_DAHA_PREFIXES: tuple[str, ...] = (
    "biryer",
    "biyer",
    "bıyer",
    "birdaha",
    "bidaha",
    "bıdaha",
)

_QUANTIFIED_COUNT_NOUNS: tuple[str, ...] = ("gün", "ay", "yıl", "kez", "kere", "defa")

_COUNT_MODIFIERS: tuple[str, ...] = (
    "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz", "on", "kaç", "birkaç",
)  # fmt: skip

_PARTICIPLE_SUFFIXES: tuple[str, ...] = (
    "dığı",
    "diği",
    "duğu",
    "düğü",
    "tığı",
    "tiği",
    "tuğu",
    "tüğü",
    "dığımız",
    "diğimiz",
    "tiğimiz",
    "tığımız",
)

_P0_72 = f32(0.72)
_P0_76 = f32(0.76)
_P0_78 = f32(0.78)
_P0_80 = f32(0.80)
_P0_82 = f32(0.82)
_P0_84 = f32(0.84)
_P0_85 = f32(0.85)
_P0_88 = f32(0.88)
_P0_90 = f32(0.90)
_P0_92 = f32(0.92)
_P0_58 = f32(0.58)
_C0_12 = f32(0.12)
_C0_15 = f32(0.15)
_C0_16 = f32(0.16)
_C0_18 = f32(0.18)
_C0_20 = f32(0.20)
_C0_22 = f32(0.22)
_C0_24 = f32(0.24)
_C0_25 = f32(0.25)
_C0_26 = f32(0.26)
_C0_28 = f32(0.28)


class _SplitHead:
    """The head word of a split: its spelling when it's a proper noun written its own
    way, and its lowercase form."""

    __slots__ = ("custom_surface", "is_proper", "norm_lower")

    def __init__(self, custom_surface: str | None, norm_lower: str, is_proper: bool):
        self.custom_surface = custom_surface
        self.norm_lower = norm_lower
        self.is_proper = is_proper

    @staticmethod
    def plain(norm_lower: str) -> _SplitHead:
        return _SplitHead(None, norm_lower, False)


class _StemClassification:
    """Whether the first token of a merge is an acronym, or a proper noun or an
    acronym."""

    __slots__ = ("is_known_acronym", "is_proper_or_acronym")

    def __init__(self, is_known_acronym: bool, is_proper_or_acronym: bool):
        self.is_known_acronym = is_known_acronym
        self.is_proper_or_acronym = is_proper_or_acronym


class _MergeContext:
    """The tokens that a merge starts at and the arcs it adds to."""

    __slots__ = (
        "cap_here",
        "g",
        "index",
        "noisy_only_context",
        "out",
        "sentence_all_caps",
        "tokens",
    )

    def __init__(
        self,
        g: Generator,
        tokens: list[SpanToken],
        index: int,
        cap_here: bool,
        sentence_all_caps: bool,
        noisy_only_context: int,
        out: list[SpanArc],
    ):
        self.g = g
        self.tokens = tokens
        self.index = index
        self.cap_here = cap_here
        self.sentence_all_caps = sentence_all_caps
        self.noisy_only_context = noisy_only_context
        self.out = out

    def first(self) -> SpanToken:
        return self.tokens[self.index]

    def truecase_from_first(self, norm_lower: str) -> str:
        t1 = self.first()
        return self.g.knowledge.truecase(
            norm_lower,
            t1.shape,
            t1.surface,
            self.cap_here,
            self.sentence_all_caps,
            self.g.morph,
            self.noisy_only_context,
        )

    def add_arc(
        self,
        span_len: int,
        norm_surface: str,
        norm_lower: str,
        sources: int,
        parallel_prob: float,
        parallel_log_count: float,
        suffix_precision: float,
        edit_cost: float,
        diacritic_diffs: int,
    ) -> SpanArc:
        arc = self.g.build_direct_arc(
            self.index,
            self.index + span_len,
            norm_surface,
            norm_lower,
            sources,
            parallel_prob,
            parallel_log_count,
            suffix_precision,
            edit_cost,
            diacritic_diffs,
        )
        self.out.append(arc)
        return arc

    def add_rule_arc(
        self,
        span_len: int,
        norm_surface: str,
        norm_lower: str,
        sources: int,
        suffix_precision: float,
        edit_cost: float,
    ) -> None:
        self.add_arc(
            span_len,
            norm_surface,
            norm_lower,
            sources,
            0.0,
            0.0,
            suffix_precision,
            edit_cost,
            0,
        )


class SplitMerger:
    """Adds the split candidates of a token and the merge arcs of adjacent tokens."""

    @staticmethod
    def new() -> SplitMerger:
        return SplitMerger()

    def add_multi_token_merges(
        self,
        g: Generator,
        tokens: list[SpanToken],
        i: int,
        cap_here: bool,
        sentence_all_caps: bool,
        context: int,
        out: list[SpanArc],
    ) -> None:
        """Adds the arcs that merge the token at `i` with the one or two after it."""
        n = len(tokens)
        ctx = _MergeContext(
            g,
            tokens,
            i,
            cap_here,
            sentence_all_caps,
            context & CTX_SENT_TITLE_NOISY,
            out,
        )
        if i + 2 < n:
            _add_three_token_merges(ctx)
        if i + 1 >= n:
            return
        t1 = tokens[i]
        t2 = tokens[i + 1]
        orphans_adjacent_third = _is_orphaning_adjacent_third_token(tokens, i)
        syntactically_blocked = _is_syntactically_blocked_merge(
            tokens, i, t1.lower, t2.lower
        )
        if not orphans_adjacent_third and not syntactically_blocked:
            _add_two_token_parallel_merges(ctx, t1, t2)
        _add_detached_numeral_two_token_merge(ctx, t1, t2)
        _add_detached_word_two_token_merges(ctx, t1, t2, syntactically_blocked)

    def add_ambiguity_preserving_splits(
        self, g: Generator, slot: SlotDraftBuilder, strict_known: bool
    ) -> None:
        """Adds the candidates that split the slot's token into two words."""
        tok = slot.tok
        low = tok.lower
        n = len(low)
        if n < 3:
            return
        if n == 3 and not tok.contains_digit():
            _add_short_pronoun_splits(slot, low)
            return
        ap = low.find("'")
        if 0 < ap < n - 1:
            _add_apostrophe_clitic_splits(slot, low[:ap], low[ap + 1 :])
            return
        if tok.contains_digit() or ap >= 0:
            return
        _add_camel_case_run_on_split(g, slot)
        has_valid_single_word = strict_known or slot.has_valid_single_word_draft()
        _add_locative_clitic_splits(g, slot, has_valid_single_word)
        _add_question_clitic_splits(g, slot)
        _add_conjunction_ki_splits(g, slot)
        _add_enclitic_ya_split(g, slot, strict_known)
        _add_fixed_prefix_splits(g, slot, strict_known)
        _add_clean_bigram_compound_splits(g, slot, strict_known)
        _add_glued_two_word_split(g, slot, strict_known)


def _add_short_pronoun_splits(slot: SlotDraftBuilder, low: str) -> None:
    if low == "oda":
        slot.add_truecased("o da", SRC_CLITIC_SPLIT, 0.0, _C0_20, 0)
    elif low == "omu":
        slot.add_truecased("o mu", SRC_CLITIC_SPLIT, _P0_88, _C0_18, 0)


def _add_apostrophe_clitic_splits(
    slot: SlotDraftBuilder, stem_low: str, tail_low: str
) -> None:
    """Splits a clitic written after an apostrophe, as in "Ali'de geldi" for "Ali de"."""
    numeric_stem = is_all_digits(stem_low)
    if tail_low in _LOCATIVE_CLITIC_TAILS:
        if not numeric_stem:
            clitic = _harmonized_de_da_clitic(stem_low)
            slot.add_truecased(
                f"{stem_low} {clitic}",
                SRC_CLITIC_SPLIT | SRC_APOSTROPHE_DROP,
                0.0,
                _C0_24,
                0,
            )
        return
    if _is_doubled_locative_tail(tail_low):
        split_low = f"{stem_low}'{tail_low[:2]} {tail_low[2:]}"
        split_surface = split_low if numeric_stem else slot.truecase(split_low)
        slot.add_rule(split_surface, split_low, SRC_CLITIC_SPLIT, _P0_90, _C0_18, 0)
        return
    if tail_low in QUESTION_TAILS and not numeric_stem:
        qt = harmonize_question_clitic(tail_low, last_turkish_vowel(stem_low))
        slot.add_truecased(
            f"{stem_low} {qt}",
            SRC_CLITIC_SPLIT | SRC_APOSTROPHE_DROP,
            _P0_90,
            _C0_18,
            0,
        )


def _is_doubled_locative_tail(tail_low: str) -> bool:
    """A locative suffix followed by the clitic "de" or "da", as in "'dada"."""
    return (
        len(tail_low) == 4
        and (tail_low.endswith(("de", "da")))
        and tail_low[:2] in _LOCATIVE_CLITIC_TAILS
    )


def _add_camel_case_run_on_split(g: Generator, slot: SlotDraftBuilder) -> None:
    """Splits two words glued in CamelCase, as in "DindarıSolcusu"."""
    tok = slot.tok
    low = tok.lower
    n = len(low)
    if (
        tok.shape != CasingShape.MIXED
        or not 6 <= n <= 24
        or g.knowledge.is_known_brand_mixed_case(low)
    ):
        return
    cut = _find_single_camel_boundary(tok.surface)
    if cut is None:
        return
    if cut < 3 or cut > n - 3:
        return
    raw_w1 = low[:cut]
    raw_w2 = low[cut:]
    real_w1 = _realize_valid_or_attested_stem(g, raw_w1)
    real_w2 = _realize_valid_or_attested_stem(g, raw_w2)
    if real_w1 is None or real_w2 is None:
        return
    if strips_explicit_stem_diacritic(
        raw_w1, real_w1
    ) or strips_explicit_stem_diacritic(raw_w2, real_w2):
        return
    surface_w1 = (
        tr_capitalize(real_w1) if tok.surface and is_upper(tok.surface[0]) else real_w1
    )
    surface_w2 = g.knowledge.truecase(
        real_w2,
        CasingShape.TITLE,
        tok.surface[cut:],
        False,
        slot.sentence_all_caps,
        g.morph,
        0,
    )
    diffs = count_diacritic_diffs(raw_w1, real_w1) + count_diacritic_diffs(
        raw_w2, real_w2
    )
    slot.add_rule(
        f"{surface_w1} {surface_w2}",
        f"{real_w1} {real_w2}",
        SRC_CLITIC_SPLIT,
        _P0_90,
        _C0_18,
        diffs,
    )


def _add_locative_clitic_splits(
    g: Generator, slot: SlotDraftBuilder, has_valid_single_word: bool
) -> None:
    """Splits a glued "de" or "da" clitic, as in "bende" for "ben de"."""
    tok = slot.tok
    low = tok.lower
    if not _ends_with_locative_clitic(low) or low in _NON_SPLITTABLE_LOC_ADVERBS:
        return
    raw_head = low[: len(low) - 2]
    if len(raw_head) < 2:
        return
    unvoiced_tail = low.endswith(("te", "ta"))
    query_head = _query_for_ascii_upper_i(tok, raw_head)
    for sh in _resolve_split_heads(g, query_head, raw_head, slot):
        head_real = sh.norm_lower
        clitic = _harmonized_de_da_clitic(head_real)
        split_low = f"{head_real} {clitic}"
        split_surface = _format_split_surface(slot, sh, clitic, split_low)
        head_summary = g.morph.summarize(head_real)
        diffs = count_diacritic_diffs(raw_head, head_real)
        sources = (
            SRC_CLITIC_SPLIT
            | (SRC_DEASCIIFIER if diffs > 0 else 0)
            | (SRC_OOV_APOSTROPHE if sh.is_proper else 0)
        )
        if head_summary.syntax_class == HEAD_SYNTAX_FINITE_OR_CONVERB:
            precision = _P0_92
        elif sh.is_proper or not has_valid_single_word:
            precision = _P0_80
        else:
            precision = 0.0
        edit_cost = _C0_26 if unvoiced_tail else _C0_22
        slot.add_rule(split_surface, split_low, sources, precision, edit_cost, diffs)


def _add_question_clitic_splits(g: Generator, slot: SlotDraftBuilder) -> None:
    """Splits a glued question clitic, as in "olurmu" for "olur mu". Stops at the first
    tail, in the order of `QUESTION_TAILS`, that gives a candidate."""
    tok = slot.tok
    low = tok.lower
    n = len(low)
    for qt in QUESTION_TAILS:
        qt_len = len(qt)
        if n < qt_len + 2 or (
            not low.endswith(qt) and not tok.ascii.endswith(to_ascii(qt))
        ):
            continue
        raw_head = low[: n - qt_len]
        query_head = _query_for_ascii_upper_i(tok, raw_head)
        heads = _resolve_split_heads(g, query_head, raw_head, slot)
        if not heads:
            continue
        emitted_any = False
        for sh in heads:
            head_real = sh.norm_lower
            if not sh.is_proper and (
                g.morph.is_bare_imperative_verb_only(head_real)
                or (qt_len >= 5 and head_real == "al")
            ):
                continue
            vowel = g.morph.expected_question_vowel(head_real)
            if vowel is None:
                vowel = last_turkish_vowel(head_real)
            harmonized = harmonize_question_clitic(qt, vowel)
            split_low = f"{head_real} {harmonized}"
            split_surface = _format_split_surface(slot, sh, harmonized, split_low)
            diffs = count_diacritic_diffs(raw_head, head_real)
            sources = (
                SRC_CLITIC_SPLIT
                | (SRC_DEASCIIFIER if diffs > 0 else 0)
                | (SRC_OOV_APOSTROPHE if sh.is_proper else 0)
            )
            slot.add_rule(split_surface, split_low, sources, _P0_88, _C0_18, diffs)
            emitted_any = True
        if emitted_any:
            return


def _add_conjunction_ki_splits(g: Generator, slot: SlotDraftBuilder) -> None:
    """Splits a glued conjunction "ki", but not in words like "sanki" or "belki" or the
    relative suffix "-daki"."""
    tok = slot.tok
    low = tok.lower
    if (
        len(low) < 4
        or (not low.endswith("ki") and not low.endswith("kı"))
        or low in _LEXICAL_KI_WORDS
        or _ends_with_locative_ki(low)
    ):
        return
    raw_head = low[: len(low) - 2]
    query_head = _query_for_ascii_upper_i(tok, raw_head)
    for sh in _resolve_split_heads(g, query_head, raw_head, slot):
        head_real = sh.norm_lower
        if f"{head_real}ki" in _LEXICAL_KI_WORDS:
            continue
        split_low = f"{head_real} ki"
        split_surface = _format_split_surface(slot, sh, "ki", split_low)
        diffs = count_diacritic_diffs(raw_head, head_real)
        sources = SRC_CLITIC_SPLIT | (SRC_DEASCIIFIER if diffs > 0 else 0)
        slot.add_rule(split_surface, split_low, sources, _P0_82, _C0_22, diffs)


def _add_enclitic_ya_split(
    g: Generator, slot: SlotDraftBuilder, strict_known: bool
) -> None:
    """Splits the particle "ya" from a finite verb, as in "uzaklasiyoruzya"."""
    tok = slot.tok
    low = tok.lower
    if strict_known or len(low) < 5 or not low.endswith("ya"):
        return
    raw_head = low[: len(low) - 2]
    query_head = _query_for_ascii_upper_i(tok, raw_head)
    head_real = g.morph.realize_valid_word(query_head)
    if head_real is None:
        return
    if (
        strips_explicit_stem_diacritic(raw_head, head_real)
        or g.morph.summarize(head_real).syntax_class != HEAD_SYNTAX_FINITE_OR_CONVERB
    ):
        return
    diffs = count_diacritic_diffs(raw_head, head_real)
    slot.add_truecased(
        f"{head_real} ya",
        SRC_CLITIC_SPLIT | (SRC_DEASCIIFIER if diffs > 0 else 0),
        _P0_88,
        _C0_20,
        diffs,
    )


def _add_fixed_prefix_splits(
    g: Generator, slot: SlotDraftBuilder, strict_known: bool
) -> None:
    """Splits "bir/her/hiçbir şey...", "bir yer/daha...", "nap/nol..." and "kimo"."""
    if strict_known:
        return
    low = slot.tok.lower
    if len(low) >= 5:
        _add_sey_prefix_split(g, slot, low)
        _add_bir_yer_daha_split(g, slot, low)
        _add_ne_yap_ol_split(g, slot, low)
    if low in ("acabao", "kimo", "nediro"):
        slot.add_truecased(
            f"{low[: len(low) - 1]} o", SRC_CLITIC_SPLIT, _P0_92, _C0_18, 0
        )


def _add_sey_prefix_split(g: Generator, slot: SlotDraftBuilder, low: str) -> None:
    for prefix in _SEY_PREFIXES:
        if not low.startswith(prefix):
            continue
        tail = low[len(prefix) :]
        if prefix in ("bişi", "bisi") and not tail:
            continue
        raw_sey = f"şey{tail}"
        sey_real = "şey" if not tail else g.morph.realize_valid_word(raw_sey)
        if sey_real is not None and sey_real.startswith("şey"):
            det = _determiner_for_sey_prefix(prefix)
            slot.add_truecased(
                f"{det} {sey_real}",
                SRC_CLITIC_SPLIT,
                _P0_90,
                _C0_22,
                count_diacritic_diffs(raw_sey, sey_real),
            )
            return


def _determiner_for_sey_prefix(prefix: str) -> str:
    if prefix.startswith(("hiç", "hic")):
        return "hiçbir"
    if prefix.startswith("her"):
        return "her"
    return "bir"


def _add_bir_yer_daha_split(g: Generator, slot: SlotDraftBuilder, low: str) -> None:
    for prefix in _BIR_YER_DAHA_PREFIXES:
        if not low.startswith(prefix):
            continue
        tail = low[len(prefix) :]
        base_head = "yer" if prefix.endswith("yer") else "daha"
        raw_second = f"{base_head}{tail}"
        second_real = base_head if not tail else g.morph.realize_valid_word(raw_second)
        if second_real is not None and second_real.startswith(base_head):
            slot.add_truecased(
                f"bir {second_real}",
                SRC_CLITIC_SPLIT,
                _P0_88,
                _C0_22,
                count_diacritic_diffs(raw_second, second_real),
            )
            return


def _add_ne_yap_ol_split(g: Generator, slot: SlotDraftBuilder, low: str) -> None:
    if not low.startswith("nap") and not low.startswith("nol"):
        return
    verb_base = "yap" if low.startswith("nap") else "ol"
    raw_verb = f"{verb_base}{low[3:]}"
    verb_real = g.morph.realize_valid_word(raw_verb)
    if verb_real is not None and verb_real.startswith(verb_base):
        slot.add_truecased(
            f"ne {verb_real}",
            SRC_CLITIC_SPLIT | SRC_INFORMAL_MORPH,
            _P0_92,
            _C0_22,
            count_diacritic_diffs(raw_verb, verb_real),
        )


def _add_clean_bigram_compound_splits(
    g: Generator, slot: SlotDraftBuilder, strict_known: bool
) -> None:
    """Splits an open compound that the clean corpus has as two words, as in
    "haftasonunda" for "hafta sonunda"."""
    low = slot.tok.lower
    n = len(low)
    if not 5 <= n <= 22:
        return
    lm = g.knowledge.clean_lm
    closed_freq = lm.unigram_count(low)
    for cut in range(2, n - 1):
        w1 = low[:cut]
        w2 = low[cut:]
        bc = lm.bigram_count(w1, w2)
        if bc >= 10 and (not strict_known or bc >= 80 or bc > closed_freq * 3):
            split_low = f"{w1} {w2}"
            surface = slot.truecase(split_low)
            slot.add(
                surface,
                split_low,
                SRC_CLITIC_SPLIT,
                0.0,
                f32(math.log1p(bc)),
                _P0_80,
                _C0_25,
                0,
            )


def _add_glued_two_word_split(
    g: Generator, slot: SlotDraftBuilder, strict_known: bool
) -> None:
    """Splits an unknown word with a missing space, with or without its diacritics, where
    the clean corpus's bigram model likes the two words."""
    tok = slot.tok
    low = tok.lower
    n = len(low)
    if strict_known or not 7 <= n <= 24 or slot.has_low_cost_morph_draft():
        return
    lm = g.knowledge.clean_lm
    best: tuple[str, int] | None = None
    best_bigram = -100.0
    query_full = _query_for_ascii_upper_i(tok, low)
    for cut in range(3, n - 2):
        raw_slice1 = low[:cut]
        raw_slice2 = low[cut:]
        w1 = _resolve_glued_first_word(g, query_full[:cut], raw_slice1)
        if w1 is None:
            continue
        w2 = _resolve_glued_second_word(g, query_full[cut:], raw_slice2, w1)
        if w2 is None:
            continue
        bigram = lm.bigram_log_prob(w1, w2)
        if bigram > best_bigram:
            best_bigram = bigram
            diffs = count_diacritic_diffs(raw_slice1, w1) + count_diacritic_diffs(
                raw_slice2, w2
            )
            best = (f"{w1} {w2}", diffs)
    if best is not None:
        split_low, diffs = best
        if best_bigram > -11.5:
            slot.add_truecased(
                split_low,
                SRC_CLITIC_SPLIT | (SRC_DEASCIIFIER if diffs > 0 else 0),
                _P0_84 if best_bigram > -6.5 else _P0_72,
                _C0_28,
                diffs,
            )


def _resolve_glued_first_word(g: Generator, query1: str, raw_slice1: str) -> str | None:
    lm = g.knowledge.clean_lm
    if g.morph.has_regular_strict_analysis(query1) or lm.unigram_count(query1) >= 20:
        return query1
    if len(query1) <= 9 and has_ascii_ambiguous_chars(query1):
        r1 = g.morph.realize_valid_word(query1)
        if (
            r1 is not None
            and not strips_explicit_stem_diacritic(raw_slice1, r1)
            and lm.unigram_count(r1) >= 40
        ):
            return r1
    return None


def _resolve_glued_second_word(
    g: Generator, query2: str, raw_slice2: str, w1: str
) -> str | None:
    lm = g.knowledge.clean_lm
    if g.morph.has_regular_strict_analysis(query2) or lm.unigram_count(query2) >= 20:
        return query2
    if lm.unigram_count(w1) >= 40 and has_ascii_ambiguous_chars(query2):
        r2 = g.morph.realize_valid_word(query2)
        if r2 is not None and not strips_explicit_stem_diacritic(raw_slice2, r2):
            return r2
    return None


def _resolve_split_heads(
    g: Generator, query_head: str, raw_head: str, slot: SlotDraftBuilder
) -> list[_SplitHead]:
    """The words that the head of a split can be: the word itself, its formal and
    diacritic spellings, a proper noun or acronym with a suffix, its spelling with a
    foreign "x" or "w" adapted, or, failing those, the word itself when the corpora
    know it."""
    out: list[_SplitHead] = []
    strict_regular = g.morph.has_regular_strict_analysis(query_head)
    if strict_regular and not strips_explicit_stem_diacritic(raw_head, query_head):
        out.append(_SplitHead.plain(query_head))
    if not strict_regular:
        exact = g.morph.first_exact_informal(query_head, raw_head)
        if exact is not None:
            _add_unique_split_head(out, _SplitHead.plain(exact))
    if not strict_regular or _is_short_pure_ambiguous_ascii(query_head):
        _collect_ascii_split_heads(g, query_head, raw_head, slot, out)
    if not out and len(query_head) >= 4:
        proper = _find_oov_proper_split_head(g, query_head, slot)
        if proper is not None:
            _add_unique_split_head(out, proper)
    if "x" in query_head or "w" in query_head:
        adapted = g.morph.realize_valid_word(
            query_head.replace("x", "ks").replace("w", "v")
        )
        if adapted is not None:
            _add_unique_split_head(out, _SplitHead.plain(adapted))
    if not out and _is_attested_fallback_head(g, query_head):
        _add_unique_split_head(out, _SplitHead.plain(query_head))
    return out


def _collect_ascii_split_heads(
    g: Generator,
    query_head: str,
    raw_head: str,
    slot: SlotDraftBuilder,
    out: list[_SplitHead],
) -> None:
    """Adds the two most frequent regular words that the head makes with diacritics, then
    the first proper noun."""
    regular: list[str] = []
    best_proper: list[_SplitHead] = []

    def consumer(a, nl: str, informal: bool) -> None:
        item = a.dict_item
        if is_abbreviation(item):
            return
        if not is_proper_noun(item):
            if nl not in regular:
                regular.append(nl)
        elif not informal and not best_proper:
            formatted = g.morph.format_proper_or_abbr(a, nl)
            if formatted:
                surface = tr_upper(formatted) if slot.sentence_all_caps else formatted
                best_proper.append(_SplitHead(surface, tr_lower(formatted), True))

    g.morph.for_each_ascii_realization(query_head, raw_head, consumer)
    if len(regular) > 1:
        lm = g.knowledge.clean_lm
        # Stable descending sort, as Rust's `sort_by` with the comparison reversed.
        regular.sort(key=lm.unigram_log_prob, reverse=True)
    added = 0
    for r in regular:
        if _add_unique_split_head(out, _SplitHead.plain(r)):
            added += 1
            if added >= 2:
                break
    if best_proper and len(out) < 3:
        _add_unique_split_head(out, best_proper[0])


def _find_oov_proper_split_head(
    g: Generator, query_head: str, slot: SlotDraftBuilder
) -> _SplitHead | None:
    """An unknown head that is a known proper noun or acronym with a case suffix, written
    with an apostrophe."""
    n = len(query_head)
    for suffix in _SPLIT_HEAD_PROPER_SUFS:
        suffix_len = len(suffix)
        if n < suffix_len + 2 or not query_head.endswith(suffix):
            continue
        stem = query_head[: n - suffix_len]
        acronym = g.knowledge.is_known_acronym_stem(stem)
        if acronym or g.knowledge.is_known_proper_or_acronym_stem(stem):
            cand_low = f"{stem}'{suffix}"
            cand_surface = (
                f"{tr_upper(stem)}'{suffix}" if acronym else slot.truecase(cand_low)
            )
            return _SplitHead(cand_surface, cand_low, True)
    return None


def _is_attested_fallback_head(g: Generator, query_head: str) -> bool:
    return len(query_head) >= 3 and (
        g.knowledge.clean_lm.unigram_count(query_head) >= 4
        or g.lm_vocab_contains(query_head)
        or g.knowledge.is_known_proper_or_acronym_stem(query_head)
    )


def _is_short_pure_ambiguous_ascii(word: str) -> bool:
    return (
        len(word) <= 6
        and not has_explicit_turkish_diacritics(word)
        and has_ascii_ambiguous_chars(word)
    )


def _format_split_surface(
    slot: SlotDraftBuilder, head: _SplitHead, clitic: str, split_lower: str
) -> str:
    if head.custom_surface is None:
        return slot.truecase(split_lower)
    tail = tr_upper(clitic) if slot.sentence_all_caps else clitic
    return f"{head.custom_surface} {tail}"


def _add_unique_split_head(heads: list[_SplitHead], cand: _SplitHead) -> bool:
    if any(sh.norm_lower == cand.norm_lower for sh in heads):
        return False
    heads.append(cand)
    return True


def _realize_valid_or_attested_stem(g: Generator, raw_head: str) -> str | None:
    """A valid spelling of a word, or the word itself when the clean corpus or the bigram
    model knows it."""
    real = g.morph.realize_valid_word(raw_head)
    if real is not None:
        return real
    if len(raw_head) >= 3 and (
        g.knowledge.clean_lm.unigram_count(raw_head) >= 4
        or g.lm_vocab_contains(raw_head)
    ):
        return raw_head
    return None


def _add_three_token_merges(ctx: _MergeContext) -> None:
    g, tokens = ctx.g, ctx.tokens
    t1 = tokens[ctx.index]
    t2 = tokens[ctx.index + 1]
    t3 = tokens[ctx.index + 2]

    entry = g.knowledge.parallel_3_to_1.get(f"{t1.lower}\t{t2.lower}\t{t3.lower}")
    if entry is not None:
        for tc in entry.targets:
            surface = ctx.truecase_from_first(tc.norm_lower)
            ctx.add_arc(
                3,
                surface,
                tc.norm_lower,
                SRC_PARALLEL_MERGE,
                entry.merge_prob(tc),
                f32(math.log1p(tc.count)),
                0.0,
                _C0_20,
                0,
            )

    if (
        t2.surface in ("'", "’")
        and not t1.is_immutable()
        and t3.lower in DETACHED_WORD_APOSTROPHE_SUFFIXES
    ):
        joined_low = f"{t1.lower}'{t3.lower}"
        if t1.kind == TokenType.Number:
            joined_surface = f"{t1.surface}'{t3.lower}"
        else:
            joined_surface = ctx.truecase_from_first(joined_low)
        ctx.add_rule_arc(
            3,
            joined_surface,
            joined_low,
            SRC_NUMERAL_JOIN | SRC_OOV_APOSTROPHE,
            _P0_92,
            _C0_12,
        )

    if (
        t2.surface == "."
        and is_all_digits(t1.surface)
        and t3.lower in DETACHED_NUM_SUFFIXES
    ):
        ordinal = rewrite.build_ordinal_inflected(t1.surface, t3.lower)
        if ordinal is not None:
            ctx.add_rule_arc(3, ordinal, ordinal, SRC_NUMERAL_JOIN, _P0_90, _C0_15)

    if (
        t2.surface == "$"
        and t2.adjacent_to_prev
        and t3.adjacent_to_prev
        and not t1.is_immutable()
        and not t3.is_immutable()
    ):
        _add_dollar_leet_three_token_merge(ctx, f"{t1.lower}ş{t3.lower}")


def _add_dollar_leet_three_token_merge(ctx: _MergeContext, leet_joined: str) -> None:
    """Merges a word written with "$" for "ş", as in "gü $ zel". Tries the question tails
    in the order of `QUESTION_TAILS` and stops at the first that gives a word."""
    morph = ctx.g.morph
    real = morph.realize_valid_word(leet_joined)
    if real is not None:
        surface = ctx.truecase_from_first(real)
        ctx.add_rule_arc(3, surface, real, SRC_COMPOUND_MERGE, _P0_90, _C0_20)
        return
    n = len(leet_joined)
    for qt in QUESTION_TAILS:
        qt_len = len(qt)
        if n <= qt_len + 2 or not leet_joined.endswith(qt):
            continue
        head_real = morph.realize_valid_word(leet_joined[: n - qt_len])
        if head_real is not None:
            harmonized = harmonize_question_clitic(qt, last_turkish_vowel(head_real))
            split_low = f"{head_real} {harmonized}"
            surface = ctx.truecase_from_first(split_low)
            ctx.add_rule_arc(
                3,
                surface,
                split_low,
                SRC_COMPOUND_MERGE | SRC_CLITIC_SPLIT,
                _P0_90,
                _C0_20,
            )
            return


def _is_orphaning_adjacent_third_token(tokens: list[SpanToken], i: int) -> bool:
    """Whether merging two tokens would leave a third one stranded: the second is "$" or
    an apostrophe and the third is attached to it or a suffix."""
    if i + 2 >= len(tokens):
        return False
    sep = tokens[i + 1].surface
    if sep not in ("$", "'", "’"):
        return False
    t3 = tokens[i + 2]
    return t3.adjacent_to_prev or t3.lower in DETACHED_WORD_APOSTROPHE_SUFFIXES


def _add_two_token_parallel_merges(
    ctx: _MergeContext, t1: SpanToken, t2: SpanToken
) -> None:
    entry = ctx.g.knowledge.parallel_2_to_1.get(f"{t1.lower}\t{t2.lower}")
    if entry is None:
        return
    total = sum(t.count for t in entry.targets)
    raw_cooccur = _as_i32(max(entry.cooccur, total))
    for tc in entry.targets:
        surface = ctx.truecase_from_first(tc.norm_lower)
        arc = ctx.add_arc(
            2,
            surface,
            tc.norm_lower,
            SRC_PARALLEL_MERGE,
            entry.merge_prob(tc),
            f32(math.log1p(tc.count)),
            0.0,
            _C0_15,
            0,
        )
        arc.raw_parallel_total = raw_cooccur


def _add_detached_numeral_two_token_merge(
    ctx: _MergeContext, t1: SpanToken, t2: SpanToken
) -> None:
    """Joins a number and the suffix written apart from it, as in "3 te" for "3'te"."""
    if t2.lower not in DETACHED_NUM_SUFFIXES:
        return
    if t1.kind == TokenType.Number:
        num = t1.surface
        if num.endswith(".") and len(num) > 1:
            ordinal = rewrite.build_ordinal_inflected(num[: len(num) - 1], t2.lower)
            if ordinal is not None:
                ctx.add_rule_arc(2, ordinal, ordinal, SRC_NUMERAL_JOIN, _P0_90, _C0_15)
        elif _is_numeric_surface(num):
            joined = f"{num}'{t2.lower}"
            ctx.add_rule_arc(2, joined, joined, SRC_NUMERAL_JOIN, _P0_85, _C0_15)
        return
    if not t1.is_immutable() and t1.contains_digit() and len(t1.surface) <= 6:
        stem_surface = (
            tr_upper(t1.lower) if _is_letters_then_digits(t1.lower) else t1.surface
        )
        ctx.add_rule_arc(
            2,
            f"{stem_surface}'{t2.lower}",
            f"{t1.lower}'{t2.lower}",
            SRC_NUMERAL_JOIN | SRC_OOV_APOSTROPHE,
            _P0_84,
            _C0_16,
        )


def _add_detached_word_two_token_merges(
    ctx: _MergeContext, t1: SpanToken, t2: SpanToken, syntactically_blocked: bool
) -> None:
    if (
        t1.is_immutable()
        or t2.is_immutable()
        or t2.adjacent_to_prev
        or t1.contains_digit()
        or t2.contains_digit()
    ):
        return
    t2_low = t2.lower
    stem_info = _classify_first_token_stem(
        ctx.g, t1, ctx.cap_here, ctx.sentence_all_caps
    )
    loc_or_abl = t2_low in LOC_OR_ABL_PARTICLES
    if loc_or_abl and len(t1.lower) >= 2:
        _add_detached_locative_or_ablative_merges(ctx, t1, t2_low, stem_info)
    if t2_low in ("ki", "kü", "kı") and len(t1.lower) >= 3:
        _add_detached_relativizer_ki_merge(ctx, t1, t2_low)
    if not loc_or_abl and t2_low != "ki" and t2_low != "kü":
        _add_closed_compound_or_copula_merge(ctx, t1, t2, syntactically_blocked)
        _add_detached_proper_suffix_merge(ctx, t1, t2_low, stem_info)


def _classify_first_token_stem(
    g: Generator, t1: SpanToken, cap_here: bool, sentence_all_caps: bool
) -> _StemClassification:
    low = t1.lower
    short_upper_acronym = (
        t1.shape == CasingShape.UPPER
        and not sentence_all_caps
        and 2 <= len(t1.surface) <= 5
        and not g.morph.has_regular_strict_analysis(low)
    )
    is_known_acronym = g.knowledge.is_known_acronym_stem(low) or short_upper_acronym
    is_proper_or_acronym = (
        is_known_acronym
        or g.knowledge.is_known_proper_or_acronym_stem(low)
        or g.morph.is_strict_proper_or_abbr_only(low)
        or (
            not cap_here
            and t1.shape == CasingShape.TITLE
            and not g.morph.has_regular_strict_analysis(low)
        )
    )
    return _StemClassification(is_known_acronym, is_proper_or_acronym)


def _add_detached_locative_or_ablative_merges(
    ctx: _MergeContext, t1: SpanToken, t2_low: str, stem_info: _StemClassification
) -> None:
    """Merges a word with its locative or ablative suffix written apart, as in "ev de"
    for "evde", or with an apostrophe after a proper noun."""
    g = ctx.g
    ablative = len(t2_low) == 3
    stem_real = _realize_or_keep(g, t1.lower)
    merged = f"{stem_real}{_assimilate_loc_or_abl_suffix(stem_real, ablative)}"
    closed_count = g.knowledge.clean_lm.unigram_count(merged)
    infinitive_prog = len(t2_low) == 2 and (stem_real.endswith(("mak", "mek")))

    if (
        g.morph.has_regular_strict_analysis(merged)
        and merged not in _BLOCKED_LOCATIVE_MERGES
        and (infinitive_prog or closed_count >= 8)
    ):
        surface = ctx.truecase_from_first(merged)
        ctx.add_arc(
            2,
            surface,
            merged,
            SRC_COMPOUND_MERGE,
            0.0,
            _log1p_count(closed_count),
            _P0_72 if infinitive_prog else _P0_58,
            _C0_20,
            count_diacritic_diffs(f"{t1.lower}{t2_low}", merged),
        )

    if stem_info.is_proper_or_acronym:
        suffix = _assimilate_loc_or_abl_suffix(t1.lower, ablative)
        ap_low = f"{t1.lower}'{suffix}"
        if stem_info.is_known_acronym:
            ap_surface = f"{tr_upper(t1.lower)}'{suffix}"
        else:
            ap_surface = ctx.truecase_from_first(ap_low)
        ctx.add_rule_arc(
            2,
            ap_surface,
            ap_low,
            SRC_OOV_APOSTROPHE | SRC_COMPOUND_MERGE,
            _P0_76,
            _C0_18,
        )


def _add_detached_relativizer_ki_merge(
    ctx: _MergeContext, t1: SpanToken, t2_low: str
) -> None:
    """Merges a word with the relative "ki" written apart, as in "dün kü" for "dünkü"."""
    g = ctx.g
    stem_real = _realize_or_keep(g, t1.lower)
    for ki_variant in (f"{stem_real}ki", f"{stem_real}kü"):
        if ki_variant in _LEXICAL_KI_WORDS or g.morph.has_regular_strict_analysis(
            ki_variant
        ):
            closed_count = g.knowledge.clean_lm.unigram_count(ki_variant)
            surface = ctx.truecase_from_first(ki_variant)
            ctx.add_arc(
                2,
                surface,
                ki_variant,
                SRC_COMPOUND_MERGE,
                0.0,
                _log1p_count(closed_count),
                _P0_78,
                _C0_18,
                count_diacritic_diffs(f"{t1.lower}{t2_low}", ki_variant),
            )
            return


def _add_closed_compound_or_copula_merge(
    ctx: _MergeContext, t1: SpanToken, t2: SpanToken, syntactically_blocked: bool
) -> None:
    """Merges a closed compound, an ability verb or a copula written as two words."""
    if syntactically_blocked:
        return
    g = ctx.g
    t2_low = t2.lower
    concat = f"{t1.lower}{t2_low}"
    realized = g.morph.realize_valid_word(concat)
    if realized is None:
        return
    if "şey" in realized or realized == "yada" or realized == "şuan":
        return
    closed_prefix = any(realized.startswith(p) for p in _CLOSED_COMPOUND_PREFIXES)
    split_ability = (t1.lower.endswith("a") or t1.lower.endswith("e")) and (
        t2_low.startswith("bil") or t2.ascii.startswith("bil")
    )
    split_copula = _is_split_copula_merge(g, t1.lower, t2_low, realized)
    closed_freq = g.knowledge.clean_lm.unigram_count(realized)
    if closed_prefix or split_ability or split_copula or closed_freq >= 80:
        surface = ctx.truecase_from_first(realized)
        ctx.add_arc(
            2,
            surface,
            realized,
            SRC_COMPOUND_MERGE,
            0.0,
            _log1p_count(closed_freq),
            _P0_85,
            _C0_20,
            count_diacritic_diffs(concat, realized),
        )


def _is_split_copula_merge(
    g: Generator, t1_low: str, t2_low: str, realized: str
) -> bool:
    if t2_low not in _SPLIT_COPULA_TAILS or not g.morph.has_regular_strict_analysis(
        realized
    ):
        return False
    if t2_low in ("sa", "se"):
        return g.morph.summarize(t1_low).syntax_class == HEAD_SYNTAX_FINITE_OR_CONVERB
    return True


def _add_detached_proper_suffix_merge(
    ctx: _MergeContext, t1: SpanToken, t2_low: str, stem_info: _StemClassification
) -> None:
    """Joins a proper noun or acronym and a suffix written apart from it, with an
    apostrophe, or without one for a derivational suffix."""
    if (
        not stem_info.is_proper_or_acronym
        or len(t1.lower) < 2
        or t2_low not in _DETACHED_PROPER_NONLOC_SUFFIXES
    ):
        return
    derivational = t2_low.startswith("l") and t2_low != "la" and t2_low != "le"
    if derivational and not stem_info.is_known_acronym:
        closed_low = f"{t1.lower}{t2_low}"
        if not ctx.sentence_all_caps and t1.shape == CasingShape.MIXED:
            closed_surface = f"{t1.surface}{t2_low}"
        else:
            closed_surface = tr_capitalize(closed_low)
        ctx.add_rule_arc(
            2, closed_surface, closed_low, SRC_COMPOUND_MERGE, _P0_78, _C0_18
        )
        return
    ap_low = f"{t1.lower}'{t2_low}"
    if stem_info.is_known_acronym:
        ap_surface = f"{tr_upper(t1.lower)}'{t2_low}"
    else:
        ap_surface = ctx.truecase_from_first(ap_low)
    ctx.add_rule_arc(
        2,
        ap_surface,
        ap_low,
        SRC_OOV_APOSTROPHE | SRC_COMPOUND_MERGE,
        _P0_84 if stem_info.is_known_acronym else _P0_78,
        _C0_18,
    )


def _log1p_count(count: int) -> float:
    return f32(math.log1p(count)) if count > 0 else 0.0


def _as_i32(v: int) -> int:
    """A u32 value cast to i32, as Rust's `as i32`."""
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v >= 1 << 31 else v


def _realize_or_keep(g: Generator, word: str) -> str:
    real = g.morph.realize_valid_word(word)
    return word if real is None else real


def _query_for_ascii_upper_i(tok: SpanToken, raw_head: str) -> str:
    """The head with its "ı" as "i" when the token is in uppercase with an ASCII "I" that
    can be an undotted "İ"."""
    if tok.has_upper_ascii_ambiguous_i():
        return raw_head.replace("ı", "i")
    return raw_head


def _ends_with_locative_clitic(low: str) -> bool:
    return low.endswith(("de", "da", "te", "ta"))


def _ends_with_locative_ki(low: str) -> bool:
    return low.endswith(("daki", "deki", "taki", "teki"))


def _harmonized_de_da_clitic(stem_lower: str) -> str:
    v = last_turkish_vowel(stem_lower)
    return "de" if v is not None and is_front_vowel(v) else "da"


def _assimilate_loc_or_abl_suffix(stem_lower: str, ablative: bool) -> str:
    """The locative ("de", "ta", ...) or ablative ("den", "tan", ...) suffix after a stem,
    by its last vowel and its last consonant."""
    v = last_turkish_vowel(stem_lower)
    vowel = "e" if v is not None and is_front_vowel(v) else "a"
    consonant = "t" if stem_lower and is_voiceless_consonant(stem_lower[-1]) else "d"
    if ablative:
        return f"{consonant}{vowel}n"
    return f"{consonant}{vowel}"


def _is_syntactically_blocked_merge(
    tokens: list[SpanToken], i: int, t1_low: str, t2_low: str
) -> bool:
    """Whether merging the two tokens would break a phrase: a count noun after a number
    ("iki gün de"), "bu gün" after a participle, or a doubled "de" after an infinitive."""
    if i == 0:
        return False
    prev = tokens[i - 1]
    prev_low = prev.lower
    if t1_low in _QUANTIFIED_COUNT_NOUNS and (
        prev.kind == TokenType.Number or prev_low in _COUNT_MODIFIERS
    ):
        return True
    if (
        t1_low == "bu"
        and t2_low.startswith("gün")
        and len(prev_low) >= 5
        and any(prev_low.endswith(s) for s in _PARTICIPLE_SUFFIXES)
    ):
        return True
    return (
        t1_low in ("de", "da")
        and t1_low == t2_low
        and (prev_low.endswith(("mak", "mek")))
    )


def harmonize_question_clitic(raw_qt: str, stem_vowel: str | None) -> str:
    """The question clitic `raw_qt` with the vowels that harmonize with `stem_vowel`.
    Without a vowel, or after "a", "ı" and the circumflexed vowels, the vowel is "ı"."""
    if stem_vowel in ("e", "i"):
        hv = "i"
    elif stem_vowel in ("ö", "ü"):
        hv = "ü"
    elif stem_vowel in ("o", "u"):
        hv = "u"
    else:
        hv = "ı"
    if len(raw_qt) == 2:
        return f"m{hv}"
    ascii_qt = to_ascii(raw_qt)
    if ascii_qt in ("miyim", "muyum"):
        return f"m{hv}y{hv}m"
    if ascii_qt in ("misin", "musun"):
        return f"m{hv}s{hv}n"
    if ascii_qt in ("miyiz", "muyuz"):
        return f"m{hv}y{hv}z"
    if ascii_qt in ("misiniz", "musunuz"):
        return f"m{hv}s{hv}n{hv}z"
    if ascii_qt in ("miydi", "muydu"):
        return f"m{hv}yd{hv}"
    if ascii_qt in ("miydim", "muydum"):
        return f"m{hv}yd{hv}m"
    if ascii_qt in ("miydin", "muydun"):
        return f"m{hv}yd{hv}n"
    if ascii_qt in ("miydik", "muyduk"):
        return f"m{hv}yd{hv}k"
    if ascii_qt in ("miydiniz", "muydunuz"):
        return f"m{hv}yd{hv}n{hv}z"
    if ascii_qt in ("miymis", "muymus"):
        return f"m{hv}ym{hv}ş"
    return raw_qt


def _find_single_camel_boundary(surface: str) -> int | None:
    """The index of the one uppercase letter after a lowercase one in a word of letters,
    or `None` when there is none or more than one."""
    cut = None
    for i in range(1, len(surface)):
        prev, cur = surface[i - 1], surface[i]
        if not is_letter(cur):
            return None
        if is_upper(cur):
            if not is_lower(prev) or cut is not None:
                return None
            cut = i
    return cut


def _is_numeric_surface(s: str) -> bool:
    """Whether a token is made of digits and ".", ",", "%", "/" or ":", ending in a
    digit."""
    if not s or not is_digit(s[-1]):
        return False
    seen_digit = False
    for c in s:
        if is_digit(c):
            seen_digit = True
        elif c not in ".,%/:":
            return False
    return seen_digit


def _is_letters_then_digits(s: str) -> bool:
    """Whether a word is one to four letters followed by digits, as in "hdp2"."""
    n = len(s)
    if n < 2:
        return False
    letters = 0
    while letters < n and is_letter(s[letters]):
        letters += 1
    if letters == 0 or letters > 4 or letters == n:
        return False
    return all(is_digit(c) for c in s[letters:])
