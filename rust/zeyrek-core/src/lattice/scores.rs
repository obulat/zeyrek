//! The hashed features of the sentence model and the scores made from them. Python: the
//! feature hashes and sentence scores of `zeyrek/lattice_deasciifier.py`.

use super::candidates::{Candidate, Pos};
use super::model::{LexiconPriors, WeightTable};
use super::text::{Casing, Token, ends_with, is_apostrophe};

const GOLDEN_GAMMA: u64 = 0x9E37_79B9_7F4A_7C15;

fn mix64(mut z: u64) -> u64 {
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    z ^ (z >> 31)
}

pub(super) fn hash1(namespace: u64, a: u64) -> u64 {
    mix64(namespace.wrapping_mul(GOLDEN_GAMMA) ^ mix64(a))
}

pub(super) fn hash2(namespace: u64, a: u64, b: u64) -> u64 {
    let h = mix64(namespace.wrapping_mul(GOLDEN_GAMMA) ^ a);
    mix64(h ^ b.wrapping_mul(GOLDEN_GAMMA))
}

pub(super) fn hash3(namespace: u64, a: u64, b: u64, c: u64) -> u64 {
    let h = mix64(namespace.wrapping_mul(GOLDEN_GAMMA) ^ a);
    let h = mix64(h ^ b.wrapping_mul(GOLDEN_GAMMA));
    mix64(h ^ c)
}

/// FNV-1a over the UTF-16 code units of a word, mixed as the other hashes are.
pub(super) fn hash_string(text: &[u16]) -> u64 {
    let mut h: u64 = 0xCBF2_9CE4_8422_2325;
    for &c in text {
        h = (h ^ u64::from(c)).wrapping_mul(0x0100_0000_01B3);
    }
    mix64(h)
}

pub(super) fn hash_prefix(text: &[u16], size: usize) -> u64 {
    hash_string(&text[..size.min(text.len())])
}

pub(super) fn hash_suffix(text: &[u16], size: usize) -> u64 {
    hash_string(&text[text.len().saturating_sub(size)..])
}

/// A negative value as Java widens an `int` to a `long`.
fn signed(value: i64) -> u64 {
    value as u64
}

const UNSEEN_OOV: f32 = -6.0;
const UNSEEN: f32 = -4.2;

/// The score of a candidate from its corpus prior, the letter model and rules about
/// its analysis, before the weights of its features.
pub(super) fn prior_score(
    index: usize,
    tokens: &[Token],
    sentence_capitalized: bool,
    candidate: &Candidate,
    empirical: f32,
    letters: f32,
    priors: &LexiconPriors,
) -> f32 {
    let token = &tokens[index];
    let mut s = 0.75 * empirical + 0.25 * letters;
    if !candidate.oov && empirical == 0.0 && priors.lemma_counts.size() > 0 {
        let count = priors.lemma_log_count(candidate);
        if count > 0.0 {
            s += 0.14 * (count - 4.0);
        } else {
            s -= 0.28;
        }
    }
    if candidate.oov {
        s -= 1.6;
    } else {
        s -= 0.18 * (candidate.group_count.saturating_sub(1)) as f32;
        if candidate.informal {
            s -= 0.35;
        }
        if candidate.is_abbreviation() && token.casing != Casing::Upper {
            s -= 2.2;
        }
        let proper = candidate.is_proper_noun();
        if token.casing == Casing::Title && token.has_apostrophe() {
            s += if proper { 1.25 } else { -0.35 };
        } else if !token.sentence_start && token.casing == Casing::Title {
            if proper && candidate.case == "Nom" && candidate.possessive == "Pnon" {
                s += 0.65;
            }
        } else if token.casing == Casing::Lower && proper {
            s -= if sentence_capitalized && !token.sentence_start {
                1.25
            } else {
                0.45
            };
        }
        if candidate.pos == Pos::Duplicator {
            let ascii = &token.ascii_lower;
            if (index > 0 && tokens[index - 1].ascii_lower == *ascii)
                || tokens
                    .get(index + 1)
                    .is_some_and(|next| next.ascii_lower == *ascii)
            {
                s += 1.6;
            }
        }
        if candidate.pos == Pos::Noun
            && candidate.last_group_pos == Pos::Verb
            && candidate.possessive != "Pnon"
            && ["sın", "sin", "sun", "sün"]
                .iter()
                .any(|ending| ends_with(&candidate.surface, ending))
        {
            s -= 1.6;
        }
    }
    if priors.is_taboo(&candidate.surface) && token.original != candidate.surface {
        s -= 4.5;
    }
    s
}

pub(super) fn unary_features(
    index: usize,
    tokens: &[Token],
    sentence_end: u16,
    sentence_capitalized: bool,
    candidate: &Candidate,
    letters: f32,
) -> Vec<u64> {
    let token = &tokens[index];
    let n = tokens.len();
    let lemma = candidate.lemma_hash;
    let surface = candidate.surface_hash;
    let mut features = vec![hash1(501, surface), hash1(502, lemma)];
    if token.right_punct != u16::from(b' ') {
        let punct = u64::from(token.right_punct);
        features.push(hash2(503, lemma, punct));
        features.push(hash2(504, candidate.morph_tag_hash, punct));
    }
    if sentence_end == u16::from(b'?') || sentence_end == u16::from(b'!') {
        features.push(hash2(
            505,
            candidate.morph_tag_hash,
            u64::from(sentence_end),
        ));
    }
    let shape = ((token.casing as u64) << 2)
        | if token.sentence_start { 2 } else { 0 }
        | u64::from(sentence_capitalized);
    let proper = u64::from(candidate.is_proper_noun());
    features.push(hash3(506, shape, proper, candidate.pos as u64));
    // Java's `Math.round` of a float, which rounds halves up. Adding the half in f64
    // keeps a float just under a half, such as 0.49999997, from rounding up.
    let bucket = ((f64::from(letters) + 0.5).floor() as i64).clamp(-6, 0);
    features.push(hash2(507, signed(bucket), u64::from(candidate.oov)));

    let mut previous_hash = 0;
    if index > 0 {
        let previous = &tokens[index - 1].ascii_lower;
        previous_hash = hash_string(previous);
        features.push(hash2(512, previous_hash, lemma));
        features.push(hash2(513, previous_hash, surface));
        if previous.len() >= 3 {
            features.push(hash2(514, hash_prefix(previous, 5), lemma));
            features.push(hash2(510, hash_suffix(previous, 3), lemma));
        }
    }
    let mut next_hash = 0;
    if index + 1 < n {
        let following = &tokens[index + 1].ascii_lower;
        next_hash = hash_string(following);
        features.push(hash2(515, lemma, next_hash));
        features.push(hash2(516, surface, next_hash));
        if following.len() >= 3 {
            features.push(hash2(517, lemma, hash_prefix(following, 5)));
            features.push(hash2(511, lemma, hash_suffix(following, 2)));
        }
    }
    if previous_hash != 0 && next_hash != 0 {
        features.push(hash3(518, previous_hash, surface, next_hash));
    }
    // The first letters of the words two to five away, which stand for their stems:
    // the heads on the right and the topic of the sentence.
    let start = index.saturating_sub(5);
    for (j, context) in tokens.iter().enumerate().take(index + 6).skip(start) {
        if j + 1 >= index && j <= index + 1 {
            continue;
        }
        let context = &context.ascii_lower;
        if context.len() >= 4 {
            features.push(hash2(519, lemma, hash_prefix(context, 5)));
        }
    }
    features
}

pub(super) fn trigram_features(a: &Candidate, b: &Candidate, c: &Candidate, out: &mut Vec<u64>) {
    out.push(hash3(524, a.lemma_hash, b.lemma_hash, c.lemma_hash));
    out.push(hash3(525, a.morph_tag_hash, b.morph_tag_hash, c.lemma_hash));
}

pub(super) fn transition_features(
    previous2: &Candidate,
    previous: &Candidate,
    current: &Candidate,
    out: &mut Vec<u64>,
) {
    out.push(hash2(520, previous.surface_hash, current.surface_hash));
    out.push(hash2(521, previous.lemma_hash, current.lemma_hash));
    out.push(hash2(522, previous.morph_tag_hash, current.lemma_hash));
    out.push(hash2(523, previous.lemma_hash, current.morph_tag_hash));
    trigram_features(previous2, previous, current, out);
    out.push(hash2(526, previous.case_hash, current.lemma_hash));
    out.push(hash2(
        527,
        previous.last_group_pos as u64,
        current.pos as u64,
    ));
    out.push(hash2(
        530,
        ((previous.pos as u64) << 1) | u64::from(previous.plural),
        ((current.pos as u64) << 1) | u64::from(current.plural),
    ));
    out.push(hash2(528, previous.vowel_harmony, current.surface_hash));
    if current.question {
        out.push(hash2(529, previous.vowel_harmony, current.surface_hash));
    }
}

fn wide_context_features(
    index: usize,
    sequence: &[&Candidate],
    candidate: &Candidate,
    out: &mut Vec<u64>,
) {
    let start = index.saturating_sub(6);
    for (j, &context) in sequence.iter().enumerate().take(index + 7).skip(start) {
        let distance = j as i64 - index as i64;
        if (-1..=1).contains(&distance) {
            continue;
        }
        if !context.content_word {
            continue;
        }
        out.push(hash2(541, candidate.lemma_hash, context.lemma_hash));
        if (-3..=3).contains(&distance) {
            let side = if distance < 0 { signed(-1) } else { 1 };
            out.push(hash3(542, candidate.lemma_hash, context.lemma_hash, side));
        }
    }
}

/// The score of a candidate in the place of the one chosen at `index`, by its unary
/// score, the pairs and trigrams it's in and the content words around it.
pub(super) fn score_in_sequence(
    index: usize,
    sequence: &[&Candidate],
    candidate: &Candidate,
    unary: f32,
    weights: &WeightTable,
    boundary: &Candidate,
    features: &mut Vec<u64>,
) -> f32 {
    let n = sequence.len();
    let previous2 = if index >= 2 {
        sequence[index - 2]
    } else {
        boundary
    };
    let previous = if index >= 1 {
        sequence[index - 1]
    } else {
        boundary
    };
    features.clear();
    transition_features(previous2, previous, candidate, features);
    let mut score = unary + weights.sum(features);
    if index + 1 < n {
        let following = sequence[index + 1];
        features.clear();
        transition_features(previous, candidate, following, features);
        score += weights.sum(features);
        if index + 2 < n {
            features.clear();
            trigram_features(candidate, following, sequence[index + 2], features);
            score += weights.sum(features);
        }
    }
    features.clear();
    wide_context_features(index, sequence, candidate, features);
    score + weights.sum(features)
}

pub(super) fn empirical_priors(
    candidates: &[Candidate],
    confusion: Option<&super::model::ConfusionSet>,
) -> Vec<f32> {
    match confusion {
        None => vec![0.0; candidates.len()],
        Some(confusion) => candidates
            .iter()
            .map(|c| confusion.log_prob(&c.surface, if c.oov { UNSEEN_OOV } else { UNSEEN }))
            .collect(),
    }
}

/// The corpus priors of the stems before the apostrophe of the candidates.
pub(super) fn stem_priors(
    candidates: &[Candidate],
    token: &Token,
    priors: &LexiconPriors,
) -> Vec<f32> {
    let index = token.apostrophe();
    let Some(confusion) = priors.confusion(
        &token.ascii_lower[..index],
        token.casing,
        token.sentence_start,
    ) else {
        return vec![0.0; candidates.len()];
    };
    candidates
        .iter()
        .map(|c| {
            if c.surface.len() > index && is_apostrophe(c.surface[index]) {
                confusion.log_prob(&c.surface[..index], if c.oov { UNSEEN_OOV } else { UNSEEN })
            } else {
                0.0
            }
        })
        .collect()
}
