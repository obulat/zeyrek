//! Picks the best path through a sentence's lattice: an averaged perceptron scores
//! each arc with 20 dense features and hashed sparse ones, and a beam search over
//! the arcs keeps the 4 best histories at each token.
//! Zemberek: `SpanLatticePerceptronNormalizer`.

use std::io::Read;

use super::generator::{
    advance_lexical_history, has_ascii_ambiguous_chars, has_explicit_turkish_diacritics,
    is_sentence_boundary_punct, is_standalone_question_clitic, next_lexical_word, Generator,
};
use super::types::{
    clamp_lm, len, CasingShape, SentenceLattice, SpanArc, SpanToken, SRC_DEASCIIFIER,
    SRC_FORMAL_MORPH, SRC_INFORMAL_EXACT,
};
use crate::binary::{fnv1a64, mix64, Reader, WeightTable};
use crate::data::{error, Error};

const DENSE_DIM: usize = 20;
const BEAM_WIDTH: usize = 4;

const F_SMOOTH_FWD2: usize = 0;
const F_SMOOTH_RIGHT2: usize = 1;
const F_SMOOTH_INTERNAL: usize = 2;
const F_SMOOTH_SPAN_LLR: usize = 3;
const F_CLEAN_FWD3: usize = 4;
const F_CLEAN_RIGHT3: usize = 5;
const F_CLEAN_SPAN_LLR: usize = 6;
const F_PARALLEL_PROB: usize = 7;
const F_PARALLEL_LOG_CNT: usize = 8;
const F_SUFFIX_PRECISION: usize = 9;
const F_EDIT_COST: usize = 10;
const F_DIACRITIC_DIFFS: usize = 11;
const F_IS_IDENTITY_LOWER: usize = 12;
const F_IS_REGULAR_MORPH: usize = 13;
const F_CHAR_PHONOTACTICS: usize = 14;
const F_ASCII_SENT_RATIO: usize = 16;
const F_INFORMAL_EXACT_VS_STRIP: usize = 17;
const F_CLITIC_SKIP_LLR: usize = 18;
const F_QUESTION_VOWEL_HARMONY: usize = 19;

// The templates of the sparse features.
const T_LEX_LOWER_PAIR: i32 = 1;
const T_LEX_SURF_PAIR: i32 = 2;
const T_ID_OOV_MORPH_SRC: i32 = 3;
const T_SRC_ASCII_DIAC: i32 = 4;
const T_RIGHT_LEX_BIGRAM: i32 = 5;
const T_LEX_PAIR_NEXT: i32 = 6;
const T_PREV_LEX_PAIR: i32 = 7;
const T_SPLIT_TAIL_HEAD_NEXT: i32 = 8;
const T_SPLIT_TAIL_QMARK: i32 = 9;
const T_MERGE_RAW_NEXT: i32 = 10;
const T_MERGE_PREV_NORM: i32 = 11;
const T_SUBJ_VERB_AGREE: i32 = 12;
const T_CASING_TRANSITION: i32 = 13;
const T_APOSTROPHE_ADD: i32 = 14;
const T_MORPH_NEXT_SHAPE: i32 = 15;
const T_SPLIT_TAIL_HEAD: i32 = 16;
const T_APOSTROPHE_DROP: i32 = 17;
const T_MERGE_SRC_PROP: i32 = 18;
const T_MERGE_MORPH_NEXT: i32 = 19;
const T_TRANS_LEX_BIGRAM: i32 = 20;
const T_TRANS_MORPH_BIGRAM: i32 = 21;
const T_TRANS_WORD_TAG: i32 = 22;
const T_TRANS_TAG_WORD: i32 = 23;
const T_POLARITY_MATCH: i32 = 24;
const T_SRC_LEN_COST_GAIN: i32 = 25;
const T_SRC_PHONO_GAIN: i32 = 26;
const T_SRC_RAW_CLEAN_ATTEST: i32 = 27;
const T_PRON_LOC_RIGHT: i32 = 28;
const T_TRANS_PRON_LOC_LEFT: i32 = 29;
const T_TRANS_QUESTION_HARMONY: i32 = 30;

/// The weights of the perceptron.
pub(super) struct Perceptron {
    dense: [f32; DENSE_DIM],
    sparse: WeightTable,
}

/// A path through the lattice up to a token: its last arc, the path before it, the
/// last two words and the morphological tag of the last word.
struct BackPointer<'a> {
    arc: Option<&'a SpanArc>,
    prev: Option<usize>,
    prev2: Option<&'a str>,
    prev1: Option<&'a str>,
    morph_tag: i16,
    score: f32,
}

impl Perceptron {
    /// Reads the gzipped model, `perceptron.bin.gz`.
    pub(super) fn read(gzipped: &[u8]) -> Result<Perceptron, Error> {
        let mut data = Vec::new();
        flate2::read::GzDecoder::new(gzipped)
            .read_to_end(&mut data)
            .or_else(|e| error(format!("Can't read the normalization model: {e}")))?;
        let reader = &mut Reader::new(&data, "normalization model");
        let (magic, version) = (reader.int()?, reader.int()?);
        if magic != 0x5A4E_5632 || !(version == 3 || version == 5) {
            return error("Not a file of the normalization model");
        }
        let count = reader.count()?;
        if count != DENSE_DIM {
            return error(format!(
                "The normalization model has {count} dense weights instead of {DENSE_DIM}"
            ));
        }
        let mut dense = [0.0; DENSE_DIM];
        for weight in &mut dense {
            *weight = reader.float()?;
        }
        Ok(Perceptron {
            dense,
            sparse: WeightTable::read(reader)?,
        })
    }

    /// The arcs of the best path through the lattice.
    pub(super) fn decode<'a>(
        &self,
        g: &Generator,
        lattice: &'a SentenceLattice,
    ) -> Vec<&'a SpanArc> {
        let n = lattice.tokens.len();
        let mut nodes = vec![BackPointer {
            arc: None,
            prev: None,
            prev2: None,
            prev1: None,
            morph_tag: -1,
            score: 0.0,
        }];
        let mut chart: Vec<Vec<usize>> = vec![Vec::with_capacity(BEAM_WIDTH + 1); n + 1];
        chart[0].push(0);
        let mut features = Vec::with_capacity(64);
        for i in 0..n {
            if chart[i].is_empty() {
                continue;
            }
            for arc in &lattice.outgoing[i] {
                features.clear();
                unary_sparse_features(lattice, g, arc, &mut features);
                let unary = self.sparse.sum(&features);
                let mut best: Option<usize> = None;
                let mut best_total = f32::NEG_INFINITY;
                for &p in &chart[i] {
                    let prev = &nodes[p];
                    let dense = dense_features(lattice, prev.prev2, prev.prev1, arc, g);
                    let dense_score = self
                        .dense
                        .iter()
                        .zip(dense)
                        .fold(0.0f32, |sum, (w, v)| sum + w * v);
                    features.clear();
                    transition_sparse_features(
                        lattice,
                        g,
                        prev.prev1,
                        prev.morph_tag,
                        arc,
                        &mut features,
                    );
                    let total = prev.score + unary + dense_score + self.sparse.sum(&features);
                    if total > best_total {
                        best_total = total;
                        best = Some(p);
                    }
                }
                let Some(best) = best else {
                    continue;
                };
                if arc.end > n {
                    continue;
                }
                let prev = &nodes[best];
                let morph_tag = advance_morph_tag(lattice, prev.morph_tag, arc);
                let (prev2, prev1) = advance_lexical_history(lattice, prev.prev2, prev.prev1, arc);
                nodes.push(BackPointer {
                    arc: Some(arc),
                    prev: Some(best),
                    prev2,
                    prev1,
                    morph_tag,
                    score: best_total,
                });
                insert_top_k(&mut chart[arc.end], &nodes, nodes.len() - 1);
            }
        }
        let finals = &chart[n];
        if finals.is_empty() {
            return lattice.outgoing.iter().map(|arcs| &arcs[0]).collect();
        }
        let mut best = finals[0];
        for &f in &finals[1..] {
            if nodes[f].score > nodes[best].score {
                best = f;
            }
        }
        let mut path = Vec::with_capacity(n);
        let mut cur = Some(best);
        while let Some(c) = cur {
            let Some(arc) = nodes[c].arc else {
                break;
            };
            path.push(arc);
            cur = nodes[c].prev;
        }
        path.reverse();
        path
    }
}

fn advance_morph_tag(lattice: &SentenceLattice, prev: i16, arc: &SpanArc) -> i16 {
    if arc.word_count == 1 && arc.end == arc.start + 1 {
        let t = &lattice.tokens[arc.start];
        if t.is_immutable() {
            return if is_sentence_boundary_punct(t) {
                -1
            } else {
                prev
            };
        }
    }
    arc.coarse_morph_tag
}

/// Adds a path to the beam of a token. A path with the same history as one in the
/// beam replaces it if it scores higher. Otherwise it joins the beam, or replaces the
/// lowest path of a full beam that it outscores.
fn insert_top_k(beam: &mut Vec<usize>, nodes: &[BackPointer], item: usize) {
    let new = &nodes[item];
    for slot in beam.iter_mut() {
        let old = &nodes[*slot];
        if old.morph_tag == new.morph_tag && old.prev1 == new.prev1 && old.prev2 == new.prev2 {
            if new.score > old.score {
                *slot = item;
            }
            return;
        }
    }
    if beam.len() < BEAM_WIDTH {
        beam.push(item);
        return;
    }
    let mut min_index = 0;
    let mut min_score = nodes[beam[0]].score;
    for (i, &b) in beam.iter().enumerate().skip(1) {
        if nodes[b].score < min_score {
            min_score = nodes[b].score;
            min_index = i;
        }
    }
    if new.score > min_score {
        beam[min_index] = item;
    }
}

fn is_identity_lower(lattice: &SentenceLattice, arc: &SpanArc) -> bool {
    arc.end == arc.start + 1 && arc.norm_lower == lattice.tokens[arc.start].lower
}

fn dense_features(
    lattice: &SentenceLattice,
    prev2: Option<&str>,
    prev1: Option<&str>,
    arc: &SpanArc,
    g: &Generator,
) -> [f32; DENSE_DIM] {
    let next_lex = next_lexical_word(&lattice.tokens, arc.end);
    let lm = g.span_lm_comparison(lattice, prev2, prev1, arc);
    let fwd_smooth2 = clamp_lm(g.lm_bigram(prev1, Some(&arc.first_word_lower)));
    let right_smooth2 = clamp_lm(g.lm_bigram(Some(&arc.last_word_lower), next_lex));
    let internal_smooth = if arc.word_count >= 2 {
        clamp_lm(arc.internal_lm_bonus)
    } else {
        0.0
    };
    let clitic_skip_llr = g.clitic_transparency_llr(lattice, arc);
    let mut out = [0.0f32; DENSE_DIM];
    out[F_SMOOTH_FWD2] = fwd_smooth2 * 0.20;
    out[F_SMOOTH_RIGHT2] = right_smooth2 * 0.20;
    out[F_SMOOTH_INTERNAL] = internal_smooth * 0.20;
    out[F_SMOOTH_SPAN_LLR] = (lm.cand_smooth - lm.raw_smooth) * 0.20;
    out[F_CLEAN_FWD3] = lm.clean_fwd3 * 0.20;
    out[F_CLEAN_RIGHT3] = lm.clean_right3 * 0.20;
    out[F_CLEAN_SPAN_LLR] = (lm.cand_clean3 - lm.raw_clean3) * 0.20;
    out[F_PARALLEL_PROB] = arc.parallel_prob;
    out[F_PARALLEL_LOG_CNT] = arc.parallel_log_count * 0.25;
    out[F_SUFFIX_PRECISION] = arc.suffix_precision;
    out[F_EDIT_COST] = arc.edit_cost;
    out[F_DIACRITIC_DIFFS] = arc.diacritic_diffs as f32 * 0.35;
    out[F_IS_IDENTITY_LOWER] = if is_identity_lower(lattice, arc) {
        1.0
    } else {
        0.0
    };
    out[F_IS_REGULAR_MORPH] = if arc.is_regular_morph { 1.0 } else { 0.0 };
    out[F_CHAR_PHONOTACTICS] = clamp_phonotactics(arc.char_phonotactic_score) * 0.25;
    out[F_ASCII_SENT_RATIO] =
        if arc.sources & (SRC_DEASCIIFIER | SRC_FORMAL_MORPH) != 0 && arc.diacritic_diffs > 0 {
            lattice.sentence_ascii_ratio
        } else {
            0.0
        };
    out[F_INFORMAL_EXACT_VS_STRIP] = if arc.sources & SRC_INFORMAL_EXACT != 0 {
        1.0
    } else if arc.strips_explicit_diacritic {
        -1.0
    } else {
        0.0
    };
    out[F_CLITIC_SKIP_LLR] = clitic_skip_llr * 0.20;
    out[F_QUESTION_VOWEL_HARMONY] = g.question_clitic_harmony(lattice, prev1, arc) * 1.5;
    out
}

fn clamp_phonotactics(v: f32) -> f32 {
    if v.is_nan() || v.is_infinite() {
        -4.5
    } else {
        v.clamp(-6.0, 0.0)
    }
}

fn unary_sparse_features(
    lattice: &SentenceLattice,
    g: &Generator,
    arc: &SpanArc,
    out: &mut Vec<u64>,
) {
    let tokens = &lattice.tokens;
    let t0 = &tokens[arc.start];
    let raw_span = raw_span_key(tokens, arc);
    let prev_raw = if arc.start > 0 {
        tokens[arc.start - 1].lower.as_str()
    } else {
        "^"
    };
    let next_lex = next_lexical_word(tokens, arc.end).unwrap_or("$");
    let identity_lower = is_identity_lower(lattice, arc);
    let ascii_bucket = bucket_ascii_ratio(lattice.sentence_ascii_ratio);

    if arc.raw_parallel_total >= 3 {
        let raw_dotless_i = raw_span.contains('ı');
        let prev_pure_ambiguous_ascii =
            !has_explicit_turkish_diacritics(prev_raw) && has_ascii_ambiguous_chars(prev_raw);
        let context_governed_question_twin = arc.word_count == 1
            && arc.start > 0
            && !(raw_dotless_i && prev_pure_ambiguous_ascii)
            && is_standalone_question_clitic(&raw_span)
            && is_standalone_question_clitic(&arc.norm_lower)
            && g.question_clitic_harmony(lattice, Some(prev_raw), arc) != 0.0;
        if !context_governed_question_twin {
            out.push(hash2(
                T_LEX_LOWER_PAIR,
                str_hash(&raw_span),
                str_hash(&arc.norm_lower),
            ));
            out.push(hash2(
                T_LEX_SURF_PAIR,
                str_hash(&t0.surface),
                str_hash(&arc.norm_surface),
            ));
        }
        out.push(hash3(
            T_LEX_PAIR_NEXT,
            str_hash(&raw_span),
            str_hash(&arc.norm_lower),
            str_hash(next_lex),
        ));
        out.push(hash3(
            T_PREV_LEX_PAIR,
            str_hash(prev_raw),
            str_hash(&raw_span),
            str_hash(&arc.norm_lower),
        ));
    }

    let raw_regular = lattice.outgoing[arc.start]
        .first()
        .is_some_and(|a| a.is_regular_morph);
    let src = i64::from(arc.sources & 0x1FFFF);
    out.push(hash3(
        T_ID_OOV_MORPH_SRC,
        i64::from((u8::from(identity_lower) * 2) | u8::from(raw_regular)),
        i64::from(arc.is_regular_morph),
        src,
    ));
    out.push(hash3(
        T_SRC_ASCII_DIAC,
        src,
        (ascii_bucket << 1) | i64::from(raw_regular),
        i64::from(arc.diacritic_diffs > 0),
    ));
    out.push(hash2(
        T_RIGHT_LEX_BIGRAM,
        str_hash(&arc.last_word_lower),
        str_hash(next_lex),
    ));

    if arc.word_count >= 2 {
        let head_state = (i64::from(arc.first_word_morph_tag as u16) << 3)
            | i64::from(arc.head_syntax_class & 0x7);
        let tail = str_hash(&arc.last_word_lower);
        out.push(hash3(
            T_SPLIT_TAIL_HEAD_NEXT,
            tail,
            head_state,
            str_hash(next_lex),
        ));
        out.push(hash2(T_SPLIT_TAIL_HEAD, tail, head_state));
        out.push(hash2(
            T_SPLIT_TAIL_QMARK,
            tail,
            i64::from(lattice.has_question_mark),
        ));
    }
    if arc.end - arc.start >= 2 {
        out.push(hash2(
            T_MERGE_RAW_NEXT,
            str_hash(&raw_span),
            str_hash(next_lex),
        ));
        out.push(hash2(
            T_MERGE_PREV_NORM,
            str_hash(prev_raw),
            str_hash(&arc.norm_lower),
        ));
        out.push(hash2(
            T_MERGE_SRC_PROP,
            src,
            i64::from(arc.is_proper_or_abbr),
        ));
        out.push(hash3(
            T_MERGE_MORPH_NEXT,
            i64::from(arc.coarse_morph_tag as u16),
            src,
            str_hash(next_lex),
        ));
    }

    if lattice.overt_subject_person != 0 && arc.verb_person != 0 {
        out.push(hash3(
            T_SUBJ_VERB_AGREE,
            i64::from(lattice.overt_subject_person),
            i64::from(arc.verb_person),
            i64::from(identity_lower),
        ));
    }

    if arc.case_changed
        || arc.apostrophe_added
        || arc.apostrophe_removed
        || t0.shape != CasingShape::Lower
    {
        out.push(hash3(
            T_CASING_TRANSITION,
            shape_ordinal(t0.shape),
            i64::from(arc.case_changed),
            i64::from((u8::from(arc.start == 0) * 2) | u8::from(arc.is_proper_or_abbr)),
        ));
        if arc.apostrophe_added {
            out.push(hash2(
                T_APOSTROPHE_ADD,
                i64::from(arc.is_proper_or_abbr),
                src,
            ));
        }
        if arc.apostrophe_removed {
            out.push(hash2(
                T_APOSTROPHE_DROP,
                i64::from(arc.is_proper_or_abbr),
                src,
            ));
        }
    }

    let next_shape = tokens.get(arc.end).map_or(5, |t| shape_ordinal(t.shape));
    out.push(hash2(
        T_MORPH_NEXT_SHAPE,
        i64::from(arc.coarse_morph_tag),
        next_shape,
    ));

    if !identity_lower && (arc.raw_neg_verb_cue || arc.verb_polarity < 0) {
        out.push(hash3(
            T_POLARITY_MATCH,
            i64::from(arc.raw_neg_verb_cue),
            i64::from(arc.verb_polarity) + 2,
            src,
        ));
    }

    if arc.end == arc.start + 1 {
        if !identity_lower {
            let length = bucket_word_length(len(&t0.lower));
            let cost = bucket_edit_cost(arc.edit_cost);
            let gain = bucket_clean_gain(arc.unary_clean_gain);
            let phonotactics =
                bucket_phonotactic_gain(arc.char_phonotactic_score - arc.raw_char_phono);
            let clean_count = bucket_clean_count(arc.raw_clean_count);
            out.push(hash3(T_SRC_LEN_COST_GAIN, src, (length << 3) | cost, gain));
            out.push(hash3(T_SRC_PHONO_GAIN, src, length, phonotactics));
            out.push(hash3(
                T_SRC_RAW_CLEAN_ATTEST,
                src,
                clean_count,
                shape_ordinal(t0.shape),
            ));
        }
        let pronoun = locative_pronoun_code(&t0.lower);
        if pronoun != 0 {
            out.push(hash3(
                T_PRON_LOC_RIGHT,
                pronoun,
                arc.word_count as i64,
                i64::from(arc.next_lex_state),
            ));
        } else if arc.word_count == 2
            && (arc.last_word_lower == "de" || arc.last_word_lower == "da")
        {
            out.push(hash3(
                T_PRON_LOC_RIGHT,
                7,
                i64::from(arc.head_syntax_class),
                i64::from(arc.next_lex_state),
            ));
        }
    }
}

fn transition_sparse_features(
    lattice: &SentenceLattice,
    g: &Generator,
    prev1: Option<&str>,
    prev_tag: i16,
    arc: &SpanArc,
    out: &mut Vec<u64>,
) {
    let prev_word = prev1.map_or(0x1111, str_hash);
    let prev_tag = i64::from(prev_tag);
    let first = str_hash(&arc.first_word_lower);
    let first_tag = i64::from(arc.first_word_morph_tag);
    out.push(hash2(T_TRANS_LEX_BIGRAM, prev_word, first));
    out.push(hash2(T_TRANS_MORPH_BIGRAM, prev_tag, first_tag));
    out.push(hash2(T_TRANS_WORD_TAG, prev_word, first_tag));
    out.push(hash2(T_TRANS_TAG_WORD, prev_tag, first));
    if arc.end == arc.start + 1 {
        if arc.next_lex_state != 0
            && len(&arc.norm_lower) <= 6
            && is_pronoun_or_locative_pronoun(&arc.first_word_lower)
        {
            out.push(hash3(
                T_TRANS_PRON_LOC_LEFT,
                prev_tag,
                arc.word_count as i64,
                i64::from(arc.next_lex_state),
            ));
        }
        let harmony = g.question_clitic_harmony(lattice, prev1, arc);
        if harmony != 0.0 {
            out.push(hash2(
                T_TRANS_QUESTION_HARMONY,
                if harmony > 0.0 { 1 } else { -1 },
                i64::from(is_identity_lower(lattice, arc)),
            ));
        }
    }
}

/// The raw tokens an arc spans, as a feature key.
fn raw_span_key(tokens: &[SpanToken], arc: &SpanArc) -> String {
    let t0 = &tokens[arc.start].lower;
    match arc.end - arc.start {
        1 => t0.clone(),
        2 => format!("{t0}+{}", tokens[arc.start + 1].lower),
        _ => format!("{t0}+3"),
    }
}

fn shape_ordinal(shape: CasingShape) -> i64 {
    shape as i64
}

fn bucket_ascii_ratio(ratio: f32) -> i64 {
    if ratio > 0.45 {
        2
    } else if ratio > 0.10 {
        1
    } else {
        0
    }
}

fn bucket_word_length(length: usize) -> i64 {
    match length {
        8.. => 3,
        6..=7 => 2,
        5 => 1,
        _ => 0,
    }
}

fn bucket_edit_cost(cost: f32) -> i64 {
    if cost <= 0.35 {
        0
    } else if cost <= 0.85 {
        1
    } else if cost <= 1.25 {
        2
    } else {
        3
    }
}

fn bucket_clean_gain(gain: f32) -> i64 {
    if gain >= 8.0 {
        4
    } else if gain >= 4.0 {
        3
    } else if gain >= 1.5 {
        2
    } else if gain >= -0.5 {
        1
    } else {
        0
    }
}

fn bucket_phonotactic_gain(gain: f32) -> i64 {
    if gain >= 1.0 {
        3
    } else if gain >= 0.35 {
        2
    } else if gain >= -0.15 {
        1
    } else {
        0
    }
}

fn bucket_clean_count(count: i32) -> i64 {
    match count {
        80.. => 4,
        20..=79 => 3,
        5..=19 => 2,
        1..=4 => 1,
        _ => 0,
    }
}

fn locative_pronoun_code(raw_lower: &str) -> i64 {
    match raw_lower {
        "bende" => 1,
        "sende" => 2,
        "onda" | "oda" => 3,
        "bizde" => 4,
        "sizde" => 5,
        _ => 0,
    }
}

fn is_pronoun_or_locative_pronoun(word: &str) -> bool {
    matches!(
        word,
        "ben"
            | "bende"
            | "sen"
            | "sende"
            | "o"
            | "onda"
            | "oda"
            | "biz"
            | "bizde"
            | "siz"
            | "sizde"
    )
}

/// FNV-1a over the UTF-16 code units of a string, Java's `char`s, as an `i64`.
fn str_hash(s: &str) -> i64 {
    fnv1a64(s.encode_utf16()) as i64
}

/// The key of a sparse feature with two values. Java widens `int` values to `long`
/// with their sign, so the values are `i64`.
fn hash2(template: i32, a: i64, b: i64) -> u64 {
    let mut h = 0x9E37_79B9_7F4A_7C15u64.wrapping_mul((i64::from(template) + 17) as u64);
    h = mix64(h ^ a as u64);
    h = mix64(h ^ b as u64);
    if h == 0 {
        1
    } else {
        h
    }
}

fn hash3(template: i32, a: i64, b: i64, c: i64) -> u64 {
    let mut h = 0x9E37_79B9_7F4A_7C15u64.wrapping_mul((i64::from(template) + 31) as u64);
    h = mix64(h ^ a as u64);
    h = mix64(h ^ b as u64);
    h = mix64(h ^ c as u64);
    if h == 0 {
        1
    } else {
        h
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn str_hash_is_fnv_over_utf16() {
        assert_eq!(str_hash(""), 0xcbf2_9ce4_8422_2325u64 as i64);
        let mut h: u64 = 0xcbf2_9ce4_8422_2325;
        h ^= 0x131;
        h = h.wrapping_mul(0x100_0000_01b3);
        assert_eq!(str_hash("ı"), h as i64);
    }

    #[test]
    fn negative_values_hash_with_their_sign() {
        assert_ne!(
            hash2(T_TRANS_MORPH_BIGRAM, -1, 3),
            hash2(T_TRANS_MORPH_BIGRAM, 0xFFFF, 3)
        );
    }
}
