//! Characters, words and tokens as Zemberek's `TurkishTextCodec` sees them.
//!
//! Text is a sequence of UTF-16 code units, as a Java `String` is, so that offsets,
//! lengths and hashes are Java's. Python: the character and token helpers of
//! `zeyrek/lattice_deasciifier.py`.

use std::sync::OnceLock;

use regex::Regex;

use crate::turkish::decimal_value;
use crate::{python_chars, spelling, turkish};

pub(super) type JString = Vec<u16>;

pub(super) fn j(text: &str) -> JString {
    text.encode_utf16().collect()
}

pub(super) fn is(word: &[u16], text: &str) -> bool {
    word.iter().copied().eq(text.encode_utf16())
}

pub(super) fn to_string(word: &[u16]) -> String {
    String::from_utf16_lossy(word)
}

pub(super) fn ends_with(word: &[u16], suffix: &str) -> bool {
    let suffix = j(suffix);
    word.ends_with(&suffix)
}

fn as_char(c: u16) -> Option<char> {
    char::from_u32(u32::from(c))
}

const TURKISH_SPECIFIC: &str = "çÇğĞıİöÖşŞüÜâîûÂÎÛ";
pub(super) const DOTLESS_I: u16 = 'ı' as u16;
pub(super) const APOSTROPHE: u16 = b'\'' as u16;

fn lower_ascii(c: u16) -> bool {
    (u16::from(b'a')..=u16::from(b'z')).contains(&c)
}

fn upper_ascii(c: u16) -> bool {
    (u16::from(b'A')..=u16::from(b'Z')).contains(&c)
}

pub(super) fn is_turkish_specific(c: u16) -> bool {
    TURKISH_SPECIFIC.encode_utf16().any(|t| t == c)
}

pub(super) fn is_apostrophe(c: u16) -> bool {
    matches!(as_char(c), Some('\'' | '’' | '‘' | '`'))
}

pub(super) fn is_letter(c: u16) -> bool {
    as_char(c).is_some_and(turkish::is_letter)
}

/// Java's `Character.isDigit`: a decimal digit of any script.
pub(super) fn is_digit(c: u16) -> bool {
    as_char(c).is_some_and(|c| decimal_value(c).is_some())
}

/// Java's `Character.isWhitespace`.
pub(super) fn is_whitespace(c: u16) -> bool {
    matches!(
        c,
        0x09..=0x0D | 0x1C..=0x20 | 0x1680 | 0x2000..=0x2006 | 0x2008..=0x200A
            | 0x2028 | 0x2029 | 0x205F | 0x3000
    )
}

pub(super) fn is_upper(c: u16) -> bool {
    as_char(c).is_some_and(python_chars::is_upper)
}

pub(super) fn is_lower(c: u16) -> bool {
    as_char(c).is_some_and(python_chars::is_lower)
}

/// A character's case mapping when it's one character in the Basic Multilingual
/// Plane, as Java maps a `char`.
fn single(mut mapped: impl Iterator<Item = char>, c: u16) -> u16 {
    match (mapped.next(), mapped.next()) {
        (Some(m), None) if (m as u32) < 0x10000 => m as u16,
        _ => c,
    }
}

fn char_lower(c: u16) -> u16 {
    as_char(c).map_or(c, |ch| single(ch.to_lowercase(), c))
}

fn char_upper(c: u16) -> u16 {
    as_char(c).map_or(c, |ch| single(ch.to_uppercase(), c))
}

pub(super) fn turkish_lower_char(c: u16) -> u16 {
    match as_char(c) {
        Some('I') => DOTLESS_I,
        Some('İ') => u16::from(b'i'),
        _ => char_lower(c),
    }
}

pub(super) fn turkish_lower(word: &[u16]) -> JString {
    word.iter().map(|&c| turkish_lower_char(c)).collect()
}

fn turkish_upper_char(c: u16) -> u16 {
    match as_char(c) {
        Some('i') => 'İ' as u16,
        Some('ı') => u16::from(b'I'),
        _ => char_upper(c),
    }
}

/// The letter without its diacritic: "c" for "ç". Zemberek's `getAsciiEqual`.
fn ascii_equal(c: u16) -> u16 {
    as_char(c).map_or(c, |ch| spelling::to_ascii(ch) as u16)
}

pub(super) fn ascii_lower_char(c: u16) -> u16 {
    if lower_ascii(c) {
        return c;
    }
    let ascii = ascii_equal(c);
    if lower_ascii(ascii) {
        ascii
    } else if upper_ascii(ascii) {
        ascii + 32
    } else if is_apostrophe(ascii) {
        APOSTROPHE
    } else {
        char_lower(ascii)
    }
}

pub(super) fn ascii_lower(word: &[u16]) -> JString {
    word.iter().map(|&c| ascii_lower_char(c)).collect()
}

fn strip_circumflex_char(c: u16) -> u16 {
    match as_char(c) {
        Some('â') => u16::from(b'a'),
        Some('Â') => u16::from(b'A'),
        Some('î') => u16::from(b'i'),
        Some('Î') => u16::from(b'I'),
        Some('û') => u16::from(b'u'),
        Some('Û') => u16::from(b'U'),
        _ => c,
    }
}

pub(super) fn strip_circumflex(word: &[u16]) -> JString {
    word.iter().map(|&c| strip_circumflex_char(c)).collect()
}

pub(super) fn is_circumflex(c: u16) -> bool {
    matches!(as_char(c), Some('â' | 'î' | 'û' | 'Â' | 'Î' | 'Û'))
}

pub(super) fn contains_circumflex(word: &[u16]) -> bool {
    word.iter().any(|&c| is_circumflex(c))
}

pub(super) fn contains_pinned(word: &[u16]) -> bool {
    word.iter().any(|&c| is_turkish_specific(c))
}

pub(super) fn contains_non_dotless_diacritic(word: &[u16]) -> bool {
    word.iter()
        .any(|&c| is_turkish_specific(c) && c != DOTLESS_I)
}

/// The vowel's row in the table of prototype nouns: a, e, ı, i, o, ö, u, ü.
pub(super) fn vowel_index(c: u16) -> Option<usize> {
    Some(match as_char(c)? {
        'a' | 'â' => 0,
        'e' => 1,
        'ı' => 2,
        'i' | 'î' => 3,
        'o' => 4,
        'ö' => 5,
        'u' => 6,
        'ü' | 'û' => 7,
        _ => return None,
    })
}

pub(super) fn is_vowel(c: u16) -> bool {
    vowel_index(c).is_some()
}

pub(super) fn is_front_vowel(c: u16) -> bool {
    matches!(as_char(c), Some('e' | 'i' | 'î' | 'ö' | 'ü' | 'û'))
}

pub(super) fn is_rounded_vowel(c: u16) -> bool {
    matches!(as_char(c), Some('o' | 'ö' | 'u' | 'ü' | 'û'))
}

pub(super) fn high_vowel(front: bool, rounded: bool) -> u16 {
    (match (front, rounded) {
        (true, true) => 'ü',
        (true, false) => 'i',
        (false, true) => 'u',
        (false, false) => 'ı',
    }) as u16
}

/// Whether a candidate is the word with diacritics added, and keeps each Turkish
/// letter the word has. Without `pin_dotless_i`, the word's "ı" may be an "i".
pub(super) fn is_compatible(original: &[u16], candidate: &[u16], pin_dotless_i: bool) -> bool {
    if original.len() != candidate.len() {
        return false;
    }
    original.iter().zip(candidate).all(|(&orig, &cand)| {
        if is_apostrophe(orig) && is_apostrophe(cand) {
            return true;
        }
        let pinned = is_turkish_specific(orig) && (pin_dotless_i || orig != DOTLESS_I);
        if pinned {
            turkish_lower_char(orig) == cand
        } else {
            ascii_lower_char(orig) == ascii_lower_char(cand)
        }
    })
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Casing {
    Lower,
    Title,
    Upper,
    Mixed,
}

#[derive(Clone, Debug)]
pub(super) struct Token {
    pub(super) start: usize,
    pub(super) end: usize,
    pub(super) original: JString,
    pub(super) ascii_lower: JString,
    pub(super) casing: Casing,
    /// Where the first apostrophe is in the token, or -1.
    pub(super) apostrophe_index: i32,
    pub(super) numeral_apostrophe: bool,
    pub(super) immutable: bool,
    pub(super) sentence_start: bool,
    pub(super) right_punct: u16,
    pub(super) has_pinned_turkish: bool,
}

impl Token {
    pub(super) fn apostrophe(&self) -> usize {
        self.apostrophe_index as usize
    }

    pub(super) fn has_apostrophe(&self) -> bool {
        self.apostrophe_index > 0 && (self.apostrophe_index as usize) < self.original.len() - 1
    }

    pub(super) fn is_plain_cacheable(&self) -> bool {
        !self.immutable
            && !self.has_pinned_turkish
            && !self.numeral_apostrophe
            && self.apostrophe_index < 0
            && matches!(self.casing, Casing::Lower | Casing::Title)
    }

    /// The token with its "ı" read as an ASCII "i", for text lowercased as Turkish
    /// from uppercase ASCII: "ISTANBUL" as "ıstanbul".
    pub(super) fn without_dotless_i_pin(&self) -> Token {
        Token {
            has_pinned_turkish: contains_non_dotless_diacritic(&self.original),
            ..self.clone()
        }
    }
}

/// The candidate in the case of the token's letters, keeping the token's Turkish
/// letters and the first `foreign_stem` characters.
pub(super) fn apply_casing_and_pins(
    token: &Token,
    candidate: &[u16],
    foreign_stem: usize,
) -> JString {
    let original = &token.original;
    if token.casing == Casing::Lower && !token.has_pinned_turkish && foreign_stem == 0 {
        return candidate.to_vec();
    }
    if original.len() != candidate.len() {
        return original.clone();
    }
    original
        .iter()
        .zip(candidate)
        .enumerate()
        .map(|(i, (&orig, &cand))| {
            let pinned = token.has_pinned_turkish && is_turkish_specific(orig);
            if is_apostrophe(orig)
                || !is_letter(orig)
                || pinned
                || i < foreign_stem
                || ascii_lower_char(orig) != ascii_lower_char(cand)
            {
                orig
            } else if is_upper(orig) {
                turkish_upper_char(cand)
            } else {
                cand
            }
        })
        .collect()
}

pub(super) fn detect_casing(text: &[u16], limit: usize) -> Casing {
    let limit = if limit > 0 {
        limit.min(text.len())
    } else {
        text.len()
    };
    let (mut upper, mut lower) = (0, 0);
    let mut first_upper = None;
    for &c in text[..limit].iter().filter(|&&c| is_letter(c)) {
        let is_up = is_upper(c);
        first_upper.get_or_insert(is_up);
        if is_up {
            upper += 1;
        } else {
            lower += 1;
        }
    }
    if upper == 0 {
        Casing::Lower
    } else if lower == 0 {
        Casing::Upper
    } else if first_upper == Some(true) && upper == 1 {
        Casing::Title
    } else {
        Casing::Mixed
    }
}

pub(super) fn is_camel_case(word: &[u16]) -> bool {
    if word.len() < 3 || contains_pinned(word) {
        return false;
    }
    let mut seen_lower = false;
    for &c in word {
        if is_apostrophe(c) {
            break;
        }
        if is_lower(c) {
            seen_lower = true;
        } else if is_upper(c) && seen_lower {
            return true;
        }
    }
    false
}

fn is_roman_numeral(word: &[u16]) -> bool {
    static ROMAN: OnceLock<Regex> = OnceLock::new();
    (2..=8).contains(&word.len())
        && word
            .iter()
            .all(|&c| matches!(as_char(c), Some('I' | 'V' | 'X')))
        && ROMAN
            .get_or_init(|| {
                Regex::new(r"^(?:X{1,3}(?:IX|IV|V?I{0,3})|IX|IV|V?I{1,3}|V)$").expect("a regex")
            })
            .is_match(&to_string(word))
}

/// Whether a run of non-space characters is a URL, an e-mail address, a mention, a
/// path or a domain name, which keep their letters.
fn is_immutable_chunk(text: &[u16], mut start: usize, mut end: usize) -> bool {
    static DOMAIN: OnceLock<Regex> = OnceLock::new();
    let opening = j("([{\"<'“‘");
    let closing = j(")]}\">'”’.,;:!?");
    while start < end && opening.contains(&text[start]) {
        start += 1;
    }
    while end > start && closing.contains(&text[end - 1]) {
        end -= 1;
    }
    if end - start <= 1 {
        return false;
    }
    let chunk = &text[start..end];
    if is(&chunk[..1], "@") {
        return true;
    }
    if !chunk
        .iter()
        .any(|&c| "_@:/.".encode_utf16().any(|m| m == c))
    {
        return false;
    }
    let chunk = to_string(chunk);
    if chunk.contains('_') || chunk.contains("://") {
        return true;
    }
    let lower = chunk.to_lowercase();
    if ["http://", "https://", "ftp://", "www.", "mailto:"]
        .iter()
        .any(|prefix| lower.starts_with(prefix))
    {
        return true;
    }
    if let Some(at) = chunk.find('@') {
        let at_units = chunk[..at].encode_utf16().count();
        let units = chunk.encode_utf16().count();
        if at_units > 0 && at_units < units - 1 && chunk[at..].contains('.') {
            return true;
        }
    }
    if chunk.starts_with('/') || chunk.starts_with("./") || chunk.starts_with("../") {
        return true;
    }
    chunk.find('.').is_some_and(|dot| dot > 0)
        && !chunk.ends_with('.')
        && DOMAIN
            .get_or_init(|| {
                Regex::new(
                    r"^(?i-u:[a-z0-9-]+(?:\.[a-z0-9-]+)+\.(?:com|org|net|edu|gov|tr|io|dev|ai|co|info|biz))(?:/[^\x{85}]*)?$",
                )
                .expect("a regex")
            })
            .is_match(&chunk)
}

/// Where a number ends, with its decimal separators and an apostrophe and suffix
/// after it, and where the apostrophe is in it, or -1.
fn scan_number(text: &[u16], start: usize, chunk_end: usize) -> (usize, i32) {
    let mut i = start;
    let mut apostrophe = -1;
    while i < chunk_end {
        let c = text[i];
        if is_digit(c)
            || (matches!(as_char(c), Some('.' | ',')) && i + 1 < chunk_end && is_digit(text[i + 1]))
            || (apostrophe >= 0 && is_letter(c))
        {
            i += 1;
        } else if apostrophe < 0 && is_apostrophe(c) && i + 1 < chunk_end && is_letter(text[i + 1])
        {
            apostrophe = (i - start) as i32;
            i += 1;
        } else {
            break;
        }
    }
    (i, apostrophe)
}

fn scan_word(text: &[u16], start: usize, chunk_end: usize) -> (usize, i32) {
    let mut i = start;
    let mut apostrophe = -1;
    while i < chunk_end {
        let c = text[i];
        if is_letter(c) || is_digit(c) {
            i += 1;
        } else if is_apostrophe(c) && i + 1 < chunk_end && is_letter(text[i + 1]) {
            if apostrophe < 0 {
                apostrophe = (i - start) as i32;
            }
            i += 1;
        } else {
            break;
        }
    }
    (i, apostrophe)
}

fn right_punct(text: &[u16], token_end: usize, chunk_end: usize) -> u16 {
    if token_end < chunk_end {
        return text[token_end];
    }
    let mut look = token_end;
    while look < text.len() && is(&text[look..look + 1], " ") {
        look += 1;
    }
    match text.get(look).and_then(|&c| as_char(c)) {
        Some(p @ ('?' | '!' | '.' | ',' | ';' | ':')) => p as u16,
        _ => u16::from(b' '),
    }
}

/// The words, numbers and unchangeable chunks of a text, with where each starts and
/// ends, and what the deasciifier needs to know about them.
pub(super) fn tokenize(text: &[u16]) -> Vec<Token> {
    let mut tokens = Vec::new();
    let mut sentence_start = true;
    let length = text.len();
    let mut pos = 0;
    while pos < length {
        while pos < length && is_whitespace(text[pos]) {
            if matches!(as_char(text[pos]), Some('\n' | '\r')) {
                sentence_start = true;
            }
            pos += 1;
        }
        if pos >= length {
            break;
        }
        let chunk_start = pos;
        while pos < length && !is_whitespace(text[pos]) {
            pos += 1;
        }
        let chunk_end = pos;

        if is_immutable_chunk(text, chunk_start, chunk_end) {
            let original = text[chunk_start..chunk_end].to_vec();
            tokens.push(Token {
                start: chunk_start,
                end: chunk_end,
                ascii_lower: ascii_lower(&original),
                has_pinned_turkish: contains_pinned(&original),
                original,
                casing: Casing::Mixed,
                apostrophe_index: -1,
                numeral_apostrophe: false,
                immutable: true,
                sentence_start,
                right_punct: u16::from(b' '),
            });
            sentence_start = false;
            continue;
        }

        let mut i = chunk_start;
        while i < chunk_end {
            let c = text[i];
            if matches!(as_char(c), Some('.' | '!' | '?' | '…')) {
                sentence_start = true;
                i += 1;
                continue;
            }
            if !is_letter(c) && !is_digit(c) {
                i += 1;
                continue;
            }
            let start = i;
            let starts_with_digit = is_digit(c);
            let (end, apostrophe) = if starts_with_digit {
                scan_number(text, start, chunk_end)
            } else {
                scan_word(text, start, chunk_end)
            };
            i = end;
            let punct = right_punct(text, end, chunk_end);
            let token = span_token(
                &text[start..end],
                start,
                apostrophe,
                starts_with_digit,
                sentence_start,
                punct,
            );
            let initial_or_roman = token.original.len() == 1 || is_roman_numeral(&token.original);
            sentence_start = matches!(as_char(punct), Some('.' | '!' | '?'))
                && !(initial_or_roman && is(&[punct], "."));
            tokens.push(token);
        }
    }
    tokens
}

fn span_token(
    original: &[u16],
    start: usize,
    apostrophe: i32,
    starts_with_digit: bool,
    sentence_start: bool,
    right_punct: u16,
) -> Token {
    let numeral_apostrophe = starts_with_digit && apostrophe > 0;
    let end = start + original.len();
    if starts_with_digit && !numeral_apostrophe {
        return Token {
            start,
            end,
            original: original.to_vec(),
            ascii_lower: original.to_vec(),
            casing: Casing::Lower,
            apostrophe_index: -1,
            numeral_apostrophe: false,
            immutable: true,
            sentence_start,
            right_punct,
            has_pinned_turkish: false,
        };
    }
    let limit = if apostrophe > 0 {
        apostrophe as usize
    } else {
        original.len()
    };
    // Alphanumeric words without an apostrophe, such as "covid19", are names or codes.
    let immutable = is_roman_numeral(original)
        || (apostrophe < 0 && (is_camel_case(original) || original.iter().any(|&c| is_digit(c))));
    Token {
        start,
        end,
        original: original.to_vec(),
        ascii_lower: ascii_lower(original),
        casing: detect_casing(original, limit),
        apostrophe_index: apostrophe,
        numeral_apostrophe,
        immutable,
        sentence_start,
        right_punct,
        has_pinned_turkish: contains_pinned(original),
    }
}

pub(super) fn has_letter_elongation(word: &[u16]) -> bool {
    let mut run = 1;
    for pair in word.windows(2) {
        if pair[0] == pair[1] {
            run += 1;
            if run >= 3 {
                return true;
            }
        } else {
            run = 1;
        }
    }
    false
}

/// The word with each run of three or more of a letter shortened to `max_run`
/// letters, and the characters of the word each letter of it stands for.
pub(super) fn squeeze_elongations(word: &[u16], max_run: usize) -> (JString, Vec<(usize, usize)>) {
    let mut letters = Vec::new();
    let mut spans = Vec::new();
    let mut i = 0;
    while i < word.len() {
        let c = word[i];
        let mut k = i + 1;
        if lower_ascii(c) {
            while k < word.len() && word[k] == c {
                k += 1;
            }
        }
        if k - i >= 3 {
            if max_run == 2 {
                letters.extend([c, c]);
                spans.extend([(i, i + 1), (i + 1, k)]);
            } else {
                letters.push(c);
                spans.push((i, k));
            }
        } else {
            letters.extend_from_slice(&word[i..k]);
            spans.extend((i..k).map(|p| (p, p + 1)));
        }
        i = k;
    }
    (letters, spans)
}

pub(super) fn unsqueeze(restored: &[u16], spans: &[(usize, usize)]) -> JString {
    if restored.len() != spans.len() {
        return restored.to_vec();
    }
    let mut out = vec![0; spans.last().map_or(0, |&(_, end)| end)];
    for (&c, &(start, end)) in restored.iter().zip(spans) {
        out[start..end].fill(c);
    }
    out
}

/// The suffix after a number with the vowels and "ş" of how the number is read:
/// "3'uncu" is "3'üncü", "6'sar" is "6'şar".
pub(super) fn restore_numeral_apostrophe(token: &Token) -> JString {
    let apostrophe = token.apostrophe();
    let number = &token.original[..apostrophe];
    let suffix_ascii = &token.ascii_lower[apostrophe + 1..];
    let (mut front, mut rounded) = (true, false);
    if let Some(&v) = spoken_number_stem(number)
        .iter()
        .rev()
        .find(|&&v| is_vowel(v))
    {
        front = is_front_vowel(v);
        rounded = is_rounded_vowel(v);
    }
    let distributive = suffix_ascii.starts_with(&j("sar")) || suffix_ascii.starts_with(&j("ser"));
    let mut out = ascii_lower(number);
    out.push(token.original[apostrophe]);
    for (i, &c) in suffix_ascii.iter().enumerate() {
        let raw = token.original[apostrophe + 1 + i];
        if token.has_pinned_turkish && is_turkish_specific(raw) {
            let lower = turkish_lower_char(raw);
            out.push(lower);
            if is_vowel(lower) {
                front = is_front_vowel(lower);
                rounded = is_rounded_vowel(lower);
            }
            continue;
        }
        out.push(match as_char(c) {
            Some('s') if i == 0 && distributive => 'ş' as u16,
            Some('e') => {
                (front, rounded) = (true, false);
                c
            }
            Some('a') => {
                (front, rounded) = (false, false);
                c
            }
            Some('i' | 'u') => high_vowel(front, rounded),
            _ => c,
        });
    }
    out
}

/// The last word of how a number is read, which its suffixes harmonize with.
pub(super) fn spoken_number_stem(number: &[u16]) -> JString {
    const ONES: [&str; 10] = [
        "sıfır", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz",
    ];
    const TENS: [&str; 10] = [
        "sıfır", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan",
    ];
    let digits_of =
        |part: &[u16]| -> JString { part.iter().copied().filter(|&c| is_digit(c)).collect() };
    let zero = u16::from(b'0');
    let value = |c: u16| -> usize {
        if (zero..=zero + 9).contains(&c) {
            usize::from(c - zero)
        } else {
            0
        }
    };
    let separator = number
        .iter()
        .rposition(|&c| matches!(as_char(c), Some('.' | ',')));
    let digits = match separator {
        Some(sep) => {
            let tail = &number[sep + 1..];
            if is(tail, "00") {
                digits_of(&number[..sep])
            } else if tail.len() == 3 && is(&number[sep..=sep], ".") {
                digits_of(number)
            } else {
                digits_of(tail)
            }
        }
        None => digits_of(number),
    };
    if digits.iter().all(|&c| c == zero) {
        return j("sıfır");
    }
    let last = digits[digits.len() - 1];
    if last != zero {
        return j(ONES[value(last)]);
    }
    let zeros = digits.iter().rev().take_while(|&&c| c == zero).count();
    j(match zeros {
        1 if digits.len() >= 2 => TENS[value(digits[digits.len() - 2])],
        2 => "yüz",
        3..=5 => "bin",
        6..=8 => "milyon",
        9..=11 => "milyar",
        _ => "trilyon",
    })
}
