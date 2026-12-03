//! Candidates that split one token into two words, such as a glued clitic ("bende"
//! to "ben de") or an open compound, and arcs that merge two or three tokens into one
//! word. Zemberek: `SplitMergeSpanGenerator`.

use super::generator::{
    count_diacritic_diffs, has_ascii_ambiguous_chars, has_explicit_turkish_diacritics, Generator,
    SlotDraftBuilder,
};
use super::knowledge::CTX_SENT_TITLE_NOISY;
use super::morph::{
    is_abbreviation, is_front_vowel, is_proper_noun, last_turkish_vowel,
    strips_explicit_stem_diacritic, DETACHED_NUM_SUFFIXES, DETACHED_WORD_APOSTROPHE_SUFFIXES,
};
use super::rewrite::build_ordinal_inflected;
use super::types::{
    char_at, from, index_of, is_all_digits, is_digit, is_letter, is_lower, is_upper,
    is_voiceless_consonant, len, sub, to_ascii, tr_capitalize, tr_lower, tr_upper, CasingShape,
    SpanArc, SpanToken, HEAD_SYNTAX_FINITE_OR_CONVERB, SRC_APOSTROPHE_DROP, SRC_CLITIC_SPLIT,
    SRC_COMPOUND_MERGE, SRC_DEASCIIFIER, SRC_INFORMAL_MORPH, SRC_NUMERAL_JOIN, SRC_OOV_APOSTROPHE,
    SRC_PARALLEL_MERGE,
};
use crate::TokenType;

/// The question clitic and its personal and past forms. Some callers return on the
/// first tail that matches, so the order matters.
pub(super) const QUESTION_TAILS: &[&str] = &[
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
];

pub(super) const LOC_OR_ABL_PARTICLES: &[&str] =
    &["de", "da", "te", "ta", "den", "dan", "ten", "tan"];

const LOCATIVE_CLITIC_TAILS: &[&str] = &["de", "da", "te", "ta"];

/// Words that end in "ki" without a conjunction "ki" in them.
const LEXICAL_KI_WORDS: &[&str] = &[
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
];

const NON_SPLITTABLE_LOC_ADVERBS: &[&str] = &["işte", "elbette", "adeta", "birlikte"];

const BLOCKED_LOCATIVE_MERGES: &[&str] = &["yada", "bide", "birde", "hemde"];

const CLOSED_COMPOUND_PREFIXES: &[&str] = &[
    "hiçbir", "birkaç", "birçok", "herhangi", "birbiri", "vazgeç", "başvur", "öngör", "varsay",
];

/// Suffixes other than the locative and ablative that a proper noun takes after an
/// apostrophe, or without one for the derivational ones.
const DETACHED_PROPER_NONLOC_SUFFIXES: &[&str] = &[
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
];

/// Past, evidential and conditional copulas written apart from their word.
const SPLIT_COPULA_TAILS: &[&str] = &[
    "dı", "di", "du", "dü", "tı", "ti", "tu", "tü", "dım", "dim", "dum", "düm", "tım", "tim",
    "tum", "tüm", "dın", "din", "dun", "dün", "tın", "tin", "tun", "tün", "dık", "dik", "duk",
    "dük", "tık", "tik", "tuk", "tük", "mış", "miş", "muş", "müş", "ydı", "ydi", "ydu", "ydü",
    "sa", "se", "ysa", "yse",
];

/// Case suffixes after which an unknown head can be a proper noun or an acronym.
const SPLIT_HEAD_PROPER_SUFS: &[&str] = &[
    "nın", "nin", "nun", "nün", "ın", "in", "un", "ün", "ya", "ye", "yı", "yi", "yu", "yü", "da",
    "de", "ta", "te", "dan", "den", "tan", "ten", "yla", "yle", "la", "le", "a", "e", "ı", "i",
    "u", "ü",
];

const SEY_PREFIXES: &[&str] = &[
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
];

const BIR_YER_DAHA_PREFIXES: &[&str] = &["biryer", "biyer", "bıyer", "birdaha", "bidaha", "bıdaha"];

const QUANTIFIED_COUNT_NOUNS: &[&str] = &["gün", "ay", "yıl", "kez", "kere", "defa"];

const COUNT_MODIFIERS: &[&str] = &[
    "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz", "on", "kaç", "birkaç",
];

const PARTICIPLE_SUFFIXES: &[&str] = &[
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
];

/// The head word of a split: its spelling when it's a proper noun written its own way,
/// and its lowercase form.
struct SplitHead {
    custom_surface: Option<String>,
    norm_lower: String,
    is_proper: bool,
}

impl SplitHead {
    fn plain(norm_lower: String) -> SplitHead {
        SplitHead {
            custom_surface: None,
            norm_lower,
            is_proper: false,
        }
    }
}

/// Whether the first token of a merge is an acronym, or a proper noun or an acronym.
struct StemClassification {
    is_known_acronym: bool,
    is_proper_or_acronym: bool,
}

/// The tokens that a merge starts at and the arcs it adds to.
struct MergeContext<'a> {
    g: &'a Generator,
    tokens: &'a [SpanToken],
    index: usize,
    cap_here: bool,
    sentence_all_caps: bool,
    noisy_only_context: u32,
    out: &'a mut Vec<SpanArc>,
}

impl MergeContext<'_> {
    fn first(&self) -> &SpanToken {
        &self.tokens[self.index]
    }

    fn truecase_from_first(&self, norm_lower: &str) -> String {
        let t1 = self.first();
        self.g.knowledge.truecase(
            norm_lower,
            t1.shape,
            &t1.surface,
            self.cap_here,
            self.sentence_all_caps,
            &self.g.morph,
            self.noisy_only_context,
        )
    }

    #[allow(clippy::too_many_arguments)]
    fn add_arc(
        &mut self,
        span_len: usize,
        norm_surface: &str,
        norm_lower: &str,
        sources: u32,
        parallel_prob: f32,
        parallel_log_count: f32,
        suffix_precision: f32,
        edit_cost: f32,
        diacritic_diffs: i32,
    ) -> &mut SpanArc {
        let arc = self.g.build_direct_arc(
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
        );
        self.out.push(arc);
        self.out.last_mut().expect("an arc was just added")
    }

    fn add_rule_arc(
        &mut self,
        span_len: usize,
        norm_surface: &str,
        norm_lower: &str,
        sources: u32,
        suffix_precision: f32,
        edit_cost: f32,
    ) {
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
        );
    }
}

pub(super) struct SplitMerger;

impl SplitMerger {
    pub(super) fn new() -> SplitMerger {
        SplitMerger
    }

    /// Adds the arcs that merge the token at `i` with the one or two after it.
    #[allow(clippy::too_many_arguments)]
    pub(super) fn add_multi_token_merges(
        &self,
        g: &Generator,
        tokens: &[SpanToken],
        i: usize,
        cap_here: bool,
        sentence_all_caps: bool,
        context: u32,
        out: &mut Vec<SpanArc>,
    ) {
        let n = tokens.len();
        let mut ctx = MergeContext {
            g,
            tokens,
            index: i,
            cap_here,
            sentence_all_caps,
            noisy_only_context: context & CTX_SENT_TITLE_NOISY,
            out,
        };
        if i + 2 < n {
            add_three_token_merges(&mut ctx);
        }
        if i + 1 >= n {
            return;
        }
        let t1 = &tokens[i];
        let t2 = &tokens[i + 1];
        let orphans_adjacent_third = is_orphaning_adjacent_third_token(tokens, i);
        let syntactically_blocked = is_syntactically_blocked_merge(tokens, i, &t1.lower, &t2.lower);
        if !orphans_adjacent_third && !syntactically_blocked {
            add_two_token_parallel_merges(&mut ctx, t1, t2);
        }
        add_detached_numeral_two_token_merge(&mut ctx, t1, t2);
        add_detached_word_two_token_merges(&mut ctx, t1, t2, syntactically_blocked);
    }

    /// Adds the candidates that split the slot's token into two words.
    pub(super) fn add_ambiguity_preserving_splits(
        &self,
        g: &Generator,
        slot: &mut SlotDraftBuilder,
        strict_known: bool,
    ) {
        let tok = slot.tok;
        let low = tok.lower.as_str();
        let n = len(low);
        if n < 3 {
            return;
        }
        if n == 3 && !tok.contains_digit() {
            add_short_pronoun_splits(slot, low);
            return;
        }
        let ap = index_of(low, '\'');
        if let Some(ap) = ap.filter(|&a| a > 0 && a < n - 1) {
            add_apostrophe_clitic_splits(slot, sub(low, 0, ap), from(low, ap + 1));
            return;
        }
        if tok.contains_digit() || ap.is_some() {
            return;
        }
        add_camel_case_run_on_split(g, slot);
        let has_valid_single_word = strict_known || slot.has_valid_single_word_draft();
        add_locative_clitic_splits(g, slot, has_valid_single_word);
        add_question_clitic_splits(g, slot);
        add_conjunction_ki_splits(g, slot);
        add_enclitic_ya_split(g, slot, strict_known);
        add_fixed_prefix_splits(g, slot, strict_known);
        add_clean_bigram_compound_splits(g, slot, strict_known);
        add_glued_two_word_split(g, slot, strict_known);
    }
}

fn add_short_pronoun_splits(slot: &mut SlotDraftBuilder, low: &str) {
    if low == "oda" {
        slot.add_truecased("o da", SRC_CLITIC_SPLIT, 0.0, 0.20, 0);
    } else if low == "omu" {
        slot.add_truecased("o mu", SRC_CLITIC_SPLIT, 0.88, 0.18, 0);
    }
}

/// Splits a clitic written after an apostrophe, as in "Ali'de geldi" for "Ali de".
fn add_apostrophe_clitic_splits(slot: &mut SlotDraftBuilder, stem_low: &str, tail_low: &str) {
    let numeric_stem = is_all_digits(stem_low);
    if LOCATIVE_CLITIC_TAILS.contains(&tail_low) {
        if !numeric_stem {
            let clitic = harmonized_de_da_clitic(stem_low);
            slot.add_truecased(
                &format!("{stem_low} {clitic}"),
                SRC_CLITIC_SPLIT | SRC_APOSTROPHE_DROP,
                0.0,
                0.24,
                0,
            );
        }
        return;
    }
    if is_doubled_locative_tail(tail_low) {
        let split_low = format!("{stem_low}'{} {}", sub(tail_low, 0, 2), from(tail_low, 2));
        let split_surface = if numeric_stem {
            split_low.clone()
        } else {
            slot.truecase(&split_low)
        };
        slot.add_rule(&split_surface, &split_low, SRC_CLITIC_SPLIT, 0.90, 0.18, 0);
        return;
    }
    if QUESTION_TAILS.contains(&tail_low) && !numeric_stem {
        let qt = harmonize_question_clitic(tail_low, last_turkish_vowel(stem_low));
        slot.add_truecased(
            &format!("{stem_low} {qt}"),
            SRC_CLITIC_SPLIT | SRC_APOSTROPHE_DROP,
            0.90,
            0.18,
            0,
        );
    }
}

/// A locative suffix followed by the clitic "de" or "da", as in "'dada".
fn is_doubled_locative_tail(tail_low: &str) -> bool {
    len(tail_low) == 4
        && (tail_low.ends_with("de") || tail_low.ends_with("da"))
        && LOCATIVE_CLITIC_TAILS.contains(&sub(tail_low, 0, 2))
}

/// Splits two words glued in CamelCase, as in "DindarıSolcusu".
fn add_camel_case_run_on_split(g: &Generator, slot: &mut SlotDraftBuilder) {
    let tok = slot.tok;
    let low = tok.lower.as_str();
    let n = len(low);
    if tok.shape != CasingShape::Mixed
        || !(6..=24).contains(&n)
        || g.knowledge.is_known_brand_mixed_case(low)
    {
        return;
    }
    let Some(cut) = find_single_camel_boundary(&tok.surface) else {
        return;
    };
    if cut < 3 || cut > n - 3 {
        return;
    }
    let raw_w1 = sub(low, 0, cut);
    let raw_w2 = from(low, cut);
    let (Some(real_w1), Some(real_w2)) = (
        realize_valid_or_attested_stem(g, raw_w1),
        realize_valid_or_attested_stem(g, raw_w2),
    ) else {
        return;
    };
    if strips_explicit_stem_diacritic(raw_w1, &real_w1)
        || strips_explicit_stem_diacritic(raw_w2, &real_w2)
    {
        return;
    }
    let surface_w1 = if is_upper(char_at(&tok.surface, 0)) {
        tr_capitalize(&real_w1)
    } else {
        real_w1.clone()
    };
    let surface_w2 = g.knowledge.truecase(
        &real_w2,
        CasingShape::Title,
        from(&tok.surface, cut),
        false,
        slot.sentence_all_caps,
        &g.morph,
        0,
    );
    let diffs = count_diacritic_diffs(raw_w1, &real_w1) + count_diacritic_diffs(raw_w2, &real_w2);
    slot.add_rule(
        &format!("{surface_w1} {surface_w2}"),
        &format!("{real_w1} {real_w2}"),
        SRC_CLITIC_SPLIT,
        0.90,
        0.18,
        diffs,
    );
}

/// Splits a glued "de" or "da" clitic, as in "bende" for "ben de".
fn add_locative_clitic_splits(
    g: &Generator,
    slot: &mut SlotDraftBuilder,
    has_valid_single_word: bool,
) {
    let tok = slot.tok;
    let low = tok.lower.as_str();
    if !ends_with_locative_clitic(low) || NON_SPLITTABLE_LOC_ADVERBS.contains(&low) {
        return;
    }
    let raw_head = sub(low, 0, len(low) - 2);
    if len(raw_head) < 2 {
        return;
    }
    let unvoiced_tail = low.ends_with("te") || low.ends_with("ta");
    let query_head = query_for_ascii_upper_i(tok, raw_head);
    for sh in resolve_split_heads(g, &query_head, raw_head, slot) {
        let head_real = sh.norm_lower.as_str();
        let clitic = harmonized_de_da_clitic(head_real);
        let split_low = format!("{head_real} {clitic}");
        let split_surface = format_split_surface(slot, &sh, clitic, &split_low);
        let head_summary = g.morph.summarize(head_real);
        let diffs = count_diacritic_diffs(raw_head, head_real);
        let sources = SRC_CLITIC_SPLIT
            | if diffs > 0 { SRC_DEASCIIFIER } else { 0 }
            | if sh.is_proper { SRC_OOV_APOSTROPHE } else { 0 };
        let precision = if head_summary.syntax_class == HEAD_SYNTAX_FINITE_OR_CONVERB {
            0.92
        } else if sh.is_proper || !has_valid_single_word {
            0.80
        } else {
            0.0
        };
        let edit_cost = if unvoiced_tail { 0.26 } else { 0.22 };
        slot.add_rule(
            &split_surface,
            &split_low,
            sources,
            precision,
            edit_cost,
            diffs,
        );
    }
}

/// Splits a glued question clitic, as in "olurmu" for "olur mu". Stops at the first
/// tail, in the order of `QUESTION_TAILS`, that gives a candidate.
fn add_question_clitic_splits(g: &Generator, slot: &mut SlotDraftBuilder) {
    let tok = slot.tok;
    let low = tok.lower.as_str();
    let n = len(low);
    for &qt in QUESTION_TAILS {
        let qt_len = len(qt);
        if n < qt_len + 2 || (!low.ends_with(qt) && !tok.ascii.ends_with(&to_ascii(qt))) {
            continue;
        }
        let raw_head = sub(low, 0, n - qt_len);
        let query_head = query_for_ascii_upper_i(tok, raw_head);
        let heads = resolve_split_heads(g, &query_head, raw_head, slot);
        if heads.is_empty() {
            continue;
        }
        let mut emitted_any = false;
        for sh in &heads {
            let head_real = sh.norm_lower.as_str();
            if !sh.is_proper
                && (g.morph.is_bare_imperative_verb_only(head_real)
                    || (qt_len >= 5 && head_real == "al"))
            {
                continue;
            }
            let vowel = g
                .morph
                .expected_question_vowel(head_real)
                .or_else(|| last_turkish_vowel(head_real));
            let harmonized = harmonize_question_clitic(qt, vowel);
            let split_low = format!("{head_real} {harmonized}");
            let split_surface = format_split_surface(slot, sh, &harmonized, &split_low);
            let diffs = count_diacritic_diffs(raw_head, head_real);
            let sources = SRC_CLITIC_SPLIT
                | if diffs > 0 { SRC_DEASCIIFIER } else { 0 }
                | if sh.is_proper { SRC_OOV_APOSTROPHE } else { 0 };
            slot.add_rule(&split_surface, &split_low, sources, 0.88, 0.18, diffs);
            emitted_any = true;
        }
        if emitted_any {
            return;
        }
    }
}

/// Splits a glued conjunction "ki", but not in words like "sanki" or "belki" or the
/// relative suffix "-daki".
fn add_conjunction_ki_splits(g: &Generator, slot: &mut SlotDraftBuilder) {
    let tok = slot.tok;
    let low = tok.lower.as_str();
    if len(low) < 4
        || (!low.ends_with("ki") && !low.ends_with("kı"))
        || LEXICAL_KI_WORDS.contains(&low)
        || ends_with_locative_ki(low)
    {
        return;
    }
    let raw_head = sub(low, 0, len(low) - 2);
    let query_head = query_for_ascii_upper_i(tok, raw_head);
    for sh in resolve_split_heads(g, &query_head, raw_head, slot) {
        let head_real = sh.norm_lower.as_str();
        if LEXICAL_KI_WORDS.contains(&format!("{head_real}ki").as_str()) {
            continue;
        }
        let split_low = format!("{head_real} ki");
        let split_surface = format_split_surface(slot, &sh, "ki", &split_low);
        let diffs = count_diacritic_diffs(raw_head, head_real);
        let sources = SRC_CLITIC_SPLIT | if diffs > 0 { SRC_DEASCIIFIER } else { 0 };
        slot.add_rule(&split_surface, &split_low, sources, 0.82, 0.22, diffs);
    }
}

/// Splits the particle "ya" from a finite verb, as in "uzaklasiyoruzya".
fn add_enclitic_ya_split(g: &Generator, slot: &mut SlotDraftBuilder, strict_known: bool) {
    let tok = slot.tok;
    let low = tok.lower.as_str();
    if strict_known || len(low) < 5 || !low.ends_with("ya") {
        return;
    }
    let raw_head = sub(low, 0, len(low) - 2);
    let query_head = query_for_ascii_upper_i(tok, raw_head);
    let Some(head_real) = g.morph.realize_valid_word(&query_head) else {
        return;
    };
    if strips_explicit_stem_diacritic(raw_head, &head_real)
        || g.morph.summarize(&head_real).syntax_class != HEAD_SYNTAX_FINITE_OR_CONVERB
    {
        return;
    }
    let diffs = count_diacritic_diffs(raw_head, &head_real);
    slot.add_truecased(
        &format!("{head_real} ya"),
        SRC_CLITIC_SPLIT | if diffs > 0 { SRC_DEASCIIFIER } else { 0 },
        0.88,
        0.20,
        diffs,
    );
}

/// Splits "bir/her/hiçbir şey...", "bir yer/daha...", "nap/nol..." and "kimo".
fn add_fixed_prefix_splits(g: &Generator, slot: &mut SlotDraftBuilder, strict_known: bool) {
    if strict_known {
        return;
    }
    let low = slot.tok.lower.as_str();
    if len(low) >= 5 {
        add_sey_prefix_split(g, slot, low);
        add_bir_yer_daha_split(g, slot, low);
        add_ne_yap_ol_split(g, slot, low);
    }
    if low == "acabao" || low == "kimo" || low == "nediro" {
        slot.add_truecased(
            &format!("{} o", sub(low, 0, len(low) - 1)),
            SRC_CLITIC_SPLIT,
            0.92,
            0.18,
            0,
        );
    }
}

fn add_sey_prefix_split(g: &Generator, slot: &mut SlotDraftBuilder, low: &str) {
    for &prefix in SEY_PREFIXES {
        let Some(tail) = low.strip_prefix(prefix) else {
            continue;
        };
        if (prefix == "bişi" || prefix == "bisi") && tail.is_empty() {
            continue;
        }
        let raw_sey = format!("şey{tail}");
        let sey_real = if tail.is_empty() {
            Some("şey".to_owned())
        } else {
            g.morph.realize_valid_word(&raw_sey)
        };
        if let Some(sey_real) = sey_real.filter(|s| s.starts_with("şey")) {
            let det = determiner_for_sey_prefix(prefix);
            slot.add_truecased(
                &format!("{det} {sey_real}"),
                SRC_CLITIC_SPLIT,
                0.90,
                0.22,
                count_diacritic_diffs(&raw_sey, &sey_real),
            );
            return;
        }
    }
}

fn determiner_for_sey_prefix(prefix: &str) -> &'static str {
    if prefix.starts_with("hiç") || prefix.starts_with("hic") {
        "hiçbir"
    } else if prefix.starts_with("her") {
        "her"
    } else {
        "bir"
    }
}

fn add_bir_yer_daha_split(g: &Generator, slot: &mut SlotDraftBuilder, low: &str) {
    for &prefix in BIR_YER_DAHA_PREFIXES {
        let Some(tail) = low.strip_prefix(prefix) else {
            continue;
        };
        let base_head = if prefix.ends_with("yer") {
            "yer"
        } else {
            "daha"
        };
        let raw_second = format!("{base_head}{tail}");
        let second_real = if tail.is_empty() {
            Some(base_head.to_owned())
        } else {
            g.morph.realize_valid_word(&raw_second)
        };
        if let Some(second_real) = second_real.filter(|s| s.starts_with(base_head)) {
            slot.add_truecased(
                &format!("bir {second_real}"),
                SRC_CLITIC_SPLIT,
                0.88,
                0.22,
                count_diacritic_diffs(&raw_second, &second_real),
            );
            return;
        }
    }
}

fn add_ne_yap_ol_split(g: &Generator, slot: &mut SlotDraftBuilder, low: &str) {
    if !low.starts_with("nap") && !low.starts_with("nol") {
        return;
    }
    let verb_base = if low.starts_with("nap") { "yap" } else { "ol" };
    let raw_verb = format!("{verb_base}{}", from(low, 3));
    if let Some(verb_real) = g
        .morph
        .realize_valid_word(&raw_verb)
        .filter(|v| v.starts_with(verb_base))
    {
        slot.add_truecased(
            &format!("ne {verb_real}"),
            SRC_CLITIC_SPLIT | SRC_INFORMAL_MORPH,
            0.92,
            0.22,
            count_diacritic_diffs(&raw_verb, &verb_real),
        );
    }
}

/// Splits an open compound that the clean corpus has as two words, as in
/// "haftasonunda" for "hafta sonunda".
fn add_clean_bigram_compound_splits(
    g: &Generator,
    slot: &mut SlotDraftBuilder,
    strict_known: bool,
) {
    let low = slot.tok.lower.as_str();
    let n = len(low);
    if !(5..=22).contains(&n) {
        return;
    }
    let lm = &g.knowledge.clean_lm;
    let closed_freq = u64::from(lm.unigram_count(low));
    for cut in 2..=n - 2 {
        let w1 = sub(low, 0, cut);
        let w2 = from(low, cut);
        let bigram_count = lm.bigram_count(Some(w1), Some(w2));
        let bc = u64::from(bigram_count);
        if bc >= 10 && (!strict_known || bc >= 80 || bc > closed_freq * 3) {
            let split_low = format!("{w1} {w2}");
            let surface = slot.truecase(&split_low);
            slot.add(
                &surface,
                &split_low,
                SRC_CLITIC_SPLIT,
                0.0,
                f64::from(bigram_count).ln_1p() as f32,
                0.80,
                0.25,
                0,
            );
        }
    }
}

/// Splits an unknown word with a missing space, with or without its diacritics, where
/// the clean corpus's bigram model likes the two words.
fn add_glued_two_word_split(g: &Generator, slot: &mut SlotDraftBuilder, strict_known: bool) {
    let tok = slot.tok;
    let low = tok.lower.as_str();
    let n = len(low);
    if strict_known || !(7..=24).contains(&n) || slot.has_low_cost_morph_draft() {
        return;
    }
    let lm = &g.knowledge.clean_lm;
    let mut best: Option<(String, i32)> = None;
    let mut best_bigram = -100.0f32;
    let query_full = query_for_ascii_upper_i(tok, low);
    for cut in 3..=n - 3 {
        let raw_slice1 = sub(low, 0, cut);
        let raw_slice2 = from(low, cut);
        let Some(w1) = resolve_glued_first_word(g, sub(&query_full, 0, cut), raw_slice1) else {
            continue;
        };
        let Some(w2) = resolve_glued_second_word(g, from(&query_full, cut), raw_slice2, &w1) else {
            continue;
        };
        let bigram = lm.bigram_log_prob(Some(&w1), Some(&w2));
        if bigram > best_bigram {
            best_bigram = bigram;
            let diffs =
                count_diacritic_diffs(raw_slice1, &w1) + count_diacritic_diffs(raw_slice2, &w2);
            best = Some((format!("{w1} {w2}"), diffs));
        }
    }
    if let Some((split_low, diffs)) = best {
        if best_bigram > -11.5 {
            slot.add_truecased(
                &split_low,
                SRC_CLITIC_SPLIT | if diffs > 0 { SRC_DEASCIIFIER } else { 0 },
                if best_bigram > -6.5 { 0.84 } else { 0.72 },
                0.28,
                diffs,
            );
        }
    }
}

fn resolve_glued_first_word(g: &Generator, query1: &str, raw_slice1: &str) -> Option<String> {
    let lm = &g.knowledge.clean_lm;
    if g.morph.has_regular_strict_analysis(query1) || lm.unigram_count(query1) >= 20 {
        return Some(query1.to_owned());
    }
    if len(query1) <= 9 && has_ascii_ambiguous_chars(query1) {
        if let Some(r1) = g.morph.realize_valid_word(query1) {
            if !strips_explicit_stem_diacritic(raw_slice1, &r1) && lm.unigram_count(&r1) >= 40 {
                return Some(r1);
            }
        }
    }
    None
}

fn resolve_glued_second_word(
    g: &Generator,
    query2: &str,
    raw_slice2: &str,
    w1: &str,
) -> Option<String> {
    let lm = &g.knowledge.clean_lm;
    if g.morph.has_regular_strict_analysis(query2) || lm.unigram_count(query2) >= 20 {
        return Some(query2.to_owned());
    }
    if lm.unigram_count(w1) >= 40 && has_ascii_ambiguous_chars(query2) {
        if let Some(r2) = g.morph.realize_valid_word(query2) {
            if !strips_explicit_stem_diacritic(raw_slice2, &r2) {
                return Some(r2);
            }
        }
    }
    None
}

/// The words that the head of a split can be: the word itself, its formal and diacritic
/// spellings, a proper noun or acronym with a suffix, its spelling with a foreign "x"
/// or "w" adapted, or, failing those, the word itself when the corpora know it.
fn resolve_split_heads(
    g: &Generator,
    query_head: &str,
    raw_head: &str,
    slot: &SlotDraftBuilder,
) -> Vec<SplitHead> {
    let mut out = Vec::with_capacity(3);
    let strict_regular = g.morph.has_regular_strict_analysis(query_head);
    if strict_regular && !strips_explicit_stem_diacritic(raw_head, query_head) {
        out.push(SplitHead::plain(query_head.to_owned()));
    }
    if !strict_regular {
        if let Some(exact) = g.morph.first_exact_informal(query_head, raw_head) {
            add_unique_split_head(&mut out, SplitHead::plain(exact));
        }
    }
    if !strict_regular || is_short_pure_ambiguous_ascii(query_head) {
        collect_ascii_split_heads(g, query_head, raw_head, slot, &mut out);
    }
    if out.is_empty() && len(query_head) >= 4 {
        if let Some(proper) = find_oov_proper_split_head(g, query_head, slot) {
            add_unique_split_head(&mut out, proper);
        }
    }
    if query_head.contains('x') || query_head.contains('w') {
        let adapted = query_head.replace('x', "ks").replace('w', "v");
        if let Some(adapted) = g.morph.realize_valid_word(&adapted) {
            add_unique_split_head(&mut out, SplitHead::plain(adapted));
        }
    }
    if out.is_empty() && is_attested_fallback_head(g, query_head) {
        add_unique_split_head(&mut out, SplitHead::plain(query_head.to_owned()));
    }
    out
}

/// Adds the two most frequent regular words that the head makes with diacritics, then
/// the first proper noun.
fn collect_ascii_split_heads(
    g: &Generator,
    query_head: &str,
    raw_head: &str,
    slot: &SlotDraftBuilder,
    out: &mut Vec<SplitHead>,
) {
    let mut regular: Vec<String> = Vec::with_capacity(4);
    let mut best_proper: Option<SplitHead> = None;
    g.morph
        .for_each_ascii_realization(query_head, raw_head, |a, nl, informal| {
            let item = &a.item;
            if is_abbreviation(item) {
                return;
            }
            if !is_proper_noun(item) {
                if !regular.iter().any(|r| r == nl) {
                    regular.push(nl.to_owned());
                }
            } else if !informal && best_proper.is_none() {
                if let Some(formatted) = g
                    .morph
                    .format_proper_or_abbr(a, Some(nl))
                    .filter(|f| !f.is_empty())
                {
                    let surface = if slot.sentence_all_caps {
                        tr_upper(&formatted)
                    } else {
                        formatted.clone()
                    };
                    best_proper = Some(SplitHead {
                        custom_surface: Some(surface),
                        norm_lower: tr_lower(&formatted),
                        is_proper: true,
                    });
                }
            }
        });
    if regular.len() > 1 {
        let lm = &g.knowledge.clean_lm;
        regular.sort_by(|x, y| {
            lm.unigram_log_prob(Some(y))
                .total_cmp(&lm.unigram_log_prob(Some(x)))
        });
    }
    let mut added = 0;
    for r in regular {
        if add_unique_split_head(out, SplitHead::plain(r)) {
            added += 1;
            if added >= 2 {
                break;
            }
        }
    }
    if let Some(proper) = best_proper {
        if out.len() < 3 {
            add_unique_split_head(out, proper);
        }
    }
}

/// An unknown head that is a known proper noun or acronym with a case suffix, written
/// with an apostrophe.
fn find_oov_proper_split_head(
    g: &Generator,
    query_head: &str,
    slot: &SlotDraftBuilder,
) -> Option<SplitHead> {
    let n = len(query_head);
    for &suffix in SPLIT_HEAD_PROPER_SUFS {
        let suffix_len = len(suffix);
        if n < suffix_len + 2 || !query_head.ends_with(suffix) {
            continue;
        }
        let stem = sub(query_head, 0, n - suffix_len);
        let acronym = g.knowledge.is_known_acronym_stem(stem);
        if acronym || g.knowledge.is_known_proper_or_acronym_stem(stem) {
            let cand_low = format!("{stem}'{suffix}");
            let cand_surface = if acronym {
                format!("{}'{suffix}", tr_upper(stem))
            } else {
                slot.truecase(&cand_low)
            };
            return Some(SplitHead {
                custom_surface: Some(cand_surface),
                norm_lower: cand_low,
                is_proper: true,
            });
        }
    }
    None
}

fn is_attested_fallback_head(g: &Generator, query_head: &str) -> bool {
    len(query_head) >= 3
        && (g.knowledge.clean_lm.unigram_count(query_head) >= 4
            || g.lm_vocab_contains(query_head)
            || g.knowledge.is_known_proper_or_acronym_stem(query_head))
}

fn is_short_pure_ambiguous_ascii(word: &str) -> bool {
    len(word) <= 6 && !has_explicit_turkish_diacritics(word) && has_ascii_ambiguous_chars(word)
}

fn format_split_surface(
    slot: &SlotDraftBuilder,
    head: &SplitHead,
    clitic: &str,
    split_lower: &str,
) -> String {
    match &head.custom_surface {
        None => slot.truecase(split_lower),
        Some(surface) => {
            let tail = if slot.sentence_all_caps {
                tr_upper(clitic)
            } else {
                clitic.to_owned()
            };
            format!("{surface} {tail}")
        }
    }
}

fn add_unique_split_head(list: &mut Vec<SplitHead>, cand: SplitHead) -> bool {
    if list.iter().any(|sh| sh.norm_lower == cand.norm_lower) {
        return false;
    }
    list.push(cand);
    true
}

/// A valid spelling of a word, or the word itself when the clean corpus or the bigram
/// model knows it.
fn realize_valid_or_attested_stem(g: &Generator, raw_head: &str) -> Option<String> {
    if let Some(real) = g.morph.realize_valid_word(raw_head) {
        return Some(real);
    }
    (len(raw_head) >= 3
        && (g.knowledge.clean_lm.unigram_count(raw_head) >= 4 || g.lm_vocab_contains(raw_head)))
    .then(|| raw_head.to_owned())
}

fn add_three_token_merges(ctx: &mut MergeContext) {
    let (g, tokens) = (ctx.g, ctx.tokens);
    let t1 = &tokens[ctx.index];
    let t2 = &tokens[ctx.index + 1];
    let t3 = &tokens[ctx.index + 2];

    if let Some(entry) = g
        .knowledge
        .parallel_3_to_1
        .get(&format!("{}\t{}\t{}", t1.lower, t2.lower, t3.lower))
    {
        for tc in &entry.targets {
            let surface = ctx.truecase_from_first(&tc.norm_lower);
            ctx.add_arc(
                3,
                &surface,
                &tc.norm_lower,
                SRC_PARALLEL_MERGE,
                entry.merge_prob(tc),
                f64::from(tc.count).ln_1p() as f32,
                0.0,
                0.20,
                0,
            );
        }
    }

    if (t2.surface == "'" || t2.surface == "’")
        && !t1.is_immutable()
        && DETACHED_WORD_APOSTROPHE_SUFFIXES.contains(&t3.lower.as_str())
    {
        let joined_low = format!("{}'{}", t1.lower, t3.lower);
        let joined_surface = if t1.kind == TokenType::Number {
            format!("{}'{}", t1.surface, t3.lower)
        } else {
            ctx.truecase_from_first(&joined_low)
        };
        ctx.add_rule_arc(
            3,
            &joined_surface,
            &joined_low,
            SRC_NUMERAL_JOIN | SRC_OOV_APOSTROPHE,
            0.92,
            0.12,
        );
    }

    if t2.surface == "."
        && is_all_digits(&t1.surface)
        && DETACHED_NUM_SUFFIXES.contains(&t3.lower.as_str())
    {
        if let Some(ordinal) = build_ordinal_inflected(&t1.surface, &t3.lower) {
            ctx.add_rule_arc(3, &ordinal, &ordinal, SRC_NUMERAL_JOIN, 0.90, 0.15);
        }
    }

    if t2.surface == "$"
        && t2.adjacent_to_prev
        && t3.adjacent_to_prev
        && !t1.is_immutable()
        && !t3.is_immutable()
    {
        add_dollar_leet_three_token_merge(ctx, &format!("{}ş{}", t1.lower, t3.lower));
    }
}

/// Merges a word written with "$" for "ş", as in "gü $ zel". Tries the question tails
/// in the order of `QUESTION_TAILS` and stops at the first that gives a word.
fn add_dollar_leet_three_token_merge(ctx: &mut MergeContext, leet_joined: &str) {
    let g = ctx.g;
    let morph = &g.morph;
    if let Some(real) = morph.realize_valid_word(leet_joined) {
        let surface = ctx.truecase_from_first(&real);
        ctx.add_rule_arc(3, &surface, &real, SRC_COMPOUND_MERGE, 0.90, 0.20);
        return;
    }
    let n = len(leet_joined);
    for &qt in QUESTION_TAILS {
        let qt_len = len(qt);
        if n <= qt_len + 2 || !leet_joined.ends_with(qt) {
            continue;
        }
        if let Some(head_real) = morph.realize_valid_word(sub(leet_joined, 0, n - qt_len)) {
            let split_low = format!(
                "{head_real} {}",
                harmonize_question_clitic(qt, last_turkish_vowel(&head_real))
            );
            let surface = ctx.truecase_from_first(&split_low);
            ctx.add_rule_arc(
                3,
                &surface,
                &split_low,
                SRC_COMPOUND_MERGE | SRC_CLITIC_SPLIT,
                0.90,
                0.20,
            );
            return;
        }
    }
}

/// Whether merging two tokens would leave a third one stranded: the second is "$" or
/// an apostrophe and the third is attached to it or a suffix.
fn is_orphaning_adjacent_third_token(tokens: &[SpanToken], i: usize) -> bool {
    if i + 2 >= tokens.len() {
        return false;
    }
    let sep = tokens[i + 1].surface.as_str();
    if sep != "$" && sep != "'" && sep != "’" {
        return false;
    }
    let t3 = &tokens[i + 2];
    t3.adjacent_to_prev || DETACHED_WORD_APOSTROPHE_SUFFIXES.contains(&t3.lower.as_str())
}

fn add_two_token_parallel_merges(ctx: &mut MergeContext, t1: &SpanToken, t2: &SpanToken) {
    let g = ctx.g;
    let Some(entry) = g
        .knowledge
        .parallel_2_to_1
        .get(&format!("{}\t{}", t1.lower, t2.lower))
    else {
        return;
    };
    let total: u32 = entry.targets.iter().map(|t| t.count).sum();
    let raw_cooccur = entry.cooccur.max(total) as i32;
    for tc in &entry.targets {
        let surface = ctx.truecase_from_first(&tc.norm_lower);
        let arc = ctx.add_arc(
            2,
            &surface,
            &tc.norm_lower,
            SRC_PARALLEL_MERGE,
            entry.merge_prob(tc),
            f64::from(tc.count).ln_1p() as f32,
            0.0,
            0.15,
            0,
        );
        arc.raw_parallel_total = raw_cooccur;
    }
}

/// Joins a number and the suffix written apart from it, as in "3 te" for "3'te".
fn add_detached_numeral_two_token_merge(ctx: &mut MergeContext, t1: &SpanToken, t2: &SpanToken) {
    if !DETACHED_NUM_SUFFIXES.contains(&t2.lower.as_str()) {
        return;
    }
    if t1.kind == TokenType::Number {
        let num = t1.surface.as_str();
        if num.ends_with('.') && len(num) > 1 {
            if let Some(ordinal) = build_ordinal_inflected(sub(num, 0, len(num) - 1), &t2.lower) {
                ctx.add_rule_arc(2, &ordinal, &ordinal, SRC_NUMERAL_JOIN, 0.90, 0.15);
            }
        } else if is_numeric_surface(num) {
            let joined = format!("{num}'{}", t2.lower);
            ctx.add_rule_arc(2, &joined, &joined, SRC_NUMERAL_JOIN, 0.85, 0.15);
        }
        return;
    }
    if !t1.is_immutable() && t1.contains_digit() && len(&t1.surface) <= 6 {
        let stem_surface = if is_letters_then_digits(&t1.lower) {
            tr_upper(&t1.lower)
        } else {
            t1.surface.clone()
        };
        ctx.add_rule_arc(
            2,
            &format!("{stem_surface}'{}", t2.lower),
            &format!("{}'{}", t1.lower, t2.lower),
            SRC_NUMERAL_JOIN | SRC_OOV_APOSTROPHE,
            0.84,
            0.16,
        );
    }
}

fn add_detached_word_two_token_merges(
    ctx: &mut MergeContext,
    t1: &SpanToken,
    t2: &SpanToken,
    syntactically_blocked: bool,
) {
    if t1.is_immutable()
        || t2.is_immutable()
        || t2.adjacent_to_prev
        || t1.contains_digit()
        || t2.contains_digit()
    {
        return;
    }
    let t2_low = t2.lower.as_str();
    let stem_info = classify_first_token_stem(ctx.g, t1, ctx.cap_here, ctx.sentence_all_caps);
    let loc_or_abl = LOC_OR_ABL_PARTICLES.contains(&t2_low);
    if loc_or_abl && len(&t1.lower) >= 2 {
        add_detached_locative_or_ablative_merges(ctx, t1, t2_low, &stem_info);
    }
    if (t2_low == "ki" || t2_low == "kü" || t2_low == "kı") && len(&t1.lower) >= 3 {
        add_detached_relativizer_ki_merge(ctx, t1, t2_low);
    }
    if !loc_or_abl && t2_low != "ki" && t2_low != "kü" {
        add_closed_compound_or_copula_merge(ctx, t1, t2, syntactically_blocked);
        add_detached_proper_suffix_merge(ctx, t1, t2_low, &stem_info);
    }
}

fn classify_first_token_stem(
    g: &Generator,
    t1: &SpanToken,
    cap_here: bool,
    sentence_all_caps: bool,
) -> StemClassification {
    let low = t1.lower.as_str();
    let short_upper_acronym = t1.shape == CasingShape::Upper
        && !sentence_all_caps
        && (2..=5).contains(&len(&t1.surface))
        && !g.morph.has_regular_strict_analysis(low);
    let is_known_acronym = g.knowledge.is_known_acronym_stem(low) || short_upper_acronym;
    let is_proper_or_acronym = is_known_acronym
        || g.knowledge.is_known_proper_or_acronym_stem(low)
        || g.morph.is_strict_proper_or_abbr_only(low)
        || (!cap_here
            && t1.shape == CasingShape::Title
            && !g.morph.has_regular_strict_analysis(low));
    StemClassification {
        is_known_acronym,
        is_proper_or_acronym,
    }
}

/// Merges a word with its locative or ablative suffix written apart, as in "ev de"
/// for "evde", or with an apostrophe after a proper noun.
fn add_detached_locative_or_ablative_merges(
    ctx: &mut MergeContext,
    t1: &SpanToken,
    t2_low: &str,
    stem_info: &StemClassification,
) {
    let g = ctx.g;
    let ablative = len(t2_low) == 3;
    let stem_real = realize_or_keep(g, &t1.lower);
    let merged = format!(
        "{stem_real}{}",
        assimilate_loc_or_abl_suffix(&stem_real, ablative)
    );
    let closed_count = g.knowledge.clean_lm.unigram_count(&merged);
    let infinitive_prog =
        len(t2_low) == 2 && (stem_real.ends_with("mak") || stem_real.ends_with("mek"));

    if g.morph.has_regular_strict_analysis(&merged)
        && !BLOCKED_LOCATIVE_MERGES.contains(&merged.as_str())
        && (infinitive_prog || closed_count >= 8)
    {
        let surface = ctx.truecase_from_first(&merged);
        ctx.add_arc(
            2,
            &surface,
            &merged,
            SRC_COMPOUND_MERGE,
            0.0,
            log1p_count(closed_count),
            if infinitive_prog { 0.72 } else { 0.58 },
            0.20,
            count_diacritic_diffs(&format!("{}{t2_low}", t1.lower), &merged),
        );
    }

    if stem_info.is_proper_or_acronym {
        let suffix = assimilate_loc_or_abl_suffix(&t1.lower, ablative);
        let ap_low = format!("{}'{suffix}", t1.lower);
        let ap_surface = if stem_info.is_known_acronym {
            format!("{}'{suffix}", tr_upper(&t1.lower))
        } else {
            ctx.truecase_from_first(&ap_low)
        };
        ctx.add_rule_arc(
            2,
            &ap_surface,
            &ap_low,
            SRC_OOV_APOSTROPHE | SRC_COMPOUND_MERGE,
            0.76,
            0.18,
        );
    }
}

/// Merges a word with the relative "ki" written apart, as in "dün kü" for "dünkü".
fn add_detached_relativizer_ki_merge(ctx: &mut MergeContext, t1: &SpanToken, t2_low: &str) {
    let g = ctx.g;
    let stem_real = realize_or_keep(g, &t1.lower);
    for ki_variant in [format!("{stem_real}ki"), format!("{stem_real}kü")] {
        if LEXICAL_KI_WORDS.contains(&ki_variant.as_str())
            || g.morph.has_regular_strict_analysis(&ki_variant)
        {
            let closed_count = g.knowledge.clean_lm.unigram_count(&ki_variant);
            let surface = ctx.truecase_from_first(&ki_variant);
            ctx.add_arc(
                2,
                &surface,
                &ki_variant,
                SRC_COMPOUND_MERGE,
                0.0,
                log1p_count(closed_count),
                0.78,
                0.18,
                count_diacritic_diffs(&format!("{}{t2_low}", t1.lower), &ki_variant),
            );
            return;
        }
    }
}

/// Merges a closed compound, an ability verb or a copula written as two words.
fn add_closed_compound_or_copula_merge(
    ctx: &mut MergeContext,
    t1: &SpanToken,
    t2: &SpanToken,
    syntactically_blocked: bool,
) {
    if syntactically_blocked {
        return;
    }
    let g = ctx.g;
    let t2_low = t2.lower.as_str();
    let concat = format!("{}{t2_low}", t1.lower);
    let Some(realized) = g.morph.realize_valid_word(&concat) else {
        return;
    };
    if realized.contains("şey") || realized == "yada" || realized == "şuan" {
        return;
    }
    let closed_prefix = CLOSED_COMPOUND_PREFIXES
        .iter()
        .any(|p| realized.starts_with(p));
    let split_ability = (t1.lower.ends_with('a') || t1.lower.ends_with('e'))
        && (t2_low.starts_with("bil") || t2.ascii.starts_with("bil"));
    let split_copula = is_split_copula_merge(g, &t1.lower, t2_low, &realized);
    let closed_freq = g.knowledge.clean_lm.unigram_count(&realized);
    if closed_prefix || split_ability || split_copula || closed_freq >= 80 {
        let surface = ctx.truecase_from_first(&realized);
        ctx.add_arc(
            2,
            &surface,
            &realized,
            SRC_COMPOUND_MERGE,
            0.0,
            log1p_count(closed_freq),
            0.85,
            0.20,
            count_diacritic_diffs(&concat, &realized),
        );
    }
}

fn is_split_copula_merge(g: &Generator, t1_low: &str, t2_low: &str, realized: &str) -> bool {
    if !SPLIT_COPULA_TAILS.contains(&t2_low) || !g.morph.has_regular_strict_analysis(realized) {
        return false;
    }
    if t2_low == "sa" || t2_low == "se" {
        return g.morph.summarize(t1_low).syntax_class == HEAD_SYNTAX_FINITE_OR_CONVERB;
    }
    true
}

/// Joins a proper noun or acronym and a suffix written apart from it, with an
/// apostrophe, or without one for a derivational suffix.
fn add_detached_proper_suffix_merge(
    ctx: &mut MergeContext,
    t1: &SpanToken,
    t2_low: &str,
    stem_info: &StemClassification,
) {
    if !stem_info.is_proper_or_acronym
        || len(&t1.lower) < 2
        || !DETACHED_PROPER_NONLOC_SUFFIXES.contains(&t2_low)
    {
        return;
    }
    let derivational = t2_low.starts_with('l') && t2_low != "la" && t2_low != "le";
    if derivational && !stem_info.is_known_acronym {
        let closed_low = format!("{}{t2_low}", t1.lower);
        let closed_surface = if !ctx.sentence_all_caps && t1.shape == CasingShape::Mixed {
            format!("{}{t2_low}", t1.surface)
        } else {
            tr_capitalize(&closed_low)
        };
        ctx.add_rule_arc(
            2,
            &closed_surface,
            &closed_low,
            SRC_COMPOUND_MERGE,
            0.78,
            0.18,
        );
        return;
    }
    let ap_low = format!("{}'{t2_low}", t1.lower);
    let ap_surface = if stem_info.is_known_acronym {
        format!("{}'{t2_low}", tr_upper(&t1.lower))
    } else {
        ctx.truecase_from_first(&ap_low)
    };
    ctx.add_rule_arc(
        2,
        &ap_surface,
        &ap_low,
        SRC_OOV_APOSTROPHE | SRC_COMPOUND_MERGE,
        if stem_info.is_known_acronym {
            0.84
        } else {
            0.78
        },
        0.18,
    );
}

fn log1p_count(count: u32) -> f32 {
    if count > 0 {
        f64::from(count).ln_1p() as f32
    } else {
        0.0
    }
}

fn realize_or_keep(g: &Generator, word: &str) -> String {
    g.morph
        .realize_valid_word(word)
        .unwrap_or_else(|| word.to_owned())
}

/// The head with its "ı" as "i" when the token is in uppercase with an ASCII "I" that
/// can be an undotted "İ".
fn query_for_ascii_upper_i(tok: &SpanToken, raw_head: &str) -> String {
    if tok.has_upper_ascii_ambiguous_i() {
        raw_head.replace('ı', "i")
    } else {
        raw_head.to_owned()
    }
}

fn ends_with_locative_clitic(low: &str) -> bool {
    low.ends_with("de") || low.ends_with("da") || low.ends_with("te") || low.ends_with("ta")
}

fn ends_with_locative_ki(low: &str) -> bool {
    low.ends_with("daki") || low.ends_with("deki") || low.ends_with("taki") || low.ends_with("teki")
}

fn harmonized_de_da_clitic(stem_lower: &str) -> &'static str {
    if last_turkish_vowel(stem_lower).is_some_and(is_front_vowel) {
        "de"
    } else {
        "da"
    }
}

/// The locative ("de", "ta", ...) or ablative ("den", "tan", ...) suffix after a stem,
/// by its last vowel and its last consonant.
fn assimilate_loc_or_abl_suffix(stem_lower: &str, ablative: bool) -> String {
    let vowel = if last_turkish_vowel(stem_lower).is_some_and(is_front_vowel) {
        'e'
    } else {
        'a'
    };
    let consonant = if stem_lower
        .chars()
        .last()
        .is_some_and(is_voiceless_consonant)
    {
        't'
    } else {
        'd'
    };
    if ablative {
        format!("{consonant}{vowel}n")
    } else {
        format!("{consonant}{vowel}")
    }
}

/// Whether merging the two tokens would break a phrase: a count noun after a number
/// ("iki gün de"), "bu gün" after a participle, or a doubled "de" after an infinitive.
fn is_syntactically_blocked_merge(
    tokens: &[SpanToken],
    i: usize,
    t1_low: &str,
    t2_low: &str,
) -> bool {
    if i == 0 {
        return false;
    }
    let prev = &tokens[i - 1];
    let prev_low = prev.lower.as_str();
    if QUANTIFIED_COUNT_NOUNS.contains(&t1_low)
        && (prev.kind == TokenType::Number || COUNT_MODIFIERS.contains(&prev_low))
    {
        return true;
    }
    if t1_low == "bu"
        && t2_low.starts_with("gün")
        && len(prev_low) >= 5
        && PARTICIPLE_SUFFIXES.iter().any(|s| prev_low.ends_with(s))
    {
        return true;
    }
    (t1_low == "de" || t1_low == "da")
        && t1_low == t2_low
        && (prev_low.ends_with("mak") || prev_low.ends_with("mek"))
}

/// The question clitic `raw_qt` with the vowels that harmonize with `stem_vowel`.
/// Without a vowel, or after "a", "ı" and the circumflexed vowels, the vowel is "ı".
pub(super) fn harmonize_question_clitic(raw_qt: &str, stem_vowel: Option<char>) -> String {
    let hv = match stem_vowel {
        Some('e' | 'i') => 'i',
        Some('ö' | 'ü') => 'ü',
        Some('o' | 'u') => 'u',
        _ => 'ı',
    };
    if len(raw_qt) == 2 {
        return format!("m{hv}");
    }
    match to_ascii(raw_qt).as_str() {
        "miyim" | "muyum" => format!("m{hv}y{hv}m"),
        "misin" | "musun" => format!("m{hv}s{hv}n"),
        "miyiz" | "muyuz" => format!("m{hv}y{hv}z"),
        "misiniz" | "musunuz" => format!("m{hv}s{hv}n{hv}z"),
        "miydi" | "muydu" => format!("m{hv}yd{hv}"),
        "miydim" | "muydum" => format!("m{hv}yd{hv}m"),
        "miydin" | "muydun" => format!("m{hv}yd{hv}n"),
        "miydik" | "muyduk" => format!("m{hv}yd{hv}k"),
        "miydiniz" | "muydunuz" => format!("m{hv}yd{hv}n{hv}z"),
        "miymis" | "muymus" => format!("m{hv}ym{hv}ş"),
        _ => raw_qt.to_owned(),
    }
}

/// The index of the one uppercase letter after a lowercase one in a word of letters,
/// or `None` when there is none or more than one.
fn find_single_camel_boundary(surface: &str) -> Option<usize> {
    let chars: Vec<char> = surface.chars().collect();
    let mut cut = None;
    for i in 1..chars.len() {
        let (prev, cur) = (chars[i - 1], chars[i]);
        if !is_letter(cur) {
            return None;
        }
        if is_upper(cur) {
            if !is_lower(prev) || cut.is_some() {
                return None;
            }
            cut = Some(i);
        }
    }
    cut
}

/// Whether a token is made of digits and ".", ",", "%", "/" or ":", ending in a digit.
fn is_numeric_surface(s: &str) -> bool {
    if !s.chars().last().is_some_and(is_digit) {
        return false;
    }
    let mut seen_digit = false;
    for c in s.chars() {
        if is_digit(c) {
            seen_digit = true;
        } else if !matches!(c, '.' | ',' | '%' | '/' | ':') {
            return false;
        }
    }
    seen_digit
}

/// Whether a word is one to four letters followed by digits, as in "hdp2".
fn is_letters_then_digits(s: &str) -> bool {
    let chars: Vec<char> = s.chars().collect();
    let n = chars.len();
    if n < 2 {
        return false;
    }
    let letters = chars.iter().take_while(|&&c| is_letter(c)).count();
    if letters == 0 || letters > 4 || letters == n {
        return false;
    }
    chars[letters..].iter().all(|&c| is_digit(c))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn question_clitic_harmony() {
        assert_eq!(harmonize_question_clitic("mi", Some('a')), "mı");
        assert_eq!(harmonize_question_clitic("mı", Some('e')), "mi");
        assert_eq!(harmonize_question_clitic("mu", Some('ö')), "mü");
        assert_eq!(harmonize_question_clitic("mi", None), "mı");
        assert_eq!(harmonize_question_clitic("misin", Some('o')), "musun");
        assert_eq!(harmonize_question_clitic("mısınız", Some('i')), "misiniz");
        assert_eq!(harmonize_question_clitic("miymiş", Some('u')), "muymuş");
        assert_eq!(harmonize_question_clitic("müydük", Some('a')), "mıydık");
        assert_eq!(harmonize_question_clitic("mi", Some('î')), "mı");
    }

    #[test]
    fn locative_and_ablative_suffixes() {
        assert_eq!(assimilate_loc_or_abl_suffix("ev", false), "de");
        assert_eq!(assimilate_loc_or_abl_suffix("kitap", false), "ta");
        assert_eq!(assimilate_loc_or_abl_suffix("okul", true), "dan");
        assert_eq!(assimilate_loc_or_abl_suffix("süt", true), "ten");
        assert_eq!(harmonized_de_da_clitic("ben"), "de");
        assert_eq!(harmonized_de_da_clitic("sen"), "de");
        assert_eq!(harmonized_de_da_clitic("o"), "da");
        assert_eq!(harmonized_de_da_clitic("xyz"), "da");
    }

    #[test]
    fn camel_boundaries() {
        assert_eq!(find_single_camel_boundary("DindarıSolcusu"), Some(7));
        assert_eq!(find_single_camel_boundary("iPhone"), Some(1));
        assert_eq!(find_single_camel_boundary("ankara"), None);
        assert_eq!(find_single_camel_boundary("AnKaRa"), None);
        assert_eq!(find_single_camel_boundary("ABc"), None);
        assert_eq!(find_single_camel_boundary("abc-De"), None);
    }

    #[test]
    fn numeric_shapes() {
        assert!(is_numeric_surface("3,5"));
        assert!(is_numeric_surface("12:30"));
        assert!(!is_numeric_surface("12."));
        assert!(!is_numeric_surface("a1"));
        assert!(!is_numeric_surface(".,"));
        assert!(is_letters_then_digits("hdp2"));
        assert!(!is_letters_then_digits("abcde1"));
        assert!(!is_letters_then_digits("abc"));
        assert!(!is_letters_then_digits("12"));
        assert!(!is_letters_then_digits("a1b"));
    }

    #[test]
    fn doubled_locative_tails() {
        assert!(is_doubled_locative_tail("dada"));
        assert!(is_doubled_locative_tail("tede"));
        assert!(!is_doubled_locative_tail("dan"));
        assert!(!is_doubled_locative_tail("lada"));
    }
}
