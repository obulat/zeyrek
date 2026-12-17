//! Turkish letters, and helpers that change, test and read words.
//!
//! [`lower`], [`upper`], [`capitalize`] and [`normalize_circumflex`] return a word with
//! its letters changed by Turkish rules. [`is_letter`], [`is_vowel`] and
//! [`contains_vowel`] test letters, and [`has_syllables`] tests whether a word splits
//! into syllables. [`letter_pronunciation`], [`guess_for_abbreviation`] and
//! [`numbers_to_string`] return how a word, an abbreviation or a number is read aloud.
//! They return [`NumberTooLarge`] for a number too large to read. [`is_python_space`],
//! [`is_digit`], [`decimal_value`] and [`is_word_char`] classify characters.
//!
//! Python: `zeyrek/tr.py` and `zeyrek/lexicon_helpers.py`.
//!
//! The character classes must give the results of Python's `str` methods and `re`, so
//! the tables list the characters by Python 3.13.

pub const LOWER_VOWELS: &str = "aeıioöuüâîû";
pub const UPPER_VOWELS: &str = "AEIİOÖUÜÂÎÛ";
pub(crate) const LOWER_LETTERS: &str = "abcçdefgğhıijklmnoöprsştuüvyzxwqâîû";
pub(crate) const UPPER_LETTERS: &str = "ABCÇDEFGĞHIİJKLMNOÖPRSŞTUÜVYZXWQÂÎÛ";

/// The ranges of whitespace characters by `str.isspace` in Python 3.13, which uses
/// Unicode 15.1. They include U+001C to U+001F, which `char::is_whitespace` doesn't
/// count.
const SPACES: [(u32, u32); 10] = [
    (0x9, 0xD),
    (0x1C, 0x20),
    (0x85, 0x85),
    (0xA0, 0xA0),
    (0x1680, 0x1680),
    (0x2000, 0x200A),
    (0x2028, 0x2029),
    (0x202F, 0x202F),
    (0x205F, 0x205F),
    (0x3000, 0x3000),
];

/// The ranges of digits by `str.isdigit` in Python 3.13, which uses Unicode 15.1.
/// They include decimal digits and other digits such as "²", but not other numbers
/// such as "½".
const DIGITS: [(u32, u32); 83] = [
    (0x30, 0x39),
    (0xB2, 0xB3),
    (0xB9, 0xB9),
    (0x660, 0x669),
    (0x6F0, 0x6F9),
    (0x7C0, 0x7C9),
    (0x966, 0x96F),
    (0x9E6, 0x9EF),
    (0xA66, 0xA6F),
    (0xAE6, 0xAEF),
    (0xB66, 0xB6F),
    (0xBE6, 0xBEF),
    (0xC66, 0xC6F),
    (0xCE6, 0xCEF),
    (0xD66, 0xD6F),
    (0xDE6, 0xDEF),
    (0xE50, 0xE59),
    (0xED0, 0xED9),
    (0xF20, 0xF29),
    (0x1040, 0x1049),
    (0x1090, 0x1099),
    (0x1369, 0x1371),
    (0x17E0, 0x17E9),
    (0x1810, 0x1819),
    (0x1946, 0x194F),
    (0x19D0, 0x19DA),
    (0x1A80, 0x1A89),
    (0x1A90, 0x1A99),
    (0x1B50, 0x1B59),
    (0x1BB0, 0x1BB9),
    (0x1C40, 0x1C49),
    (0x1C50, 0x1C59),
    (0x2070, 0x2070),
    (0x2074, 0x2079),
    (0x2080, 0x2089),
    (0x2460, 0x2468),
    (0x2474, 0x247C),
    (0x2488, 0x2490),
    (0x24EA, 0x24EA),
    (0x24F5, 0x24FD),
    (0x24FF, 0x24FF),
    (0x2776, 0x277E),
    (0x2780, 0x2788),
    (0x278A, 0x2792),
    (0xA620, 0xA629),
    (0xA8D0, 0xA8D9),
    (0xA900, 0xA909),
    (0xA9D0, 0xA9D9),
    (0xA9F0, 0xA9F9),
    (0xAA50, 0xAA59),
    (0xABF0, 0xABF9),
    (0xFF10, 0xFF19),
    (0x104A0, 0x104A9),
    (0x10A40, 0x10A43),
    (0x10D30, 0x10D39),
    (0x10E60, 0x10E68),
    (0x11052, 0x1105A),
    (0x11066, 0x1106F),
    (0x110F0, 0x110F9),
    (0x11136, 0x1113F),
    (0x111D0, 0x111D9),
    (0x112F0, 0x112F9),
    (0x11450, 0x11459),
    (0x114D0, 0x114D9),
    (0x11650, 0x11659),
    (0x116C0, 0x116C9),
    (0x11730, 0x11739),
    (0x118E0, 0x118E9),
    (0x11950, 0x11959),
    (0x11C50, 0x11C59),
    (0x11D50, 0x11D59),
    (0x11DA0, 0x11DA9),
    (0x11F50, 0x11F59),
    (0x16A60, 0x16A69),
    (0x16AC0, 0x16AC9),
    (0x16B50, 0x16B59),
    (0x1D7CE, 0x1D7FF),
    (0x1E140, 0x1E149),
    (0x1E2F0, 0x1E2F9),
    (0x1E4F0, 0x1E4F9),
    (0x1E950, 0x1E959),
    (0x1F100, 0x1F10A),
    (0x1FBF0, 0x1FBF9),
];

/// The ranges of decimal digits by `str.isdecimal` in Python 3.13, which uses Unicode
/// 15.1. Python's `\d` matches the same characters. Each range is made of whole runs of
/// the digits 0 to 9, which `decimal_value` relies on.
const DECIMALS: [(u32, u32); 64] = [
    (0x30, 0x39),
    (0x660, 0x669),
    (0x6F0, 0x6F9),
    (0x7C0, 0x7C9),
    (0x966, 0x96F),
    (0x9E6, 0x9EF),
    (0xA66, 0xA6F),
    (0xAE6, 0xAEF),
    (0xB66, 0xB6F),
    (0xBE6, 0xBEF),
    (0xC66, 0xC6F),
    (0xCE6, 0xCEF),
    (0xD66, 0xD6F),
    (0xDE6, 0xDEF),
    (0xE50, 0xE59),
    (0xED0, 0xED9),
    (0xF20, 0xF29),
    (0x1040, 0x1049),
    (0x1090, 0x1099),
    (0x17E0, 0x17E9),
    (0x1810, 0x1819),
    (0x1946, 0x194F),
    (0x19D0, 0x19D9),
    (0x1A80, 0x1A89),
    (0x1A90, 0x1A99),
    (0x1B50, 0x1B59),
    (0x1BB0, 0x1BB9),
    (0x1C40, 0x1C49),
    (0x1C50, 0x1C59),
    (0xA620, 0xA629),
    (0xA8D0, 0xA8D9),
    (0xA900, 0xA909),
    (0xA9D0, 0xA9D9),
    (0xA9F0, 0xA9F9),
    (0xAA50, 0xAA59),
    (0xABF0, 0xABF9),
    (0xFF10, 0xFF19),
    (0x104A0, 0x104A9),
    (0x10D30, 0x10D39),
    (0x11066, 0x1106F),
    (0x110F0, 0x110F9),
    (0x11136, 0x1113F),
    (0x111D0, 0x111D9),
    (0x112F0, 0x112F9),
    (0x11450, 0x11459),
    (0x114D0, 0x114D9),
    (0x11650, 0x11659),
    (0x116C0, 0x116C9),
    (0x11730, 0x11739),
    (0x118E0, 0x118E9),
    (0x11950, 0x11959),
    (0x11C50, 0x11C59),
    (0x11D50, 0x11D59),
    (0x11DA0, 0x11DA9),
    (0x11F50, 0x11F59),
    (0x16A60, 0x16A69),
    (0x16AC0, 0x16AC9),
    (0x16B50, 0x16B59),
    (0x1D7CE, 0x1D7FF),
    (0x1E140, 0x1E149),
    (0x1E2F0, 0x1E2F9),
    (0x1E4F0, 0x1E4F9),
    (0x1E950, 0x1E959),
    (0x1FBF0, 0x1FBF9),
];

// For one character, Python's `str.isupper` and `str.islower` test the Uppercase and
// Lowercase properties, and so do `char::is_uppercase` and `char::is_lowercase`. They
// can differ only where Rust and Python use different Unicode versions. Code that must
// match Python 3.13 exactly uses the tables in `python_chars`.

fn range_of(table: &[(u32, u32)], c: char) -> Option<(u32, u32)> {
    let c = c as u32;
    table
        .binary_search_by(|&(start, end)| {
            if end < c {
                std::cmp::Ordering::Less
            } else if start > c {
                std::cmp::Ordering::Greater
            } else {
                std::cmp::Ordering::Equal
            }
        })
        .ok()
        .map(|i| table[i])
}

/// Whether `c` is whitespace by Python's `str.isspace`.
pub fn is_python_space(c: char) -> bool {
    range_of(&SPACES, c).is_some()
}

/// Whether `c` is a digit by Python's `str.isdigit`, which counts digits such as "²".
pub fn is_digit(c: char) -> bool {
    range_of(&DIGITS, c).is_some()
}

/// The value of a decimal digit, or `None` if `c` isn't one. These are the characters
/// that Python's `\d` matches and `int` reads.
pub fn decimal_value(c: char) -> Option<u32> {
    range_of(&DECIMALS, c).map(|(start, _)| (c as u32 - start) % 10)
}

/// Whether `c` is a letter, a number or "_". Python's `\w` differs on marks with the
/// Other_Alphabetic property, such as Devanagari vowel signs. `char::is_alphabetic`
/// counts them and `\w` doesn't.
pub fn is_word_char(c: char) -> bool {
    c.is_alphabetic() || c.is_numeric() || c == '_'
}

/// Whether `c` is a Turkish vowel, in either case.
pub fn is_vowel(c: char) -> bool {
    LOWER_VOWELS.contains(c) || UPPER_VOWELS.contains(c)
}

/// Whether a word has a lowercase Turkish vowel. Uppercase vowels don't count.
pub fn contains_vowel(word: &str) -> bool {
    word.chars().any(|c| LOWER_VOWELS.contains(c))
}

fn translate(word: &str, from: &str, to: &str) -> String {
    word.chars()
        .map(|c| match from.chars().position(|f| f == c) {
            Some(i) => to.chars().nth(i).expect("as many letters"),
            None => c,
        })
        .collect()
}

/// The word with its Turkish capital letters made lowercase, so "I" becomes "ı" and
/// "İ" becomes "i". Other characters stay as they are.
pub fn lower(word: &str) -> String {
    translate(word, UPPER_LETTERS, LOWER_LETTERS)
}

/// The word with its Turkish lowercase letters made uppercase, so "ı" becomes "I" and
/// "i" becomes "İ". Other characters stay as they are.
pub fn upper(word: &str) -> String {
    translate(word, LOWER_LETTERS, UPPER_LETTERS)
}

/// Whether a character is one of the Turkish letters, in either case.
pub fn is_letter(c: char) -> bool {
    LOWER_LETTERS.contains(c) || UPPER_LETTERS.contains(c)
}

/// The word with its first letter uppercase and the rest lowercase, by Turkish rules.
/// Python: `capitalize` in `zeyrek/unknown_tokens.py`.
pub fn capitalize(word: &str) -> String {
    let mut chars = word.chars();
    match chars.next() {
        Some(first) => upper(&first.to_string()) + &lower(chars.as_str()),
        None => String::new(),
    }
}

/// The word with the circumflex removed from its vowels, in either case.
pub fn normalize_circumflex(word: &str) -> String {
    translate(word, "âîûÂÎÛ", "aiuAIU")
}

/// The length of the syllable that ends at `end`, or `None` if no syllable ends there.
/// With `strict`, a syllable can't end in two consonants. Python:
/// `hyphenation._last_syllable_length`.
fn last_syllable_length(word: &[char], end: usize, strict: bool) -> Option<usize> {
    let vowel = |i: usize| is_vowel(word[i]);
    if end == 0 {
        return None;
    }
    if vowel(end - 1) {
        if end == 1 || vowel(end - 2) {
            return Some(1);
        }
        if end == 2 {
            return Some(2);
        }
        if end == 3 && !vowel(0) {
            return Some(3);
        }
        return Some(2);
    }
    if end == 1 {
        return None;
    }
    if vowel(end - 2) {
        if end == 2 || vowel(end - 3) {
            return Some(2);
        }
        if end == 3 || vowel(end - 4) {
            return Some(3);
        }
        // The word starts with two consonants, as in "tren".
        return if end == 4 { None } else { Some(3) };
    }
    if strict || end == 2 || !vowel(end - 3) {
        return None;
    }
    Some(if end > 3 && !vowel(end - 4) { 4 } else { 3 })
}

/// Whether the word can be split into syllables. With `strict`, no syllable can end in
/// two consonants. Python: `hyphenation.syllables`.
pub fn has_syllables(word: &str, strict: bool) -> bool {
    let chars: Vec<char> = word.chars().collect();
    let mut end = chars.len();
    if end == 0 {
        return false;
    }
    while end > 0 {
        match last_syllable_length(&chars, end, strict) {
            Some(length) => end -= length,
            None => return false,
        }
    }
    true
}

/// The Turkish name of each letter, for reading a word letter by letter. Python:
/// `turkish-letter-names.txt`.
const LETTER_NAMES: [(&str, &str); 29] = [
    ("a", "a"),
    ("b", "be"),
    ("c", "ce"),
    ("ç", "çe"),
    ("d", "de"),
    ("e", "e"),
    ("f", "fe"),
    ("g", "ge"),
    ("ğ", "yumuşakge"),
    ("h", "he"),
    ("ı", "ı"),
    ("i", "i"),
    ("j", "je"),
    ("k", "ke"),
    ("l", "le"),
    ("m", "me"),
    ("n", "ne"),
    ("o", "o"),
    ("ö", "ö"),
    ("p", "pe"),
    ("r", "re"),
    ("s", "se"),
    ("ş", "şe"),
    ("t", "te"),
    ("u", "u"),
    ("ü", "ü"),
    ("v", "ve"),
    ("y", "ye"),
    ("z", "ze"),
];
const FOREIGN_LETTER_NAMES: [(&str, &str); 3] = [("w", "dabılyu"), ("q", "kü"), ("x", "iks")];

fn letter_name(letter: &str) -> Option<&'static str> {
    LETTER_NAMES
        .iter()
        .chain(&FOREIGN_LETTER_NAMES)
        .find(|&&(l, _)| l == letter)
        .map(|&(_, name)| name)
}

/// How a word is read letter by letter, such as "tebememe" for "tbmm". A last "k" is
/// read "ka". If the word has digits, its numbers are read as numbers. Returns
/// `NumberTooLarge` for a number too large to read. Python:
/// `to_turkish_letter_pronunciation`.
pub fn letter_pronunciation(word: &str) -> Result<String, NumberTooLarge> {
    if word.chars().any(|c| decimal_value(c).is_some()) {
        return letter_pronunciation_with_digits(word);
    }
    let chars: Vec<char> = word.chars().collect();
    let mut result = String::new();
    for (i, &c) in chars.iter().enumerate() {
        // Unicode lowercase, not the Turkish `lower`, to match Python's `str.lower`.
        // "İ" becomes "i̇", which has no name, so it's skipped.
        let lowered: String = c.to_lowercase().collect();
        if lowered == "-" {
            continue;
        }
        if let Some(name) = letter_name(&lowered) {
            if i == chars.len() - 1 && lowered == "k" {
                result.push_str("ka");
            } else {
                result.push_str(name);
            }
        }
    }
    Ok(result)
}

/// How a word with digits is read. Each number is read as a number. The text before
/// the last number is read letter by letter, and the text after it is spelled by
/// `replace_english_letters`. Python: `to_turkish_letter_pronunciation_with_digit`.
fn letter_pronunciation_with_digits(word: &str) -> Result<String, NumberTooLarge> {
    // Runs of text and runs of digits, with `true` for digits. They alternate, and the
    // first and last are text, which can be empty. Python gets the same pieces from
    // `re.split(r"(\d+)", word)`.
    let mut pieces: Vec<(bool, String)> = vec![(false, String::new())];
    for c in word.chars() {
        let digit = decimal_value(c).is_some();
        if digit != pieces.last().expect("a piece").0 {
            if !digit {
                pieces.push((false, String::new()));
            } else {
                pieces.push((true, String::new()));
            }
        }
        pieces.last_mut().expect("a piece").1.push(c);
    }
    if pieces.last().expect("a piece").0 {
        pieces.push((false, String::new()));
    }
    let mut result = String::new();
    let count = pieces.len();
    for (i, (digits, piece)) in pieces.iter().enumerate() {
        if *digits {
            result.push_str(&numbers_to_string(piece)?);
        } else if i < count - 1 {
            result.push_str(&letter_pronunciation(piece)?);
        } else {
            result.push_str(&replace_english_letters(piece));
        }
    }
    Ok(result)
}

/// The word with the lowercase letters that Turkish doesn't use spelled with Turkish
/// ones, and without hyphens and apostrophes. Python: `replace_english_specific_chars`.
pub fn replace_english_letters(word: &str) -> String {
    let mut result = String::with_capacity(word.len());
    for c in word.chars() {
        match c {
            'w' => result.push('v'),
            'q' => result.push('k'),
            'x' => result.push_str("ks"),
            '-' | '\'' => {}
            _ => result.push(c),
        }
    }
    result
}

/// How an abbreviation is read. It is read as a word when it has at least three
/// characters, a lowercase vowel in its first two, and syllables by the `strict` rules.
/// Otherwise, or with a digit in it, as "CO2", it is read letter by letter.
pub fn guess_for_abbreviation(word: &str) -> Result<String, NumberTooLarge> {
    if word.chars().any(is_digit) {
        return letter_pronunciation(word);
    }
    let length = word.chars().count();
    let first_two: String = word.chars().take(2).collect();
    let first_two_consonants = length > 2 && !contains_vowel(&first_two);
    if !has_syllables(word, true) || length < 3 || first_two_consonants {
        letter_pronunciation(word)
    } else {
        Ok(replace_english_letters(word))
    }
}

const UNITS: [&str; 10] = [
    "", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz",
];
const TENS: [&str; 10] = [
    "", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan",
];
const THOUSANDS: [&str; 6] = ["", "bin", "milyon", "milyar", "trilyon", "katrilyon"];
const MAX_NUMBER: u128 = 999_999_999_999_999_999;

/// The error for a number that can't be read as words, because it is too large or
/// isn't a number. Python raises `ValueError` in both cases.
#[derive(Debug)]
pub struct NumberTooLarge;

/// A number below 1000 read as words. Python: `convert_three_digit`.
fn three_digits(number: u128) -> String {
    let (hundreds, tens, units) = (number / 100, number / 10 % 10, number % 10);
    let mut result = String::new();
    if hundreds != 0 {
        result = "yüz".to_owned();
    }
    if hundreds > 1 {
        result = format!("{} {result}", UNITS[hundreds as usize]);
    }
    result = format!("{result} {} {}", TENS[tens as usize], UNITS[units as usize]);
    result.trim_matches(is_python_space).to_owned()
}

/// A number read as words. Returns `NumberTooLarge` above `MAX_NUMBER`. Python:
/// `convert_to_string`, which also reads negative numbers.
fn number_to_string(number: u128) -> Result<String, NumberTooLarge> {
    if number == 0 {
        return Ok("sıfır".to_owned());
    }
    if number > MAX_NUMBER {
        return Err(NumberTooLarge);
    }
    let mut result = String::new();
    let mut rest = number;
    let mut counter = 0;
    while rest >= 1 {
        let group = rest % 1000;
        if group != 0 {
            if group == 1 && counter == 1 {
                result = format!("{} {result}", THOUSANDS[counter]);
            } else {
                result = format!("{} {} {result}", three_digits(group), THOUSANDS[counter]);
            }
        }
        counter += 1;
        rest /= 1000;
    }
    Ok(result
        .split(is_python_space)
        .filter(|part| !part.is_empty())
        .collect::<Vec<_>>()
        .join(" "))
}

/// A string of digits read as words, with each leading zero read on its own. A leading
/// "+" is dropped. Returns `NumberTooLarge` if the number is too large or a character
/// isn't a decimal digit. Python: `turkish_numbers_to_string`.
pub fn numbers_to_string(word: &str) -> Result<String, NumberTooLarge> {
    let word = word.strip_prefix('+').unwrap_or(word);
    let chars: Vec<char> = word.chars().collect();
    let mut result = Vec::new();
    let mut i = 0;
    for &c in chars.iter().take(chars.len().saturating_sub(1)) {
        if c != '0' {
            break;
        }
        result.push("sıfır".to_owned());
        i += 1;
    }
    let rest = &chars[i..];
    if !rest.is_empty() {
        let mut number: u128 = 0;
        for &c in rest {
            let Some(digit) = decimal_value(c) else {
                return Err(NumberTooLarge);
            };
            number = number.saturating_mul(10).saturating_add(u128::from(digit));
        }
        result.push(number_to_string(number)?);
    }
    Ok(result.join(" "))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn helpers_give_what_python_does() {
        assert_eq!(lower("İSTANBUL"), "istanbul");
        assert_eq!(capitalize("ıSPARTA"), "Isparta");
        assert_eq!(letter_pronunciation("tbmm").unwrap(), "tebememe");
        assert_eq!(letter_pronunciation("abk").unwrap(), "abeka");
        assert_eq!(letter_pronunciation("s3").unwrap(), "seüç");
        assert_eq!(guess_for_abbreviation("nato").unwrap(), "nato");
        assert_eq!(numbers_to_string("1001").unwrap(), "bin bir");
        assert_eq!(numbers_to_string("007").unwrap(), "sıfır sıfır yedi");
        assert_eq!(numbers_to_string("250000").unwrap(), "iki yüz elli bin");
        assert!(numbers_to_string("1000000000000000000").is_err());
        assert_eq!(decimal_value('٣'), Some(3));
        assert!(is_digit('²') && decimal_value('²').is_none());
        assert!(has_syllables("kitap", true) && !has_syllables("kart", true));
    }
}
