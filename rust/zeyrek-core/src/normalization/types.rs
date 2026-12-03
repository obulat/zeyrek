//! The tokens and candidate arcs of a sentence's lattice, the Java character and case
//! rules the normalizer follows, and the joining of the chosen words back into text.
//! Zemberek: `NormV2Types`.

use crate::phonetics::is_voiceless;
use crate::python_chars;
use crate::spelling;
use crate::turkish::decimal_value;
use crate::{TokenType, Tokenizer};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum CasingShape {
    Lower,
    Title,
    Upper,
    Mixed,
    NonAlpha,
}

// Where a candidate comes from, as bits of `SpanArc::sources`.
pub(super) const SRC_IDENTITY: u32 = 1;
pub(super) const SRC_PARALLEL_1TO1: u32 = 1 << 1;
pub(super) const SRC_PARALLEL_SPLIT: u32 = 1 << 2;
pub(super) const SRC_PARALLEL_MERGE: u32 = 1 << 3;
pub(super) const SRC_FORMAL_MORPH: u32 = 1 << 4;
pub(super) const SRC_INFORMAL_MORPH: u32 = 1 << 5;
pub(super) const SRC_DEASCIIFIER: u32 = 1 << 6;
pub(super) const SRC_SUFFIX_RULE: u32 = 1 << 7;
pub(super) const SRC_OOV_APOSTROPHE: u32 = 1 << 8;
pub(super) const SRC_ELONGATION: u32 = 1 << 9;
pub(super) const SRC_SPELLCHECK: u32 = 1 << 10;
pub(super) const SRC_CLITIC_SPLIT: u32 = 1 << 11;
pub(super) const SRC_COMPOUND_MERGE: u32 = 1 << 12;
pub(super) const SRC_NUMERAL_JOIN: u32 = 1 << 13;
pub(super) const SRC_INFORMAL_EXACT: u32 = 1 << 14;
pub(super) const SRC_APOSTROPHE_DROP: u32 = 1 << 15;
pub(super) const SRC_SHORTHAND: u32 = 1 << 16;

// The syntactic class of the head word of a split or a merge.
pub(super) const HEAD_SYNTAX_OTHER: i8 = 0;
pub(super) const HEAD_SYNTAX_FINITE_OR_CONVERB: i8 = 1;
pub(super) const HEAD_SYNTAX_PRON_ADV_CONJ: i8 = 2;
pub(super) const HEAD_SYNTAX_NOMINAL: i8 = 3;

const TRAILING_PUNCT: &str = ".,;:!?…)]}»”’%";
const OPENING_PUNCT: &str = "([{«“‘";
const EMOTICON_MOUTHS: &str = "()dDpP/\\|oO03";
const EMOTICON_EXTRAS: &str = "()dDpP/\\|oO03><*";

// Java's `Character` predicates, by Python's rules as `python_chars` has them. Strings
// are handled as characters where Java counts UTF-16 units, which differ only outside
// the Basic Multilingual Plane.

pub(super) fn is_letter(c: char) -> bool {
    python_chars::is_alpha(c)
}

pub(super) fn is_upper(c: char) -> bool {
    python_chars::is_upper(c)
}

pub(super) fn is_lower(c: char) -> bool {
    python_chars::is_lower(c)
}

pub(super) fn is_digit(c: char) -> bool {
    decimal_value(c).is_some()
}

pub(super) fn len(s: &str) -> usize {
    s.chars().count()
}

/// The characters of `s` from `start` to `end`, counted in characters.
pub(super) fn sub(s: &str, start: usize, end: usize) -> &str {
    let byte = |n: usize| s.char_indices().nth(n).map_or(s.len(), |(i, _)| i);
    &s[byte(start)..byte(end)]
}

/// The characters of `s` from `start` on.
pub(super) fn from(s: &str, start: usize) -> &str {
    &s[s.char_indices().nth(start).map_or(s.len(), |(i, _)| i)..]
}

pub(super) fn char_at(s: &str, i: usize) -> char {
    s.chars().nth(i).unwrap_or('\0')
}

/// The character index of the first `c` in `s`.
pub(super) fn index_of(s: &str, c: char) -> Option<usize> {
    s.chars().position(|x| x == c)
}

/// The character index of the last `c` in `s`.
pub(super) fn last_index_of(s: &str, c: char) -> Option<usize> {
    let n = len(s);
    s.chars().rev().position(|x| x == c).map(|i| n - 1 - i)
}

/// Java's `toLowerCase` in the Turkish locale, after turning "’" into "'".
pub(super) fn tr_lower(s: &str) -> String {
    spelling::lower(&s.replace('’', "'"))
}

/// Java's `toUpperCase` in the Turkish locale, after turning "’" into "'".
pub(super) fn tr_upper(s: &str) -> String {
    spelling::upper(&s.replace('’', "'"))
}

/// The word with its first character uppercase by the Turkish rules, and the rest
/// as it is.
pub(super) fn tr_capitalize(s: &str) -> String {
    let mut chars = s.chars();
    match chars.next() {
        Some(first) => spelling::upper(&first.to_string()) + chars.as_str(),
        None => String::new(),
    }
}

/// The word with each Turkish letter replaced by its ASCII letter: Zemberek's
/// `TurkishAlphabet.toAscii`.
pub(super) fn to_ascii(s: &str) -> String {
    s.chars().map(spelling::to_ascii).collect()
}

pub(super) fn contains_digit(s: &str) -> bool {
    s.chars().any(is_digit)
}

pub(super) fn is_all_digits(s: &str) -> bool {
    !s.is_empty() && s.chars().all(is_digit)
}

pub(super) fn is_digits_or_punct_only(s: &str) -> bool {
    !s.is_empty() && !s.chars().any(is_letter)
}

pub(super) fn is_personal_initial(s: &str) -> bool {
    let chars: Vec<char> = s.chars().collect();
    chars.len() == 2 && chars[1] == '.' && is_letter(chars[0])
}

pub(super) fn has_upper_turkish_diacritics(s: &str) -> bool {
    s.chars().any(|c| "İÇĞÖŞÜ".contains(c))
}

/// Zemberek's `TurkishAlphabet.isVoicelessConsonant`.
pub(super) fn is_voiceless_consonant(c: char) -> bool {
    c.to_lowercase().all(is_voiceless)
}

/// A log probability clamped to [-20, 0], with -20 for NaN and the infinities.
pub(super) fn clamp_lm(v: f32) -> f32 {
    if v.is_nan() || v.is_infinite() {
        -20.0
    } else {
        v.clamp(-20.0, 0.0)
    }
}

pub(super) fn detect_shape(s: &str) -> CasingShape {
    let (mut upper, mut lower) = (0, 0);
    let mut first_upper = None;
    for c in s.chars().filter(|&c| is_letter(c)) {
        let up = is_upper(c);
        first_upper.get_or_insert(up);
        if up {
            upper += 1;
        } else {
            lower += 1;
        }
    }
    let Some(first_upper) = first_upper else {
        return CasingShape::NonAlpha;
    };
    if upper == 0 {
        return CasingShape::Lower;
    }
    if lower == 0 {
        return if upper >= 2 {
            CasingShape::Upper
        } else {
            CasingShape::Title
        };
    }
    if first_upper && upper == 1 {
        return CasingShape::Title;
    }
    let apostrophe = [index_of(s, '\''), index_of(s, '’')]
        .into_iter()
        .flatten()
        .max();
    if let Some(apostrophe) = apostrophe.filter(|&a| a > 0) {
        if first_upper {
            return apostrophe_stem_shape(s, apostrophe);
        }
    }
    CasingShape::Mixed
}

/// The shape of a word by the letters of its stem after the first one.
fn apostrophe_stem_shape(s: &str, apostrophe: usize) -> CasingShape {
    let (mut upper, mut lower) = (0, 0);
    for c in s.chars().take(apostrophe).skip(1).filter(|&c| is_letter(c)) {
        if is_upper(c) {
            upper += 1;
        } else {
            lower += 1;
        }
    }
    if upper == 0 {
        CasingShape::Title
    } else if lower == 0 {
        CasingShape::Upper
    } else {
        CasingShape::Mixed
    }
}

/// A token of the sentence.
#[derive(Clone, Debug)]
pub(super) struct SpanToken {
    pub(super) surface: String,
    pub(super) lower: String,
    pub(super) ascii: String,
    pub(super) kind: TokenType,
    pub(super) shape: CasingShape,
    /// Whether no space separates the token from the one before it.
    pub(super) adjacent_to_prev: bool,
}

impl SpanToken {
    /// Whether the token is kept as it is: punctuation, emoji, emoticons, URLs, e-mail
    /// addresses, hashtags, mentions, times, dates, percentages and Roman numerals.
    pub(super) fn is_immutable(&self) -> bool {
        matches!(
            self.kind,
            TokenType::Punctuation
                | TokenType::Emoji
                | TokenType::Emoticon
                | TokenType::Url
                | TokenType::Email
                | TokenType::HashTag
                | TokenType::Mention
                | TokenType::Time
                | TokenType::Date
                | TokenType::PercentNumeral
                | TokenType::RomanNumeral
        )
    }

    pub(super) fn contains_digit(&self) -> bool {
        contains_digit(&self.surface)
    }

    /// Whether the token is a laugh typed as random letters, such as "asdfgh" or
    /// "hahaha".
    pub(super) fn is_random_laugh(&self) -> bool {
        len(&self.surface) >= 4 && is_random_laugh(&self.ascii)
    }

    /// Whether an all-caps token has an ASCII "I" and no Turkish capital letter, so
    /// that its "I" can be an "İ" typed without the dot.
    pub(super) fn has_upper_ascii_ambiguous_i(&self) -> bool {
        self.shape == CasingShape::Upper
            && self.surface.contains('I')
            && !has_upper_turkish_diacritics(&self.surface)
    }
}

/// `^(?:[asjkdfghwqe]{5,}|(?:ha){2,}h?|(?:he){2,}h?|(?:hi){2,}h?|(?:ho){2,}h?|(?:sj){2,}s?|(?:js){2,}j?|(?:ah){2,}a?)$`
fn is_random_laugh(s: &str) -> bool {
    let chars: Vec<char> = s.chars().collect();
    if chars.len() >= 5 && chars.iter().all(|c| "asjkdfghwqe".contains(*c)) {
        return true;
    }
    let repeated = |a: char, b: char| {
        let pairs = chars.len() / 2;
        pairs >= 2
            && (0..pairs).all(|i| chars[2 * i] == a && chars[2 * i + 1] == b)
            && (chars.len() % 2 == 0 || chars[chars.len() - 1] == a)
    };
    [
        ('h', 'a'),
        ('h', 'e'),
        ('h', 'i'),
        ('h', 'o'),
        ('s', 'j'),
        ('j', 's'),
        ('a', 'h'),
    ]
    .into_iter()
    .any(|(a, b)| repeated(a, b))
}

/// A candidate in the lattice: the words that the tokens from `start` to `end`
/// become.
#[derive(Clone, Debug)]
pub(super) struct SpanArc {
    pub(super) start: usize,
    pub(super) end: usize,
    pub(super) norm_surface: String,
    pub(super) norm_lower: String,
    pub(super) first_word_lower: String,
    pub(super) last_word_lower: String,
    pub(super) word_count: usize,
    pub(super) sources: u32,
    pub(super) first_word_morph_tag: i16,
    pub(super) coarse_morph_tag: i16,
    pub(super) head_syntax_class: i8,
    pub(super) verb_person: i8,
    pub(super) is_regular_morph: bool,
    pub(super) is_proper_or_abbr: bool,
    pub(super) parallel_prob: f32,
    pub(super) parallel_log_count: f32,
    pub(super) raw_parallel_total: i32,
    pub(super) suffix_precision: f32,
    pub(super) edit_cost: f32,
    pub(super) diacritic_diffs: i32,
    pub(super) case_changed: bool,
    pub(super) apostrophe_added: bool,
    pub(super) apostrophe_removed: bool,
    pub(super) strips_explicit_diacritic: bool,
    pub(super) char_phonotactic_score: f32,
    pub(super) internal_lm_bonus: f32,
    pub(super) verb_polarity: i8,
    pub(super) raw_neg_verb_cue: bool,
    pub(super) raw_clean_count: i32,
    pub(super) raw_char_phono: f32,
    pub(super) unary_clean_gain: f32,
    pub(super) next_lex_state: i8,
}

/// The fields of a new arc that `SpanArc::new` takes.
#[derive(Clone, Debug)]
pub(super) struct ArcFields {
    pub(super) start: usize,
    pub(super) end: usize,
    pub(super) norm_surface: String,
    pub(super) norm_lower: String,
    pub(super) sources: u32,
    pub(super) first_word_morph_tag: i16,
    pub(super) coarse_morph_tag: i16,
    pub(super) head_syntax_class: i8,
    pub(super) verb_person: i8,
    pub(super) is_regular_morph: bool,
    pub(super) is_proper_or_abbr: bool,
    pub(super) parallel_prob: f32,
    pub(super) parallel_log_count: f32,
    pub(super) suffix_precision: f32,
    pub(super) edit_cost: f32,
    pub(super) diacritic_diffs: i32,
    pub(super) case_changed: bool,
    pub(super) apostrophe_added: bool,
    pub(super) apostrophe_removed: bool,
    pub(super) strips_explicit_diacritic: bool,
    pub(super) char_phonotactic_score: f32,
    pub(super) internal_lm_bonus: f32,
}

impl SpanArc {
    pub(super) fn new(f: ArcFields) -> SpanArc {
        let (first, last, words) = match f.norm_lower.find(' ') {
            None => (f.norm_lower.clone(), f.norm_lower.clone(), 1),
            Some(space) => (
                f.norm_lower[..space].to_owned(),
                f.norm_lower[f.norm_lower.rfind(' ').expect("a space") + 1..].to_owned(),
                f.norm_lower.matches(' ').count() + 1,
            ),
        };
        SpanArc {
            start: f.start,
            end: f.end,
            norm_surface: f.norm_surface,
            norm_lower: f.norm_lower,
            first_word_lower: first,
            last_word_lower: last,
            word_count: words,
            sources: f.sources,
            first_word_morph_tag: f.first_word_morph_tag,
            coarse_morph_tag: f.coarse_morph_tag,
            head_syntax_class: f.head_syntax_class,
            verb_person: f.verb_person,
            is_regular_morph: f.is_regular_morph,
            is_proper_or_abbr: f.is_proper_or_abbr,
            parallel_prob: f.parallel_prob,
            parallel_log_count: f.parallel_log_count,
            raw_parallel_total: 0,
            suffix_precision: f.suffix_precision,
            edit_cost: f.edit_cost,
            diacritic_diffs: f.diacritic_diffs,
            case_changed: f.case_changed,
            apostrophe_added: f.apostrophe_added,
            apostrophe_removed: f.apostrophe_removed,
            strips_explicit_diacritic: f.strips_explicit_diacritic,
            char_phonotactic_score: f.char_phonotactic_score,
            internal_lm_bonus: f.internal_lm_bonus,
            verb_polarity: 0,
            raw_neg_verb_cue: false,
            raw_clean_count: 0,
            raw_char_phono: 0.0,
            unary_clean_gain: 0.0,
            next_lex_state: 0,
        }
    }

    /// An arc that keeps its tokens, without features of its own.
    pub(super) fn plain(
        start: usize,
        end: usize,
        norm_surface: &str,
        norm_lower: &str,
        sources: u32,
        coarse_morph_tag: i16,
    ) -> SpanArc {
        SpanArc::new(ArcFields {
            start,
            end,
            norm_surface: norm_surface.to_owned(),
            norm_lower: norm_lower.to_owned(),
            sources,
            first_word_morph_tag: coarse_morph_tag,
            coarse_morph_tag,
            head_syntax_class: HEAD_SYNTAX_OTHER,
            verb_person: 0,
            is_regular_morph: true,
            is_proper_or_abbr: false,
            parallel_prob: 1.0,
            parallel_log_count: 0.0,
            suffix_precision: 0.0,
            edit_cost: 0.0,
            diacritic_diffs: 0,
            case_changed: false,
            apostrophe_added: false,
            apostrophe_removed: false,
            strips_explicit_diacritic: false,
            char_phonotactic_score: 0.0,
            internal_lm_bonus: 0.0,
        })
    }
}

/// The tokens of a sentence and the arcs that start at each of them.
pub(super) struct SentenceLattice {
    pub(super) tokens: Vec<SpanToken>,
    pub(super) outgoing: Vec<Vec<SpanArc>>,
    pub(super) sentence_ascii_ratio: f32,
    pub(super) overt_subject_person: i8,
    pub(super) sentence_all_caps: bool,
    pub(super) has_question_mark: bool,
}

/// The tokens of a sentence, without spaces.
pub(super) fn span_tokenize(tokenizer: &Tokenizer, sentence: &str) -> Vec<SpanToken> {
    let mut out = Vec::new();
    let mut prev_end = None;
    for token in tokenizer.tokenize(sentence, false) {
        let surface = &sentence[token.start..token.end];
        let lower = tr_lower(surface);
        out.push(SpanToken {
            surface: surface.to_owned(),
            ascii: to_ascii(&lower),
            lower,
            kind: token.kind,
            shape: detect_shape(surface),
            adjacent_to_prev: prev_end == Some(token.start),
        });
        prev_end = Some(token.end);
    }
    out
}

/// The text of the words of a path of arcs, with spaces between them except where
/// punctuation, quotes, decimal numbers, ranges, emoticons and emoji attach to the
/// word before or after.
pub(super) fn reconstruct_text(tokens: &[SpanToken], path: &[&SpanArc]) -> String {
    let mut sb = String::new();
    let mut prev_was_opening = false;
    let mut prev_attach_next = false;
    let mut in_double_quotes = false;
    let mut in_single_quotes = false;
    let mut prev_val: &str = "";
    let mut prev_type: Option<TokenType> = None;

    for arc in path {
        let val = arc.norm_surface.as_str();
        if val.is_empty() {
            continue;
        }
        let first = &tokens[arc.start];
        let last = &tokens[(tokens.len() - 1).min(arc.end - 1)];
        let kind = if arc.word_count == 1 {
            first.kind
        } else {
            TokenType::Word
        };
        let raw_adjacent = first.adjacent_to_prev;
        let single_punct = kind == TokenType::Punctuation && len(val) == 1;
        let mut attach_to_prev = false;
        let mut next_opening = false;
        let mut next_attach = false;

        if raw_adjacent
            && (val.starts_with('\'')
                || (kind == TokenType::Emoji && prev_type == Some(TokenType::Emoji))
                || is_emoticon_suffix(prev_type, prev_val, kind, val))
        {
            attach_to_prev = true;
        } else if !raw_adjacent && is_emoticon_eyes_before_mouth(tokens, arc, val) {
            attach_to_prev = false;
        } else if raw_adjacent && is_numeric_range_dash(prev_val, val) {
            attach_to_prev = true;
        } else if single_punct && val == "\"" {
            attach_to_prev = in_double_quotes;
            next_opening = !in_double_quotes;
            in_double_quotes = !in_double_quotes;
        } else if single_punct && (val == "'" || val == "’") {
            attach_to_prev = in_single_quotes;
            next_opening = !in_single_quotes;
            in_single_quotes = !in_single_quotes;
        } else if single_punct && val == "/" {
            if raw_adjacent {
                attach_to_prev = true;
                next_attach = true;
            }
        } else if kind == TokenType::Punctuation && all_chars_in(val, TRAILING_PUNCT) {
            attach_to_prev = val != "%" || raw_adjacent;
            if starts_decimal_separator(single_punct, raw_adjacent, prev_val, val)
                || (val == "%" && !attach_to_prev)
            {
                next_attach = true;
            }
        } else if single_punct && OPENING_PUNCT.contains(char_at(val, 0)) {
            next_opening = true;
        }

        if prev_attach_next && raw_adjacent && continues_slash_decimal_or_percent(prev_val, val) {
            attach_to_prev = true;
        }

        if !(sb.is_empty() || prev_was_opening || attach_to_prev) {
            sb.push(' ');
        }
        sb.push_str(val);

        prev_was_opening = next_opening;
        prev_attach_next = next_attach;
        prev_val = val;
        prev_type = if prev_type == Some(TokenType::Emoticon) && attach_to_prev {
            Some(TokenType::Emoticon)
        } else {
            Some(last.kind)
        };
    }
    sb
}

fn is_emoticon_suffix(
    prev_type: Option<TokenType>,
    prev_val: &str,
    kind: TokenType,
    val: &str,
) -> bool {
    if prev_type == Some(TokenType::Emoticon) && kind == TokenType::Punctuation {
        return all_chars_in(val, EMOTICON_EXTRAS);
    }
    (prev_val == ":" || prev_val == ";") && all_chars_in(val, EMOTICON_MOUTHS)
}

fn is_emoticon_eyes_before_mouth(tokens: &[SpanToken], arc: &SpanArc, val: &str) -> bool {
    if val != ":" && val != ";" {
        return false;
    }
    tokens
        .get(arc.end)
        .is_some_and(|next| next.adjacent_to_prev && all_chars_in(&next.surface, EMOTICON_MOUTHS))
}

fn is_numeric_range_dash(prev_val: &str, val: &str) -> bool {
    let mut chars = val.chars();
    len(val) > 1
        && chars.next() == Some('-')
        && chars.next().is_some_and(is_digit)
        && ends_with_digit(prev_val)
}

fn starts_decimal_separator(
    single_punct: bool,
    raw_adjacent: bool,
    prev_val: &str,
    val: &str,
) -> bool {
    single_punct && raw_adjacent && (val == "." || val == ",") && ends_with_digit(prev_val)
}

fn continues_slash_decimal_or_percent(prev_val: &str, val: &str) -> bool {
    if prev_val == "/" {
        return true;
    }
    matches!(prev_val, "." | "," | "%") && val.chars().next().is_some_and(is_digit)
}

fn ends_with_digit(s: &str) -> bool {
    s.chars().last().is_some_and(is_digit)
}

fn all_chars_in(s: &str, allowed: &str) -> bool {
    !s.is_empty() && s.chars().all(|c| allowed.contains(c))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn random_laughs() {
        for laugh in ["hahaha", "hahah", "asdfg", "sjsjsj", "ahaha"] {
            assert!(is_random_laugh(laugh), "{laugh}");
        }
        for word in ["haha_", "hah", "abcde", "hahax"] {
            assert!(!is_random_laugh(word), "{word}");
        }
    }

    #[test]
    fn shapes() {
        assert_eq!(detect_shape("ankara"), CasingShape::Lower);
        assert_eq!(detect_shape("Ankara"), CasingShape::Title);
        assert_eq!(detect_shape("A"), CasingShape::Title);
        assert_eq!(detect_shape("THY"), CasingShape::Upper);
        assert_eq!(detect_shape("THY'nin"), CasingShape::Upper);
        assert_eq!(detect_shape("iPhone"), CasingShape::Mixed);
        assert_eq!(detect_shape("123"), CasingShape::NonAlpha);
    }
}
