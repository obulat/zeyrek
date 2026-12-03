//! The lattice of a sentence: for each token, the candidates that the corpus
//! rewrites, the deasciifier, the analyzers, suffix rules, shorthands, the spell
//! checker and splits give it, and the merges of tokens with the ones after them.
//! Also the language model scores that the decoder's features use.
//! Zemberek: `SpanCandidateGenerator`.

use std::sync::Arc;

use super::knowledge::{
    Knowledge, RewriteEntry, CTX_ADJ_DATE_NUM, CTX_AFTER_NUMBER, CTX_BEFORE_GAZETTEER_OR_HONORIFIC,
    CTX_PROMOTE_PROPER_IN_CONTEXT, CTX_SENT_TITLE_NOISY,
};
use super::morph::{
    encode_morph_tag, equals_ignore_diacritics, strips_explicit_diacritic, MorphSupport,
};
use super::rewrite::{max_repeated_letter_run, Rewriter};
use super::shorthand::ShorthandExpander;
use super::spell::StemEndingSpellChecker;
use super::split_merge::{SplitMerger, LOC_OR_ABL_PARTICLES, QUESTION_TAILS};
use super::types::{
    char_at, clamp_lm, has_upper_turkish_diacritics, index_of, is_all_digits, is_digit, is_letter,
    is_personal_initial, is_upper, len, span_tokenize, sub, to_ascii, tr_lower, ArcFields,
    CasingShape, SentenceLattice, SpanArc, SpanToken, SRC_DEASCIIFIER, SRC_ELONGATION,
    SRC_FORMAL_MORPH, SRC_IDENTITY, SRC_INFORMAL_EXACT, SRC_INFORMAL_MORPH, SRC_OOV_APOSTROPHE,
    SRC_PARALLEL_1TO1, SRC_PARALLEL_SPLIT, SRC_SHORTHAND, SRC_SUFFIX_RULE,
};
use crate::lattice::{CircumflexMode, LatticeDeasciifier};
use crate::spelling::BigramModel;
use crate::{TokenType, Tokenizer};

const MAX_ARCS_PER_START: usize = 14;
const NEXT_STATE_EXISTENTIAL: i8 = 10;
const NEXT_STATE_CLAUSE_END: i8 = 11;

const XIAOMI_MI_PRODUCT_TAILS: &[&str] = &["band", "box", "note", "mix", "stick", "pad", "tv"];

const GIVEN_NAME_HOMOGRAPHS: &[&str] = &[
    "ümit", "metin", "lale", "çağrı", "zafer", "savaş", "barış", "deniz", "umut", "zeki", "mimar",
    "sultan", "kemal", "yaşar",
];

const GAZETTEER_TITLE_HEAD_PREFIXES: &[&str] = &[
    "sokak",
    "sokağı",
    "cadde",
    "caddesi",
    "bulvar",
    "bulvarı",
    "mahalle",
    "mahallesi",
    "üniversite",
    "üniversitesi",
    "okulu",
    "lisesi",
    "ilkokulu",
    "ortaokulu",
    "klinik",
    "kliniği",
    "hastanesi",
    "kompleksi",
    "şampiyonası",
    "barajı",
    "köprü",
    "köprüsü",
    "dağı",
    "gölü",
    "nehri",
    "adaları",
    "ceza",
    "içmesi",
];

const HOLIDAY_MODIFIERS: &[&str] = &[
    "sevgililer",
    "anneler",
    "babalar",
    "öğretmenler",
    "kadınlar",
    "cumhuriyet",
    "zafer",
    "gençlik",
];

const DOTTED_GAZETTEER_OR_HONORIFIC: &[&str] = &[
    "mah.", "cad.", "sok.", "apt.", "malz.", "san.", "tic.", "ltd.", "şti.", "bey", "hanım",
];

const HARD_END_PUNCT: &[&str] = &[".", "!", "?", "..", "...", "…"];
const SOFT_BOUNDARY_PUNCT: &[&str] = &[":", ";", "-", "–", "—"];

const VALID_SINGLE_WORD_MASK: u32 = SRC_DEASCIIFIER
    | SRC_FORMAL_MORPH
    | SRC_INFORMAL_MORPH
    | SRC_INFORMAL_EXACT
    | SRC_OOV_APOSTROPHE
    | SRC_SUFFIX_RULE
    | SRC_ELONGATION
    | SRC_SHORTHAND;

const NON_SENT_END_ABBREVS: &[&str] = &[
    "vs", "vb", "mah", "cad", "sok", "sk", "apt", "no", "blv", "dr", "prof", "doç", "doc", "op",
    "uzm", "av", "arb", "hz", "bkz", "bknz", "yy", "kr", "tl", "dk", "sn", "st", "gr", "kg", "cm",
    "mm", "km", "lt", "ltd", "şti", "sti", "inc", "co", "mr", "mrs", "ms", "inş", "ins", "ör",
    "örn", "yak", "ort", "maks", "min", "tel", "faks", "fax", "cep", "www", "http", "https", "alb",
    "yb", "gn", "yd", "yrd", "ogr", "öğr", "gör", "gor", "arş", "ars", "vet", "ecz", "dt", "mim",
    "müh", "muh",
];

const DOMAIN_OR_FILE_EXTS: &[&str] = &[
    "com", "net", "org", "tr", "gov", "edu", "io", "co", "uk", "de", "ru", "nl", "fr", "it",
    "info", "biz", "php", "html", "htm", "asp", "aspx", "jsp", "js", "css", "pdf", "jpg", "jpeg",
    "png", "gif", "mp3", "mp4", "exe", "zip", "rar", "txt",
];

const QUOTED_DETACHED_SUFFIXES: &[&str] = &[
    "ler", "lar", "da", "de", "ta", "te", "dan", "den", "tan", "ten", "nin", "nın", "nun", "nün",
    "in", "ın", "un", "ün", "ye", "ya", "yi", "yı", "yu", "yü", "le", "la", "li", "lı", "lu", "lü",
];

/// What the sentence as a whole is like.
struct SentenceProfile {
    strict_known: Vec<bool>,
    sentence_all_caps: bool,
    sentence_title_noisy: bool,
    starts_cap: bool,
    sentence_ascii_ratio: f32,
    overt_subject_person: i8,
    has_question_mark: bool,
    /// The deasciified lowercase word of each token, where the deasciifier changed it
    /// or it's a known word.
    deasciified: Option<Vec<Option<String>>>,
}

/// A candidate for a token, before it becomes an arc.
#[derive(Clone, Debug)]
pub(super) struct CandidateDraft {
    pub(super) norm_surface: String,
    pub(super) norm_lower: String,
    pub(super) sources: u32,
    pub(super) parallel_prob: f32,
    pub(super) parallel_log_count: f32,
    pub(super) suffix_precision: f32,
    pub(super) edit_cost: f32,
    pub(super) diacritic_diffs: i32,
}

impl CandidateDraft {
    fn first_word_lower(&self) -> &str {
        self.norm_lower.split(' ').next().unwrap_or("")
    }

    fn last_word_lower(&self) -> &str {
        self.norm_lower.rsplit(' ').next().unwrap_or("")
    }
}

/// The candidates of one token, in the order they were added. A candidate with the
/// spelling of an earlier one is merged into it.
pub(super) struct SlotDraftBuilder<'a> {
    pub(super) tok: &'a SpanToken,
    pub(super) cap_here: bool,
    pub(super) sentence_all_caps: bool,
    knowledge: &'a Knowledge,
    morph: &'a MorphSupport,
    drafts: Vec<CandidateDraft>,
}

impl<'a> SlotDraftBuilder<'a> {
    fn new(
        tok: &'a SpanToken,
        cap_here: bool,
        sentence_all_caps: bool,
        knowledge: &'a Knowledge,
        morph: &'a MorphSupport,
    ) -> Self {
        SlotDraftBuilder {
            tok,
            cap_here,
            sentence_all_caps,
            knowledge,
            morph,
            drafts: Vec::new(),
        }
    }

    pub(super) fn truecase(&self, norm_lower: &str) -> String {
        self.knowledge.truecase(
            norm_lower,
            self.tok.shape,
            &self.tok.surface,
            self.cap_here,
            self.sentence_all_caps,
            self.morph,
            0,
        )
    }

    /// Adds a candidate, unless it has a vulgar word that the token doesn't have.
    #[allow(clippy::too_many_arguments)]
    pub(super) fn add(
        &mut self,
        norm_surface: &str,
        norm_lower: &str,
        sources: u32,
        parallel_prob: f32,
        parallel_log_count: f32,
        suffix_precision: f32,
        edit_cost: f32,
        diacritic_diffs: i32,
    ) {
        if sources & SRC_IDENTITY == 0
            && norm_lower != self.tok.lower
            && self.morph.contains_vulgar_word(norm_lower)
        {
            return;
        }
        put_or_merge(
            &mut self.drafts,
            CandidateDraft {
                norm_surface: norm_surface.to_owned(),
                norm_lower: norm_lower.to_owned(),
                sources,
                parallel_prob,
                parallel_log_count,
                suffix_precision,
                edit_cost,
                diacritic_diffs,
            },
        );
    }

    pub(super) fn add_rule(
        &mut self,
        norm_surface: &str,
        norm_lower: &str,
        sources: u32,
        suffix_precision: f32,
        edit_cost: f32,
        diacritic_diffs: i32,
    ) {
        self.add(
            norm_surface,
            norm_lower,
            sources,
            0.0,
            0.0,
            suffix_precision,
            edit_cost,
            diacritic_diffs,
        );
    }

    pub(super) fn add_truecased(
        &mut self,
        norm_lower: &str,
        sources: u32,
        suffix_precision: f32,
        edit_cost: f32,
        diacritic_diffs: i32,
    ) {
        let surface = self.truecase(norm_lower);
        self.add(
            &surface,
            norm_lower,
            sources,
            0.0,
            0.0,
            suffix_precision,
            edit_cost,
            diacritic_diffs,
        );
    }

    pub(super) fn add_truecased_auto_cost(
        &mut self,
        norm_lower: &str,
        sources: u32,
        suffix_precision: f32,
    ) {
        let low = &self.tok.lower;
        let edit_cost = weighted_edit_cost(low, norm_lower);
        let diffs = count_diacritic_diffs(low, norm_lower);
        self.add_truecased(norm_lower, sources, suffix_precision, edit_cost, diffs);
    }

    pub(super) fn has_low_cost_morph_draft(&self) -> bool {
        let mask = SRC_DEASCIIFIER | SRC_FORMAL_MORPH | SRC_INFORMAL_EXACT;
        self.drafts
            .iter()
            .any(|d| d.sources & mask != 0 && d.edit_cost <= 0.30)
    }

    pub(super) fn has_valid_single_word_draft(&self) -> bool {
        self.drafts
            .iter()
            .any(|d| !d.norm_lower.contains(' ') && d.sources & VALID_SINGLE_WORD_MASK != 0)
    }

    /// Respells each candidate that has the spelling truecasing gives it without
    /// context with the spelling it gives it in the token's context.
    fn apply_contextual_truecasing(&mut self, context: u32) {
        let mut drafts = Vec::with_capacity(self.drafts.len());
        for mut d in std::mem::take(&mut self.drafts) {
            let truecase = |context| {
                self.knowledge.truecase(
                    &d.norm_lower,
                    self.tok.shape,
                    &self.tok.surface,
                    self.cap_here,
                    self.sentence_all_caps,
                    self.morph,
                    context,
                )
            };
            if d.norm_surface == truecase(0) {
                d.norm_surface = truecase(context);
            }
            put_or_merge(&mut drafts, d);
        }
        self.drafts = drafts;
    }

    pub(super) fn values(&self) -> &[CandidateDraft] {
        &self.drafts
    }
}

fn put_or_merge(drafts: &mut Vec<CandidateDraft>, draft: CandidateDraft) {
    match drafts
        .iter_mut()
        .find(|d| d.norm_surface == draft.norm_surface)
    {
        None => drafts.push(draft),
        Some(existing) => {
            existing.sources |= draft.sources;
            existing.parallel_prob = existing.parallel_prob.max(draft.parallel_prob);
            existing.parallel_log_count = existing.parallel_log_count.max(draft.parallel_log_count);
            existing.suffix_precision = existing.suffix_precision.max(draft.suffix_precision);
            existing.edit_cost = existing.edit_cost.min(draft.edit_cost);
        }
    }
}

/// The language model scores of an arc and of the raw tokens it spans, from the
/// word before it to the next word: the bigram model's, the trigram model's, and the
/// trigram model's for the arc's first word and for the next word after the arc.
pub(super) struct SpanLmComparison {
    pub(super) cand_smooth: f32,
    pub(super) raw_smooth: f32,
    pub(super) cand_clean3: f32,
    pub(super) raw_clean3: f32,
    pub(super) clean_fwd3: f32,
    pub(super) clean_right3: f32,
}

/// Builds the lattices.
pub(super) struct Generator {
    pub(super) knowledge: Arc<Knowledge>,
    pub(super) morph: MorphSupport,
    pub(super) tokenizer: Tokenizer,
    deasciifier: LatticeDeasciifier,
    pub(super) spell_checker: StemEndingSpellChecker,
    lm: BigramModel,
    rewriter: Rewriter,
    shorthand: ShorthandExpander,
    split_merger: SplitMerger,
}

impl Generator {
    pub(super) fn new(
        knowledge: Arc<Knowledge>,
        morph: MorphSupport,
        tokenizer: Tokenizer,
        deasciifier: LatticeDeasciifier,
        spell_checker: StemEndingSpellChecker,
        lm: BigramModel,
    ) -> Generator {
        let shorthand = ShorthandExpander::new(&knowledge, &morph);
        Generator {
            rewriter: Rewriter::new(),
            split_merger: SplitMerger::new(),
            shorthand,
            knowledge,
            morph,
            tokenizer,
            deasciifier,
            spell_checker,
            lm,
        }
    }

    pub(super) fn build_lattice(&self, raw_sentence: &str) -> SentenceLattice {
        let tokens = span_tokenize(&self.tokenizer, raw_sentence);
        let n = tokens.len();
        let mut outgoing: Vec<Vec<SpanArc>> = (0..n).map(|_| Vec::new()).collect();
        if n == 0 {
            return SentenceLattice {
                tokens,
                outgoing,
                sentence_ascii_ratio: 0.0,
                overt_subject_person: 0,
                sentence_all_caps: false,
                has_question_mark: false,
            };
        }
        let profile = self.analyze_sentence(raw_sentence, &tokens);
        let cap_start_at = sentence_starts(
            &tokens,
            profile.starts_cap,
            profile.sentence_all_caps,
            profile.sentence_title_noisy,
        );
        let casing_contexts = self.token_casing_contexts(
            &tokens,
            profile.sentence_all_caps,
            profile.sentence_title_noisy,
        );
        for i in 0..n {
            let tok = &tokens[i];
            let cap_here = cap_start_at[i];
            let context = casing_contexts[i];
            if tok.is_immutable() {
                let tag = encode_morph_tag(Some("Punc"), None);
                outgoing[i].push(SpanArc::plain(
                    i,
                    i + 1,
                    &tok.surface,
                    &tok.lower,
                    SRC_IDENTITY,
                    tag,
                ));
            } else {
                let entry = self.knowledge.parallel_1_to_n.get(&tok.lower);
                let slot = self.populate_slot(&tokens, i, &profile, cap_here, context, entry);
                self.emit_pruned_slot_arcs(&tokens, i, &slot, entry, &mut outgoing[i]);
            }
            let before = outgoing[i].len();
            self.split_merger.add_multi_token_merges(
                self,
                &tokens,
                i,
                cap_here,
                profile.sentence_all_caps,
                context,
                &mut outgoing[i],
            );
            let mut k = before;
            while k < outgoing[i].len() {
                if self.morph.contains_vulgar_word(&outgoing[i][k].norm_lower) {
                    outgoing[i].remove(k);
                } else {
                    k += 1;
                }
            }
        }
        SentenceLattice {
            tokens,
            outgoing,
            sentence_ascii_ratio: profile.sentence_ascii_ratio,
            overt_subject_person: profile.overt_subject_person,
            sentence_all_caps: profile.sentence_all_caps,
            has_question_mark: profile.has_question_mark,
        }
    }

    fn analyze_sentence(&self, raw_sentence: &str, tokens: &[SpanToken]) -> SentenceProfile {
        let n = tokens.len();
        let (mut alpha_words, mut all_upper_words, mut title_case_words) = (0, 0, 0);
        let (mut ascii_candidate_words, mut pure_ascii_words) = (0, 0);
        let (mut explicit_diacritic_words, mut oov_ascii_words) = (0, 0);
        let mut first_alpha_cap = None;
        let mut has_question_mark = false;
        let mut overt_subject_person = 0;
        let mut strict_known = vec![false; n];
        for (i, t) in tokens.iter().enumerate() {
            if t.kind == TokenType::Punctuation && t.surface.contains('?') {
                has_question_mark = true;
            }
            if t.is_immutable() {
                continue;
            }
            if t.shape != CasingShape::NonAlpha {
                alpha_words += 1;
                if t.shape == CasingShape::Upper {
                    all_upper_words += 1;
                } else if t.shape == CasingShape::Title {
                    title_case_words += 1;
                }
                first_alpha_cap
                    .get_or_insert_with(|| t.surface.chars().next().is_some_and(is_upper));
            }
            let regular = self.morph.has_regular_strict_analysis(&t.lower);
            strict_known[i] = regular;
            let explicit = has_explicit_turkish_diacritics(&t.lower);
            if explicit {
                explicit_diacritic_words += 1;
            }
            let upper_ambiguous_i = t.has_upper_ascii_ambiguous_i();
            if has_ascii_ambiguous_chars(&t.lower) || upper_ambiguous_i {
                ascii_candidate_words += 1;
                if upper_ambiguous_i || !explicit {
                    pure_ascii_words += 1;
                }
                if !regular || self.is_pure_ascii_vulgar(&t.lower) {
                    oov_ascii_words += 1;
                }
            }
            if overt_subject_person == 0 {
                overt_subject_person = match t.lower.as_str() {
                    "ben" => 1,
                    "sen" => 2,
                    "biz" => 4,
                    "siz" => 5,
                    _ => 0,
                };
            }
        }
        let sentence_all_caps = alpha_words >= 3 && all_upper_words * 10 >= alpha_words * 8;
        let sentence_title_noisy =
            !sentence_all_caps && alpha_words >= 4 && title_case_words * 100 >= alpha_words * 45;
        let starts_cap = sentence_all_caps || first_alpha_cap == Some(true);
        let sentence_ascii_ratio = if ascii_candidate_words > 0 {
            pure_ascii_words as f32 / ascii_candidate_words as f32
        } else {
            0.0
        };
        let run_deasciifier = ascii_candidate_words > 0
            && (oov_ascii_words > 0
                || explicit_diacritic_words == 0
                || (pure_ascii_words >= 2 && pure_ascii_words * 2 >= alpha_words));
        let deasciified = if run_deasciifier {
            self.deasciify_sentence_tokens(
                raw_sentence,
                tokens,
                sentence_all_caps,
                pure_ascii_words > 0,
            )
        } else {
            None
        };
        SentenceProfile {
            strict_known,
            sentence_all_caps,
            sentence_title_noisy,
            starts_cap,
            sentence_ascii_ratio,
            overt_subject_person,
            has_question_mark,
            deasciified,
        }
    }

    fn deasciify_sentence_tokens(
        &self,
        raw_sentence: &str,
        tokens: &[SpanToken],
        sentence_all_caps: bool,
        has_pure_ascii_words: bool,
    ) -> Option<Vec<Option<String>>> {
        let lowered_all_caps = sentence_all_caps
            && has_pure_ascii_words
            && !has_upper_turkish_diacritics(raw_sentence);
        let input = if lowered_all_caps {
            tr_lower(raw_sentence).replace('ı', "i")
        } else {
            raw_sentence.to_owned()
        };
        let output = self
            .deasciifier
            .deasciify_known_words(&input, CircumflexMode::None);
        if output == input {
            return None;
        }
        let out_tokens = span_tokenize(&self.tokenizer, &output);
        let lowered;
        let in_tokens = if lowered_all_caps {
            lowered = span_tokenize(&self.tokenizer, &input);
            &lowered
        } else {
            tokens
        };
        if out_tokens.len() != tokens.len() || in_tokens.len() != tokens.len() {
            return None;
        }
        Some(
            out_tokens
                .iter()
                .zip(in_tokens)
                .map(|(d, t)| {
                    (d.lower != t.lower || self.morph.has_regular_strict_analysis(&d.lower))
                        .then(|| d.lower.clone())
                })
                .collect(),
        )
    }

    fn populate_slot<'s>(
        &'s self,
        tokens: &'s [SpanToken],
        i: usize,
        profile: &SentenceProfile,
        cap_here: bool,
        context: u32,
        entry: Option<&RewriteEntry>,
    ) -> SlotDraftBuilder<'s> {
        let tok = &tokens[i];
        let strict_known = profile.strict_known[i];
        let mut slot = SlotDraftBuilder::new(
            tok,
            cap_here,
            profile.sentence_all_caps,
            &self.knowledge,
            &self.morph,
        );
        let expected_q = self.immediate_prev_question_vowel(
            tokens,
            profile.deasciified.as_deref(),
            i,
            profile.sentence_all_caps,
        );
        let keep_prob = entry.map_or(0.0, RewriteEntry::keep_prob);
        let keep_log_count = entry.map_or(0.0, |e| (e.keep as f64).ln_1p() as f32);
        let deasciified = profile.deasciified.as_ref().and_then(|d| d[i].as_deref());
        if deasciified.map_or(true, |d| d == tok.lower) || !self.is_pure_ascii_vulgar(&tok.lower) {
            self.add_identity(
                &mut slot,
                strict_known,
                context,
                entry,
                expected_q,
                keep_prob,
                keep_log_count,
            );
        }
        self.add_parallel_rewrites(&mut slot, tokens, i, profile, cap_here, entry);
        if !tok.is_random_laugh() {
            self.add_deasciifier_and_morph(
                &mut slot,
                strict_known,
                profile,
                cap_here,
                i,
                expected_q,
                keep_prob,
                keep_log_count,
            );
            if !strict_known {
                self.rewriter
                    .add_suffix_and_haplology_candidates(self, &mut slot);
            }
            if !strict_known
                && !tok.contains_digit()
                && !(tok.shape == CasingShape::Upper && !profile.sentence_all_caps)
            {
                self.shorthand.add_candidates(self, &mut slot);
            }
            self.rewriter
                .add_proper_acronym_and_numeral_candidates(self, &mut slot);
            if has_repeated_letters(&tok.lower) {
                self.rewriter
                    .add_elongation_candidates(self, &mut slot, expected_q, strict_known);
            }
            self.split_merger
                .add_ambiguity_preserving_splits(self, &mut slot, strict_known);
            if self.should_run_spell_checker(&slot, strict_known, profile.sentence_all_caps, entry)
            {
                let protect_mid_title = !profile.sentence_all_caps
                    && !profile.sentence_title_noisy
                    && !cap_here
                    && tok.shape == CasingShape::Title;
                self.rewriter
                    .add_guarded_spell_candidates(self, &mut slot, protect_mid_title);
            }
        }
        if slot.values().is_empty() {
            self.add_identity(
                &mut slot,
                strict_known,
                context,
                entry,
                expected_q,
                keep_prob,
                keep_log_count,
            );
        }
        if context != 0 {
            slot.apply_contextual_truecasing(context);
        }
        slot
    }

    fn is_pure_ascii_vulgar(&self, word: &str) -> bool {
        !has_explicit_turkish_diacritics(word) && self.morph.is_vulgar_only(word)
    }

    #[allow(clippy::too_many_arguments)]
    fn add_identity(
        &self,
        slot: &mut SlotDraftBuilder,
        strict_known: bool,
        context: u32,
        entry: Option<&RewriteEntry>,
        expected_q: Option<char>,
        keep_prob: f32,
        keep_log_count: f32,
    ) {
        let tok = slot.tok;
        let low = &tok.lower;
        let disharmonic = expected_q.is_some_and(|q| {
            is_standalone_question_clitic(low)
                && len(low) >= 2
                && char_at(low, 1) != q
                && is_same_rounding_question_vowel(char_at(low, 1), q)
        });
        let (prob, log_count) = if disharmonic {
            (keep_prob.min(0.12), keep_log_count.min(1.0))
        } else {
            (keep_prob, keep_log_count)
        };
        let surface = self.knowledge.truecase(
            low,
            tok.shape,
            &tok.surface,
            slot.cap_here,
            slot.sentence_all_caps,
            &self.morph,
            context,
        );
        let sources = SRC_IDENTITY
            | if strict_known { SRC_FORMAL_MORPH } else { 0 }
            | if entry.is_some_and(|e| e.keep > 0) {
                SRC_PARALLEL_1TO1
            } else {
                0
            };
        slot.add(&surface, low, sources, prob, log_count, 0.0, 0.0, 0);
    }

    fn add_parallel_rewrites(
        &self,
        slot: &mut SlotDraftBuilder,
        tokens: &[SpanToken],
        i: usize,
        profile: &SentenceProfile,
        cap_here: bool,
        entry: Option<&RewriteEntry>,
    ) {
        let Some(entry) = entry else {
            return;
        };
        let tok = &tokens[i];
        let protect_upper_acronym = tok.shape == CasingShape::Upper
            && !profile.sentence_all_caps
            && (self.knowledge.is_known_acronym_stem(&tok.lower)
                || self.morph.is_known_strict_abbreviation(&tok.lower));
        let protect_mid_title = !profile.sentence_all_caps
            && !profile.sentence_title_noisy
            && !cap_here
            && tok.shape == CasingShape::Title
            && i > 0
            && tokens[i - 1].shape == CasingShape::Title;
        for target in &entry.targets {
            let nl = &target.norm_lower;
            if *nl == tok.lower {
                continue;
            }
            if (protect_upper_acronym || protect_mid_title)
                && !equals_ignore_diacritics(&tok.lower, nl)
            {
                continue;
            }
            let source = if nl.contains(' ') {
                SRC_PARALLEL_SPLIT
            } else {
                SRC_PARALLEL_1TO1
            };
            let surface = slot.truecase(nl);
            slot.add(
                &surface,
                nl,
                source,
                entry.prob_of(nl),
                (f64::from(target.count)).ln_1p() as f32,
                0.0,
                weighted_edit_cost(&tok.lower, nl),
                count_diacritic_diffs(&tok.lower, nl),
            );
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn add_deasciifier_and_morph(
        &self,
        slot: &mut SlotDraftBuilder,
        strict_known: bool,
        profile: &SentenceProfile,
        cap_here: bool,
        i: usize,
        expected_q: Option<char>,
        keep_prob: f32,
        keep_log_count: f32,
    ) {
        let tok = slot.tok;
        if let Some(d) = profile.deasciified.as_ref().and_then(|d| d[i].as_deref()) {
            if d != tok.lower && !strips_explicit_diacritic(&tok.lower, d) {
                let diffs = count_diacritic_diffs(&tok.lower, d);
                slot.add_truecased(d, SRC_DEASCIIFIER, 0.0, diffs as f32 * 0.12, diffs);
            }
        }
        let short_ambiguous_ascii = len(&tok.lower) <= 6
            && !has_explicit_turkish_diacritics(&tok.lower)
            && has_ascii_ambiguous_chars(&tok.lower);
        if !strict_known || tok.has_upper_ascii_ambiguous_i() || short_ambiguous_ascii {
            self.add_morphological_realizations(slot);
        }
        let mid_sentence_title =
            !profile.sentence_all_caps && !cap_here && tok.shape == CasingShape::Title;
        if !mid_sentence_title {
            self.rewriter.add_question_clitic_diacritic_twins(
                self,
                slot,
                &tok.lower,
                expected_q,
                keep_prob,
                keep_log_count,
                false,
            );
        }
    }

    fn should_run_spell_checker(
        &self,
        slot: &SlotDraftBuilder,
        strict_known: bool,
        sentence_all_caps: bool,
        entry: Option<&RewriteEntry>,
    ) -> bool {
        let tok = slot.tok;
        let low = &tok.lower;
        let n = len(low);
        if strict_known
            || tok.contains_digit()
            || !(3..=18).contains(&n)
            || entry.is_some_and(|e| e.total >= 8)
            || self.knowledge.is_known_acronym_stem(low)
            || low.chars().any(|c| matches!(c, 'w' | 'x' | 'q'))
            || slot.has_low_cost_morph_draft()
        {
            return false;
        }
        if !sentence_all_caps && tok.shape == CasingShape::Upper {
            return false;
        }
        if self.morph.is_strict_proper_or_abbr_only(low)
            && (tok.shape != CasingShape::Lower || self.knowledge.clean_lm.unigram_count(low) >= 10)
        {
            return false;
        }
        !self.is_clean_loanword(low, entry)
    }

    fn is_clean_loanword(&self, low: &str, entry: Option<&RewriteEntry>) -> bool {
        if entry.is_some_and(|e| e.keep < e.total) {
            return false;
        }
        let count = self.knowledge.clean_lm.unigram_count(low);
        let n = len(low);
        if n <= 4 && count >= 12 {
            return true;
        }
        n <= 6 && !has_explicit_turkish_diacritics(low) && count >= 35
    }

    fn emit_pruned_slot_arcs(
        &self,
        tokens: &[SpanToken],
        i: usize,
        slot: &SlotDraftBuilder,
        entry: Option<&RewriteEntry>,
        arcs: &mut Vec<SpanArc>,
    ) {
        let tok = &tokens[i];
        let raw_total = entry.map_or(0, |e| e.total as i32);
        let raw_neg_cue = self.morph.has_raw_negative_verb_cue(&tok.lower);
        let next_lex = next_lexical_word(tokens, i + 1);
        let next_state = self.next_syntactic_state(tokens, i + 1, next_lex);
        let mut count = 0;
        for d in slot.values() {
            if count >= MAX_ARCS_PER_START && d.sources & SRC_IDENTITY == 0 {
                continue;
            }
            let mut arc = self.materialize_arc(i, i + 1, tok, next_lex, d);
            arc.raw_parallel_total = raw_total;
            arc.raw_neg_verb_cue = raw_neg_cue;
            arc.next_lex_state = next_state;
            arcs.push(arc);
            count += 1;
        }
    }

    fn add_morphological_realizations(&self, slot: &mut SlotDraftBuilder) {
        let low = &slot.tok.lower;
        if len(low) < 2 || slot.tok.contains_digit() {
            return;
        }
        for item in self.morph.morph_realizations(low).iter() {
            let surface = match &item.fixed_proper_surface {
                Some(fixed) => fixed.clone(),
                None => slot.truecase(&item.norm_lower),
            };
            slot.add_rule(
                &surface,
                &item.norm_lower,
                item.sources,
                item.suffix_precision,
                item.edit_cost,
                item.diacritic_diffs,
            );
        }
    }

    fn materialize_arc(
        &self,
        start: usize,
        end: usize,
        raw: &SpanToken,
        next_lex: Option<&str>,
        d: &CandidateDraft,
    ) -> SpanArc {
        let first = d.first_word_lower();
        let last = d.last_word_lower();
        let ms_last = self.morph.summarize(last);
        let ms_first = if first == last {
            ms_last
        } else {
            self.morph.summarize(first)
        };
        let internal_lm = if d.norm_lower.contains(' ') {
            self.internal_lm(&d.norm_lower)
        } else {
            0.0
        };
        let mut arc = SpanArc::new(ArcFields {
            start,
            end,
            norm_surface: d.norm_surface.clone(),
            norm_lower: d.norm_lower.clone(),
            sources: d.sources,
            first_word_morph_tag: ms_first.coarse_tag,
            coarse_morph_tag: ms_last.coarse_tag,
            head_syntax_class: ms_first.syntax_class,
            verb_person: ms_last.verb_person,
            is_regular_morph: ms_last.is_regular && ms_first.is_regular,
            is_proper_or_abbr: ms_last.is_proper_or_abbr
                || index_of(&d.norm_surface, '\'').is_some_and(|a| a > 0),
            parallel_prob: d.parallel_prob,
            parallel_log_count: d.parallel_log_count,
            suffix_precision: d.suffix_precision,
            edit_cost: d.edit_cost,
            diacritic_diffs: d.diacritic_diffs,
            case_changed: d.norm_surface != raw.surface && d.norm_lower == raw.lower,
            apostrophe_added: !raw.surface.contains('\'') && d.norm_surface.contains('\''),
            apostrophe_removed: raw.surface.contains('\'') && !d.norm_surface.contains('\''),
            strips_explicit_diacritic: strips_explicit_diacritic(&raw.lower, &d.norm_lower),
            char_phonotactic_score: self.knowledge.char_phonotactics.score_word(last),
            internal_lm_bonus: internal_lm,
        });
        arc.verb_polarity = ms_last.verb_polarity;
        let lm = &self.knowledge.clean_lm;
        arc.raw_clean_count = lm.unigram_count(&raw.lower) as i32;
        arc.raw_char_phono = self.knowledge.char_phonotactics.score_word(&raw.lower);
        if d.norm_lower != raw.lower {
            let unigram_diff =
                lm.unigram_log_prob(Some(last)) - lm.unigram_log_prob(Some(&raw.lower));
            let bigram_diff = match next_lex {
                Some(next) => {
                    lm.bigram_log_prob(Some(last), Some(next))
                        - lm.bigram_log_prob(Some(&raw.lower), Some(next))
                }
                None => 0.0,
            };
            arc.unary_clean_gain = unigram_diff + bigram_diff;
        }
        arc
    }

    /// An arc for a candidate that spans several tokens or splits one.
    #[allow(clippy::too_many_arguments)]
    pub(super) fn build_direct_arc(
        &self,
        start: usize,
        end: usize,
        norm_surface: &str,
        norm_lower: &str,
        sources: u32,
        parallel_prob: f32,
        parallel_log_count: f32,
        suffix_precision: f32,
        edit_cost: f32,
        diacritic_diffs: i32,
    ) -> SpanArc {
        let first = norm_lower.split(' ').next().unwrap_or("");
        let last = norm_lower.rsplit(' ').next().unwrap_or("");
        let ms_last = self.morph.summarize(last);
        let ms_first = if first == last {
            ms_last
        } else {
            self.morph.summarize(first)
        };
        let internal_lm = if norm_lower.contains(' ') {
            self.internal_lm(norm_lower)
        } else {
            0.0
        };
        let mut arc = SpanArc::new(ArcFields {
            start,
            end,
            norm_surface: norm_surface.to_owned(),
            norm_lower: norm_lower.to_owned(),
            sources,
            first_word_morph_tag: ms_first.coarse_tag,
            coarse_morph_tag: ms_last.coarse_tag,
            head_syntax_class: ms_first.syntax_class,
            verb_person: ms_last.verb_person,
            is_regular_morph: ms_last.is_regular && ms_first.is_regular,
            is_proper_or_abbr: ms_last.is_proper_or_abbr
                || index_of(norm_surface, '\'').is_some_and(|a| a > 0),
            parallel_prob,
            parallel_log_count,
            suffix_precision,
            edit_cost,
            diacritic_diffs,
            case_changed: false,
            apostrophe_added: norm_surface.contains('\''),
            apostrophe_removed: false,
            strips_explicit_diacritic: false,
            char_phonotactic_score: self.knowledge.char_phonotactics.score_word(last),
            internal_lm_bonus: internal_lm,
        });
        arc.verb_polarity = ms_last.verb_polarity;
        arc
    }

    fn next_syntactic_state(
        &self,
        tokens: &[SpanToken],
        next: usize,
        next_lex: Option<&str>,
    ) -> i8 {
        let Some(nt) = tokens.get(next) else {
            return NEXT_STATE_CLAUSE_END;
        };
        if matches!(nt.kind, TokenType::Emoticon | TokenType::Emoji) {
            return NEXT_STATE_CLAUSE_END;
        }
        if nt.kind == TokenType::Punctuation
            && (is_sentence_boundary_punct(nt) || nt.surface == ";" || nt.surface == ":")
        {
            return NEXT_STATE_CLAUSE_END;
        }
        let Some(next_lex) = next_lex else {
            return NEXT_STATE_CLAUSE_END;
        };
        if next_lex == "var"
            || next_lex == "yok"
            || next_lex.starts_with("vardı")
            || next_lex.starts_with("yoktu")
            || next_lex.starts_with("mevcut")
        {
            return NEXT_STATE_EXISTENTIAL;
        }
        self.morph.summarize(next_lex).verb_person
    }

    /// The language model scores of an arc and of its raw tokens, after the words
    /// `prev2` and `prev`, up to the next word after the arc.
    pub(super) fn span_lm_comparison(
        &self,
        lattice: &SentenceLattice,
        prev2: Option<&str>,
        prev: Option<&str>,
        arc: &SpanArc,
    ) -> SpanLmComparison {
        let tokens = &lattice.tokens;
        let next_lex = next_lexical_word(tokens, arc.end);
        let lm = &self.knowledge.clean_lm;
        let (mut raw_smooth, mut raw_clean3) = (0.0f32, 0.0f32);
        let (mut r_prev2, mut r_prev1) = (prev2, prev);
        for rt in &tokens[arc.start..arc.end] {
            if rt.is_immutable() {
                if is_sentence_boundary_punct(rt) {
                    r_prev2 = None;
                    r_prev1 = None;
                }
                continue;
            }
            let rw = rt.lower.as_str();
            raw_smooth += clamp_lm(self.lm_bigram(r_prev1, Some(rw)));
            raw_clean3 += lm.trigram_log_prob(r_prev2, r_prev1, Some(rw));
            r_prev2 = r_prev1;
            r_prev1 = Some(rw);
        }
        raw_smooth += clamp_lm(self.lm_bigram(r_prev1, next_lex));
        raw_clean3 += lm.trigram_log_prob(r_prev2, r_prev1, next_lex);

        let (mut cand_smooth, mut cand_clean3) = (0.0f32, 0.0f32);
        let (mut c_prev2, mut c_prev1) = (prev2, prev);
        let clean_fwd3 = lm.trigram_log_prob(c_prev2, c_prev1, Some(&arc.first_word_lower));
        if arc.word_count == 1 {
            let cw = arc.first_word_lower.as_str();
            cand_smooth += clamp_lm(self.lm_bigram(c_prev1, Some(cw)));
            cand_clean3 += clean_fwd3;
            c_prev2 = c_prev1;
            c_prev1 = Some(cw);
        } else {
            for cw in arc.norm_lower.split(' ').filter(|w| !w.is_empty()) {
                cand_smooth += clamp_lm(self.lm_bigram(c_prev1, Some(cw)));
                cand_clean3 += lm.trigram_log_prob(c_prev2, c_prev1, Some(cw));
                c_prev2 = c_prev1;
                c_prev1 = Some(cw);
            }
        }
        let clean_right3 = lm.trigram_log_prob(c_prev2, c_prev1, next_lex);
        cand_smooth += clamp_lm(self.lm_bigram(c_prev1, next_lex));
        cand_clean3 += clean_right3;
        SpanLmComparison {
            cand_smooth,
            raw_smooth,
            cand_clean3,
            raw_clean3,
            clean_fwd3,
            clean_right3,
        }
    }

    /// How much more likely the next word is after the head of a split clitic, or
    /// after a word merged with its "de" or "den", than after the raw token.
    pub(super) fn clitic_transparency_llr(&self, lattice: &SentenceLattice, arc: &SpanArc) -> f32 {
        let lm = &self.knowledge.clean_lm;
        let tokens = &lattice.tokens;
        let next_lex = next_lexical_word(tokens, arc.end);
        if arc.end == arc.start + 1 && arc.word_count == 2 {
            let lw = arc.last_word_lower.as_str();
            if lw == "de" || lw == "da" || QUESTION_TAILS.contains(&lw) {
                let raw = tokens[arc.start].lower.as_str();
                let skip = lm.bigram_log_prob(Some(&arc.first_word_lower), next_lex);
                let closed = lm.bigram_log_prob(Some(raw), next_lex);
                return (skip - closed).clamp(-12.0, 12.0);
            }
            return 0.0;
        }
        if arc.end == arc.start + 2 && arc.word_count == 1 && arc.start + 1 < tokens.len() {
            let t2 = tokens[arc.start + 1].lower.as_str();
            if LOC_OR_ABL_PARTICLES.contains(&t2) {
                let t1 = tokens[arc.start].lower.as_str();
                let merged = lm.bigram_log_prob(Some(&arc.last_word_lower), next_lex);
                let skip = lm.bigram_log_prob(Some(t1), next_lex);
                return (merged - skip).clamp(-12.0, 12.0);
            }
        }
        0.0
    }

    /// 1 when a question clitic's vowel harmonizes with the word before it, -1 when
    /// it doesn't, 0 when that can't be told.
    pub(super) fn question_clitic_harmony(
        &self,
        lattice: &SentenceLattice,
        prev1: Option<&str>,
        arc: &SpanArc,
    ) -> f32 {
        let lw = arc.last_word_lower.as_str();
        if arc.end == arc.start + 1
            && arc.word_count == 2
            && QUESTION_TAILS.contains(&lw)
            && len(lw) >= 2
        {
            return match self.morph.expected_question_vowel(&arc.first_word_lower) {
                None => 0.0,
                Some(v) if char_at(lw, 1) == v => 1.0,
                Some(_) => -1.0,
            };
        }
        let Some(prev1) = prev1 else {
            return 0.0;
        };
        if arc.end != arc.start + 1
            || arc.word_count != 1
            || arc.start == 0
            || !QUESTION_TAILS.contains(&arc.norm_lower.as_str())
        {
            return 0.0;
        }
        let tokens = &lattice.tokens;
        let all_caps = lattice.sentence_all_caps;
        let cur = &tokens[arc.start];
        if (cur.shape == CasingShape::Title && !all_caps)
            || is_xiaomi_mi_product_context(tokens, arc.start, arc.end)
        {
            return 0.0;
        }
        let prev = &tokens[arc.start - 1];
        if prev.is_immutable()
            || (prev.shape == CasingShape::Upper && !all_caps)
            || (prev.contains_digit() && !prev1.contains('\''))
        {
            return 0.0;
        }
        match self.morph.expected_question_vowel(prev1) {
            Some(v) if len(&arc.norm_lower) >= 2 => {
                if char_at(&arc.norm_lower, 1) == v {
                    1.0
                } else {
                    -1.0
                }
            }
            _ => 0.0,
        }
    }

    /// The natural log probability of a word after another by Zemberek's bigram model.
    /// `None` is the start or the end of the sentence.
    pub(super) fn lm_bigram(&self, prev: Option<&str>, cur: Option<&str>) -> f32 {
        self.lm.natural_log_probability(prev, cur)
    }

    /// Whether Zemberek's bigram model has the word, exactly as it's written.
    pub(super) fn lm_vocab_contains(&self, word: &str) -> bool {
        self.lm.contains_word(word)
    }

    pub(super) fn internal_lm(&self, multi_word: &str) -> f32 {
        let parts: Vec<&str> = multi_word.split(' ').collect();
        let mut s = 0.0f32;
        for pair in parts.windows(2) {
            s += self.lm_bigram(Some(pair[0]), Some(pair[1]));
        }
        s
    }

    fn immediate_prev_question_vowel(
        &self,
        tokens: &[SpanToken],
        deasciified: Option<&[Option<String>]>,
        idx: usize,
        sentence_all_caps: bool,
    ) -> Option<char> {
        if idx == 0 {
            return None;
        }
        let cur = &tokens[idx];
        if (!sentence_all_caps && cur.shape == CasingShape::Title)
            || is_xiaomi_mi_product_context(tokens, idx, idx + 1)
        {
            return None;
        }
        let prev = &tokens[idx - 1];
        if prev.is_immutable() || (!sentence_all_caps && prev.shape == CasingShape::Upper) {
            return None;
        }
        if prev.contains_digit() && !prev.lower.contains('\'') && !prev.surface.contains('’') {
            return None;
        }
        let query = if prev.surface.contains('’') {
            prev.lower.replace('’', "'")
        } else {
            prev.lower.clone()
        };
        if let Some(d) = deasciified.and_then(|d| d[idx - 1].as_deref()) {
            if d != query {
                if let Some(v) = self.morph.expected_question_vowel(d) {
                    return Some(v);
                }
            }
        }
        if cur.lower.contains('ı')
            && !has_explicit_turkish_diacritics(&query)
            && has_ascii_ambiguous_chars(&query)
        {
            return None;
        }
        self.morph.expected_question_vowel(&query)
    }

    fn token_casing_contexts(
        &self,
        tokens: &[SpanToken],
        all_caps: bool,
        title_noisy: bool,
    ) -> Vec<u32> {
        let n = tokens.len();
        let base = if title_noisy { CTX_SENT_TITLE_NOISY } else { 0 };
        let mut out = vec![base; n];
        for i in 0..n {
            let cur = &tokens[i];
            if cur.is_immutable() {
                continue;
            }
            let mut flags = base;
            let prev = i.checked_sub(1).map(|p| &tokens[p]);
            let next = tokens.get(i + 1);
            if prev.is_some_and(|p| p.kind == TokenType::Number || p.contains_digit()) {
                flags |= CTX_AFTER_NUMBER;
            }
            if prev.is_some_and(|p| is_calendar_day_or_year_number(&p.surface))
                || next.is_some_and(|n| is_calendar_year_number(&n.surface))
            {
                flags |= CTX_ADJ_DATE_NUM;
            }
            if next.is_some_and(|n| is_gazetteer_or_honorific_head(n, all_caps, title_noisy)) {
                flags |= CTX_BEFORE_GAZETTEER_OR_HONORIFIC;
            }
            if self.should_promote_proper_in_context(
                tokens,
                i,
                &cur.lower,
                prev,
                next,
                all_caps,
                title_noisy,
            ) {
                flags |= CTX_PROMOTE_PROPER_IN_CONTEXT;
            }
            out[i] = flags;
        }
        out
    }

    #[allow(clippy::too_many_arguments)]
    fn should_promote_proper_in_context(
        &self,
        tokens: &[SpanToken],
        idx: usize,
        cur: &str,
        prev: Option<&SpanToken>,
        next: Option<&SpanToken>,
        all_caps: bool,
        title_noisy: bool,
    ) -> bool {
        if is_holiday_word_in_phrase(cur, prev, next) {
            return true;
        }
        if self.is_post_nominal_title(cur, prev, all_caps, title_noisy) {
            return true;
        }
        if self.is_given_name_before_title_or_surname(cur, next, all_caps, title_noisy) {
            return true;
        }
        is_personal_initial(cur)
            && self.has_initial_surname_chain_ahead(tokens, idx, all_caps, title_noisy)
    }

    fn is_post_nominal_title(
        &self,
        cur: &str,
        prev: Option<&SpanToken>,
        all_caps: bool,
        title_noisy: bool,
    ) -> bool {
        let honorific =
            cur == "hanım" || cur.starts_with("hanım'") || cur == "bey" || cur.starts_with("bey'");
        let Some(prev) = prev.filter(|p| honorific && !p.is_immutable()) else {
            return false;
        };
        (!all_caps && !title_noisy && prev.shape == CasingShape::Title)
            || self.morph.is_strict_proper_or_abbr_only(&prev.lower)
    }

    fn is_given_name_before_title_or_surname(
        &self,
        cur: &str,
        next: Option<&SpanToken>,
        all_caps: bool,
        title_noisy: bool,
    ) -> bool {
        let Some(next) = next.filter(|n| GIVEN_NAME_HOMOGRAPHS.contains(&cur) && !n.is_immutable())
        else {
            return false;
        };
        if next.lower == "bey" || next.lower == "hanım" {
            return true;
        }
        !all_caps
            && !title_noisy
            && next.shape == CasingShape::Title
            && self.is_likely_proper_surname(next)
    }

    fn is_likely_proper_surname(&self, t: &SpanToken) -> bool {
        if [index_of(&t.surface, '\''), index_of(&t.surface, '’')]
            .into_iter()
            .flatten()
            .any(|a| a > 0)
        {
            return true;
        }
        self.morph.is_strict_proper_or_abbr_only(&t.lower)
            || self.knowledge.is_known_proper_or_acronym_stem(&t.lower)
    }

    fn has_initial_surname_chain_ahead(
        &self,
        tokens: &[SpanToken],
        idx: usize,
        all_caps: bool,
        title_noisy: bool,
    ) -> bool {
        for t in tokens.iter().take(idx + 4).skip(idx + 1) {
            if is_personal_initial(&t.lower) {
                if !all_caps && t.shape == CasingShape::Title {
                    return true;
                }
                continue;
            }
            return !all_caps
                && !title_noisy
                && t.shape == CasingShape::Title
                && (self.is_likely_proper_surname(t) || len(&t.lower) >= 3);
        }
        false
    }
}

/// The lowercase word of the first token from `from` on that isn't punctuation or
/// other kept tokens, or `None` when a sentence boundary or the end comes first.
pub(super) fn next_lexical_word(tokens: &[SpanToken], from: usize) -> Option<&str> {
    for t in tokens.iter().skip(from) {
        if is_sentence_boundary_punct(t) {
            return None;
        }
        if !t.is_immutable() {
            return Some(&t.lower);
        }
    }
    None
}

pub(super) fn is_sentence_boundary_punct(t: &SpanToken) -> bool {
    t.kind == TokenType::Punctuation && t.surface.chars().any(|c| matches!(c, '.' | '?' | '!'))
}

/// The two words before the next arc after `arc`, from the two before it.
pub(super) fn advance_lexical_history<'a>(
    lattice: &SentenceLattice,
    prev2: Option<&'a str>,
    prev1: Option<&'a str>,
    arc: &'a SpanArc,
) -> (Option<&'a str>, Option<&'a str>) {
    if arc.word_count == 1 && arc.end == arc.start + 1 {
        let t = &lattice.tokens[arc.start];
        if t.is_immutable() {
            return if is_sentence_boundary_punct(t) {
                (None, None)
            } else {
                (prev2, prev1)
            };
        }
        return (prev1, Some(&arc.last_word_lower));
    }
    if arc.word_count == 1 {
        return (prev1, Some(&arc.last_word_lower));
    }
    if arc.word_count == 2 {
        return (Some(&arc.first_word_lower), Some(&arc.last_word_lower));
    }
    let words: Vec<&str> = arc.norm_lower.split(' ').collect();
    (Some(words[words.len() - 2]), Some(&arc.last_word_lower))
}

pub(super) fn is_standalone_question_clitic(word: &str) -> bool {
    if len(word) < 2 {
        return false;
    }
    if QUESTION_TAILS.contains(&word) {
        return true;
    }
    let ascii = to_ascii(word);
    ascii == "miymis" || ascii == "muymus"
}

fn is_same_rounding_question_vowel(v1: char, v2: char) -> bool {
    (matches!(v1, 'i' | 'ı') && matches!(v2, 'i' | 'ı'))
        || (matches!(v1, 'u' | 'ü') && matches!(v2, 'u' | 'ü'))
}

fn is_xiaomi_mi_product_context(tokens: &[SpanToken], cur: usize, next: usize) -> bool {
    if tokens[cur].lower != "mi" {
        return false;
    }
    tokens
        .get(next)
        .is_some_and(|n| n.contains_digit() || XIAOMI_MI_PRODUCT_TAILS.contains(&n.lower.as_str()))
}

fn is_dot_or_ellipsis(s: &str) -> bool {
    matches!(s, "." | ".." | "..." | "…")
}

fn is_closing_quote_or_bracket(s: &str) -> bool {
    matches!(s, "\"" | "'" | "”" | "’" | ")" | "]")
}

/// Whether the punctuation at `i` ends a sentence inside the text, and not an
/// abbreviation, a number, a web address or an ellipsis.
fn is_true_internal_sentence_boundary(tokens: &[SpanToken], i: usize) -> bool {
    let n = tokens.len();
    let s = tokens[i].surface.as_str();
    if !matches!(s, "." | "!" | "?") || i == 0 {
        return false;
    }
    if s == "." {
        if is_dot_or_ellipsis(&tokens[i - 1].surface)
            || (i + 1 < n && is_dot_or_ellipsis(&tokens[i + 1].surface))
        {
            return false;
        }
    } else if i + 1 < n && matches!(tokens[i + 1].surface.as_str(), "!" | "?") {
        return false;
    }
    let prev = &tokens[i - 1];
    if s == "." {
        if matches!(
            prev.kind,
            TokenType::Number
                | TokenType::Url
                | TokenType::Email
                | TokenType::Mention
                | TokenType::Date
                | TokenType::Time
                | TokenType::RomanNumeral
        ) || prev.contains_digit()
            || prev.surface.contains('/')
            || prev.surface.contains(':')
        {
            return false;
        }
        let pl = prev.lower.as_str();
        if (len(pl) == 1 && is_letter(char_at(pl, 0))) || NON_SENT_END_ABBREVS.contains(&pl) {
            return false;
        }
    }
    let mut j = i + 1;
    let mut had_quote = false;
    while j < n && is_closing_quote_or_bracket(&tokens[j].surface) {
        had_quote = true;
        j += 1;
    }
    if j >= n {
        return false;
    }
    let next = &tokens[j];
    if next.is_immutable() || next.kind == TokenType::Number || next.contains_digit() {
        return false;
    }
    let nl = next.lower.as_str();
    if !nl.chars().any(is_letter) {
        return false;
    }
    if s == "." && DOMAIN_OR_FILE_EXTS.contains(&nl) {
        return false;
    }
    if j + 2 < n
        && tokens[j + 1].surface == "."
        && DOMAIN_OR_FILE_EXTS.contains(&tokens[j + 2].lower.as_str())
    {
        return false;
    }
    if j + 1 < n && matches!(tokens[j + 1].kind, TokenType::Mention | TokenType::Email) {
        return false;
    }
    !(had_quote && QUOTED_DETACHED_SUFFIXES.contains(&nl))
}

/// Which tokens start a sentence and get capitalized.
fn sentence_starts(
    tokens: &[SpanToken],
    starts_cap: bool,
    all_caps: bool,
    title_noisy: bool,
) -> Vec<bool> {
    let n = tokens.len();
    let mut out = vec![false; n];
    let first_true_bound = (0..n.saturating_sub(1)).find(|&i| {
        tokens[i].kind == TokenType::Punctuation && is_true_internal_sentence_boundary(tokens, i)
    });
    let mut pending_start = starts_cap;
    if let Some(bound) = first_true_bound.filter(|&b| !pending_start && b > 0) {
        let mut idx = 0;
        while idx < bound
            && matches!(
                tokens[idx].kind,
                TokenType::Mention | TokenType::Emoji | TokenType::Emoticon
            )
        {
            idx += 1;
        }
        if idx < bound {
            let first = &tokens[idx];
            if !first.is_immutable() && first.kind != TokenType::Number && !first.contains_digit() {
                pending_start = true;
            }
        }
    }
    let (mut after_true_end, mut after_end, mut soft) = (false, false, false);
    for (i, t) in tokens.iter().enumerate() {
        if t.kind == TokenType::Punctuation {
            let s = t.surface.as_str();
            if HARD_END_PUNCT.contains(&s) {
                if is_true_internal_sentence_boundary(tokens, i) {
                    after_true_end = true;
                    after_end = false;
                } else {
                    after_end = true;
                }
            } else if SOFT_BOUNDARY_PUNCT.contains(&s) {
                soft = true;
            }
            continue;
        }
        if matches!(t.kind, TokenType::Emoji | TokenType::Emoticon) {
            if !pending_start && !after_true_end {
                soft = true;
            }
            continue;
        }
        if t.is_immutable() {
            if matches!(
                t.kind,
                TokenType::Url
                    | TokenType::Email
                    | TokenType::Date
                    | TokenType::Time
                    | TokenType::PercentNumeral
            ) {
                pending_start = false;
                after_true_end = false;
                after_end = false;
                soft = false;
            }
            continue;
        }
        if t.kind == TokenType::Number || t.contains_digit() {
            pending_start = false;
            after_true_end = false;
            after_end = false;
            soft = false;
            continue;
        }
        let starts_upper = t.surface.chars().next().is_some_and(is_upper);
        if pending_start {
            out[i] = true;
            pending_start = false;
        } else if after_true_end {
            out[i] = true;
        } else if after_end {
            if all_caps || starts_upper {
                out[i] = true;
            }
        } else if soft && !all_caps && !title_noisy && starts_upper {
            out[i] = true;
        }
        after_true_end = false;
        after_end = false;
        soft = false;
    }
    out
}

fn is_holiday_word_in_phrase(
    cur: &str,
    prev: Option<&SpanToken>,
    next: Option<&SpanToken>,
) -> bool {
    if HOLIDAY_MODIFIERS.contains(&cur) {
        if let Some(next) = next {
            return is_holiday_head(&next.lower);
        }
    }
    is_holiday_head(cur) && prev.is_some_and(|p| HOLIDAY_MODIFIERS.contains(&p.lower.as_str()))
}

fn is_holiday_head(word: &str) -> bool {
    word.starts_with("günü") || word.starts_with("bayramı")
}

/// Whether a token is a day of the month or a year, as in "3", "(2019", "12." or
/// "12/05".
fn is_calendar_day_or_year_number(s: &str) -> bool {
    let chars: Vec<char> = s.chars().collect();
    let start = chars.iter().take_while(|&&c| c == '(' || c == '[').count();
    let end = start + chars[start..].iter().take_while(|&&c| is_digit(c)).count();
    if end == start || end - start > 4 {
        return false;
    }
    let v = number_value(&chars[start..end]);
    if !((1..=31).contains(&v) || (1850..=2099).contains(&v)) {
        return false;
    }
    if end == chars.len() || (end == chars.len() - 1 && chars[end] == '.') {
        return true;
    }
    let sep = chars[end];
    (sep == '-' || sep == '/') && end + 1 < chars.len() && is_digit(chars[end + 1])
}

fn number_value(digits: &[char]) -> u32 {
    digits.iter().fold(0, |v, &c| {
        v * 10 + crate::turkish::decimal_value(c).unwrap_or(0)
    })
}

fn is_calendar_year_number(s: &str) -> bool {
    if len(s) < 4 {
        return false;
    }
    let mut clean = if s.ends_with(')') || s.ends_with(']') || s.ends_with('.') {
        sub(s, 0, len(s) - 1)
    } else {
        s
    };
    let apostrophe = [index_of(clean, '\''), index_of(clean, '’')]
        .into_iter()
        .flatten()
        .max();
    if apostrophe == Some(4) {
        clean = sub(clean, 0, 4);
    }
    if len(clean) != 4 || !is_all_digits(clean) {
        return false;
    }
    let v = number_value(&clean.chars().collect::<Vec<_>>());
    (1850..=2099).contains(&v)
}

fn is_gazetteer_or_honorific_head(t: &SpanToken, all_caps: bool, title_noisy: bool) -> bool {
    let low = t.lower.as_str();
    if DOTTED_GAZETTEER_OR_HONORIFIC.contains(&low) {
        return true;
    }
    if !all_caps && !title_noisy && t.shape == CasingShape::Title {
        let apostrophe = [index_of(low, '\''), index_of(low, '’')]
            .into_iter()
            .flatten()
            .max();
        let stem = match apostrophe.filter(|&a| a > 0) {
            Some(a) => sub(low, 0, a),
            None => low,
        };
        return stem == "mah" || GAZETTEER_TITLE_HEAD_PREFIXES.contains(&stem);
    }
    false
}

pub(super) fn has_ascii_ambiguous_chars(lower: &str) -> bool {
    lower
        .chars()
        .any(|c| matches!(c, 'c' | 'g' | 'i' | 'o' | 's' | 'u'))
}

pub(super) fn has_explicit_turkish_diacritics(lower: &str) -> bool {
    lower
        .chars()
        .any(|c| matches!(c, 'ç' | 'ğ' | 'ı' | 'ö' | 'ş' | 'ü'))
}

pub(super) fn has_repeated_letters(s: &str) -> bool {
    max_repeated_letter_run(s) >= 2
}

/// The number of letters of two words of the same length that differ only by their
/// marks, or 0 for words of different lengths.
pub(super) fn count_diacritic_diffs(a: &str, b: &str) -> i32 {
    if len(a) != len(b) {
        return 0;
    }
    a.chars()
        .zip(b.chars())
        .filter(|&(x, y)| x != y && crate::spelling::to_ascii(x) == crate::spelling::to_ascii(y))
        .count() as i32
}

/// A weighted edit distance: changing only a letter's marks costs 0.15, inserting a
/// space or an apostrophe 0.20, replacing a letter with one 0.25, dropping an
/// apostrophe or a repeated letter 0.20, other insertions and deletions 0.85 and other
/// replacements 0.90. Words whose lengths differ by more than 8 cost that difference.
pub(super) fn weighted_edit_cost(a: &str, b: &str) -> f32 {
    if a == b {
        return 0.0;
    }
    let a: Vec<char> = a.chars().collect();
    let b: Vec<char> = b.chars().collect();
    let (n, m) = (a.len(), b.len());
    if n.abs_diff(m) > 8 {
        return n.abs_diff(m) as f32;
    }
    let mut prev: Vec<f32> = (0..=m).map(|j| j as f32 * 0.85).collect();
    let mut curr = vec![0.0f32; m + 1];
    for i in 1..=n {
        curr[0] = i as f32 * 0.85;
        let ca = a[i - 1];
        for j in 1..=m {
            let cb = b[j - 1];
            let substitution = char_substitution_cost(ca, cb);
            let insertion = if cb == '\'' || cb == ' ' { 0.20 } else { 0.85 };
            let deletion = if ca == '\'' || (i > 1 && ca == a[i - 2]) {
                0.20
            } else {
                0.85
            };
            curr[j] =
                (prev[j - 1] + substitution).min((curr[j - 1] + insertion).min(prev[j] + deletion));
        }
        std::mem::swap(&mut prev, &mut curr);
    }
    prev[m]
}

fn char_substitution_cost(ca: char, cb: char) -> f32 {
    if ca == cb {
        return 0.0;
    }
    if crate::spelling::to_ascii(ca) == crate::spelling::to_ascii(cb) {
        return 0.15;
    }
    if cb == '\'' || cb == ' ' {
        0.25
    } else {
        0.90
    }
}
