"""The lattice of a sentence: for each token, the candidates that the corpus
rewrites, the deasciifier, the analyzers, suffix rules, shorthands, the spell
checker and splits give it, and the merges of tokens with the ones after them.
Also the language model scores that the decoder's features use.

Rust: `normalization/generator.rs`. Zemberek: `SpanCandidateGenerator`.
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING

from zeyrek.binary import f32
from zeyrek.lattice_deasciifier import CircumflexMode
from zeyrek.normalization.knowledge import (
    CTX_ADJ_DATE_NUM,
    CTX_AFTER_NUMBER,
    CTX_BEFORE_GAZETTEER_OR_HONORIFIC,
    CTX_PROMOTE_PROPER_IN_CONTEXT,
    CTX_SENT_TITLE_NOISY,
)
from zeyrek.normalization.types import (
    SRC_DEASCIIFIER,
    SRC_ELONGATION,
    SRC_FORMAL_MORPH,
    SRC_IDENTITY,
    SRC_INFORMAL_EXACT,
    SRC_INFORMAL_MORPH,
    SRC_OOV_APOSTROPHE,
    SRC_PARALLEL_1TO1,
    SRC_PARALLEL_SPLIT,
    SRC_SHORTHAND,
    SRC_SUFFIX_RULE,
    ArcFields,
    CasingShape,
    SentenceLattice,
    SpanArc,
    SpanToken,
    clamp_lm,
    has_upper_turkish_diacritics,
    is_all_digits,
    is_digit,
    is_letter,
    is_personal_initial,
    is_upper,
    span_tokenize,
    to_ascii,
    tr_lower,
)
from zeyrek.spelling import _to_ascii
from zeyrek.tokenization import TokenType

if TYPE_CHECKING:
    from zeyrek.normalization.knowledge import Knowledge, RewriteEntry
    from zeyrek.normalization.morph import MorphSupport
    from zeyrek.normalization.spell import StemEndingSpellChecker

_MAX_ARCS_PER_START = 14
_NEXT_STATE_EXISTENTIAL = 10
_NEXT_STATE_CLAUSE_END = 11

_XIAOMI_MI_PRODUCT_TAILS = ("band", "box", "note", "mix", "stick", "pad", "tv")

_GIVEN_NAME_HOMOGRAPHS = (
    "ümit", "metin", "lale", "çağrı", "zafer", "savaş", "barış", "deniz", "umut",
    "zeki", "mimar", "sultan", "kemal", "yaşar",
)  # fmt: skip

_GAZETTEER_TITLE_HEAD_PREFIXES = (
    "sokak", "sokağı", "cadde", "caddesi", "bulvar", "bulvarı", "mahalle",
    "mahallesi", "üniversite", "üniversitesi", "okulu", "lisesi", "ilkokulu",
    "ortaokulu", "klinik", "kliniği", "hastanesi", "kompleksi", "şampiyonası",
    "barajı", "köprü", "köprüsü", "dağı", "gölü", "nehri", "adaları", "ceza",
    "içmesi",
)  # fmt: skip

_HOLIDAY_MODIFIERS = (
    "sevgililer", "anneler", "babalar", "öğretmenler", "kadınlar", "cumhuriyet",
    "zafer", "gençlik",
)  # fmt: skip

_DOTTED_GAZETTEER_OR_HONORIFIC = (
    "mah.", "cad.", "sok.", "apt.", "malz.", "san.", "tic.", "ltd.", "şti.", "bey",
    "hanım",
)  # fmt: skip

_HARD_END_PUNCT = (".", "!", "?", "..", "...", "…")
_SOFT_BOUNDARY_PUNCT = (":", ";", "-", "–", "—")

_VALID_SINGLE_WORD_MASK = (
    SRC_DEASCIIFIER
    | SRC_FORMAL_MORPH
    | SRC_INFORMAL_MORPH
    | SRC_INFORMAL_EXACT
    | SRC_OOV_APOSTROPHE
    | SRC_SUFFIX_RULE
    | SRC_ELONGATION
    | SRC_SHORTHAND
)

_NON_SENT_END_ABBREVS = frozenset((
    "vs", "vb", "mah", "cad", "sok", "sk", "apt", "no", "blv", "dr", "prof", "doç",
    "doc", "op", "uzm", "av", "arb", "hz", "bkz", "bknz", "yy", "kr", "tl", "dk",
    "sn", "st", "gr", "kg", "cm", "mm", "km", "lt", "ltd", "şti", "sti", "inc",
    "co", "mr", "mrs", "ms", "inş", "ins", "ör", "örn", "yak", "ort", "maks",
    "min", "tel", "faks", "fax", "cep", "www", "http", "https", "alb", "yb", "gn",
    "yd", "yrd", "ogr", "öğr", "gör", "gor", "arş", "ars", "vet", "ecz", "dt",
    "mim", "müh", "muh",
))  # fmt: skip

_DOMAIN_OR_FILE_EXTS = frozenset((
    "com", "net", "org", "tr", "gov", "edu", "io", "co", "uk", "de", "ru", "nl",
    "fr", "it", "info", "biz", "php", "html", "htm", "asp", "aspx", "jsp", "js",
    "css", "pdf", "jpg", "jpeg", "png", "gif", "mp3", "mp4", "exe", "zip", "rar",
    "txt",
))  # fmt: skip

_QUOTED_DETACHED_SUFFIXES = frozenset((
    "ler", "lar", "da", "de", "ta", "te", "dan", "den", "tan", "ten", "nin", "nın",
    "nun", "nün", "in", "ın", "un", "ün", "ye", "ya", "yi", "yı", "yu", "yü", "le",
    "la", "li", "lı", "lu", "lü",
))  # fmt: skip

_F32_0_12 = f32(0.12)
_F32_0_15 = f32(0.15)
_F32_0_20 = f32(0.20)
_F32_0_25 = f32(0.25)
_F32_0_30 = f32(0.30)
_F32_0_85 = f32(0.85)
_F32_0_90 = f32(0.90)


def _clamp(v: float, lo: float, hi: float) -> float:
    """`v` limited to [`lo`, `hi`]. A NaN stays NaN, as with Rust's `f32::clamp`."""
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


class _SentenceProfile:
    """What the sentence as a whole is like."""

    __slots__ = (
        "deasciified",
        "has_question_mark",
        "overt_subject_person",
        "sentence_all_caps",
        "sentence_ascii_ratio",
        "sentence_title_noisy",
        "starts_cap",
        "strict_known",
    )

    def __init__(
        self,
        strict_known: list[bool],
        sentence_all_caps: bool,
        sentence_title_noisy: bool,
        starts_cap: bool,
        sentence_ascii_ratio: float,
        overt_subject_person: int,
        has_question_mark: bool,
        deasciified: list[str | None] | None,
    ):
        self.strict_known = strict_known
        self.sentence_all_caps = sentence_all_caps
        self.sentence_title_noisy = sentence_title_noisy
        self.starts_cap = starts_cap
        self.sentence_ascii_ratio = sentence_ascii_ratio
        self.overt_subject_person = overt_subject_person
        self.has_question_mark = has_question_mark
        # The deasciified lowercase word of each token, where the deasciifier changed
        # it or it's a known word.
        self.deasciified = deasciified


@dataclass(slots=True)
class CandidateDraft:
    """A candidate for a token, before it becomes an arc."""

    norm_surface: str
    norm_lower: str
    sources: int
    parallel_prob: float
    parallel_log_count: float
    suffix_precision: float
    edit_cost: float
    diacritic_diffs: int

    def first_word_lower(self) -> str:
        return self.norm_lower.split(" ", 1)[0]

    def last_word_lower(self) -> str:
        return self.norm_lower.rsplit(" ", 1)[-1]


class SlotDraftBuilder:
    """The candidates of one token, in the order they were added. A candidate with
    the spelling of an earlier one is merged into it."""

    def __init__(
        self,
        tok: SpanToken,
        cap_here: bool,
        sentence_all_caps: bool,
        knowledge: Knowledge,
        morph: MorphSupport,
    ):
        self.tok = tok
        self.cap_here = cap_here
        self.sentence_all_caps = sentence_all_caps
        self._knowledge = knowledge
        self._morph = morph
        self._drafts: list[CandidateDraft] = []

    def truecase(self, norm_lower: str) -> str:
        return self._knowledge.truecase(
            norm_lower,
            self.tok.shape,
            self.tok.surface,
            self.cap_here,
            self.sentence_all_caps,
            self._morph,
            0,
        )

    def add(
        self,
        norm_surface: str,
        norm_lower: str,
        sources: int,
        parallel_prob: float,
        parallel_log_count: float,
        suffix_precision: float,
        edit_cost: float,
        diacritic_diffs: int,
    ) -> None:
        """Adds a candidate, unless it has a vulgar word that the token doesn't have."""
        if (
            sources & SRC_IDENTITY == 0
            and norm_lower != self.tok.lower
            and self._morph.contains_vulgar_word(norm_lower)
        ):
            return
        _put_or_merge(
            self._drafts,
            CandidateDraft(
                norm_surface,
                norm_lower,
                sources,
                parallel_prob,
                parallel_log_count,
                suffix_precision,
                edit_cost,
                diacritic_diffs,
            ),
        )

    def add_rule(
        self,
        norm_surface: str,
        norm_lower: str,
        sources: int,
        suffix_precision: float,
        edit_cost: float,
        diacritic_diffs: int,
    ) -> None:
        self.add(
            norm_surface,
            norm_lower,
            sources,
            0.0,
            0.0,
            suffix_precision,
            edit_cost,
            diacritic_diffs,
        )

    def add_truecased(
        self,
        norm_lower: str,
        sources: int,
        suffix_precision: float,
        edit_cost: float,
        diacritic_diffs: int,
    ) -> None:
        surface = self.truecase(norm_lower)
        self.add(
            surface,
            norm_lower,
            sources,
            0.0,
            0.0,
            suffix_precision,
            edit_cost,
            diacritic_diffs,
        )

    def add_truecased_auto_cost(
        self, norm_lower: str, sources: int, suffix_precision: float
    ) -> None:
        low = self.tok.lower
        edit_cost = weighted_edit_cost(low, norm_lower)
        diffs = count_diacritic_diffs(low, norm_lower)
        self.add_truecased(norm_lower, sources, suffix_precision, edit_cost, diffs)

    def has_low_cost_morph_draft(self) -> bool:
        mask = SRC_DEASCIIFIER | SRC_FORMAL_MORPH | SRC_INFORMAL_EXACT
        return any(
            d.sources & mask != 0 and d.edit_cost <= _F32_0_30 for d in self._drafts
        )

    def has_valid_single_word_draft(self) -> bool:
        return any(
            " " not in d.norm_lower and d.sources & _VALID_SINGLE_WORD_MASK != 0
            for d in self._drafts
        )

    def _apply_contextual_truecasing(self, context: int) -> None:
        """Respells each candidate that has the spelling truecasing gives it without
        context with the spelling it gives it in the token's context."""
        drafts: list[CandidateDraft] = []
        for d in self._drafts:

            def truecase(context: int, d: CandidateDraft = d) -> str:
                return self._knowledge.truecase(
                    d.norm_lower,
                    self.tok.shape,
                    self.tok.surface,
                    self.cap_here,
                    self.sentence_all_caps,
                    self._morph,
                    context,
                )

            if d.norm_surface == truecase(0):
                d.norm_surface = truecase(context)
            _put_or_merge(drafts, d)
        self._drafts = drafts

    def values(self) -> list[CandidateDraft]:
        return self._drafts


def _put_or_merge(drafts: list[CandidateDraft], draft: CandidateDraft) -> None:
    for existing in drafts:
        if existing.norm_surface == draft.norm_surface:
            existing.sources |= draft.sources
            existing.parallel_prob = max(existing.parallel_prob, draft.parallel_prob)
            existing.parallel_log_count = max(
                existing.parallel_log_count, draft.parallel_log_count
            )
            existing.suffix_precision = max(
                existing.suffix_precision, draft.suffix_precision
            )
            existing.edit_cost = min(existing.edit_cost, draft.edit_cost)
            return
    drafts.append(draft)


@dataclass
class SpanLmComparison:
    """The language model scores of an arc and of the raw tokens it spans, from the
    word before it to the next word: the bigram model's, the trigram model's, and
    the trigram model's for the arc's first word and for the next word after the
    arc."""

    cand_smooth: float
    raw_smooth: float
    cand_clean3: float
    raw_clean3: float
    clean_fwd3: float
    clean_right3: float


class Generator:
    """Builds the lattices.

    `tokenizer` is the `zeyrek.tokenization` module (anything with its
    `tokenize(text, keep_spaces)`), `deasciifier` a
    `zeyrek.lattice_deasciifier.LatticeDeasciifier` and `lm` the bigram model of
    `zeyrek.spelling`.
    """

    def __init__(
        self,
        knowledge: Knowledge,
        morph: MorphSupport,
        tokenizer,
        deasciifier,
        spell_checker: StemEndingSpellChecker,
        lm,
    ):
        self.knowledge = knowledge
        self.morph = morph
        self.tokenizer = tokenizer
        self._deasciifier = deasciifier
        self.spell_checker = spell_checker
        self._lm = lm
        self._rewriter = _rewrite.Rewriter()
        self._shorthand = _shorthand.ShorthandExpander(knowledge, morph)
        self._split_merger = _split_merge.SplitMerger()

    def build_lattice(self, raw_sentence: str) -> SentenceLattice:
        tokens = span_tokenize(self.tokenizer, raw_sentence)
        n = len(tokens)
        outgoing: list[list[SpanArc]] = [[] for _ in range(n)]
        if n == 0:
            return SentenceLattice(
                tokens=tokens,
                outgoing=outgoing,
                sentence_ascii_ratio=0.0,
                overt_subject_person=0,
                sentence_all_caps=False,
                has_question_mark=False,
            )
        profile = self._analyze_sentence(raw_sentence, tokens)
        cap_start_at = _sentence_starts(
            tokens,
            profile.starts_cap,
            profile.sentence_all_caps,
            profile.sentence_title_noisy,
        )
        casing_contexts = self._token_casing_contexts(
            tokens, profile.sentence_all_caps, profile.sentence_title_noisy
        )
        for i in range(n):
            tok = tokens[i]
            cap_here = cap_start_at[i]
            context = casing_contexts[i]
            arcs = outgoing[i]
            if tok.is_immutable():
                tag = _morph.encode_morph_tag("Punc", None)
                arcs.append(
                    SpanArc.plain(i, i + 1, tok.surface, tok.lower, SRC_IDENTITY, tag)
                )
            else:
                entry = self.knowledge.parallel_1_to_n.get(tok.lower)
                slot = self._populate_slot(tokens, i, profile, cap_here, context, entry)
                self._emit_pruned_slot_arcs(tokens, i, slot, entry, arcs)
            before = len(arcs)
            self._split_merger.add_multi_token_merges(
                self,
                tokens,
                i,
                cap_here,
                profile.sentence_all_caps,
                context,
                arcs,
            )
            k = before
            while k < len(arcs):
                if self.morph.contains_vulgar_word(arcs[k].norm_lower):
                    del arcs[k]
                else:
                    k += 1
        return SentenceLattice(
            tokens=tokens,
            outgoing=outgoing,
            sentence_ascii_ratio=profile.sentence_ascii_ratio,
            overt_subject_person=profile.overt_subject_person,
            sentence_all_caps=profile.sentence_all_caps,
            has_question_mark=profile.has_question_mark,
        )

    def _analyze_sentence(
        self, raw_sentence: str, tokens: list[SpanToken]
    ) -> _SentenceProfile:
        n = len(tokens)
        alpha_words = all_upper_words = title_case_words = 0
        ascii_candidate_words = pure_ascii_words = 0
        explicit_diacritic_words = oov_ascii_words = 0
        first_alpha_cap = None
        has_question_mark = False
        overt_subject_person = 0
        strict_known = [False] * n
        for i, t in enumerate(tokens):
            if t.kind == TokenType.Punctuation and "?" in t.surface:
                has_question_mark = True
            if t.is_immutable():
                continue
            if t.shape != CasingShape.NON_ALPHA:
                alpha_words += 1
                if t.shape == CasingShape.UPPER:
                    all_upper_words += 1
                elif t.shape == CasingShape.TITLE:
                    title_case_words += 1
                if first_alpha_cap is None:
                    first_alpha_cap = bool(t.surface) and is_upper(t.surface[0])
            regular = self.morph.has_regular_strict_analysis(t.lower)
            strict_known[i] = regular
            explicit = has_explicit_turkish_diacritics(t.lower)
            if explicit:
                explicit_diacritic_words += 1
            upper_ambiguous_i = t.has_upper_ascii_ambiguous_i()
            if has_ascii_ambiguous_chars(t.lower) or upper_ambiguous_i:
                ascii_candidate_words += 1
                if upper_ambiguous_i or not explicit:
                    pure_ascii_words += 1
                if not regular or self._is_pure_ascii_vulgar(t.lower):
                    oov_ascii_words += 1
            if overt_subject_person == 0:
                overt_subject_person = {"ben": 1, "sen": 2, "biz": 4, "siz": 5}.get(
                    t.lower, 0
                )
        sentence_all_caps = alpha_words >= 3 and all_upper_words * 10 >= alpha_words * 8
        sentence_title_noisy = (
            not sentence_all_caps
            and alpha_words >= 4
            and title_case_words * 100 >= alpha_words * 45
        )
        starts_cap = sentence_all_caps or first_alpha_cap is True
        if ascii_candidate_words > 0:
            sentence_ascii_ratio = f32(pure_ascii_words / ascii_candidate_words)
        else:
            sentence_ascii_ratio = 0.0
        run_deasciifier = ascii_candidate_words > 0 and (
            oov_ascii_words > 0
            or explicit_diacritic_words == 0
            or (pure_ascii_words >= 2 and pure_ascii_words * 2 >= alpha_words)
        )
        if run_deasciifier:
            deasciified = self._deasciify_sentence_tokens(
                raw_sentence, tokens, sentence_all_caps, pure_ascii_words > 0
            )
        else:
            deasciified = None
        return _SentenceProfile(
            strict_known,
            sentence_all_caps,
            sentence_title_noisy,
            starts_cap,
            sentence_ascii_ratio,
            overt_subject_person,
            has_question_mark,
            deasciified,
        )

    def _deasciify_sentence_tokens(
        self,
        raw_sentence: str,
        tokens: list[SpanToken],
        sentence_all_caps: bool,
        has_pure_ascii_words: bool,
    ) -> list[str | None] | None:
        lowered_all_caps = (
            sentence_all_caps
            and has_pure_ascii_words
            and not has_upper_turkish_diacritics(raw_sentence)
        )
        if lowered_all_caps:
            text = tr_lower(raw_sentence).replace("ı", "i")
        else:
            text = raw_sentence
        output = self._deasciifier.deasciify_known_words(text, CircumflexMode.NONE)
        if output == text:
            return None
        out_tokens = span_tokenize(self.tokenizer, output)
        if lowered_all_caps:
            in_tokens = span_tokenize(self.tokenizer, text)
        else:
            in_tokens = tokens
        if len(out_tokens) != len(tokens) or len(in_tokens) != len(tokens):
            return None
        return [
            d.lower
            if d.lower != t.lower or self.morph.has_regular_strict_analysis(d.lower)
            else None
            for d, t in zip(out_tokens, in_tokens, strict=True)
        ]

    def _populate_slot(
        self,
        tokens: list[SpanToken],
        i: int,
        profile: _SentenceProfile,
        cap_here: bool,
        context: int,
        entry: RewriteEntry | None,
    ) -> SlotDraftBuilder:
        tok = tokens[i]
        strict_known = profile.strict_known[i]
        slot = SlotDraftBuilder(
            tok, cap_here, profile.sentence_all_caps, self.knowledge, self.morph
        )
        expected_q = self._immediate_prev_question_vowel(
            tokens, profile.deasciified, i, profile.sentence_all_caps
        )
        keep_prob = 0.0 if entry is None else entry.keep_prob()
        keep_log_count = 0.0 if entry is None else f32(math.log1p(entry.keep))
        deasciified = None if profile.deasciified is None else profile.deasciified[i]
        if (
            deasciified is None
            or deasciified == tok.lower
            or not self._is_pure_ascii_vulgar(tok.lower)
        ):
            self._add_identity(
                slot,
                strict_known,
                context,
                entry,
                expected_q,
                keep_prob,
                keep_log_count,
            )
        self._add_parallel_rewrites(slot, tokens, i, profile, cap_here, entry)
        if not tok.is_random_laugh():
            self._add_deasciifier_and_morph(
                slot,
                strict_known,
                profile,
                cap_here,
                i,
                expected_q,
                keep_prob,
                keep_log_count,
            )
            if not strict_known:
                self._rewriter.add_suffix_and_haplology_candidates(self, slot)
            if (
                not strict_known
                and not tok.contains_digit()
                and not (
                    tok.shape == CasingShape.UPPER and not profile.sentence_all_caps
                )
            ):
                self._shorthand.add_candidates(self, slot)
            self._rewriter.add_proper_acronym_and_numeral_candidates(self, slot)
            if has_repeated_letters(tok.lower):
                self._rewriter.add_elongation_candidates(
                    self, slot, expected_q, strict_known
                )
            self._split_merger.add_ambiguity_preserving_splits(self, slot, strict_known)
            if self._should_run_spell_checker(
                slot, strict_known, profile.sentence_all_caps, entry
            ):
                protect_mid_title = (
                    not profile.sentence_all_caps
                    and not profile.sentence_title_noisy
                    and not cap_here
                    and tok.shape == CasingShape.TITLE
                )
                self._rewriter.add_guarded_spell_candidates(
                    self, slot, protect_mid_title
                )
        if not slot.values():
            self._add_identity(
                slot,
                strict_known,
                context,
                entry,
                expected_q,
                keep_prob,
                keep_log_count,
            )
        if context != 0:
            slot._apply_contextual_truecasing(context)
        return slot

    def _is_pure_ascii_vulgar(self, word: str) -> bool:
        return not has_explicit_turkish_diacritics(word) and self.morph.is_vulgar_only(
            word
        )

    def _add_identity(
        self,
        slot: SlotDraftBuilder,
        strict_known: bool,
        context: int,
        entry: RewriteEntry | None,
        expected_q: str | None,
        keep_prob: float,
        keep_log_count: float,
    ) -> None:
        tok = slot.tok
        low = tok.lower
        disharmonic = (
            expected_q is not None
            and is_standalone_question_clitic(low)
            and len(low) >= 2
            and low[1] != expected_q
            and _is_same_rounding_question_vowel(low[1], expected_q)
        )
        if disharmonic:
            prob, log_count = min(keep_prob, _F32_0_12), min(keep_log_count, 1.0)
        else:
            prob, log_count = keep_prob, keep_log_count
        surface = self.knowledge.truecase(
            low,
            tok.shape,
            tok.surface,
            slot.cap_here,
            slot.sentence_all_caps,
            self.morph,
            context,
        )
        sources = SRC_IDENTITY
        if strict_known:
            sources |= SRC_FORMAL_MORPH
        if entry is not None and entry.keep > 0:
            sources |= SRC_PARALLEL_1TO1
        slot.add(surface, low, sources, prob, log_count, 0.0, 0.0, 0)

    def _add_parallel_rewrites(
        self,
        slot: SlotDraftBuilder,
        tokens: list[SpanToken],
        i: int,
        profile: _SentenceProfile,
        cap_here: bool,
        entry: RewriteEntry | None,
    ) -> None:
        if entry is None:
            return
        tok = tokens[i]
        protect_upper_acronym = (
            tok.shape == CasingShape.UPPER
            and not profile.sentence_all_caps
            and (
                self.knowledge.is_known_acronym_stem(tok.lower)
                or self.morph.is_known_strict_abbreviation(tok.lower)
            )
        )
        protect_mid_title = (
            not profile.sentence_all_caps
            and not profile.sentence_title_noisy
            and not cap_here
            and tok.shape == CasingShape.TITLE
            and i > 0
            and tokens[i - 1].shape == CasingShape.TITLE
        )
        for target in entry.targets:
            nl = target.norm_lower
            if nl == tok.lower:
                continue
            if (
                protect_upper_acronym or protect_mid_title
            ) and not _morph.equals_ignore_diacritics(tok.lower, nl):
                continue
            source = SRC_PARALLEL_SPLIT if " " in nl else SRC_PARALLEL_1TO1
            surface = slot.truecase(nl)
            slot.add(
                surface,
                nl,
                source,
                entry.prob_of(nl),
                f32(math.log1p(target.count)),
                0.0,
                weighted_edit_cost(tok.lower, nl),
                count_diacritic_diffs(tok.lower, nl),
            )

    def _add_deasciifier_and_morph(
        self,
        slot: SlotDraftBuilder,
        strict_known: bool,
        profile: _SentenceProfile,
        cap_here: bool,
        i: int,
        expected_q: str | None,
        keep_prob: float,
        keep_log_count: float,
    ) -> None:
        tok = slot.tok
        d = None if profile.deasciified is None else profile.deasciified[i]
        if (
            d is not None
            and d != tok.lower
            and not _morph.strips_explicit_diacritic(tok.lower, d)
        ):
            diffs = count_diacritic_diffs(tok.lower, d)
            slot.add_truecased(d, SRC_DEASCIIFIER, 0.0, f32(diffs * _F32_0_12), diffs)
        short_ambiguous_ascii = (
            len(tok.lower) <= 6
            and not has_explicit_turkish_diacritics(tok.lower)
            and has_ascii_ambiguous_chars(tok.lower)
        )
        if (
            not strict_known
            or tok.has_upper_ascii_ambiguous_i()
            or short_ambiguous_ascii
        ):
            self._add_morphological_realizations(slot)
        mid_sentence_title = (
            not profile.sentence_all_caps
            and not cap_here
            and tok.shape == CasingShape.TITLE
        )
        if not mid_sentence_title:
            self._rewriter.add_question_clitic_diacritic_twins(
                self,
                slot,
                tok.lower,
                expected_q,
                keep_prob,
                keep_log_count,
                False,
            )

    def _should_run_spell_checker(
        self,
        slot: SlotDraftBuilder,
        strict_known: bool,
        sentence_all_caps: bool,
        entry: RewriteEntry | None,
    ) -> bool:
        tok = slot.tok
        low = tok.lower
        n = len(low)
        if (
            strict_known
            or tok.contains_digit()
            or not 3 <= n <= 18
            or (entry is not None and entry.total >= 8)
            or self.knowledge.is_known_acronym_stem(low)
            or any(c in "wxq" for c in low)
            or slot.has_low_cost_morph_draft()
        ):
            return False
        if not sentence_all_caps and tok.shape == CasingShape.UPPER:
            return False
        if self.morph.is_strict_proper_or_abbr_only(low) and (
            tok.shape != CasingShape.LOWER
            or self.knowledge.clean_lm.unigram_count(low) >= 10
        ):
            return False
        return not self._is_clean_loanword(low, entry)

    def _is_clean_loanword(self, low: str, entry: RewriteEntry | None) -> bool:
        if entry is not None and entry.keep < entry.total:
            return False
        count = self.knowledge.clean_lm.unigram_count(low)
        n = len(low)
        if n <= 4 and count >= 12:
            return True
        return n <= 6 and not has_explicit_turkish_diacritics(low) and count >= 35

    def _emit_pruned_slot_arcs(
        self,
        tokens: list[SpanToken],
        i: int,
        slot: SlotDraftBuilder,
        entry: RewriteEntry | None,
        arcs: list[SpanArc],
    ) -> None:
        tok = tokens[i]
        raw_total = 0 if entry is None else entry.total
        raw_neg_cue = self.morph.has_raw_negative_verb_cue(tok.lower)
        next_lex = next_lexical_word(tokens, i + 1)
        next_state = self._next_syntactic_state(tokens, i + 1, next_lex)
        count = 0
        for d in slot.values():
            if count >= _MAX_ARCS_PER_START and d.sources & SRC_IDENTITY == 0:
                continue
            arc = self._materialize_arc(i, i + 1, tok, next_lex, d)
            arc.raw_parallel_total = raw_total
            arc.raw_neg_verb_cue = raw_neg_cue
            arc.next_lex_state = next_state
            arcs.append(arc)
            count += 1

    def _add_morphological_realizations(self, slot: SlotDraftBuilder) -> None:
        low = slot.tok.lower
        if len(low) < 2 or slot.tok.contains_digit():
            return
        for item in self.morph.morph_realizations(low):
            if item.fixed_proper_surface is not None:
                surface = item.fixed_proper_surface
            else:
                surface = slot.truecase(item.norm_lower)
            slot.add_rule(
                surface,
                item.norm_lower,
                item.sources,
                item.suffix_precision,
                item.edit_cost,
                item.diacritic_diffs,
            )

    def _materialize_arc(
        self,
        start: int,
        end: int,
        raw: SpanToken,
        next_lex: str | None,
        d: CandidateDraft,
    ) -> SpanArc:
        first = d.first_word_lower()
        last = d.last_word_lower()
        ms_last = self.morph.summarize(last)
        ms_first = ms_last if first == last else self.morph.summarize(first)
        internal_lm = self.internal_lm(d.norm_lower) if " " in d.norm_lower else 0.0
        arc = SpanArc.new(
            ArcFields(
                start=start,
                end=end,
                norm_surface=d.norm_surface,
                norm_lower=d.norm_lower,
                sources=d.sources,
                first_word_morph_tag=ms_first.coarse_tag,
                coarse_morph_tag=ms_last.coarse_tag,
                head_syntax_class=ms_first.syntax_class,
                verb_person=ms_last.verb_person,
                is_regular_morph=ms_last.is_regular and ms_first.is_regular,
                is_proper_or_abbr=ms_last.is_proper_or_abbr
                or d.norm_surface.find("'") > 0,
                parallel_prob=d.parallel_prob,
                parallel_log_count=d.parallel_log_count,
                suffix_precision=d.suffix_precision,
                edit_cost=d.edit_cost,
                diacritic_diffs=d.diacritic_diffs,
                case_changed=d.norm_surface != raw.surface
                and d.norm_lower == raw.lower,
                apostrophe_added="'" not in raw.surface and "'" in d.norm_surface,
                apostrophe_removed="'" in raw.surface and "'" not in d.norm_surface,
                strips_explicit_diacritic=_morph.strips_explicit_diacritic(
                    raw.lower, d.norm_lower
                ),
                char_phonotactic_score=self.knowledge.char_phonotactics.score_word(
                    last
                ),
                internal_lm_bonus=internal_lm,
            )
        )
        arc.verb_polarity = ms_last.verb_polarity
        lm = self.knowledge.clean_lm
        arc.raw_clean_count = lm.unigram_count(raw.lower)
        arc.raw_char_phono = self.knowledge.char_phonotactics.score_word(raw.lower)
        if d.norm_lower != raw.lower:
            unigram_diff = f32(
                lm.unigram_log_prob(last) - lm.unigram_log_prob(raw.lower)
            )
            if next_lex is not None:
                bigram_diff = f32(
                    lm.bigram_log_prob(last, next_lex)
                    - lm.bigram_log_prob(raw.lower, next_lex)
                )
            else:
                bigram_diff = 0.0
            arc.unary_clean_gain = f32(unigram_diff + bigram_diff)
        return arc

    def build_direct_arc(
        self,
        start: int,
        end: int,
        norm_surface: str,
        norm_lower: str,
        sources: int,
        parallel_prob: float,
        parallel_log_count: float,
        suffix_precision: float,
        edit_cost: float,
        diacritic_diffs: int,
    ) -> SpanArc:
        """An arc for a candidate that spans several tokens or splits one."""
        first = norm_lower.split(" ", 1)[0]
        last = norm_lower.rsplit(" ", 1)[-1]
        ms_last = self.morph.summarize(last)
        ms_first = ms_last if first == last else self.morph.summarize(first)
        internal_lm = self.internal_lm(norm_lower) if " " in norm_lower else 0.0
        arc = SpanArc.new(
            ArcFields(
                start=start,
                end=end,
                norm_surface=norm_surface,
                norm_lower=norm_lower,
                sources=sources,
                first_word_morph_tag=ms_first.coarse_tag,
                coarse_morph_tag=ms_last.coarse_tag,
                head_syntax_class=ms_first.syntax_class,
                verb_person=ms_last.verb_person,
                is_regular_morph=ms_last.is_regular and ms_first.is_regular,
                is_proper_or_abbr=ms_last.is_proper_or_abbr
                or norm_surface.find("'") > 0,
                parallel_prob=parallel_prob,
                parallel_log_count=parallel_log_count,
                suffix_precision=suffix_precision,
                edit_cost=edit_cost,
                diacritic_diffs=diacritic_diffs,
                case_changed=False,
                apostrophe_added="'" in norm_surface,
                apostrophe_removed=False,
                strips_explicit_diacritic=False,
                char_phonotactic_score=self.knowledge.char_phonotactics.score_word(
                    last
                ),
                internal_lm_bonus=internal_lm,
            )
        )
        arc.verb_polarity = ms_last.verb_polarity
        return arc

    def _next_syntactic_state(
        self, tokens: list[SpanToken], next: int, next_lex: str | None
    ) -> int:
        if next >= len(tokens):
            return _NEXT_STATE_CLAUSE_END
        nt = tokens[next]
        if nt.kind in (TokenType.Emoticon, TokenType.Emoji):
            return _NEXT_STATE_CLAUSE_END
        if nt.kind == TokenType.Punctuation and (
            is_sentence_boundary_punct(nt) or nt.surface == ";" or nt.surface == ":"
        ):
            return _NEXT_STATE_CLAUSE_END
        if next_lex is None:
            return _NEXT_STATE_CLAUSE_END
        if (
            next_lex == "var"
            or next_lex == "yok"
            or next_lex.startswith(("vardı", "yoktu", "mevcut"))
        ):
            return _NEXT_STATE_EXISTENTIAL
        return self.morph.summarize(next_lex).verb_person

    def span_lm_comparison(
        self,
        lattice: SentenceLattice,
        prev2: str | None,
        prev: str | None,
        arc: SpanArc,
    ) -> SpanLmComparison:
        """The language model scores of an arc and of its raw tokens, after the
        words `prev2` and `prev`, up to the next word after the arc."""
        tokens = lattice.tokens
        next_lex = next_lexical_word(tokens, arc.end)
        lm = self.knowledge.clean_lm
        raw_smooth = raw_clean3 = 0.0
        r_prev2, r_prev1 = prev2, prev
        for rt in tokens[arc.start : arc.end]:
            if rt.is_immutable():
                if is_sentence_boundary_punct(rt):
                    r_prev2 = None
                    r_prev1 = None
                continue
            rw = rt.lower
            raw_smooth = f32(raw_smooth + clamp_lm(self.lm_bigram(r_prev1, rw)))
            raw_clean3 = f32(raw_clean3 + lm.trigram_log_prob(r_prev2, r_prev1, rw))
            r_prev2 = r_prev1
            r_prev1 = rw
        raw_smooth = f32(raw_smooth + clamp_lm(self.lm_bigram(r_prev1, next_lex)))
        raw_clean3 = f32(raw_clean3 + lm.trigram_log_prob(r_prev2, r_prev1, next_lex))

        cand_smooth = cand_clean3 = 0.0
        c_prev2, c_prev1 = prev2, prev
        clean_fwd3 = lm.trigram_log_prob(c_prev2, c_prev1, arc.first_word_lower)
        if arc.word_count == 1:
            cw = arc.first_word_lower
            cand_smooth = f32(cand_smooth + clamp_lm(self.lm_bigram(c_prev1, cw)))
            cand_clean3 = f32(cand_clean3 + clean_fwd3)
            c_prev2 = c_prev1
            c_prev1 = cw
        else:
            for cw in arc.norm_lower.split(" "):
                if not cw:
                    continue
                cand_smooth = f32(cand_smooth + clamp_lm(self.lm_bigram(c_prev1, cw)))
                cand_clean3 = f32(
                    cand_clean3 + lm.trigram_log_prob(c_prev2, c_prev1, cw)
                )
                c_prev2 = c_prev1
                c_prev1 = cw
        clean_right3 = lm.trigram_log_prob(c_prev2, c_prev1, next_lex)
        cand_smooth = f32(cand_smooth + clamp_lm(self.lm_bigram(c_prev1, next_lex)))
        cand_clean3 = f32(cand_clean3 + clean_right3)
        return SpanLmComparison(
            cand_smooth,
            raw_smooth,
            cand_clean3,
            raw_clean3,
            clean_fwd3,
            clean_right3,
        )

    def clitic_transparency_llr(self, lattice: SentenceLattice, arc: SpanArc) -> float:
        """How much more likely the next word is after the head of a split clitic, or
        after a word merged with its "de" or "den", than after the raw token."""
        lm = self.knowledge.clean_lm
        tokens = lattice.tokens
        next_lex = next_lexical_word(tokens, arc.end)
        if arc.end == arc.start + 1 and arc.word_count == 2:
            lw = arc.last_word_lower
            if lw == "de" or lw == "da" or lw in _split_merge.QUESTION_TAILS:
                raw = tokens[arc.start].lower
                skip = lm.bigram_log_prob(arc.first_word_lower, next_lex)
                closed = lm.bigram_log_prob(raw, next_lex)
                return _clamp(f32(skip - closed), -12.0, 12.0)
            return 0.0
        if (
            arc.end == arc.start + 2
            and arc.word_count == 1
            and arc.start + 1 < len(tokens)
        ):
            t2 = tokens[arc.start + 1].lower
            if t2 in _split_merge.LOC_OR_ABL_PARTICLES:
                t1 = tokens[arc.start].lower
                merged = lm.bigram_log_prob(arc.last_word_lower, next_lex)
                skip = lm.bigram_log_prob(t1, next_lex)
                return _clamp(f32(merged - skip), -12.0, 12.0)
        return 0.0

    def question_clitic_harmony(
        self, lattice: SentenceLattice, prev1: str | None, arc: SpanArc
    ) -> float:
        """1 when a question clitic's vowel harmonizes with the word before it, -1
        when it doesn't, 0 when that can't be told."""
        lw = arc.last_word_lower
        if (
            arc.end == arc.start + 1
            and arc.word_count == 2
            and lw in _split_merge.QUESTION_TAILS
            and len(lw) >= 2
        ):
            v = self.morph.expected_question_vowel(arc.first_word_lower)
            if v is None:
                return 0.0
            return 1.0 if lw[1] == v else -1.0
        if prev1 is None:
            return 0.0
        if (
            arc.end != arc.start + 1
            or arc.word_count != 1
            or arc.start == 0
            or arc.norm_lower not in _split_merge.QUESTION_TAILS
        ):
            return 0.0
        tokens = lattice.tokens
        all_caps = lattice.sentence_all_caps
        cur = tokens[arc.start]
        if (
            cur.shape == CasingShape.TITLE and not all_caps
        ) or _is_xiaomi_mi_product_context(tokens, arc.start, arc.end):
            return 0.0
        prev = tokens[arc.start - 1]
        if (
            prev.is_immutable()
            or (prev.shape == CasingShape.UPPER and not all_caps)
            or (prev.contains_digit() and "'" not in prev1)
        ):
            return 0.0
        v = self.morph.expected_question_vowel(prev1)
        if v is not None and len(arc.norm_lower) >= 2:
            return 1.0 if arc.norm_lower[1] == v else -1.0
        return 0.0

    def lm_bigram(self, prev: str | None, cur: str | None) -> float:
        """The natural log probability of a word after another by Zemberek's bigram
        model. `None` is the start or the end of the sentence."""
        return self._lm.natural_log_probability(prev, cur)

    def lm_vocab_contains(self, word: str) -> bool:
        """Whether Zemberek's bigram model has the word, exactly as it's written."""
        return self._lm.contains_word(word)

    def internal_lm(self, multi_word: str) -> float:
        s = 0.0
        for a, b in pairwise(multi_word.split(" ")):
            s = f32(s + self.lm_bigram(a, b))
        return s

    def _immediate_prev_question_vowel(
        self,
        tokens: list[SpanToken],
        deasciified: list[str | None] | None,
        idx: int,
        sentence_all_caps: bool,
    ) -> str | None:
        if idx == 0:
            return None
        cur = tokens[idx]
        if (
            not sentence_all_caps and cur.shape == CasingShape.TITLE
        ) or _is_xiaomi_mi_product_context(tokens, idx, idx + 1):
            return None
        prev = tokens[idx - 1]
        if prev.is_immutable() or (
            not sentence_all_caps and prev.shape == CasingShape.UPPER
        ):
            return None
        if prev.contains_digit() and "'" not in prev.lower and "’" not in prev.surface:
            return None
        if "’" in prev.surface:
            query = prev.lower.replace("’", "'")
        else:
            query = prev.lower
        d = None if deasciified is None else deasciified[idx - 1]
        if d is not None and d != query:
            v = self.morph.expected_question_vowel(d)
            if v is not None:
                return v
        if (
            "ı" in cur.lower
            and not has_explicit_turkish_diacritics(query)
            and has_ascii_ambiguous_chars(query)
        ):
            return None
        return self.morph.expected_question_vowel(query)

    def _token_casing_contexts(
        self, tokens: list[SpanToken], all_caps: bool, title_noisy: bool
    ) -> list[int]:
        n = len(tokens)
        base = CTX_SENT_TITLE_NOISY if title_noisy else 0
        out = [base] * n
        for i in range(n):
            cur = tokens[i]
            if cur.is_immutable():
                continue
            flags = base
            prev = tokens[i - 1] if i > 0 else None
            next = tokens[i + 1] if i + 1 < n else None
            if prev is not None and (
                prev.kind == TokenType.Number or prev.contains_digit()
            ):
                flags |= CTX_AFTER_NUMBER
            if (prev is not None and _is_calendar_day_or_year_number(prev.surface)) or (
                next is not None and _is_calendar_year_number(next.surface)
            ):
                flags |= CTX_ADJ_DATE_NUM
            if next is not None and _is_gazetteer_or_honorific_head(
                next, all_caps, title_noisy
            ):
                flags |= CTX_BEFORE_GAZETTEER_OR_HONORIFIC
            if self._should_promote_proper_in_context(
                tokens, i, cur.lower, prev, next, all_caps, title_noisy
            ):
                flags |= CTX_PROMOTE_PROPER_IN_CONTEXT
            out[i] = flags
        return out

    def _should_promote_proper_in_context(
        self,
        tokens: list[SpanToken],
        idx: int,
        cur: str,
        prev: SpanToken | None,
        next: SpanToken | None,
        all_caps: bool,
        title_noisy: bool,
    ) -> bool:
        if _is_holiday_word_in_phrase(cur, prev, next):
            return True
        if self._is_post_nominal_title(cur, prev, all_caps, title_noisy):
            return True
        if self._is_given_name_before_title_or_surname(
            cur, next, all_caps, title_noisy
        ):
            return True
        return is_personal_initial(cur) and self._has_initial_surname_chain_ahead(
            tokens, idx, all_caps, title_noisy
        )

    def _is_post_nominal_title(
        self, cur: str, prev: SpanToken | None, all_caps: bool, title_noisy: bool
    ) -> bool:
        honorific = cur in ("hanım", "bey") or cur.startswith(("hanım'", "bey'"))
        if prev is None or not honorific or prev.is_immutable():
            return False
        return (
            not all_caps and not title_noisy and prev.shape == CasingShape.TITLE
        ) or self.morph.is_strict_proper_or_abbr_only(prev.lower)

    def _is_given_name_before_title_or_surname(
        self, cur: str, next: SpanToken | None, all_caps: bool, title_noisy: bool
    ) -> bool:
        if next is None or cur not in _GIVEN_NAME_HOMOGRAPHS or next.is_immutable():
            return False
        if next.lower == "bey" or next.lower == "hanım":
            return True
        return (
            not all_caps
            and not title_noisy
            and next.shape == CasingShape.TITLE
            and self._is_likely_proper_surname(next)
        )

    def _is_likely_proper_surname(self, t: SpanToken) -> bool:
        if t.surface.find("'") > 0 or t.surface.find("’") > 0:
            return True
        return self.morph.is_strict_proper_or_abbr_only(
            t.lower
        ) or self.knowledge.is_known_proper_or_acronym_stem(t.lower)

    def _has_initial_surname_chain_ahead(
        self, tokens: list[SpanToken], idx: int, all_caps: bool, title_noisy: bool
    ) -> bool:
        for t in tokens[idx + 1 : idx + 4]:
            if is_personal_initial(t.lower):
                if not all_caps and t.shape == CasingShape.TITLE:
                    return True
                continue
            return (
                not all_caps
                and not title_noisy
                and t.shape == CasingShape.TITLE
                and (self._is_likely_proper_surname(t) or len(t.lower) >= 3)
            )
        return False


def next_lexical_word(tokens: list[SpanToken], start: int) -> str | None:
    """The lowercase word of the first token from `start` on that isn't punctuation
    or other kept tokens, or `None` when a sentence boundary or the end comes
    first."""
    for t in tokens[start:]:
        if is_sentence_boundary_punct(t):
            return None
        if not t.is_immutable():
            return t.lower
    return None


def is_sentence_boundary_punct(t: SpanToken) -> bool:
    return t.kind == TokenType.Punctuation and any(c in ".?!" for c in t.surface)


def advance_lexical_history(
    lattice: SentenceLattice, prev2: str | None, prev1: str | None, arc: SpanArc
) -> tuple[str | None, str | None]:
    """The two words before the next arc after `arc`, from the two before it."""
    if arc.word_count == 1 and arc.end == arc.start + 1:
        t = lattice.tokens[arc.start]
        if t.is_immutable():
            if is_sentence_boundary_punct(t):
                return None, None
            return prev2, prev1
        return prev1, arc.last_word_lower
    if arc.word_count == 1:
        return prev1, arc.last_word_lower
    if arc.word_count == 2:
        return arc.first_word_lower, arc.last_word_lower
    words = arc.norm_lower.split(" ")
    return words[-2], arc.last_word_lower


def is_standalone_question_clitic(word: str) -> bool:
    if len(word) < 2:
        return False
    if word in _split_merge.QUESTION_TAILS:
        return True
    ascii = to_ascii(word)
    return ascii == "miymis" or ascii == "muymus"


def _is_same_rounding_question_vowel(v1: str, v2: str) -> bool:
    return (v1 in "iı" and v2 in "iı") or (v1 in "uü" and v2 in "uü")


def _is_xiaomi_mi_product_context(tokens: list[SpanToken], cur: int, next: int) -> bool:
    if tokens[cur].lower != "mi":
        return False
    if next >= len(tokens):
        return False
    n = tokens[next]
    return n.contains_digit() or n.lower in _XIAOMI_MI_PRODUCT_TAILS


def _is_dot_or_ellipsis(s: str) -> bool:
    return s in (".", "..", "...", "…")


def _is_closing_quote_or_bracket(s: str) -> bool:
    return s in ('"', "'", "”", "’", ")", "]")


def _is_true_internal_sentence_boundary(tokens: list[SpanToken], i: int) -> bool:
    """Whether the punctuation at `i` ends a sentence inside the text, and not an
    abbreviation, a number, a web address or an ellipsis."""
    n = len(tokens)
    s = tokens[i].surface
    if s not in (".", "!", "?") or i == 0:
        return False
    if s == ".":
        if _is_dot_or_ellipsis(tokens[i - 1].surface) or (
            i + 1 < n and _is_dot_or_ellipsis(tokens[i + 1].surface)
        ):
            return False
    elif i + 1 < n and tokens[i + 1].surface in ("!", "?"):
        return False
    prev = tokens[i - 1]
    if s == ".":
        if (
            prev.kind
            in (
                TokenType.Number,
                TokenType.URL,
                TokenType.Email,
                TokenType.Mention,
                TokenType.Date,
                TokenType.Time,
                TokenType.RomanNumeral,
            )
            or prev.contains_digit()
            or "/" in prev.surface
            or ":" in prev.surface
        ):
            return False
        pl = prev.lower
        if (len(pl) == 1 and is_letter(pl[0])) or pl in _NON_SENT_END_ABBREVS:
            return False
    j = i + 1
    had_quote = False
    while j < n and _is_closing_quote_or_bracket(tokens[j].surface):
        had_quote = True
        j += 1
    if j >= n:
        return False
    next = tokens[j]
    if next.is_immutable() or next.kind == TokenType.Number or next.contains_digit():
        return False
    nl = next.lower
    if not any(is_letter(c) for c in nl):
        return False
    if s == "." and nl in _DOMAIN_OR_FILE_EXTS:
        return False
    if (
        j + 2 < n
        and tokens[j + 1].surface == "."
        and tokens[j + 2].lower in _DOMAIN_OR_FILE_EXTS
    ):
        return False
    if j + 1 < n and tokens[j + 1].kind in (TokenType.Mention, TokenType.Email):
        return False
    return not (had_quote and nl in _QUOTED_DETACHED_SUFFIXES)


def _sentence_starts(
    tokens: list[SpanToken], starts_cap: bool, all_caps: bool, title_noisy: bool
) -> list[bool]:
    """Which tokens start a sentence and get capitalized."""
    n = len(tokens)
    out = [False] * n
    first_true_bound = next(
        (
            i
            for i in range(max(n - 1, 0))
            if tokens[i].kind == TokenType.Punctuation
            and _is_true_internal_sentence_boundary(tokens, i)
        ),
        None,
    )
    pending_start = starts_cap
    if first_true_bound is not None and not pending_start and first_true_bound > 0:
        bound = first_true_bound
        idx = 0
        while idx < bound and tokens[idx].kind in (
            TokenType.Mention,
            TokenType.Emoji,
            TokenType.Emoticon,
        ):
            idx += 1
        if idx < bound:
            first = tokens[idx]
            if (
                not first.is_immutable()
                and first.kind != TokenType.Number
                and not first.contains_digit()
            ):
                pending_start = True
    after_true_end = after_end = soft = False
    for i, t in enumerate(tokens):
        if t.kind == TokenType.Punctuation:
            s = t.surface
            if s in _HARD_END_PUNCT:
                if _is_true_internal_sentence_boundary(tokens, i):
                    after_true_end = True
                    after_end = False
                else:
                    after_end = True
            elif s in _SOFT_BOUNDARY_PUNCT:
                soft = True
            continue
        if t.kind in (TokenType.Emoji, TokenType.Emoticon):
            if not pending_start and not after_true_end:
                soft = True
            continue
        if t.is_immutable():
            if t.kind in (
                TokenType.URL,
                TokenType.Email,
                TokenType.Date,
                TokenType.Time,
                TokenType.PercentNumeral,
            ):
                pending_start = False
                after_true_end = False
                after_end = False
                soft = False
            continue
        if t.kind == TokenType.Number or t.contains_digit():
            pending_start = False
            after_true_end = False
            after_end = False
            soft = False
            continue
        starts_upper = bool(t.surface) and is_upper(t.surface[0])
        if pending_start:
            out[i] = True
            pending_start = False
        elif after_true_end:
            out[i] = True
        elif after_end:
            if all_caps or starts_upper:
                out[i] = True
        elif soft and not all_caps and not title_noisy and starts_upper:
            out[i] = True
        after_true_end = False
        after_end = False
        soft = False
    return out


def _is_holiday_word_in_phrase(
    cur: str, prev: SpanToken | None, next: SpanToken | None
) -> bool:
    if cur in _HOLIDAY_MODIFIERS and next is not None:
        return _is_holiday_head(next.lower)
    return (
        _is_holiday_head(cur) and prev is not None and prev.lower in _HOLIDAY_MODIFIERS
    )


def _is_holiday_head(word: str) -> bool:
    return word.startswith(("günü", "bayramı"))


def _is_calendar_day_or_year_number(s: str) -> bool:
    """Whether a token is a day of the month or a year, as in "3", "(2019", "12." or
    "12/05"."""
    start = 0
    while start < len(s) and s[start] in "([":
        start += 1
    end = start
    while end < len(s) and is_digit(s[end]):
        end += 1
    if end == start or end - start > 4:
        return False
    v = _number_value(s[start:end])
    if not (1 <= v <= 31 or 1850 <= v <= 2099):
        return False
    if end == len(s) or (end == len(s) - 1 and s[end] == "."):
        return True
    sep = s[end]
    return (sep == "-" or sep == "/") and end + 1 < len(s) and is_digit(s[end + 1])


def _number_value(digits: str) -> int:
    v = 0
    for c in digits:
        v = v * 10 + unicodedata.decimal(c, 0)
    return v


def _is_calendar_year_number(s: str) -> bool:
    if len(s) < 4:
        return False
    clean = s[:-1] if s.endswith((")", "]", ".")) else s
    if max(clean.find("'"), clean.find("’")) == 4:
        clean = clean[:4]
    if len(clean) != 4 or not is_all_digits(clean):
        return False
    return 1850 <= _number_value(clean) <= 2099


def _is_gazetteer_or_honorific_head(
    t: SpanToken, all_caps: bool, title_noisy: bool
) -> bool:
    low = t.lower
    if low in _DOTTED_GAZETTEER_OR_HONORIFIC:
        return True
    if not all_caps and not title_noisy and t.shape == CasingShape.TITLE:
        apostrophe = max(low.find("'"), low.find("’"))
        stem = low[:apostrophe] if apostrophe > 0 else low
        return stem == "mah" or stem in _GAZETTEER_TITLE_HEAD_PREFIXES
    return False


def has_ascii_ambiguous_chars(lower: str) -> bool:
    return any(c in "cgiosu" for c in lower)


def has_explicit_turkish_diacritics(lower: str) -> bool:
    return any(c in "çğıöşü" for c in lower)


def has_repeated_letters(s: str) -> bool:
    return _rewrite.max_repeated_letter_run(s) >= 2


def count_diacritic_diffs(a: str, b: str) -> int:
    """The number of letters of two words of the same length that differ only by
    their marks, or 0 for words of different lengths."""
    if len(a) != len(b):
        return 0
    return sum(
        1 for x, y in zip(a, b, strict=True) if x != y and _to_ascii(x) == _to_ascii(y)
    )


def weighted_edit_cost(a: str, b: str) -> float:
    """A weighted edit distance: changing only a letter's marks costs 0.15, inserting
    a space or an apostrophe 0.20, replacing a letter with one 0.25, dropping an
    apostrophe or a repeated letter 0.20, other insertions and deletions 0.85 and
    other replacements 0.90. Words whose lengths differ by more than 8 cost that
    difference."""
    if a == b:
        return 0.0
    n, m = len(a), len(b)
    if abs(n - m) > 8:
        return float(abs(n - m))
    prev = [f32(j * _F32_0_85) for j in range(m + 1)]
    curr = [0.0] * (m + 1)
    for i in range(1, n + 1):
        curr[0] = f32(i * _F32_0_85)
        ca = a[i - 1]
        for j in range(1, m + 1):
            cb = b[j - 1]
            substitution = _char_substitution_cost(ca, cb)
            insertion = _F32_0_20 if cb == "'" or cb == " " else _F32_0_85
            if ca == "'" or (i > 1 and ca == a[i - 2]):
                deletion = _F32_0_20
            else:
                deletion = _F32_0_85
            curr[j] = min(
                f32(prev[j - 1] + substitution),
                min(f32(curr[j - 1] + insertion), f32(prev[j] + deletion)),
            )
        prev, curr = curr, prev
    return prev[m]


def _char_substitution_cost(ca: str, cb: str) -> float:
    if ca == cb:
        return 0.0
    if _to_ascii(ca) == _to_ascii(cb):
        return _F32_0_15
    if cb == "'" or cb == " ":
        return _F32_0_25
    return _F32_0_90


# These modules import names from this one, so they're imported once its names
# exist, and used through their modules.
from zeyrek.normalization import morph as _morph
from zeyrek.normalization import rewrite as _rewrite
from zeyrek.normalization import shorthand as _shorthand
from zeyrek.normalization import split_merge as _split_merge
