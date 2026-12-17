//! Phonetic attributes as bits, and the letter classes they come from.
//!
//! Mirrors `PhoneticAttribute` and `calculate_phonetic_attributes` in
//! `zeyrek/attributes.py`, and the letter sets in `zeyrek/tr.py`.

/// The names of `PhoneticAttribute`, in its order: bit `i` is the `i`-th name.
pub const NAMES: [&str; 20] = [
    "HasVowel",
    "HasNoVowel",
    "LastLetterVowel",
    "LastLetterConsonant",
    "LastVowelFrontal",
    "LastVowelBack",
    "LastVowelRounded",
    "LastVowelUnrounded",
    "LastLetterVoiceless",
    "LastLetterVoiced",
    "LastLetterVoicelessStop",
    "LastLetterVoicedStop",
    "FirstLetterVowel",
    "FirstLetterConsonant",
    "ExpectsVowel",
    "ExpectsConsonant",
    "ModifiedPronoun",
    "UnModifiedPronoun",
    "LastLetterDropped",
    "CannotTerminate",
];

pub const HAS_NO_VOWEL: u64 = 1 << 1;
pub const LAST_LETTER_VOWEL: u64 = 1 << 2;
pub const LAST_LETTER_CONSONANT: u64 = 1 << 3;
pub const LAST_VOWEL_FRONTAL: u64 = 1 << 4;
pub const LAST_VOWEL_BACK: u64 = 1 << 5;
pub const LAST_VOWEL_ROUNDED: u64 = 1 << 6;
pub const LAST_VOWEL_UNROUNDED: u64 = 1 << 7;
pub const LAST_LETTER_VOICELESS: u64 = 1 << 8;
pub const LAST_LETTER_VOICELESS_STOP: u64 = 1 << 10;
pub const FIRST_LETTER_VOWEL: u64 = 1 << 12;
pub const FIRST_LETTER_CONSONANT: u64 = 1 << 13;
pub const EXPECTS_VOWEL: u64 = 1 << 14;
pub const EXPECTS_CONSONANT: u64 = 1 << 15;
pub const CANNOT_TERMINATE: u64 = 1 << 19;

pub fn is_vowel(c: char) -> bool {
    matches!(
        c,
        'a' | 'e' | 'ı' | 'i' | 'o' | 'ö' | 'u' | 'ü' | 'â' | 'î' | 'û'
    )
}

pub(crate) fn is_voiceless(c: char) -> bool {
    matches!(c, 'ş' | 'k' | 'h' | 'ç' | 's' | 't' | 'f' | 'p')
}

fn is_voiceless_stop(c: char) -> bool {
    matches!(c, 'ç' | 'k' | 'p' | 't')
}

pub(crate) fn is_back(c: char) -> bool {
    matches!(c, 'a' | 'ı' | 'o' | 'u' | 'â')
}

fn is_rounded(c: char) -> bool {
    matches!(c, 'o' | 'u' | 'ö' | 'ü' | 'û')
}

pub fn devoice(c: char) -> char {
    match c {
        'b' => 'p',
        'c' => 'ç',
        'd' => 't',
        'g' | 'ğ' => 'k',
        other => other,
    }
}

/// The attributes of a lowercase surface that follows one with `predecessor`.
///
/// A surface without vowels, such as "-m", has the vowel of its predecessor, but its
/// own first and last letters. Zeyrek never sets `HasVowel` or `LastLetterVoiced`.
pub fn calculate(word: &str, predecessor: u64) -> u64 {
    let (Some(first), Some(last)) = (word.chars().next(), word.chars().next_back()) else {
        return predecessor;
    };
    let mut result = 0;
    let last_vowel = if is_vowel(last) {
        result |= LAST_LETTER_VOWEL;
        Some(last)
    } else {
        result |= LAST_LETTER_CONSONANT;
        if is_voiceless(last) {
            result |= LAST_LETTER_VOICELESS;
            if is_voiceless_stop(last) {
                result |= LAST_LETTER_VOICELESS_STOP;
            }
        }
        word.chars().rev().find(|&c| is_vowel(c))
    };
    if let Some(vowel) = last_vowel {
        result |= if is_back(vowel) {
            LAST_VOWEL_BACK
        } else {
            LAST_VOWEL_FRONTAL
        };
        result |= if is_rounded(vowel) {
            LAST_VOWEL_ROUNDED
        } else {
            LAST_VOWEL_UNROUNDED
        };
    }
    result |= if is_vowel(first) {
        FIRST_LETTER_VOWEL
    } else {
        FIRST_LETTER_CONSONANT
    };
    if last_vowel.is_none() {
        const NOT_INHERITED: u64 = LAST_LETTER_VOWEL
            | FIRST_LETTER_VOWEL
            | LAST_LETTER_VOICELESS
            | LAST_LETTER_VOICELESS_STOP
            | EXPECTS_CONSONANT
            | EXPECTS_VOWEL;
        result |= predecessor & !NOT_INHERITED
            | LAST_LETTER_CONSONANT
            | FIRST_LETTER_CONSONANT
            | HAS_NO_VOWEL;
    }
    result
}

/// The same letter with its diacritic added or removed, as `tr.ascii_equal` has it:
/// "ç" for "c" and "c" for "ç".
pub fn ascii_counterpart(c: char) -> Option<char> {
    const PAIRS: [(char, char); 12] = [
        ('c', 'ç'),
        ('C', 'Ç'),
        ('g', 'ğ'),
        ('G', 'Ğ'),
        ('i', 'ı'),
        ('I', 'İ'),
        ('o', 'ö'),
        ('O', 'Ö'),
        ('s', 'ş'),
        ('S', 'Ş'),
        ('u', 'ü'),
        ('U', 'Ü'),
    ];
    PAIRS.iter().find_map(|&(plain, marked)| {
        if c == plain {
            Some(marked)
        } else if c == marked {
            Some(plain)
        } else {
            None
        }
    })
}

/// A word without Turkish letters, as `tr.to_ascii` writes it: "çocuğu" is "cocugu".
pub fn to_ascii(word: &str) -> String {
    word.chars()
        .map(|c| match c {
            'ç' => 'c',
            'Ç' => 'C',
            'ğ' => 'g',
            'Ğ' => 'G',
            'ı' => 'i',
            'İ' => 'I',
            'ö' => 'o',
            'Ö' => 'O',
            'ş' => 's',
            'Ş' => 'S',
            'ü' => 'u',
            'Ü' => 'U',
            'â' => 'a',
            'î' => 'i',
            'û' => 'u',
            'Â' => 'A',
            'Î' => 'I',
            'Û' => 'U',
            c => c,
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn vowel_harmony_of_the_last_vowel() {
        let kitap = calculate("kitap", 0);
        assert_eq!(kitap & LAST_VOWEL_BACK, LAST_VOWEL_BACK);
        assert_eq!(
            kitap & LAST_LETTER_VOICELESS_STOP,
            LAST_LETTER_VOICELESS_STOP
        );
        assert_eq!(calculate("ev", 0) & LAST_VOWEL_FRONTAL, LAST_VOWEL_FRONTAL);
    }

    #[test]
    fn a_surface_without_vowels_keeps_its_predecessors_attributes() {
        let ev = calculate("ev", 0);
        let m = calculate("m", ev | EXPECTS_CONSONANT);
        assert_eq!(m & LAST_VOWEL_FRONTAL, LAST_VOWEL_FRONTAL);
        assert_eq!(m & (EXPECTS_CONSONANT | LAST_LETTER_VOWEL), 0);
        assert_eq!(m & HAS_NO_VOWEL, HAS_NO_VOWEL);
    }
}
