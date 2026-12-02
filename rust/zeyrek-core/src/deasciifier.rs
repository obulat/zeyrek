//! Restores the Turkish letters of text typed without them, as `zeyrek/deasciifier.py`
//! does: a port of Zemberek's `Deasciifier`, from Deniz Yüret's Emacs Turkish mode.
//!
//! For each letter that could be a Turkish one (c, g, i, o, s, u and their Turkish
//! forms), it looks up the letters around it in a table of patterns learned from a
//! corpus, `resources/deasciifier/patterns.tsv`, and decides from the pattern that
//! matches best whether to toggle the letter.

use std::collections::HashMap;

use crate::data::{error, Error};

#[cfg(feature = "bundled")]
const PATTERNS: &str = include_str!(concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/../../src/zeyrek/resources/deasciifier/patterns.tsv"
));

pub struct Deasciifier {
    /// The patterns of each ASCII letter, with their ranks.
    patterns: HashMap<char, HashMap<String, i32>>,
}

/// `_TOGGLE_ACCENT`: the letter with its Turkish mark added or removed.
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

/// `_ASCIIFY`, which leaves "ü" and "Ü" as they are.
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

/// `_CONTEXT_AFTER`: after the letter being decided, the text isn't deasciified yet,
/// so Turkish letters are read as ASCII ones.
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

/// `_CONTEXT_BEFORE`: before it, a Turkish letter is its ASCII one in uppercase, and
/// "İ" is "i".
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
    /// Reads the lines of `patterns.tsv`: a letter, a pattern and its rank, separated by
    /// tabs.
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

    /// The deasciifier of `zeyrek.deasciifier`, with the patterns of the zeyrek
    /// package, which are built into the crate with the `bundled` feature.
    #[cfg(feature = "bundled")]
    pub fn bundled() -> Deasciifier {
        Deasciifier::new(PATTERNS).expect("the bundled patterns are valid")
    }

    /// `deasciify`: the text with the Turkish letters restored. Each c, g, i, o, s and
    /// u is decided from up to `context_size` letters on each side of it.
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

    /// `_needs_toggle`.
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

/// `_context`: the letters around `point`, with an `X` in its place. Every letter of
/// the context is ASCII.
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

    // Python's `i` and `index` go below zero to end the loop; these count one more.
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

/// `_matches`: whether the pattern of lowest absolute rank that the context has, from
/// any start before `X` to any end after it, has a positive rank.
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
