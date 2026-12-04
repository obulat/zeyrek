"""
The candidates of a single token from rewrite rules: colloquial suffixes and haplology,
proper nouns, acronyms and numerals with or without their apostrophe, expressive
elongation, the twins of a question clitic, and the spell checker's suggestions that
pass the guards. Rust: `normalization/rewrite.rs`. Zemberek:
`SingleTokenRewriteGenerator`.
"""

import math
from typing import TYPE_CHECKING

from zeyrek.binary import f32
from zeyrek.normalization.types import (
    SRC_APOSTROPHE_DROP,
    SRC_CLITIC_SPLIT,
    SRC_DEASCIIFIER,
    SRC_ELONGATION,
    SRC_FORMAL_MORPH,
    SRC_INFORMAL_MORPH,
    SRC_OOV_APOSTROPHE,
    SRC_PARALLEL_1TO1,
    SRC_SPELLCHECK,
    SRC_SUFFIX_RULE,
    CasingShape,
    is_digit,
    is_digits_or_punct_only,
    is_letter,
    is_voiceless_consonant,
    tr_capitalize,
    tr_lower,
    tr_upper,
)
from zeyrek.tr import to_ascii

if TYPE_CHECKING:
    from zeyrek.normalization.generator import Generator, SlotDraftBuilder
    from zeyrek.normalization.types import SpanToken

_COMMON_UNITS = (
    "gb", "mb", "kb", "tb", "tl", "usd", "eur", "mhz", "ghz", "mah", "kg", "gr", "mg",
    "cm", "mm", "km", "ml", "lt", "dk", "sn", "saat", "gün", "ay", "yıl", "adet",
)  # fmt: skip

_UPPERCASE_UNITS = (
    "gb", "mb", "kb", "tb", "tl", "usd", "eur", "mhz", "ghz", "hd", "fps",
)  # fmt: skip

# Words in "-cim" that are agent nouns with a possessive, not diminutives.
_REAL_AGENTIVE_CIM_WORDS = (
    "öğrencim", "takipçim", "izleyicim", "dinleyicim", "okuyucum", "yardımcım",
    "temsilcim", "sunucum", "oyuncum", "yöneticim", "eğitimcim", "işçim", "bekçim",
    "aşçım", "avcım", "yolcum", "komşum", "ciğim", "cığım", "cuğum", "cüğüm", "çiğim",
    "çığım", "çuğum", "çüğüm",
)  # fmt: skip

_OOV_PROPER_INFLECT_SUFS = (
    "dayız", "deyiz", "tayız", "teyiz", "dayım", "deyim", "tayım", "teyim", "ndaki",
    "ndeki", "daki", "deki", "taki", "teki", "lılar", "liler", "lular", "lüler", "dır",
    "dir", "dur", "dür", "tır", "tir", "tur", "tür", "ydı", "ydi", "ydu", "ydü", "dan",
    "den", "tan", "ten", "da", "de", "ta", "te", "nın", "nin", "nun", "nün", "ın", "in",
    "un", "ün", "ya", "ye", "yı", "yi", "yu", "yü", "yla", "yle", "la", "le", "li", "lı",
    "lu", "lü", "lik", "lık", "luk", "lük", "ler", "lar", "di", "dı", "du", "dü", "ti",
    "tı", "tu", "tü", "a", "e", "ı", "i", "u", "ü",
)  # fmt: skip

# The derivational suffixes that the spelling rules join to a proper noun without an
# apostrophe.
_TDK_NO_APOSTROPHE_DERIV_PREFIXES = (
    "lı", "li", "lu", "lü", "lık", "lik", "luk", "lük", "lar", "ler", "ca", "ce", "ça",
    "çe", "cı", "ci", "cu", "cü", "çı", "çi", "çu", "çü", "gil", "cığ", "ciğ", "cuğ",
    "cüğ", "çığ", "çiğ", "çuğ", "çüğ", "cug", "cüg", "cım", "cim", "cum", "cüm",
)  # fmt: skip

# Spoken stems with a dropped syllable and their written forms.
_HAPLOLOGY_STEMS = (
    ("burda", "burada"),
    ("orda", "orada"),
    ("şurda", "şurada"),
    ("nerde", "nerede"),
    ("nerden", "nereden"),
    ("burdan", "buradan"),
    ("ordan", "oradan"),
    ("şurdan", "şuradan"),
)

# Spoken progressives without their "r", and the written forms.
_INTERNAL_PROG_PATTERNS = (
    ("iyod", "iyord"),
    ("ıyod", "ıyord"),
    ("uyod", "uyord"),
    ("üyod", "üyord"),
    ("iod", "iyord"),
    ("ıod", "ıyord"),
    ("iyomuş", "iyormuş"),
    ("ıyomuş", "ıyormuş"),
    ("uyomuş", "uyormuş"),
    ("üyomuş", "üyormuş"),
    ("iyomus", "iyormuş"),
    ("iomuş", "iyormuş"),
    ("iomus", "iyormuş"),
    ("iyosa", "iyorsa"),
    ("ıyosa", "ıyorsa"),
    ("uyosa", "uyorsa"),
    ("üyosa", "üyorsa"),
)

_NEG_OPT_ENDINGS = (
    "miyim", "mıyım", "muyum", "müyüm", "miyiz", "mıyız", "muyuz", "müyüz",
)  # fmt: skip

_HYPOCORISTIC_ENDINGS = ("cım", "cim", "cum", "cüm", "çım", "çim", "çum", "çüm", "cm")

_VOWELS = "aeıioöuü"


class Rewriter:
    # Informal suffixes, haplology and colloquial verbs.

    def add_suffix_and_haplology_candidates(
        self, g: "Generator", slot: "SlotDraftBuilder"
    ) -> None:
        tok = slot.tok
        low = tok.lower
        if len(low) < 4 or tok.contains_digit():
            return
        _add_haplology_candidates(g, slot, low)
        _add_foreign_phonetic_adaptation(g, slot, low)
        _add_internal_progressive_candidate(g, slot, low)
        _add_soft_g_dropped_candidate(g, slot, low)
        _add_negative_optative_candidates(g, slot, low)
        _add_hypocoristic_candidate(g, slot, low)
        _add_mined_suffix_rule_candidates(g, slot, low)

    # Proper nouns, acronyms, numerals and wrong apostrophes.

    def add_proper_acronym_and_numeral_candidates(
        self, g: "Generator", slot: "SlotDraftBuilder"
    ) -> None:
        tok = slot.tok
        low = tok.lower
        ap = low.find("'")
        if ap >= 0:
            if 0 < ap < len(low) - 1:
                _add_apostrophe_cleanup_candidates(g, slot, low[:ap], low[ap + 1 :])
        elif tok.contains_digit():
            _add_alphanumeric_token_candidates(g, slot, low)
        else:
            _add_lexicon_proper_and_abbr_candidates(g, slot, low)
            _add_oov_proper_or_acronym_candidates(g, slot, low)

    # Expressive elongation, question-clitic twins and the guarded spell checker.

    def add_elongation_candidates(
        self,
        g: "Generator",
        slot: "SlotDraftBuilder",
        expected_q: str | None,
        strict_known: bool,
    ) -> None:
        tok = slot.tok
        low = tok.lower
        max_run = max_repeated_letter_run(low)
        if max_run < 3 and _is_protected_from_double_letter_squeeze(
            g, slot, low, strict_known
        ):
            return
        m_stem_question_boundary = max_run < 3 and _is_m_stem_plus_question_clitic(
            g, tok
        )
        sq1 = low if m_stem_question_boundary else squeeze_runs(low, 1)
        candidates = (
            sq1,
            squeeze_runs(low, 2),
            squeeze_trailing_run(low),
            _squeeze_vowel_runs(low, 1),
        )
        unique_sq: list[str] = []
        for cand in candidates:
            if len(cand) >= 2 and cand != low and cand not in unique_sq:
                unique_sq.append(cand)
        for sq in unique_sq:
            entry = g.knowledge.parallel_1_to_n.get(sq)
            if entry is not None:
                for tc in entry.targets:
                    surface = slot.truecase(tc.norm_lower)
                    slot.add(
                        surface,
                        tc.norm_lower,
                        SRC_ELONGATION | SRC_PARALLEL_1TO1,
                        entry.prob_of(tc.norm_lower),
                        f32(math.log1p(tc.count)),
                        0.0,
                        f32(0.35),
                        generator.count_diacritic_diffs(sq, tc.norm_lower),
                    )
            realized = g.morph.realize_valid_word(sq)
            if realized is not None:
                disharmonic_sq_question = (
                    expected_q is not None
                    and generator.is_standalone_question_clitic(realized)
                    and len(realized) >= 2
                    and realized[1] != expected_q
                )
                slot.add_truecased(
                    realized,
                    SRC_ELONGATION,
                    f32(0.25) if disharmonic_sq_question else f32(0.80),
                    f32(0.35),
                    generator.count_diacritic_diffs(sq, realized),
                )
            if not _is_mid_sentence_title(slot):
                self.add_question_clitic_diacritic_twins(
                    g, slot, sq, expected_q, 0.0, 0.0, True
                )

    def add_question_clitic_diacritic_twins(
        self,
        _g: "Generator",
        slot: "SlotDraftBuilder",
        low: str,
        expected_q: str | None,
        keep_prob: float,
        keep_log_count: float,
        from_elongation: bool,
    ) -> None:
        """
        Adds the question clitic with the other high vowel of the same rounding ("mi"
        and "mı", "mu" and "mü").
        """
        if not generator.is_standalone_question_clitic(low):
            return
        cur_v = low[1] if len(low) >= 2 else "\0"
        same_rounding_vowels = _same_rounding_high_vowels(cur_v)
        if same_rounding_vowels is None:
            return
        for hv in same_rounding_vowels:
            variant = split_merge.harmonize_question_clitic(low, hv)
            if not from_elongation and variant == slot.tok.lower:
                continue
            raw_diffs = generator.count_diacritic_diffs(low, variant)
            effective_diffs = min(raw_diffs, 1)
            matches_prev_harmony = expected_q == hv
            sources = (
                SRC_FORMAL_MORPH
                | (SRC_DEASCIIFIER if raw_diffs > 0 else 0)
                | (SRC_ELONGATION if from_elongation else 0)
                | (SRC_PARALLEL_1TO1 if matches_prev_harmony and keep_prob > 0.0 else 0)
            )
            par_prob = (
                max(keep_prob, f32(0.85))
                if matches_prev_harmony and not from_elongation
                else 0.0
            )
            par_log_count = (
                keep_log_count if matches_prev_harmony and not from_elongation else 0.0
            )
            suffix_precision = _question_twin_precision(
                matches_prev_harmony, from_elongation, expected_q
            )
            cost = f32(
                (f32(0.32) if from_elongation else 0.0)
                + f32(effective_diffs * f32(0.08))
            )
            surface = slot.truecase(variant)
            slot.add(
                surface,
                variant,
                sources,
                par_prob,
                par_log_count,
                suffix_precision,
                cost,
                effective_diffs,
            )

    def add_guarded_spell_candidates(
        self, g: "Generator", slot: "SlotDraftBuilder", protect_mid_title: bool
    ) -> None:
        tok = slot.tok
        low = tok.lower
        cands = g.spell_checker.suggest_scored(g.morph, low)
        raw_neg_cue = g.morph.has_raw_negative_verb_cue(low)
        squeezed1 = (
            squeeze_runs(low, 1) if _is_m_stem_plus_question_clitic(g, tok) else None
        )
        added = 0
        for sc in cands:
            nl = tr_lower(sc.surface)
            if nl == low or squeezed1 == nl:
                continue
            if protect_mid_title and sc.edit_cost > f32(0.35):
                continue
            if not g.morph.has_regular_strict_analysis(nl):
                continue
            if morph.strips_explicit_diacritic(low, nl) and sc.edit_cost > f32(0.65):
                continue
            edit_cost = sc.edit_cost
            if raw_neg_cue and g.morph.summarize(nl).verb_polarity >= 0:
                edit_cost = f32(edit_cost + f32(0.55))
            slot.add_truecased(nl, SRC_SPELLCHECK, 0.0, edit_cost, sc.diacritic_diffs)
            added += 1
            if added >= 5:
                return


def _add_haplology_candidates(
    g: "Generator", slot: "SlotDraftBuilder", low: str
) -> None:
    for bad, good in _HAPLOLOGY_STEMS:
        if low.startswith(bad) or slot.tok.ascii.startswith(to_ascii(bad)):
            candidate = good + low[len(bad) :]
            realized = g.morph.realize_valid_word(candidate)
            if realized is not None:
                slot.add_truecased_auto_cost(realized, SRC_SUFFIX_RULE, f32(0.92))


def _add_foreign_phonetic_adaptation(
    g: "Generator", slot: "SlotDraftBuilder", low: str
) -> None:
    """Adapts a foreign "x" to "ks" and "w" to "v" ("indexlenmesini" to
    "indekslenmesini")."""
    if (
        len(low) < 5
        or ("x" not in low and "w" not in low)
        or _is_mid_sentence_title(slot)
    ):
        return
    adapted = low.replace("x", "ks").replace("w", "v")
    realized = g.morph.realize_valid_word(adapted)
    if realized is not None:
        slot.add_truecased(
            realized,
            SRC_SUFFIX_RULE,
            f32(0.88),
            generator.weighted_edit_cost(low, realized),
            generator.count_diacritic_diffs(adapted, realized),
        )


def _add_internal_progressive_candidate(
    g: "Generator", slot: "SlotDraftBuilder", low: str
) -> None:
    """Restores the dropped "r" of a progressive inside a word ("geliyomuş" to
    "geliyormuş")."""
    o = low.find("o")
    if len(low) < 6 or o < 2:
        return
    prog = _expand_internal_informal_progressive(low)
    if prog is None:
        return
    realized = g.morph.realize_valid_word(prog)
    if realized is not None and not morph.strips_explicit_stem_diacritic(low, realized):
        slot.add_truecased(
            realized,
            SRC_SUFFIX_RULE | SRC_INFORMAL_MORPH,
            f32(0.90),
            generator.weighted_edit_cost(low, realized),
            generator.count_diacritic_diffs(prog, realized),
        )


def _add_soft_g_dropped_candidate(
    g: "Generator", slot: "SlotDraftBuilder", low: str
) -> None:
    """Restores the spoken "ğ" dropped between two vowels ("oynadıım" to
    "oynadığım")."""
    n = len(low)
    if n < 5:
        return
    k = 2
    while k + 2 < n:
        v = low[k]
        if v == low[k + 1] and _is_high_turkish_vowel(v):
            g_cand = low[: k + 1] + "ğ" + low[k + 1 :]
            realized = g.morph.realize_valid_word(g_cand)
            if (
                realized is not None
                and "ğ" in realized
                and not morph.strips_explicit_stem_diacritic(low, realized)
            ):
                slot.add_truecased(
                    realized,
                    SRC_SUFFIX_RULE | SRC_INFORMAL_MORPH,
                    f32(0.88),
                    generator.weighted_edit_cost(low, realized),
                    generator.count_diacritic_diffs(g_cand, realized),
                )
            return
        k += 1


def _add_negative_optative_candidates(
    g: "Generator", slot: "SlotDraftBuilder", low: str
) -> None:
    """Expands the spoken first-person negative optative and progressive ("almiyim"
    to "almayayım")."""
    if len(low) < 6:
        return
    ending = next((e for e in _NEG_OPT_ENDINGS if low.endswith(e)), None)
    if ending is None:
        return
    v_stem = low[: len(low) - len(ending)]
    if len(v_stem) < 2 or not g.morph.is_verb_root_candidate(v_stem):
        return
    if ending.endswith("z"):
        formal_tails: tuple[str, ...] = ("mayalım", "meyelim")
    else:
        formal_tails = (
            "mayayım", "meyeyim", "mıyorum", "miyorum", "muyorum", "müyorum",
        )  # fmt: skip
    for ft in formal_tails:
        realized = g.morph.realize_valid_word(v_stem + ft)
        if realized is None:
            continue
        if morph.strips_explicit_stem_diacritic(low, realized):
            continue
        stem_check_len = min(len(v_stem), len(realized))
        slot.add_truecased(
            realized,
            SRC_SUFFIX_RULE | SRC_INFORMAL_MORPH,
            f32(0.80) if ft.endswith("yorum") else f32(0.90),
            generator.weighted_edit_cost(low, realized),
            generator.count_diacritic_diffs(v_stem, realized[:stem_check_len]),
        )


def _add_hypocoristic_candidate(
    g: "Generator", slot: "SlotDraftBuilder", low: str
) -> None:
    """Expands a spoken diminutive ("annecim" to "anneciğim")."""
    if len(low) < 5:
        return
    expanded = _expand_hypocoristic(g, low)
    if expanded is None:
        return
    stem, hyp = expanded
    force_title = g.morph.is_strict_proper_or_abbr_only(
        stem
    ) or g.knowledge.is_known_proper_or_acronym_stem(stem)
    if force_title and not slot.sentence_all_caps:
        surface = tr_capitalize(hyp)
    else:
        surface = slot.truecase(hyp)
    slot.add_rule(
        surface,
        hyp,
        SRC_SUFFIX_RULE,
        f32(0.88),
        generator.weighted_edit_cost(low, hyp),
        generator.count_diacritic_diffs(low, hyp),
    )


def _add_mined_suffix_rule_candidates(
    g: "Generator", slot: "SlotDraftBuilder", low: str
) -> None:
    n = len(low)
    rules = g.knowledge.suffix_rules.get(low[n - 1])
    if rules is None:
        return
    added = 0
    for sr in rules:
        raw_len = len(sr.raw_suffix)
        if n <= raw_len + 1 or not low.endswith(sr.raw_suffix):
            continue
        stem = low[: n - raw_len]
        realized = g.morph.realize_valid_word(stem + sr.norm_suffix)
        if realized is None:
            continue
        if morph.strips_explicit_stem_diacritic(low, realized):
            continue
        surface = slot.truecase(realized)
        slot.add(
            surface,
            realized,
            SRC_SUFFIX_RULE,
            0.0,
            f32(math.log1p(sr.support)),
            sr.precision,
            generator.weighted_edit_cost(low, realized),
            generator.count_diacritic_diffs(low, realized),
        )
        added += 1
        if added >= 4:
            return


def _expand_internal_informal_progressive(low: str) -> str | None:
    for bad, good in _INTERNAL_PROG_PATTERNS:
        idx = low.rfind(bad)
        if idx >= 2:
            return low[:idx] + good + low[idx + len(bad) :]
    return None


def _expand_hypocoristic(g: "Generator", low: str) -> tuple[str, str] | None:
    """The stem of a spoken diminutive and the written diminutive."""
    if low in _REAL_AGENTIVE_CIM_WORDS or g.knowledge.clean_lm.unigram_count(low) >= 25:
        return None
    for end in _HYPOCORISTIC_ENDINGS:
        if not low.endswith(end) or len(low) - len(end) < 3:
            continue
        raw_stem = low[: len(low) - len(end)]
        stem = g.morph.realize_valid_word(raw_stem)
        if stem is None:
            stem = raw_stem
        last_v = morph.last_turkish_vowel(stem)
        if last_v is None:
            return None
        cons = "ç" if is_voiceless_consonant(stem[-1]) else "c"
        if last_v in "ei":
            suffix = "iğim"
        elif last_v in "öü":
            suffix = "üğüm"
        elif last_v in "ou":
            suffix = "uğum"
        else:
            suffix = "ığım"
        return stem, stem + cons + suffix
    return None


def _add_apostrophe_cleanup_candidates(
    g: "Generator", slot: "SlotDraftBuilder", stem: str, tail: str
) -> None:
    """Drops a wrong apostrophe ("azerice'ye" to "Azericeye", "altın'ın" to
    "altının")."""
    if is_digits_or_punct_only(stem):
        return
    tok = slot.tok
    joined = stem + tail
    is_acronym = g.knowledge.is_known_acronym_stem(stem)

    for a in g.morph.strict_analyses(joined):
        if not g.morph.is_known_lexical(a):
            continue
        if (
            morph.is_proper_noun(a.dict_item)
            and not g.morph.proper_noun_takes_apostrophe(a)
            and not is_acronym
            and not (tok.shape is CasingShape.UPPER and not slot.sentence_all_caps)
        ):
            fmt = g.morph.format_proper_or_abbr(a, None)
            if fmt is not None and "'" not in fmt:
                fl = tr_lower(fmt)
                slot.add_rule(
                    fmt,
                    fl,
                    SRC_APOSTROPHE_DROP | SRC_FORMAL_MORPH,
                    f32(0.92),
                    f32(0.15),
                    generator.count_diacritic_diffs(joined, fl),
                )

    if is_acronym:
        return
    if g.morph.has_regular_strict_analysis(joined):
        common_lower = _is_predominantly_lower_stem(g, stem, 5)
        if common_lower or tok.shape is CasingShape.LOWER:
            surface = tr_capitalize(joined) if slot.cap_here else joined
            slot.add_rule(
                surface,
                joined,
                SRC_APOSTROPHE_DROP | SRC_FORMAL_MORPH,
                f32(0.85) if common_lower else f32(0.55),
                f32(0.20),
                0,
            )
    elif _starts_with_no_apostrophe_deriv(tail):
        cand_low = stem + _assimilate_derivational_tail(stem, tail)
        surface = _format_derived_word_without_apostrophe(g, slot, stem, cand_low)
        slot.add_rule(
            surface,
            cand_low,
            SRC_APOSTROPHE_DROP,
            f32(0.86),
            f32(0.18),
            generator.count_diacritic_diffs(joined, cand_low),
        )


def _format_derived_word_without_apostrophe(
    g: "Generator", slot: "SlotDraftBuilder", stem: str, cand_low: str
) -> str:
    keep_lower_unless_start = _is_predominantly_lower_stem(g, stem, 4) or (
        slot.tok.shape is CasingShape.LOWER
        and not g.knowledge.is_known_proper_or_acronym_stem(stem)
    )
    if keep_lower_unless_start and not slot.cap_here:
        return cand_low
    return tr_capitalize(cand_low)


def _is_predominantly_lower_stem(
    g: "Generator", stem: str, min_lower_count: int
) -> bool:
    cc = g.knowledge.lookup_casing(stem)
    return (
        cc is not None
        and cc.lower >= min_lower_count
        and cc.lower > (cc.title + cc.upper + cc.apostrophe_stem) * 2
    )


def _add_alphanumeric_token_candidates(
    g: "Generator", slot: "SlotDraftBuilder", low: str
) -> None:
    """Handles digits glued to a unit or a suffix ("16gb" to "16 GB", "2024te" to
    "2024'te")."""
    d_end = 0
    while d_end < len(low) and is_digit(low[d_end]):
        d_end += 1
    if 0 < d_end < len(low):
        _add_leading_digits_candidates(g, slot, low[:d_end], low[d_end:])
    elif d_end == 0:
        _add_alphanumeric_stem_suffix_candidate(slot, low)


def _add_leading_digits_candidates(
    g: "Generator", slot: "SlotDraftBuilder", num_part: str, rest: str
) -> None:
    if rest.startswith(".") and len(rest) > 1:
        ordinal = build_ordinal_inflected(num_part, rest[1:])
        if ordinal is not None:
            slot.add_rule(ordinal, ordinal, SRC_OOV_APOSTROPHE, f32(0.90), f32(0.2), 0)
        return
    if rest in _COMMON_UNITS:
        split_unit = f"{num_part} {_format_measurement_unit(rest)}"
        slot.add_rule(
            split_unit,
            tr_lower(split_unit),
            SRC_CLITIC_SPLIT,
            f32(0.90),
            f32(0.2),
            0,
        )
        return
    if rest in morph.DETACHED_NUM_SUFFIXES:
        joined = f"{num_part}'{rest}"
        slot.add_rule(joined, joined, SRC_OOV_APOSTROPHE, f32(0.88), f32(0.2), 0)
        return
    if _is_tech_model_unit_plus_suffix(rest):
        unit = rest[0]
        unit_surface = "s" if unit == "s" else unit.upper()
        joined_surface = f"{num_part}{unit_surface}'{rest[1:]}"
        slot.add_rule(
            joined_surface,
            tr_lower(joined_surface),
            SRC_OOV_APOSTROPHE,
            f32(0.86),
            f32(0.2),
            0,
        )
        return
    if len(rest) >= 2:
        real_word = g.morph.realize_valid_word(rest)
        if real_word is not None:
            split = f"{num_part} {real_word}"
            slot.add_rule(
                split,
                split,
                SRC_CLITIC_SPLIT,
                f32(0.85),
                f32(0.2),
                generator.count_diacritic_diffs(rest, real_word),
            )


def _format_measurement_unit(unit_lower: str) -> str:
    if unit_lower in _UPPERCASE_UNITS:
        return tr_upper(unit_lower)
    if unit_lower == "mah":
        return "mAh"
    return unit_lower


def _is_tech_model_unit_plus_suffix(rest: str) -> bool:
    """Whether a rest after digits is a model unit letter and a suffix, as in
    "5g'ye"."""
    return (
        len(rest) >= 2
        and rest[0] in "sgkd"
        and rest[1:] in morph.DETACHED_WORD_APOSTROPHE_SUFFIXES
    )


def _add_alphanumeric_stem_suffix_candidate(slot: "SlotDraftBuilder", low: str) -> None:
    """Handles an alphanumeric brand with a glued case suffix ("tv8e" to "TV8'e")."""
    last_digit = None
    for k, c in enumerate(low):
        if is_digit(c):
            last_digit = k
    if last_digit is None:
        return
    if not 1 <= last_digit <= 5 or last_digit >= len(low) - 1:
        return
    stem = low[: last_digit + 1]
    suffix = low[last_digit + 1 :]
    if suffix in morph.DETACHED_NUM_SUFFIXES:
        slot.add_rule(
            f"{tr_upper(stem)}'{suffix}",
            f"{stem}'{suffix}",
            SRC_OOV_APOSTROPHE,
            f32(0.86),
            f32(0.2),
            0,
        )


def _add_lexicon_proper_and_abbr_candidates(
    g: "Generator", slot: "SlotDraftBuilder", low: str
) -> None:
    for a in g.morph.strict_analyses(low):
        if not g.morph.is_known_lexical(a) or not a.suffix:
            continue
        if not morph.is_proper_noun(a.dict_item) and not morph.is_abbreviation(
            a.dict_item
        ):
            continue
        formatted = g.morph.format_proper_or_abbr(a, None)
        if formatted is not None and formatted != slot.tok.surface:
            fl = tr_lower(formatted)
            slot.add_rule(
                formatted,
                fl,
                SRC_OOV_APOSTROPHE,
                f32(0.85),
                f32(0.15),
                generator.count_diacritic_diffs(low, fl),
            )


def _add_oov_proper_or_acronym_candidates(
    g: "Generator", slot: "SlotDraftBuilder", low: str
) -> None:
    """Handles an unknown brand or acronym with a suffix ("ramdi" to "RAM'di",
    "akpli" to "AKP'li")."""
    n = len(low)
    if not 4 <= n <= 20:
        return
    tok = slot.tok
    regular_word = g.morph.has_regular_strict_analysis(low)
    for suffix in _OOV_PROPER_INFLECT_SUFS:
        if n < len(suffix) + 2 or not low.endswith(suffix):
            continue
        stem_low = low[: n - len(suffix)]
        is_acronym = g.knowledge.is_known_acronym_stem(stem_low)
        if _is_acronym_only_suffix(suffix) and not is_acronym:
            continue
        if tok.shape is CasingShape.LOWER and shorthand.is_curated_shorthand(low):
            continue
        if regular_word and not is_acronym:
            continue
        known_proper = is_acronym or g.knowledge.is_known_proper_or_acronym_stem(
            stem_low
        )
        mid_sentence_title_oov = (
            not known_proper
            and not slot.cap_here
            and tok.shape is CasingShape.TITLE
            and len(stem_low) >= 3
            and not g.morph.has_regular_strict_analysis(stem_low)
        )
        if known_proper or mid_sentence_title_oov:
            cand_low = f"{stem_low}'{suffix}"
            if is_acronym:
                cand_surface = f"{tr_upper(stem_low)}'{suffix}"
                precision = f32(0.86)
            else:
                cand_surface = slot.truecase(cand_low)
                precision = f32(0.80) if known_proper else f32(0.72)
            slot.add_rule(
                cand_surface, cand_low, SRC_OOV_APOSTROPHE, precision, f32(0.22), 0
            )
            return


def _is_acronym_only_suffix(suffix: str) -> bool:
    return suffix.startswith(("li", "lı", "lu", "lü")) or suffix in ("ler", "lar")


def _starts_with_no_apostrophe_deriv(tail: str) -> bool:
    return tail.startswith(_TDK_NO_APOSTROPHE_DERIV_PREFIXES)


def _assimilate_derivational_tail(stem: str, tail: str) -> str:
    """The derivational tail with "c" hardened to "ç" after a voiceless consonant and a
    "g" softened to "ğ" in "-cığ"."""
    if not stem or not tail:
        return tail
    voiceless = is_voiceless_consonant(stem[-1])
    for raw, soft, hard in (
        ("cug", "cuğ", "çuğ"),
        ("cüg", "cüğ", "çüğ"),
        ("cig", "ciğ", "çiğ"),
        ("cıg", "cığ", "çığ"),
    ):
        if tail.startswith(raw):
            return (hard if voiceless else soft) + tail[3:]
    if voiceless and tail.startswith("c"):
        return "ç" + tail[1:]
    return tail


def _is_protected_from_double_letter_squeeze(
    g: "Generator", slot: "SlotDraftBuilder", low: str, strict_known: bool
) -> bool:
    if (
        strict_known
        or len(low) <= 3
        or g.morph.is_strict_proper_or_abbr_only(low)
        or g.knowledge.is_known_proper_or_acronym_stem(low)
    ):
        return True
    if slot.sentence_all_caps:
        return False
    shape = slot.tok.shape
    return shape is CasingShape.UPPER or (
        not slot.cap_here and shape is CasingShape.TITLE
    )


def _same_rounding_high_vowels(vowel: str) -> tuple[str, str] | None:
    if vowel in ("i", "ı"):
        return ("i", "ı")
    if vowel in ("u", "ü"):
        return ("u", "ü")
    return None


def _question_twin_precision(
    matches_prev_harmony: bool, from_elongation: bool, expected_q: str | None
) -> float:
    if matches_prev_harmony:
        return f32(0.92)
    if from_elongation and expected_q is None:
        return f32(0.78)
    return 0.0


def _is_m_stem_plus_question_clitic(g: "Generator", tok: "SpanToken") -> bool:
    """Whether a token is a word ending in "m" glued to a question clitic, as in
    "tamammı", so that its double "m" isn't squeezed."""
    low = tok.lower
    for qt in split_merge.QUESTION_TAILS:
        if len(low) < len(qt) + 3 or not (
            low.endswith(qt) or tok.ascii.endswith(to_ascii(qt))
        ):
            continue
        raw_head = low[: len(low) - len(qt)]
        if raw_head.endswith("m") and (
            g.morph.has_regular_strict_analysis(raw_head)
            or g.morph.realize_valid_word(raw_head) is not None
        ):
            return True
    return False


def _is_mid_sentence_title(slot: "SlotDraftBuilder") -> bool:
    return (
        not slot.sentence_all_caps
        and not slot.cap_here
        and slot.tok.shape is CasingShape.TITLE
    )


def _is_high_turkish_vowel(v: str) -> bool:
    return v in ("ı", "i", "u", "ü")


def build_ordinal_inflected(digits: str, suffix: str) -> str | None:
    """An ordinal number with a suffix after its apostrophe: "3" and "de" give
    "3'üncüde", "10" and "ncu" give "10'ncu"."""
    if not digits:
        return None
    last_digit = digits[-1]
    if digits.endswith(("10", "30", "40", "60", "90")):
        last_digit = "X"
    if last_digit in "158":
        ord_base = "inci"
    elif last_digit in "27":
        ord_base = "nci"
    elif last_digit in "34":
        ord_base = "üncü"
    elif last_digit == "6":
        ord_base = "ncı"
    else:
        ord_base = "uncu"
    if suffix.startswith(("nc", "ınc", "inc", "unc", "ünc")):
        return f"{digits}'{suffix}"
    last_v = morph.last_turkish_vowel(ord_base)
    front = last_v is not None and morph.is_front_vowel(last_v)
    if suffix in ("da", "de"):
        harmonized = "de" if front else "da"
    elif suffix in ("dan", "den"):
        harmonized = "den" if front else "dan"
    else:
        harmonized = suffix
    return f"{digits}'{ord_base}{harmonized}"


def max_repeated_letter_run(s: str) -> int:
    """The length of the longest run of one repeated letter."""
    max_run = 1
    run = 1
    prev = None
    for c in s:
        if prev == c and is_letter(c):
            run += 1
            max_run = max(max_run, run)
        else:
            run = 1
        prev = c
    return max_run


def squeeze_runs(s: str, max_run: int) -> str:
    """The word with each run of a repeated letter cut to `max_run` letters."""
    return _squeeze(s, max_run, is_letter)


def squeeze_trailing_run(s: str) -> str:
    """The word with a run of its last letter cut to one letter."""
    n = len(s)
    if n < 2:
        return s
    last = s[n - 1]
    if not is_letter(last):
        return s
    cut = n - 1
    while cut > 0 and s[cut - 1] == last:
        cut -= 1
    if cut < n - 1:
        return s[: cut + 1]
    return s


def _squeeze_vowel_runs(s: str, max_run: int) -> str:
    """The word with each run of a repeated vowel cut to `max_run` letters."""
    return _squeeze(s, max_run, lambda c: c in _VOWELS)


def _squeeze(s: str, max_run: int, squeezable) -> str:
    out = []
    run = 0
    prev = None
    for c in s:
        if prev == c and squeezable(c):
            run += 1
            if run <= max_run:
                out.append(c)
        else:
            prev = c
            run = 1
            out.append(c)
    return "".join(out)


# These modules import each other, as the Rust ones do, so they're imported once this
# module's names exist, and used through their modules.
from zeyrek.normalization import generator, morph, shorthand, split_merge
