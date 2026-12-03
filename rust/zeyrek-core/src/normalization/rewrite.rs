//! The candidates of a single token from rewrite rules: colloquial suffixes and
//! haplology, proper nouns, acronyms and numerals with or without their apostrophe,
//! expressive elongation, the twins of a question clitic, and the spell checker's
//! suggestions that pass the guards. Zemberek: `SingleTokenRewriteGenerator`.

use super::generator::{
    count_diacritic_diffs, is_standalone_question_clitic, weighted_edit_cost, Generator,
    SlotDraftBuilder,
};
use super::morph::{
    is_front_vowel, is_proper_noun, last_turkish_vowel, strips_explicit_diacritic,
    strips_explicit_stem_diacritic, DETACHED_NUM_SUFFIXES, DETACHED_WORD_APOSTROPHE_SUFFIXES,
};
use super::split_merge::{harmonize_question_clitic, QUESTION_TAILS};
use super::types::{
    char_at, from, index_of, is_digit, is_digits_or_punct_only, is_letter, is_voiceless_consonant,
    len, sub, to_ascii, tr_capitalize, tr_lower, tr_upper, CasingShape, SpanToken,
    SRC_APOSTROPHE_DROP, SRC_CLITIC_SPLIT, SRC_DEASCIIFIER, SRC_ELONGATION, SRC_FORMAL_MORPH,
    SRC_INFORMAL_MORPH, SRC_OOV_APOSTROPHE, SRC_PARALLEL_1TO1, SRC_SPELLCHECK, SRC_SUFFIX_RULE,
};

const COMMON_UNITS: &[&str] = &[
    "gb", "mb", "kb", "tb", "tl", "usd", "eur", "mhz", "ghz", "mah", "kg", "gr", "mg", "cm", "mm",
    "km", "ml", "lt", "dk", "sn", "saat", "gün", "ay", "yıl", "adet",
];

const UPPERCASE_UNITS: &[&str] = &[
    "gb", "mb", "kb", "tb", "tl", "usd", "eur", "mhz", "ghz", "hd", "fps",
];

/// Words in "-cim" that are agent nouns with a possessive, not diminutives.
const REAL_AGENTIVE_CIM_WORDS: &[&str] = &[
    "öğrencim",
    "takipçim",
    "izleyicim",
    "dinleyicim",
    "okuyucum",
    "yardımcım",
    "temsilcim",
    "sunucum",
    "oyuncum",
    "yöneticim",
    "eğitimcim",
    "işçim",
    "bekçim",
    "aşçım",
    "avcım",
    "yolcum",
    "komşum",
    "ciğim",
    "cığım",
    "cuğum",
    "cüğüm",
    "çiğim",
    "çığım",
    "çuğum",
    "çüğüm",
];

const OOV_PROPER_INFLECT_SUFS: &[&str] = &[
    "dayız", "deyiz", "tayız", "teyiz", "dayım", "deyim", "tayım", "teyim", "ndaki", "ndeki",
    "daki", "deki", "taki", "teki", "lılar", "liler", "lular", "lüler", "dır", "dir", "dur", "dür",
    "tır", "tir", "tur", "tür", "ydı", "ydi", "ydu", "ydü", "dan", "den", "tan", "ten", "da", "de",
    "ta", "te", "nın", "nin", "nun", "nün", "ın", "in", "un", "ün", "ya", "ye", "yı", "yi", "yu",
    "yü", "yla", "yle", "la", "le", "li", "lı", "lu", "lü", "lik", "lık", "luk", "lük", "ler",
    "lar", "di", "dı", "du", "dü", "ti", "tı", "tu", "tü", "a", "e", "ı", "i", "u", "ü",
];

/// The derivational suffixes that the spelling rules join to a proper noun without an
/// apostrophe.
const TDK_NO_APOSTROPHE_DERIV_PREFIXES: &[&str] = &[
    "lı", "li", "lu", "lü", "lık", "lik", "luk", "lük", "lar", "ler", "ca", "ce", "ça", "çe", "cı",
    "ci", "cu", "cü", "çı", "çi", "çu", "çü", "gil", "cığ", "ciğ", "cuğ", "cüğ", "çığ", "çiğ",
    "çuğ", "çüğ", "cug", "cüg", "cım", "cim", "cum", "cüm",
];

/// Spoken stems with a dropped syllable and their written forms.
const HAPLOLOGY_STEMS: &[(&str, &str)] = &[
    ("burda", "burada"),
    ("orda", "orada"),
    ("şurda", "şurada"),
    ("nerde", "nerede"),
    ("nerden", "nereden"),
    ("burdan", "buradan"),
    ("ordan", "oradan"),
    ("şurdan", "şuradan"),
];

/// Spoken progressives without their "r", and the written forms.
const INTERNAL_PROG_PATTERNS: &[(&str, &str)] = &[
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
];

const NEG_OPT_ENDINGS: &[&str] = &[
    "miyim", "mıyım", "muyum", "müyüm", "miyiz", "mıyız", "muyuz", "müyüz",
];

const HYPOCORISTIC_ENDINGS: &[&str] =
    &["cım", "cim", "cum", "cüm", "çım", "çim", "çum", "çüm", "cm"];

pub(super) struct Rewriter;

impl Rewriter {
    pub(super) fn new() -> Rewriter {
        Rewriter
    }

    // Informal suffixes, haplology and colloquial verbs.

    pub(super) fn add_suffix_and_haplology_candidates(
        &self,
        g: &Generator,
        slot: &mut SlotDraftBuilder,
    ) {
        let tok = slot.tok;
        let low = tok.lower.as_str();
        if len(low) < 4 || tok.contains_digit() {
            return;
        }
        add_haplology_candidates(g, slot, low);
        add_foreign_phonetic_adaptation(g, slot, low);
        add_internal_progressive_candidate(g, slot, low);
        add_soft_g_dropped_candidate(g, slot, low);
        add_negative_optative_candidates(g, slot, low);
        add_hypocoristic_candidate(g, slot, low);
        add_mined_suffix_rule_candidates(g, slot, low);
    }

    // Proper nouns, acronyms, numerals and wrong apostrophes.

    pub(super) fn add_proper_acronym_and_numeral_candidates(
        &self,
        g: &Generator,
        slot: &mut SlotDraftBuilder,
    ) {
        let tok = slot.tok;
        let low = tok.lower.as_str();
        match index_of(low, '\'') {
            Some(ap) if ap > 0 && ap < len(low) - 1 => {
                add_apostrophe_cleanup_candidates(g, slot, sub(low, 0, ap), from(low, ap + 1));
            }
            Some(_) => {}
            None if tok.contains_digit() => add_alphanumeric_token_candidates(g, slot, low),
            None => {
                add_lexicon_proper_and_abbr_candidates(g, slot, low);
                add_oov_proper_or_acronym_candidates(g, slot, low);
            }
        }
    }

    // Expressive elongation, question-clitic twins and the guarded spell checker.

    pub(super) fn add_elongation_candidates(
        &self,
        g: &Generator,
        slot: &mut SlotDraftBuilder,
        expected_q: Option<char>,
        strict_known: bool,
    ) {
        let tok = slot.tok;
        let low = tok.lower.as_str();
        let max_run = max_repeated_letter_run(low);
        if max_run < 3 && is_protected_from_double_letter_squeeze(g, slot, low, strict_known) {
            return;
        }
        let m_stem_question_boundary = max_run < 3 && is_m_stem_plus_question_clitic(g, tok);
        let sq1 = if m_stem_question_boundary {
            low.to_owned()
        } else {
            squeeze_runs(low, 1)
        };
        let candidates = [
            sq1,
            squeeze_runs(low, 2),
            squeeze_trailing_run(low),
            squeeze_vowel_runs(low, 1),
        ];
        let mut unique_sq: Vec<String> = Vec::with_capacity(4);
        for cand in candidates {
            if len(&cand) >= 2 && cand != low && !unique_sq.contains(&cand) {
                unique_sq.push(cand);
            }
        }
        for sq in &unique_sq {
            if let Some(re) = g.knowledge.parallel_1_to_n.get(sq.as_str()) {
                for tc in &re.targets {
                    let surface = slot.truecase(&tc.norm_lower);
                    slot.add(
                        &surface,
                        &tc.norm_lower,
                        SRC_ELONGATION | SRC_PARALLEL_1TO1,
                        re.prob_of(&tc.norm_lower),
                        (tc.count as f64).ln_1p() as f32,
                        0.0,
                        0.35,
                        count_diacritic_diffs(sq, &tc.norm_lower),
                    );
                }
            }
            if let Some(realized) = g.morph.realize_valid_word(sq) {
                let disharmonic_sq_question = expected_q.is_some_and(|q| {
                    is_standalone_question_clitic(&realized)
                        && len(&realized) >= 2
                        && char_at(&realized, 1) != q
                });
                slot.add_truecased(
                    &realized,
                    SRC_ELONGATION,
                    if disharmonic_sq_question { 0.25 } else { 0.80 },
                    0.35,
                    count_diacritic_diffs(sq, &realized),
                );
            }
            if !is_mid_sentence_title(slot) {
                self.add_question_clitic_diacritic_twins(g, slot, sq, expected_q, 0.0, 0.0, true);
            }
        }
    }

    /// Adds the question clitic with the other high vowel of the same rounding
    /// ("mi" and "mı", "mu" and "mü").
    #[allow(clippy::too_many_arguments)]
    pub(super) fn add_question_clitic_diacritic_twins(
        &self,
        _g: &Generator,
        slot: &mut SlotDraftBuilder,
        low: &str,
        expected_q: Option<char>,
        keep_prob: f32,
        keep_log_count: f32,
        from_elongation: bool,
    ) {
        if !is_standalone_question_clitic(low) {
            return;
        }
        let cur_v = if len(low) >= 2 { char_at(low, 1) } else { '\0' };
        let Some(same_rounding_vowels) = same_rounding_high_vowels(cur_v) else {
            return;
        };
        for hv in same_rounding_vowels {
            let variant = harmonize_question_clitic(low, Some(hv));
            if !from_elongation && variant == slot.tok.lower {
                continue;
            }
            let raw_diffs = count_diacritic_diffs(low, &variant);
            let effective_diffs = raw_diffs.min(1);
            let matches_prev_harmony = expected_q == Some(hv);
            let sources = SRC_FORMAL_MORPH
                | if raw_diffs > 0 { SRC_DEASCIIFIER } else { 0 }
                | if from_elongation { SRC_ELONGATION } else { 0 }
                | if matches_prev_harmony && keep_prob > 0.0 {
                    SRC_PARALLEL_1TO1
                } else {
                    0
                };
            let par_prob = if matches_prev_harmony && !from_elongation {
                keep_prob.max(0.85)
            } else {
                0.0
            };
            let par_log_count = if matches_prev_harmony && !from_elongation {
                keep_log_count
            } else {
                0.0
            };
            let suffix_precision =
                question_twin_precision(matches_prev_harmony, from_elongation, expected_q);
            let cost =
                (if from_elongation { 0.32f32 } else { 0.0 }) + effective_diffs as f32 * 0.08;
            let surface = slot.truecase(&variant);
            slot.add(
                &surface,
                &variant,
                sources,
                par_prob,
                par_log_count,
                suffix_precision,
                cost,
                effective_diffs,
            );
        }
    }

    pub(super) fn add_guarded_spell_candidates(
        &self,
        g: &Generator,
        slot: &mut SlotDraftBuilder,
        protect_mid_title: bool,
    ) {
        let tok = slot.tok;
        let low = tok.lower.as_str();
        let cands = g.spell_checker.suggest_scored(&g.morph, low);
        let raw_neg_cue = g.morph.has_raw_negative_verb_cue(low);
        let squeezed1 = is_m_stem_plus_question_clitic(g, tok).then(|| squeeze_runs(low, 1));
        let mut added = 0;
        for sc in &cands {
            let nl = tr_lower(&sc.surface);
            if nl == low || squeezed1.as_deref() == Some(nl.as_str()) {
                continue;
            }
            if protect_mid_title && sc.edit_cost > 0.35 {
                continue;
            }
            if !g.morph.has_regular_strict_analysis(&nl) {
                continue;
            }
            if strips_explicit_diacritic(low, &nl) && sc.edit_cost > 0.65 {
                continue;
            }
            let mut edit_cost = sc.edit_cost;
            if raw_neg_cue && g.morph.summarize(&nl).verb_polarity >= 0 {
                edit_cost += 0.55;
            }
            slot.add_truecased(&nl, SRC_SPELLCHECK, 0.0, edit_cost, sc.diacritic_diffs);
            added += 1;
            if added >= 5 {
                return;
            }
        }
    }
}

fn add_haplology_candidates(g: &Generator, slot: &mut SlotDraftBuilder, low: &str) {
    for &(bad, good) in HAPLOLOGY_STEMS {
        if low.starts_with(bad) || slot.tok.ascii.starts_with(&to_ascii(bad)) {
            let candidate = format!("{good}{}", from(low, len(bad)));
            if let Some(realized) = g.morph.realize_valid_word(&candidate) {
                slot.add_truecased_auto_cost(&realized, SRC_SUFFIX_RULE, 0.92);
            }
        }
    }
}

/// Adapts a foreign "x" to "ks" and "w" to "v" ("indexlenmesini" to "indekslenmesini").
fn add_foreign_phonetic_adaptation(g: &Generator, slot: &mut SlotDraftBuilder, low: &str) {
    if len(low) < 5 || (!low.contains('x') && !low.contains('w')) || is_mid_sentence_title(slot) {
        return;
    }
    let adapted = low.replace('x', "ks").replace('w', "v");
    if let Some(realized) = g.morph.realize_valid_word(&adapted) {
        slot.add_truecased(
            &realized,
            SRC_SUFFIX_RULE,
            0.88,
            weighted_edit_cost(low, &realized),
            count_diacritic_diffs(&adapted, &realized),
        );
    }
}

/// Restores the dropped "r" of a progressive inside a word ("geliyomuş" to "geliyormuş").
fn add_internal_progressive_candidate(g: &Generator, slot: &mut SlotDraftBuilder, low: &str) {
    if len(low) < 6 || index_of(low, 'o').map_or(true, |i| i < 2) {
        return;
    }
    let Some(prog) = expand_internal_informal_progressive(low) else {
        return;
    };
    if let Some(realized) = g.morph.realize_valid_word(&prog) {
        if !strips_explicit_stem_diacritic(low, &realized) {
            slot.add_truecased(
                &realized,
                SRC_SUFFIX_RULE | SRC_INFORMAL_MORPH,
                0.90,
                weighted_edit_cost(low, &realized),
                count_diacritic_diffs(&prog, &realized),
            );
        }
    }
}

/// Restores the spoken "ğ" dropped between two vowels ("oynadıım" to "oynadığım").
fn add_soft_g_dropped_candidate(g: &Generator, slot: &mut SlotDraftBuilder, low: &str) {
    let chars: Vec<char> = low.chars().collect();
    if chars.len() < 5 {
        return;
    }
    let mut k = 2;
    while k + 2 < chars.len() {
        let v = chars[k];
        if v == chars[k + 1] && is_high_turkish_vowel(v) {
            let g_cand = format!("{}ğ{}", sub(low, 0, k + 1), from(low, k + 1));
            if let Some(realized) = g.morph.realize_valid_word(&g_cand) {
                if realized.contains('ğ') && !strips_explicit_stem_diacritic(low, &realized) {
                    slot.add_truecased(
                        &realized,
                        SRC_SUFFIX_RULE | SRC_INFORMAL_MORPH,
                        0.88,
                        weighted_edit_cost(low, &realized),
                        count_diacritic_diffs(&g_cand, &realized),
                    );
                }
            }
            return;
        }
        k += 1;
    }
}

/// Expands the spoken first-person negative optative and progressive ("almiyim" to
/// "almayayım").
fn add_negative_optative_candidates(g: &Generator, slot: &mut SlotDraftBuilder, low: &str) {
    if len(low) < 6 {
        return;
    }
    let Some(ending) = NEG_OPT_ENDINGS.iter().find(|e| low.ends_with(*e)) else {
        return;
    };
    let v_stem = sub(low, 0, len(low) - len(ending));
    if len(v_stem) < 2 || !g.morph.is_verb_root_candidate(v_stem) {
        return;
    }
    let formal_tails: &[&str] = if ending.ends_with('z') {
        &["mayalım", "meyelim"]
    } else {
        &[
            "mayayım", "meyeyim", "mıyorum", "miyorum", "muyorum", "müyorum",
        ]
    };
    for ft in formal_tails {
        let Some(realized) = g.morph.realize_valid_word(&format!("{v_stem}{ft}")) else {
            continue;
        };
        if strips_explicit_stem_diacritic(low, &realized) {
            continue;
        }
        let stem_check_len = len(v_stem).min(len(&realized));
        slot.add_truecased(
            &realized,
            SRC_SUFFIX_RULE | SRC_INFORMAL_MORPH,
            if ft.ends_with("yorum") { 0.80 } else { 0.90 },
            weighted_edit_cost(low, &realized),
            count_diacritic_diffs(v_stem, sub(&realized, 0, stem_check_len)),
        );
    }
}

/// Expands a spoken diminutive ("annecim" to "anneciğim").
fn add_hypocoristic_candidate(g: &Generator, slot: &mut SlotDraftBuilder, low: &str) {
    if len(low) < 5 {
        return;
    }
    let Some((stem, hyp)) = expand_hypocoristic(g, low) else {
        return;
    };
    let force_title = g.morph.is_strict_proper_or_abbr_only(&stem)
        || g.knowledge.is_known_proper_or_acronym_stem(&stem);
    let surface = if force_title && !slot.sentence_all_caps {
        tr_capitalize(&hyp)
    } else {
        slot.truecase(&hyp)
    };
    slot.add_rule(
        &surface,
        &hyp,
        SRC_SUFFIX_RULE,
        0.88,
        weighted_edit_cost(low, &hyp),
        count_diacritic_diffs(low, &hyp),
    );
}

fn add_mined_suffix_rule_candidates(g: &Generator, slot: &mut SlotDraftBuilder, low: &str) {
    let n = len(low);
    let Some(rules) = g
        .knowledge
        .suffix_rules
        .get(&char_at(low, n - 1).to_string())
    else {
        return;
    };
    let mut added = 0;
    for sr in rules {
        let raw_len = len(&sr.raw_suffix);
        if n <= raw_len + 1 || !low.ends_with(sr.raw_suffix.as_str()) {
            continue;
        }
        let stem = sub(low, 0, n - raw_len);
        let Some(realized) = g
            .morph
            .realize_valid_word(&format!("{stem}{}", sr.norm_suffix))
        else {
            continue;
        };
        if strips_explicit_stem_diacritic(low, &realized) {
            continue;
        }
        let surface = slot.truecase(&realized);
        slot.add(
            &surface,
            &realized,
            SRC_SUFFIX_RULE,
            0.0,
            (sr.support as f64).ln_1p() as f32,
            sr.precision,
            weighted_edit_cost(low, &realized),
            count_diacritic_diffs(low, &realized),
        );
        added += 1;
        if added >= 4 {
            return;
        }
    }
}

fn expand_internal_informal_progressive(low: &str) -> Option<String> {
    for &(bad, good) in INTERNAL_PROG_PATTERNS {
        if let Some(idx) = last_index_of_str(low, bad).filter(|&i| i >= 2) {
            return Some(format!(
                "{}{good}{}",
                sub(low, 0, idx),
                from(low, idx + len(bad))
            ));
        }
    }
    None
}

/// The stem of a spoken diminutive and the written diminutive.
fn expand_hypocoristic(g: &Generator, low: &str) -> Option<(String, String)> {
    if REAL_AGENTIVE_CIM_WORDS.contains(&low) || g.knowledge.clean_lm.unigram_count(low) >= 25 {
        return None;
    }
    for end in HYPOCORISTIC_ENDINGS {
        if !low.ends_with(end) || len(low) - len(end) < 3 {
            continue;
        }
        let raw_stem = sub(low, 0, len(low) - len(end));
        let stem = g
            .morph
            .realize_valid_word(raw_stem)
            .unwrap_or_else(|| raw_stem.to_owned());
        let last_v = last_turkish_vowel(&stem)?;
        let cons = if is_voiceless_consonant(char_at(&stem, len(&stem) - 1)) {
            "ç"
        } else {
            "c"
        };
        let suffix = match last_v {
            'e' | 'i' => "iğim",
            'ö' | 'ü' => "üğüm",
            'o' | 'u' => "uğum",
            _ => "ığım",
        };
        let hyp = format!("{stem}{cons}{suffix}");
        return Some((stem, hyp));
    }
    None
}

/// Drops a wrong apostrophe ("azerice'ye" to "Azericeye", "altın'ın" to "altının").
fn add_apostrophe_cleanup_candidates(
    g: &Generator,
    slot: &mut SlotDraftBuilder,
    stem: &str,
    tail: &str,
) {
    if is_digits_or_punct_only(stem) {
        return;
    }
    let tok = slot.tok;
    let joined = format!("{stem}{tail}");
    let is_acronym = g.knowledge.is_known_acronym_stem(stem);

    for a in g.morph.strict_analyses(&joined).iter() {
        if !g.morph.is_known_lexical(a) {
            continue;
        }
        if is_proper_noun(&a.item)
            && !g.morph.proper_noun_takes_apostrophe(a)
            && !is_acronym
            && !(tok.shape == CasingShape::Upper && !slot.sentence_all_caps)
        {
            if let Some(fmt) = g.morph.format_proper_or_abbr(a, None) {
                if !fmt.contains('\'') {
                    let fl = tr_lower(&fmt);
                    slot.add_rule(
                        &fmt,
                        &fl,
                        SRC_APOSTROPHE_DROP | SRC_FORMAL_MORPH,
                        0.92,
                        0.15,
                        count_diacritic_diffs(&joined, &fl),
                    );
                }
            }
        }
    }

    if is_acronym {
        return;
    }
    if g.morph.has_regular_strict_analysis(&joined) {
        let common_lower = is_predominantly_lower_stem(g, stem, 5);
        if common_lower || tok.shape == CasingShape::Lower {
            let surface = if slot.cap_here {
                tr_capitalize(&joined)
            } else {
                joined.clone()
            };
            slot.add_rule(
                &surface,
                &joined,
                SRC_APOSTROPHE_DROP | SRC_FORMAL_MORPH,
                if common_lower { 0.85 } else { 0.55 },
                0.20,
                0,
            );
        }
    } else if starts_with_no_apostrophe_deriv(tail) {
        let cand_low = format!("{stem}{}", assimilate_derivational_tail(stem, tail));
        let surface = format_derived_word_without_apostrophe(g, slot, stem, &cand_low);
        slot.add_rule(
            &surface,
            &cand_low,
            SRC_APOSTROPHE_DROP,
            0.86,
            0.18,
            count_diacritic_diffs(&joined, &cand_low),
        );
    }
}

fn format_derived_word_without_apostrophe(
    g: &Generator,
    slot: &SlotDraftBuilder,
    stem: &str,
    cand_low: &str,
) -> String {
    let keep_lower_unless_start = is_predominantly_lower_stem(g, stem, 4)
        || (slot.tok.shape == CasingShape::Lower
            && !g.knowledge.is_known_proper_or_acronym_stem(stem));
    if keep_lower_unless_start && !slot.cap_here {
        cand_low.to_owned()
    } else {
        tr_capitalize(cand_low)
    }
}

fn is_predominantly_lower_stem(g: &Generator, stem: &str, min_lower_count: u32) -> bool {
    g.knowledge.lookup_casing(stem).is_some_and(|cc| {
        cc.lower >= min_lower_count
            && u64::from(cc.lower)
                > (u64::from(cc.title) + u64::from(cc.upper) + u64::from(cc.apostrophe_stem)) * 2
    })
}

/// Handles digits glued to a unit or a suffix ("16gb" to "16 GB", "2024te" to
/// "2024'te").
fn add_alphanumeric_token_candidates(g: &Generator, slot: &mut SlotDraftBuilder, low: &str) {
    let d_end = low.chars().take_while(|&c| is_digit(c)).count();
    if d_end > 0 && d_end < len(low) {
        add_leading_digits_candidates(g, slot, sub(low, 0, d_end), from(low, d_end));
    } else if d_end == 0 {
        add_alphanumeric_stem_suffix_candidate(slot, low);
    }
}

fn add_leading_digits_candidates(
    g: &Generator,
    slot: &mut SlotDraftBuilder,
    num_part: &str,
    rest: &str,
) {
    if rest.starts_with('.') && len(rest) > 1 {
        if let Some(ord) = build_ordinal_inflected(num_part, from(rest, 1)) {
            slot.add_rule(&ord, &ord, SRC_OOV_APOSTROPHE, 0.90, 0.2, 0);
        }
        return;
    }
    if COMMON_UNITS.contains(&rest) {
        let split_unit = format!("{num_part} {}", format_measurement_unit(rest));
        slot.add_rule(
            &split_unit,
            &tr_lower(&split_unit),
            SRC_CLITIC_SPLIT,
            0.90,
            0.2,
            0,
        );
        return;
    }
    if DETACHED_NUM_SUFFIXES.contains(&rest) {
        let joined = format!("{num_part}'{rest}");
        slot.add_rule(&joined, &joined, SRC_OOV_APOSTROPHE, 0.88, 0.2, 0);
        return;
    }
    if is_tech_model_unit_plus_suffix(rest) {
        let unit = char_at(rest, 0);
        let unit_surface = if unit == 's' {
            's'
        } else {
            unit.to_ascii_uppercase()
        };
        let joined_surface = format!("{num_part}{unit_surface}'{}", from(rest, 1));
        slot.add_rule(
            &joined_surface,
            &tr_lower(&joined_surface),
            SRC_OOV_APOSTROPHE,
            0.86,
            0.2,
            0,
        );
        return;
    }
    if len(rest) >= 2 {
        if let Some(real_word) = g.morph.realize_valid_word(rest) {
            let split = format!("{num_part} {real_word}");
            slot.add_rule(
                &split,
                &split,
                SRC_CLITIC_SPLIT,
                0.85,
                0.2,
                count_diacritic_diffs(rest, &real_word),
            );
        }
    }
}

fn format_measurement_unit(unit_lower: &str) -> String {
    if UPPERCASE_UNITS.contains(&unit_lower) {
        tr_upper(unit_lower)
    } else if unit_lower == "mah" {
        "mAh".to_owned()
    } else {
        unit_lower.to_owned()
    }
}

/// Whether a rest after digits is a model unit letter and a suffix, as in "5g'ye".
fn is_tech_model_unit_plus_suffix(rest: &str) -> bool {
    len(rest) >= 2
        && matches!(char_at(rest, 0), 's' | 'g' | 'k' | 'd')
        && DETACHED_WORD_APOSTROPHE_SUFFIXES.contains(&from(rest, 1))
}

/// Handles an alphanumeric brand with a glued case suffix ("tv8e" to "TV8'e").
fn add_alphanumeric_stem_suffix_candidate(slot: &mut SlotDraftBuilder, low: &str) {
    let Some(last_digit) = low
        .chars()
        .enumerate()
        .filter(|&(_, c)| is_digit(c))
        .map(|(k, _)| k)
        .last()
    else {
        return;
    };
    if !(1..=5).contains(&last_digit) || last_digit >= len(low) - 1 {
        return;
    }
    let stem = sub(low, 0, last_digit + 1);
    let suffix = from(low, last_digit + 1);
    if DETACHED_NUM_SUFFIXES.contains(&suffix) {
        slot.add_rule(
            &format!("{}'{suffix}", tr_upper(stem)),
            &format!("{stem}'{suffix}"),
            SRC_OOV_APOSTROPHE,
            0.86,
            0.2,
            0,
        );
    }
}

fn add_lexicon_proper_and_abbr_candidates(g: &Generator, slot: &mut SlotDraftBuilder, low: &str) {
    for a in g.morph.strict_analyses(low).iter() {
        if !g.morph.is_known_lexical(a) || a.suffix.is_empty() {
            continue;
        }
        if !is_proper_noun(&a.item) && a.item.secondary_pos != "Abbrv" {
            continue;
        }
        if let Some(formatted) = g.morph.format_proper_or_abbr(a, None) {
            if formatted != slot.tok.surface {
                let fl = tr_lower(&formatted);
                slot.add_rule(
                    &formatted,
                    &fl,
                    SRC_OOV_APOSTROPHE,
                    0.85,
                    0.15,
                    count_diacritic_diffs(low, &fl),
                );
            }
        }
    }
}

/// Handles an unknown brand or acronym with a suffix ("ramdi" to "RAM'di", "akpli" to
/// "AKP'li").
fn add_oov_proper_or_acronym_candidates(g: &Generator, slot: &mut SlotDraftBuilder, low: &str) {
    let n = len(low);
    if !(4..=20).contains(&n) {
        return;
    }
    let tok = slot.tok;
    let regular_word = g.morph.has_regular_strict_analysis(low);
    for suffix in OOV_PROPER_INFLECT_SUFS {
        if n < len(suffix) + 2 || !low.ends_with(suffix) {
            continue;
        }
        let stem_low = sub(low, 0, n - len(suffix));
        let is_acronym = g.knowledge.is_known_acronym_stem(stem_low);
        if is_acronym_only_suffix(suffix) && !is_acronym {
            continue;
        }
        if tok.shape == CasingShape::Lower && super::shorthand::is_curated_shorthand(low) {
            continue;
        }
        if regular_word && !is_acronym {
            continue;
        }
        let known_proper = is_acronym || g.knowledge.is_known_proper_or_acronym_stem(stem_low);
        let mid_sentence_title_oov = !known_proper
            && !slot.cap_here
            && tok.shape == CasingShape::Title
            && len(stem_low) >= 3
            && !g.morph.has_regular_strict_analysis(stem_low);
        if known_proper || mid_sentence_title_oov {
            let cand_low = format!("{stem_low}'{suffix}");
            let cand_surface = if is_acronym {
                format!("{}'{suffix}", tr_upper(stem_low))
            } else {
                slot.truecase(&cand_low)
            };
            let precision = if is_acronym {
                0.86
            } else if known_proper {
                0.80
            } else {
                0.72
            };
            slot.add_rule(
                &cand_surface,
                &cand_low,
                SRC_OOV_APOSTROPHE,
                precision,
                0.22,
                0,
            );
            return;
        }
    }
}

fn is_acronym_only_suffix(suffix: &str) -> bool {
    ["li", "lı", "lu", "lü"]
        .iter()
        .any(|p| suffix.starts_with(p))
        || suffix == "ler"
        || suffix == "lar"
}

fn starts_with_no_apostrophe_deriv(tail: &str) -> bool {
    TDK_NO_APOSTROPHE_DERIV_PREFIXES
        .iter()
        .any(|p| tail.starts_with(p))
}

/// The derivational tail with "c" hardened to "ç" after a voiceless consonant and a
/// "g" softened to "ğ" in "-cığ".
fn assimilate_derivational_tail(stem: &str, tail: &str) -> String {
    if stem.is_empty() || tail.is_empty() {
        return tail.to_owned();
    }
    let voiceless = is_voiceless_consonant(char_at(stem, len(stem) - 1));
    for (raw, soft, hard) in [
        ("cug", "cuğ", "çuğ"),
        ("cüg", "cüğ", "çüğ"),
        ("cig", "ciğ", "çiğ"),
        ("cıg", "cığ", "çığ"),
    ] {
        if tail.starts_with(raw) {
            return format!("{}{}", if voiceless { hard } else { soft }, from(tail, 3));
        }
    }
    if voiceless && tail.starts_with('c') {
        return format!("ç{}", from(tail, 1));
    }
    tail.to_owned()
}

fn is_protected_from_double_letter_squeeze(
    g: &Generator,
    slot: &SlotDraftBuilder,
    low: &str,
    strict_known: bool,
) -> bool {
    if strict_known
        || len(low) <= 3
        || g.morph.is_strict_proper_or_abbr_only(low)
        || g.knowledge.is_known_proper_or_acronym_stem(low)
    {
        return true;
    }
    if slot.sentence_all_caps {
        return false;
    }
    let shape = slot.tok.shape;
    shape == CasingShape::Upper || (!slot.cap_here && shape == CasingShape::Title)
}

fn same_rounding_high_vowels(vowel: char) -> Option<[char; 2]> {
    match vowel {
        'i' | 'ı' => Some(['i', 'ı']),
        'u' | 'ü' => Some(['u', 'ü']),
        _ => None,
    }
}

fn question_twin_precision(
    matches_prev_harmony: bool,
    from_elongation: bool,
    expected_q: Option<char>,
) -> f32 {
    if matches_prev_harmony {
        0.92
    } else if from_elongation && expected_q.is_none() {
        0.78
    } else {
        0.0
    }
}

/// Whether a token is a word ending in "m" glued to a question clitic, as in
/// "tamammı", so that its double "m" isn't squeezed.
fn is_m_stem_plus_question_clitic(g: &Generator, tok: &SpanToken) -> bool {
    let low = tok.lower.as_str();
    QUESTION_TAILS.iter().any(|qt| {
        if len(low) < len(qt) + 3 || !(low.ends_with(qt) || tok.ascii.ends_with(&to_ascii(qt))) {
            return false;
        }
        let raw_head = sub(low, 0, len(low) - len(qt));
        raw_head.ends_with('m')
            && (g.morph.has_regular_strict_analysis(raw_head)
                || g.morph.realize_valid_word(raw_head).is_some())
    })
}

fn is_mid_sentence_title(slot: &SlotDraftBuilder) -> bool {
    !slot.sentence_all_caps && !slot.cap_here && slot.tok.shape == CasingShape::Title
}

fn is_high_turkish_vowel(v: char) -> bool {
    matches!(v, 'ı' | 'i' | 'u' | 'ü')
}

/// The character index of the last occurrence of `needle` in `s`.
fn last_index_of_str(s: &str, needle: &str) -> Option<usize> {
    s.rfind(needle).map(|byte| s[..byte].chars().count())
}

/// An ordinal number with a suffix after its apostrophe: "3" and "de" give
/// "3'üncüde", "10" and "ncu" give "10'ncu".
pub(super) fn build_ordinal_inflected(digits: &str, suffix: &str) -> Option<String> {
    if digits.is_empty() {
        return None;
    }
    let mut last_digit = char_at(digits, len(digits) - 1);
    if ["10", "30", "40", "60", "90"]
        .iter()
        .any(|t| digits.ends_with(t))
    {
        last_digit = 'X';
    }
    let ord_base = match last_digit {
        '1' | '5' | '8' => "inci",
        '2' | '7' => "nci",
        '3' | '4' => "üncü",
        '6' => "ncı",
        _ => "uncu",
    };
    if ["nc", "ınc", "inc", "unc", "ünc"]
        .iter()
        .any(|p| suffix.starts_with(p))
    {
        return Some(format!("{digits}'{suffix}"));
    }
    let front = last_turkish_vowel(ord_base).is_some_and(is_front_vowel);
    let harmonized = match suffix {
        "da" | "de" => {
            if front {
                "de"
            } else {
                "da"
            }
        }
        "dan" | "den" => {
            if front {
                "den"
            } else {
                "dan"
            }
        }
        _ => suffix,
    };
    Some(format!("{digits}'{ord_base}{harmonized}"))
}

/// The length of the longest run of one repeated letter.
pub(super) fn max_repeated_letter_run(s: &str) -> usize {
    let mut max_run = 1;
    let mut run = 1;
    let mut prev = None;
    for c in s.chars() {
        if prev == Some(c) && is_letter(c) {
            run += 1;
            max_run = max_run.max(run);
        } else {
            run = 1;
        }
        prev = Some(c);
    }
    max_run
}

/// The word with each run of a repeated letter cut to `max_run` letters.
pub(super) fn squeeze_runs(s: &str, max_run: usize) -> String {
    squeeze(s, max_run, is_letter)
}

/// The word with a run of its last letter cut to one letter.
pub(super) fn squeeze_trailing_run(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let n = chars.len();
    if n < 2 {
        return s.to_owned();
    }
    let last = chars[n - 1];
    if !is_letter(last) {
        return s.to_owned();
    }
    let mut cut = n - 1;
    while cut > 0 && chars[cut - 1] == last {
        cut -= 1;
    }
    if cut < n - 1 {
        chars[..=cut].iter().collect()
    } else {
        s.to_owned()
    }
}

/// The word with each run of a repeated vowel cut to `max_run` letters.
fn squeeze_vowel_runs(s: &str, max_run: usize) -> String {
    squeeze(s, max_run, |c| "aeıioöuü".contains(c))
}

fn squeeze(s: &str, max_run: usize, squeezable: impl Fn(char) -> bool) -> String {
    let mut out = String::with_capacity(s.len());
    let mut run = 0;
    let mut prev = None;
    for c in s.chars() {
        if prev == Some(c) && squeezable(c) {
            run += 1;
            if run <= max_run {
                out.push(c);
            }
        } else {
            prev = Some(c);
            run = 1;
            out.push(c);
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn squeezes_runs_of_letters() {
        assert_eq!(squeeze_runs("çoooook", 1), "çok");
        assert_eq!(squeeze_runs("çoooook", 2), "çook");
        assert_eq!(squeeze_runs("1111aa", 1), "1111a");
        assert_eq!(squeeze_trailing_run("yaaaa"), "ya");
        assert_eq!(squeeze_trailing_run("aaab"), "aaab");
        assert_eq!(squeeze_trailing_run("ab!!"), "ab!!");
        assert_eq!(squeeze_vowel_runs("gelllmeeee", 1), "gelllme");
    }

    #[test]
    fn measures_letter_runs() {
        assert_eq!(max_repeated_letter_run(""), 1);
        assert_eq!(max_repeated_letter_run("abc"), 1);
        assert_eq!(max_repeated_letter_run("caaanım"), 3);
        assert_eq!(max_repeated_letter_run("2000"), 1);
    }

    #[test]
    fn builds_inflected_ordinals() {
        assert_eq!(
            build_ordinal_inflected("3", "da").as_deref(),
            Some("3'üncüde")
        );
        assert_eq!(
            build_ordinal_inflected("6", "dan").as_deref(),
            Some("6'ncıdan")
        );
        assert_eq!(
            build_ordinal_inflected("10", "ncu").as_deref(),
            Some("10'ncu")
        );
        assert_eq!(
            build_ordinal_inflected("40", "de").as_deref(),
            Some("40'uncuda")
        );
        assert_eq!(
            build_ordinal_inflected("1", "si").as_deref(),
            Some("1'incisi")
        );
        assert_eq!(build_ordinal_inflected("", "de"), None);
    }

    #[test]
    fn assimilates_derivational_tails() {
        assert_eq!(assimilate_derivational_tail("kitap", "cı"), "çı");
        assert_eq!(assimilate_derivational_tail("ev", "cig"), "ciğ");
        assert_eq!(assimilate_derivational_tail("at", "cugum"), "çuğum");
        assert_eq!(assimilate_derivational_tail("ev", "ler"), "ler");
    }

    #[test]
    fn expands_internal_progressives() {
        assert_eq!(
            expand_internal_informal_progressive("geliyomuş").as_deref(),
            Some("geliyormuş")
        );
        assert_eq!(
            expand_internal_informal_progressive("gidiodum").as_deref(),
            Some("gidiyordum")
        );
        assert_eq!(expand_internal_informal_progressive("iod"), None);
    }
}
