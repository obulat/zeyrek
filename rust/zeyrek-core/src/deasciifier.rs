//! Restores the Turkish letters of text typed without them.
//!
//! [`Deasciifier::new`] reads a pattern table and [`Deasciifier::bundled`] returns a
//! deasciifier with the table of the zeyrek package. [`Deasciifier::deasciify`]
//! returns the text with its Turkish letters restored.
//!
//! Each letter that has a Turkish counterpart is decided on its own. The letters
//! around it are looked up in the pattern table, and the pattern with the lowest
//! absolute rank decides whether the letter changes.
//!
//! Ported from the `Deasciifier` of Zemberek 0.21.0, which is based on Deniz Yüret's
//! Turkish mode for Emacs. Python: `zeyrek.deasciifier`.

use std::collections::HashMap;

use crate::data::{error, Error};

#[cfg(feature = "bundled")]
const PATTERNS: &str = include_str!(concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/../../src/zeyrek/resources/deasciifier/patterns.tsv"
));

pub struct Deasciifier {
    /// The rank of each pattern, by the lowercase ASCII letter it decides.
    patterns: HashMap<char, HashMap<String, i32>>,
}

/// The counterpart of a letter, such as "ç" for "c" and "c" for "ç", or `None` for a
/// letter that has none. Python: `_TOGGLE_ACCENT`.
fn toggle(c: char) -> Option<char> {
    let toggled = match c {
        'c' => 'ç',
        'C' => 'Ç',
        'g' => 'ğ',
        'G' => 'Ğ',
        'o' => 'ö',
        'O' => 'Ö',
        'u' => 'ü',
        'U' => 'Ü',
        'i' => 'ı',
        'I' => 'İ',
        's' => 'ş',
        'S' => 'Ş',
        'ç' => 'c',
        'Ç' => 'C',
        'ğ' => 'g',
        'Ğ' => 'G',
        'ö' => 'o',
        'Ö' => 'O',
        'ü' => 'u',
        'Ü' => 'U',
        'ı' => 'i',
        'İ' => 'I',
        'ş' => 's',
        'Ş' => 'S',
        _ => return None,
    };
    Some(toggled)
}

/// The ASCII letter of a Turkish one. "ü" and "Ü" stay as they are.
/// Python: `_ASCIIFY`.
fn asciify(c: char) -> char {
    match c {
        'ç' => 'c',
        'Ç' => 'C',
        'ğ' => 'g',
        'Ğ' => 'G',
        'ö' => 'o',
        'Ö' => 'O',
        'ı' => 'i',
        'İ' => 'I',
        'ş' => 's',
        'Ş' => 'S',
        other => other,
    }
}

/// How a character after the letter being decided is written in the context, or
/// `None` if it isn't a letter. That part of the text isn't deasciified yet, so a
/// Turkish letter is read as its lowercase ASCII letter. Python: `_CONTEXT_AFTER`.
fn context_after(c: char) -> Option<char> {
    match c {
        'a'..='z' => Some(c),
        'A'..='Z' => Some(c.to_ascii_lowercase()),
        'ç' | 'Ç' => Some('c'),
        'ğ' | 'Ğ' => Some('g'),
        'ö' | 'Ö' => Some('o'),
        'ı' | 'İ' => Some('i'),
        'ş' | 'Ş' => Some('s'),
        'ü' | 'Ü' => Some('u'),
        _ => None,
    }
}

/// How a character before the letter being decided is written in the context, or
/// `None` if it isn't a letter. That part of the text is already deasciified. A
/// Turkish letter is written as its ASCII letter in uppercase, and "İ" as "i".
/// Python: `_CONTEXT_BEFORE`.
fn context_before(c: char) -> Option<char> {
    match c {
        'a'..='z' => Some(c),
        'A'..='Z' => Some(c.to_ascii_lowercase()),
        'ç' | 'Ç' => Some('C'),
        'ğ' | 'Ğ' => Some('G'),
        'ö' | 'Ö' => Some('O'),
        'ı' => Some('I'),
        'İ' => Some('i'),
        'ş' | 'Ş' => Some('S'),
        'ü' | 'Ü' => Some('U'),
        _ => None,
    }
}

impl Deasciifier {
    /// Reads a pattern table. Each line has a letter, a pattern and the pattern's rank,
    /// separated by tabs. A malformed line is an error.
    pub fn new(patterns: &str) -> Result<Deasciifier, Error> {
        let mut table: HashMap<char, HashMap<String, i32>> = HashMap::new();
        for (i, line) in patterns.split_terminator('\n').enumerate() {
            let fields: Vec<&str> = line.split('\t').collect();
            let [letter, pattern, rank] = fields[..] else {
                return error(format!(
                    "Line {} of the patterns has no three fields",
                    i + 1
                ));
            };
            let mut letters = letter.chars();
            let (Some(letter), None) = (letters.next(), letters.next()) else {
                return error(format!("Line {} of the patterns has no letter", i + 1));
            };
            let Ok(rank) = rank.trim().parse() else {
                return error(format!("Line {} of the patterns has no rank", i + 1));
            };
            table
                .entry(letter)
                .or_default()
                .insert(pattern.to_owned(), rank);
        }
        Ok(Deasciifier { patterns: table })
    }

    /// A deasciifier with the pattern table of the zeyrek package. The `bundled`
    /// feature builds the table into the crate.
    #[cfg(feature = "bundled")]
    pub fn bundled() -> Deasciifier {
        Deasciifier::new(PATTERNS).expect("the bundled patterns are valid")
    }

    /// Returns the text with its Turkish letters restored. Each letter that has a
    /// Turkish counterpart is decided from up to `context_size` letters on each side
    /// of it.
    pub fn deasciify(&self, text: &str, context_size: usize) -> String {
        let mut chars: Vec<char> = text.chars().collect();
        let mut context = Vec::with_capacity(2 * context_size + 1);
        for point in 0..chars.len() {
            if let Some(toggled) = toggle(chars[point]) {
                if self.needs_toggle(&chars, point, context_size, &mut context) {
                    chars[point] = toggled;
                }
            }
        }
        chars.into_iter().collect()
    }

    /// Whether the letter at `point` changes to its counterpart. A positive rank asks
    /// for the Turkish letter, and for "i" that's the dotless "ı". `toggle` turns "I"
    /// into the dotted "İ", so for "I" and "İ" the answer is reversed.
    /// Python: `_needs_toggle`.
    fn needs_toggle(
        &self,
        chars: &[char],
        point: usize,
        size: usize,
        context: &mut Vec<u8>,
    ) -> bool {
        let letter = chars[point];
        let ascii = asciify(letter);
        let matched = match self
            .patterns
            .get(&ascii.to_lowercase().next().unwrap_or(ascii))
        {
            Some(patterns) => {
                fill_context(chars, point, size, context);
                matches(patterns, context, size)
            }
            None => false,
        };
        if ascii == 'I' {
            if letter == ascii {
                !matched
            } else {
                matched
            }
        } else if letter == ascii {
            matched
        } else {
            !matched
        }
    }
}

/// Writes the letters around `point` into `context`, with `X` in its place and up to
/// `size` places on each side. Before `point`, each run of characters that aren't
/// letters is one space. After it, the context ends with a space at the first
/// character that isn't a letter. Every byte of the context is ASCII.
/// Python: `_context`.
fn fill_context(chars: &[char], point: usize, size: usize, context: &mut Vec<u8>) {
    context.clear();
    context.resize(2 * size + 1, b' ');
    context[size] = b'X';

    let mut i = size + 1;
    let mut index = point + 1;
    while i < context.len() && index < chars.len() {
        let letter = context_after(chars[index]);
        i += 1;
        index += 1;
        let Some(letter) = letter else {
            break;
        };
        context[i - 1] = letter as u8;
    }
    context.truncate(i);

    // `i` and `index` are one more than the places they write and read, so the loop
    // ends when either reaches zero.
    let mut i = size;
    let mut index = point;
    let mut space = false;
    while i > 0 && index > 0 {
        match context_before(chars[index - 1]) {
            Some(letter) => {
                context[i - 1] = letter as u8;
                i -= 1;
                space = false;
            }
            None if !space => {
                i -= 1;
                space = true;
            }
            None => {}
        }
        index -= 1;
    }
}

/// Whether the context asks for the Turkish letter. Of the patterns that are a part of
/// the context with `X` in it, the one with the lowest absolute rank decides, and a
/// positive rank is a match. A context without any pattern is a match too.
/// Python: `_matches`.
fn matches(patterns: &HashMap<String, i32>, context: &[u8], size: usize) -> bool {
    let mut rank = 2 * patterns.len() as i64;
    let text = std::str::from_utf8(context).expect("an ASCII context");
    for start in 0..=size {
        for end in size + 1..=text.len() {
            if let Some(&r) = patterns.get(&text[start..end]) {
                if i64::from(r).abs() < rank.abs() {
                    rank = i64::from(r);
                }
            }
        }
    }
    rank > 0
}

#[cfg(all(test, feature = "bundled"))]
mod tests {
    use super::*;

    #[test]
    fn turkish_letters_are_restored() {
        let deasciifier = Deasciifier::bundled();
        assert_eq!(
            deasciifier.deasciify("Kitabimizdaymis, ogretmenimiz soyledi.", 10),
            "Kitabımızdaymış, öğretmenimiz söyledi."
        );
        assert_eq!(deasciifier.deasciify("cocuk", 10), "çocuk");
        assert_eq!(deasciifier.deasciify("cocuk", 0), "çoçuk");
    }
}
