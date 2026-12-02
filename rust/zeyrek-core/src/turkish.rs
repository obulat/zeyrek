//! Turkish letters and the text helpers of `zeyrek/tr.py` and
//! `zeyrek/lexicon_helpers.py`, and the character classes of Python's `str` methods
//! that zeyrek's rules depend on.

pub const LOWER_VOWELS: &str = "aeıioöuüâîû";
pub const UPPER_VOWELS: &str = "AEIİOÖUÜÂÎÛ";
pub(crate) const LOWER_LETTERS: &str = "abcçdefgğhıijklmnoöprsştuüvyzxwqâîû";
pub(crate) const UPPER_LETTERS: &str = "ABCÇDEFGĞHIİJKLMNOÖPRSŞTUÜVYZXWQÂÎÛ";

/// The characters for which Python's `str.isspace` is true, in Python 3.13 (Unicode
/// 15.1). Unlike `char::is_whitespace`, it counts U+001C to U+001F.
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

/// The characters for which Python's `str.isdigit` is true, in Python 3.13 (Unicode
/// 15.1): decimal digits and others such as "²", not numbers such as "½".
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

/// The characters for which Python's `str.isdecimal` is true, and which `\d` in its
/// regular expressions matches, in Python 3.13 (Unicode 15.1). Each range is runs of
/// the ten digits from 0 to 9.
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

// Python's `str.isupper` and `str.islower` of one character are the Uppercase and
// Lowercase properties, as `char::is_uppercase` and `char::is_lowercase` are. They
// differ only in the letters of Unicode versions after Python's.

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

/// Python's `str.isspace` of one character.
pub fn is_python_space(c: char) -> bool {
    range_of(&SPACES, c).is_some()
}

/// Python's `str.isdigit` of one character.
pub fn is_digit(c: char) -> bool {
    range_of(&DIGITS, c).is_some()
}

/// The value of a decimal digit, which Python's `\d` matches and `int` reads.
pub fn decimal_value(c: char) -> Option<u32> {
    range_of(&DECIMALS, c).map(|(start, _)| (c as u32 - start) % 10)
}

/// Python's `\w` of one character: a letter, a number or "_". The categories of
/// letters and numbers are close to Rust's `char::is_alphabetic` and
/// `char::is_numeric`, which also count a few marks.
pub fn is_word_char(c: char) -> bool {
    c.is_alphabetic() || c.is_numeric() || c == '_'
}

/// `tr.is_vowel`.
pub fn is_vowel(c: char) -> bool {
    LOWER_VOWELS.contains(c) || UPPER_VOWELS.contains(c)
}

/// `tr.contains_vowel`: whether a word has a lowercase Turkish vowel.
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

/// `tr.lower`: the word with the Turkish capital letters made lowercase.
pub fn lower(word: &str) -> String {
    translate(word, UPPER_LETTERS, LOWER_LETTERS)
}

/// `tr.upper`.
pub fn upper(word: &str) -> String {
    translate(word, LOWER_LETTERS, UPPER_LETTERS)
}

/// Whether a character is one of the Turkish letters, in either case.
pub fn is_letter(c: char) -> bool {
    LOWER_LETTERS.contains(c) || UPPER_LETTERS.contains(c)
}

/// `capitalize` in `zeyrek/unknown_tokens.py`: the first letter uppercase, the rest
/// lowercase.
pub fn capitalize(word: &str) -> String {
    let mut chars = word.chars();
    match chars.next() {
        Some(first) => upper(&first.to_string()) + &lower(chars.as_str()),
        None => String::new(),
    }
}

/// `tr.normalize_circumflex`: "â", "î" and "û" as "a", "i" and "u".
pub fn normalize_circumflex(word: &str) -> String {
    translate(word, "âîûÂÎÛ", "aiuAIU")
}

/// The length of the syllable that ends at `end`, or `None` if there isn't one, as
/// `tr._last_syllable_length` finds it.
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

/// Whether `tr.syllables` can split the word into syllables.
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

/// The name of each letter, as `turkish-letter-names.txt` has them.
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

/// `to_turkish_letter_pronunciation`: how a word is read letter by letter, such as
/// "tebeemme" for "tbmm", with numbers read as words.
pub fn letter_pronunciation(word: &str) -> Result<String, NumberTooLarge> {
    if word.chars().any(|c| decimal_value(c).is_some()) {
        return letter_pronunciation_with_digits(word);
    }
    let chars: Vec<char> = word.chars().collect();
    let mut result = String::new();
    for (i, &c) in chars.iter().enumerate() {
        // Python's `str.lower`, not the Turkish one: "İ" is "i̇", which has no name.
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

/// `to_turkish_letter_pronunciation_with_digit`: the numbers of a word read as
/// words, the letters before the last number letter by letter, and the rest as
/// `replace_english_specific_chars` writes it.
fn letter_pronunciation_with_digits(word: &str) -> Result<String, NumberTooLarge> {
    // The pieces `re.split(r"(\d+)", word)` makes: text, then a number and text, in
    // turns, so the first and last are text, and can be empty.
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

/// `replace_english_specific_chars`: "w" as "v", "q" as "k", "x" as "ks", without
/// hyphens and apostrophes.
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

/// `guess_for_abbreviation`: an abbreviation is read as a word when it can be split
/// into syllables, and letter by letter otherwise.
pub fn guess_for_abbreviation(word: &str) -> Result<String, NumberTooLarge> {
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

/// A number too large for `convert_to_string`, which raises `ValueError` for it.
#[derive(Debug)]
pub struct NumberTooLarge;

/// `convert_three_digit`.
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

/// `convert_to_string`, for numbers that aren't negative.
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

/// `turkish_numbers_to_string`: a string of digits read as words, with a "sıfır" for
/// each leading zero.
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
