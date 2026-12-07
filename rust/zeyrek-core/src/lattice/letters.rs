//! The letter model: Zemberek's `CharacterHarmonyModel`, which scores each letter by
//! the letters around it and the vowel harmony state before it. Python: the letter
//! model functions of `zeyrek/lattice_deasciifier.py`.

use super::candidates::Candidate;
use super::scores::{hash_prefix, hash_suffix, hash1, hash2, hash3};
use super::text::{
    JString, Token, ascii_lower_char, is_apostrophe, is_digit, is_letter, is_turkish_specific,
    is_whitespace, turkish_lower_char,
};
use crate::binary::WeightTable;

const CONTEXT_RADIUS: usize = 6;
/// Longer than any Turkish word. Scoring each one-letter change of a word takes time
/// quadratic in its length, so the letter model doesn't try them past this.
const LONGEST_WORD: usize = 100;

fn advance_harmony(previous: usize, c: u16) -> usize {
    match char::from_u32(u32::from(c)) {
        Some('a' | 'ı') => 1,
        Some('o' | 'u') => 2,
        Some('e' | 'i' | 'â' | 'î') => 3,
        Some('ö' | 'ü' | 'û') => 4,
        _ => previous,
    }
}

fn letter_options(raw: u16, ascii_lower: u16, pin_turkish: bool) -> Vec<u16> {
    if !is_letter(raw) {
        return vec![raw];
    }
    if pin_turkish && is_turkish_specific(raw) {
        return vec![turkish_lower_char(raw)];
    }
    let turkish = match char::from_u32(u32::from(ascii_lower)) {
        Some('c') => 'ç',
        Some('g') => 'ğ',
        Some('i') => 'ı',
        Some('o') => 'ö',
        Some('s') => 'ş',
        Some('u') => 'ü',
        _ => return vec![ascii_lower],
    };
    vec![ascii_lower, turkish as u16]
}

fn symbol(c: u16) -> u64 {
    let a = ascii_lower_char(c);
    if (u16::from(b'a')..=u16::from(b'z')).contains(&a) {
        u64::from(a - u16::from(b'a') + 1)
    } else if is_apostrophe(c) {
        29
    } else if is_digit(c) {
        30
    } else {
        31
    }
}

fn window_side(text: &[u16], start: isize, step: isize) -> u64 {
    let mut packed = 0;
    let mut p = start;
    let mut hit_space = false;
    for k in 0..CONTEXT_RADIUS {
        let symbol = if p < 0 || p as usize >= text.len() {
            27
        } else {
            let c = text[p as usize];
            p += step;
            if is_whitespace(c) {
                let symbol = if hit_space { 27 } else { 28 };
                hit_space = true;
                symbol
            } else {
                symbol(c)
            }
        };
        packed |= symbol << (k * 5);
    }
    packed
}

fn window(text: &[u16], center: usize) -> u64 {
    let center = center as isize;
    window_side(text, center - 1, -1) | (window_side(text, center + 1, 1) << 32)
}

/// For each character, the nearest vowel before it, or "_" if there is none.
fn nearest_vowels(chars: impl Iterator<Item = u16>) -> Vec<u64> {
    let mut vowel = u64::from(b'_');
    chars
        .map(|c| {
            let before = vowel;
            if matches!(
                char::from_u32(u32::from(c)),
                Some('a' | 'e' | 'i' | 'o' | 'u')
            ) {
                vowel = u64::from(c);
            }
            before
        })
        .collect()
}

/// For each letter of `word`, the nearest vowels before and after it, packed.
fn surrounding_vowels(word: &[u16]) -> Vec<u64> {
    let before = nearest_vowels(word.iter().copied());
    let mut after = nearest_vowels(word.iter().rev().copied());
    after.reverse();
    before
        .iter()
        .zip(&after)
        .map(|(&b, &a)| (b << 16) | a)
        .collect()
}

struct Word {
    prefix: u64,
    suffix: u64,
    length: usize,
}

impl Word {
    fn of(ascii_lower: &[u16]) -> Word {
        Word {
            prefix: hash_prefix(ascii_lower, 4),
            suffix: hash_suffix(ascii_lower, 4),
            length: ascii_lower.len(),
        }
    }

    fn emission(&self, window: u64, vowels: u64, pos: usize, c: u16, out: &mut Vec<u64>) {
        let l1 = window & 0x1F;
        let l2 = window & 0x3FF;
        let l3 = window & 0x7FFF;
        let l5 = window & 0x1FF_FFFF;
        let right = window >> 32;
        let r1 = right & 0x1F;
        let r2 = right & 0x3FF;
        let r3 = right & 0x7FFF;
        let r5 = right & 0x1FF_FFFF;
        let dist_right = (self.length - 1 - pos).min(6) as u64;
        let dist_left = pos.min(6) as u64;
        let ch = u64::from(c);
        out.extend([
            hash1(101, ch),
            hash2(102, l1, ch),
            hash2(103, l2, ch),
            hash2(104, l3, ch),
            hash2(105, l5, ch),
            hash2(106, r1, ch),
            hash2(107, r2, ch),
            hash2(108, r3, ch),
            hash2(109, r5, ch),
            hash3(110, l1, r1, ch),
            hash3(111, l2, r1, ch),
            hash3(112, l1, r2, ch),
            hash3(113, l2, r2, ch),
            hash3(114, l3, r2, ch),
            hash3(115, l2, r3, ch),
            hash2(116, (dist_left << 4) | dist_right, ch),
            hash3(117, self.suffix, dist_right, ch),
            hash3(118, self.prefix, dist_left, ch),
            hash3(119, vowels, dist_right, ch),
        ]);
    }

    fn transition(
        &self,
        previous: usize,
        c: u16,
        following: usize,
        pos: usize,
        out: &mut Vec<u64>,
    ) {
        let previous = previous as u64;
        out.push(hash2(130, previous, u64::from(c)));
        out.push(hash3(131, previous, following as u64, pos.min(5) as u64));
        if pos == self.length - 1 {
            out.push(hash2(132, previous, u64::from(c)));
        }
    }
}

/// The letter model's score of each candidate, relative to the best one and at least
/// -6, from the letters where the candidates differ.
pub(super) fn letter_scores(
    weights: &WeightTable,
    text: &[u16],
    token: &Token,
    candidates: &[Candidate],
) -> Vec<f32> {
    let k = candidates.len();
    let ascii = &token.ascii_lower;
    if k <= 1 || candidates.iter().any(|c| c.surface.len() != ascii.len()) {
        return vec![0.0; k];
    }
    let word = Word::of(ascii);
    let vowels_at = surrounding_vowels(ascii);
    let mut harmony = vec![0; k];
    let mut raw = vec![0.0f32; k];
    let mut features = Vec::with_capacity(24);
    for pos in 0..word.length {
        let first = candidates[0].surface[pos];
        if candidates
            .iter()
            .zip(&harmony)
            .all(|(c, &h)| c.surface[pos] == first && h == harmony[0])
        {
            let following = advance_harmony(harmony[0], first);
            harmony.fill(following);
            continue;
        }
        let window = window(text, token.start + pos);
        let vowels = vowels_at[pos];
        for (i, candidate) in candidates.iter().enumerate() {
            let c = candidate.surface[pos];
            let following = advance_harmony(harmony[i], c);
            features.clear();
            word.emission(window, vowels, pos, c, &mut features);
            word.transition(harmony[i], c, following, pos, &mut features);
            raw[i] += weights.sum(&features);
            harmony[i] = following;
        }
    }
    let best = raw.iter().copied().fold(f32::NEG_INFINITY, f32::max);
    raw.iter()
        .map(|&score| (score - best).clamp(-6.0, 0.0))
        .collect()
}

/// The most likely spellings of a word by the letter model, with their scores: the
/// best one by Viterbi search over the vowel harmony states, then, unless the word is
/// longer than any Turkish word, the best one with one letter changed.
pub(super) fn decode_letters(
    weights: &WeightTable,
    text: &[u16],
    token: &Token,
    max_candidates: usize,
) -> Vec<(JString, f32)> {
    let original = &token.original;
    let ascii = &token.ascii_lower;
    let length = original.len();
    if length == 0 {
        return vec![(Vec::new(), 0.0)];
    }
    let word = Word::of(ascii);
    let vowels_at = surrounding_vowels(ascii);
    let mut dp = vec![[f32::NEG_INFINITY; 5]; length + 1];
    dp[0][0] = 0.0;
    let mut back_state = vec![[0usize; 5]; length];
    let mut back_char = vec![[0u16; 5]; length];
    let mut options_at = Vec::with_capacity(length);
    let mut emissions_at = Vec::with_capacity(length);
    let mut features = Vec::with_capacity(24);
    for pos in 0..length {
        let options = letter_options(original[pos], ascii[pos], token.has_pinned_turkish);
        let mut emissions = vec![0.0f32; options.len()];
        if options.len() > 1 {
            let window = window(text, token.start + pos);
            let vowels = vowels_at[pos];
            for (i, &c) in options.iter().enumerate() {
                features.clear();
                word.emission(window, vowels, pos, c, &mut features);
                emissions[i] = weights.sum(&features);
            }
        }
        for previous in 0..5 {
            let score = dp[pos][previous];
            if score == f32::NEG_INFINITY {
                continue;
            }
            for (i, &c) in options.iter().enumerate() {
                let following = advance_harmony(previous, c);
                features.clear();
                word.transition(previous, c, following, pos, &mut features);
                let total = score + emissions[i] + weights.sum(&features);
                if total > dp[pos + 1][following] {
                    dp[pos + 1][following] = total;
                    back_state[pos][following] = previous;
                    back_char[pos][following] = c;
                }
            }
        }
        options_at.push(options);
        emissions_at.push(emissions);
    }

    let mut best_state = 0;
    let mut best_score = f32::NEG_INFINITY;
    for (state, &score) in dp[length].iter().enumerate() {
        if score > best_score {
            best_score = score;
            best_state = state;
        }
    }
    let mut best = vec![0u16; length];
    let mut state = best_state;
    for pos in (0..length).rev() {
        best[pos] = back_char[pos][state];
        state = back_state[pos][state];
    }
    let mut results = vec![(best.clone(), best_score)];
    if max_candidates <= 1 || length > LONGEST_WORD {
        return results;
    }
    for pos in 0..length {
        if options_at[pos].len() <= 1 {
            continue;
        }
        for &alternative in &options_at[pos] {
            if alternative == best[pos] {
                continue;
            }
            let mut path = best.clone();
            path[pos] = alternative;
            if results.iter().any(|(surface, _)| *surface == path) {
                continue;
            }
            let score = path_score(weights, &word, &path, &options_at, &emissions_at);
            results.push((path, score));
        }
    }
    results.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal));
    results.truncate(max_candidates);
    results
}

fn path_score(
    weights: &WeightTable,
    word: &Word,
    path: &[u16],
    options_at: &[Vec<u16>],
    emissions_at: &[Vec<f32>],
) -> f32 {
    let mut total = 0.0f32;
    let mut previous = 0;
    let mut features = Vec::with_capacity(4);
    for (pos, &c) in path.iter().enumerate() {
        if let Some(i) = options_at[pos].iter().position(|&o| o == c) {
            total += emissions_at[pos][i];
        }
        let following = advance_harmony(previous, c);
        features.clear();
        word.transition(previous, c, following, pos, &mut features);
        total += weights.sum(&features);
        previous = following;
    }
    total
}
