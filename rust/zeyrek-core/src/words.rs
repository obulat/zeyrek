//! The analysis of any word or token. [`WordAnalyzer::analyze`] returns the
//! [`WordAnalysis`] values of a word. It normalizes the word, reads suffixes after an
//! apostrophe and Ottoman compounds such as "bakiye-i", and makes items for tokens
//! that aren't in the lexicon. [`WordAnalyzer::analyze_unknown`] analyzes such a token
//! on its own. It handles proper nouns, abbreviations, numbers, dates, clock times,
//! Roman numerals, URLs, emails, hashtags, mentions and emoticons.
//! [`WordAnalyzer::features`] returns the [`Word`] that the disambiguator scores for
//! an analysis.
//!
//! Python: `MorphAnalyzer._analyze` in `zeyrek/morphology.py` and
//! `UnknownTokenAnalyzer` in `zeyrek/unknown_tokens.py`.

use std::borrow::Cow;
use std::collections::HashMap;
use std::sync::Arc;

use regex::Regex;

use crate::data::{Error, Item, error};
use crate::graph::formal_morpheme;
use crate::phonetics::ascii_counterpart;
use crate::turkish::{
    self, NumberTooLarge, capitalize, contains_vowel, guess_for_abbreviation, is_digit, is_letter,
    is_vowel, is_word_char, letter_pronunciation, normalize_circumflex, replace_english_letters,
};
use crate::{Analysis, Analyzer, POS_MORPHEMES, TokenType, Tokenizer, Word};

const PROPER: [&str; 2] = ["Prop", "Abbrv"];
const UNITS: [&str; 10] = [
    "", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz",
];
const TENS: [&str; 10] = [
    "", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan",
];
/// The last word of a number that ends in zeros when it's read aloud, by the count
/// of its trailing zeros minus one, such as "yüz" for 100. The first word is for a
/// number that is only a zero.
const ZEROS: [&str; 17] = [
    "sıfır",
    "yüz",
    "bin",
    "bin",
    "bin",
    "milyon",
    "milyon",
    "milyon",
    "milyar",
    "milyar",
    "milyar",
    "trilyon",
    "trilyon",
    "trilyon",
    "katrilyon",
    "katrilyon",
    "katrilyon",
];
const LETTERS: &str = "a-zA-ZçğıöşüâîûÇĞİÖŞÜÂÎÛ";

/// A morpheme of an analysis, and the letters it adds to the word.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Morpheme {
    /// The morpheme's short name, such as `A3pl` or `Abl`.
    pub id: String,
    pub surface: String,
    /// Whether the morpheme starts a new inflectional group, as "-sız" does.
    pub derivational: bool,
}

/// One analysis of a word. Python: `SingleAnalysis`.
#[derive(Clone, Debug)]
pub struct WordAnalysis {
    /// The dictionary item of the word's root.
    pub item: Item,
    /// The root as the word has it, such as "kitab" in "kitabımdan".
    pub stem: String,
    /// The rest of the word after the stem.
    pub suffix: String,
    /// Each morpheme, starting with the root's, and the letters it adds.
    pub morphemes: Vec<Morpheme>,
    /// The index in `morphemes` where each inflectional group starts.
    pub group_boundaries: Vec<usize>,
    /// The part of speech of the last inflectional group.
    pub pos: String,
}

impl WordAnalysis {
    pub(crate) fn of(analysis: &Analysis) -> WordAnalysis {
        let morphemes: Vec<Morpheme> = analysis
            .morpheme_parts()
            .into_iter()
            .map(|(id, surface, derivational)| Morpheme {
                id: id.to_owned(),
                surface: surface.to_owned(),
                derivational,
            })
            .collect();
        let (_, boundaries) = analysis.morpheme_steps();
        let group_boundaries: Vec<usize> = boundaries.iter().map(|&b| usize::from(b)).collect();
        let last_group = *group_boundaries.last().expect("a group");
        let pos = morphemes[last_group..]
            .iter()
            .map(|morpheme| morpheme.id.as_str())
            .find(|id| POS_MORPHEMES.contains(id))
            .unwrap_or("Unknown")
            .to_owned();
        WordAnalysis {
            item: analysis.item().clone(),
            stem: morphemes.first().map_or("", |m| &m.surface).to_owned(),
            suffix: morphemes
                .iter()
                .skip(1)
                .map(|m| m.surface.as_str())
                .collect(),
            morphemes,
            group_boundaries,
            pos,
        }
    }

    /// The analysis with its item and stem replaced.
    fn copy_for(mut self, item: &Item, stem: &str) -> WordAnalysis {
        self.item = item.clone();
        stem.clone_into(&mut self.stem);
        stem.clone_into(&mut self.morphemes[0].surface);
        self
    }
}

/// Makes an item that isn't in the lexicon, without root attributes. Its id is the
/// lemma and the parts of speech joined with "_", such as `Ali_Noun_Prop`.
fn item(
    lemma: &str,
    root: &str,
    primary_pos: &str,
    secondary_pos: &str,
    pronunciation: &str,
) -> Item {
    let mut id = format!("{lemma}_{primary_pos}");
    if !secondary_pos.is_empty() {
        id = format!("{id}_{secondary_pos}");
    }
    Item {
        id,
        lemma: lemma.to_owned(),
        root: root.to_owned(),
        pronunciation: pronunciation.to_owned(),
        primary_pos: primary_pos.to_owned(),
        secondary_pos: secondary_pos.to_owned(),
        attributes: 0,
        index: 0,
        ref_item: None,
    }
}

/// The text with each apostrophe-like character replaced with a straight apostrophe.
pub(crate) fn normalize_apostrophes(text: &str) -> String {
    text.chars()
        .map(|c| match c {
            '`' | '\u{91}' | '\u{92}' | '´' | '‘' | '’' | '′' => '\'',
            _ => c,
        })
        .collect()
}

/// The text in lowercase, with each character other than a letter, a dot or a hyphen
/// replaced with "?".
fn normalize(text: &str) -> String {
    normalize_apostrophes(&turkish::lower(text))
        .chars()
        .map(|c| {
            if is_letter(c) || c == '.' || c == '-' {
                c
            } else {
                '?'
            }
        })
        .collect()
}

/// The word in lowercase, with straight apostrophes, and without dots unless it's
/// only dots.
fn normalize_word(word: &str) -> String {
    let lowered = turkish::lower(word);
    let without_dots = lowered.replace('.', "");
    normalize_apostrophes(if without_dots.is_empty() {
        &lowered
    } else {
        &without_dots
    })
}

/// The word with each accented letter in `FROM` replaced with the plain letter at
/// the same place in `TO`, such as "é" with "e".
fn without_foreign_diacritics(word: &str) -> String {
    const FROM: &str = "ÀÁÂÃÄÅÈÉÊËÌÍÎÏÑÒÓÔÕÙÚÛàáâãäåèéêëìíîïñòóôõùúû";
    const TO: &str = "AAAAAAEEEEIIIINOOOOUUUaaaaaaeeeeiiiinoooouuu";
    word.chars()
        .map(|c| match FROM.chars().position(|f| f == c) {
            Some(i) => TO.chars().nth(i).expect("as many letters"),
            None => c,
        })
        .collect()
}

/// The last word of a number read aloud, such as "üç" for "123" and "yüz" for
/// "12300". It's empty when the number doesn't end in a digit.
fn numeral_ending(number: &str) -> &'static str {
    let mut zeros: i32 = -1;
    for c in number.chars().rev() {
        let Some(digit) = c.to_digit(10).filter(|_| c.is_ascii_digit()) else {
            return if zeros >= 0 { "sıfır" } else { "" };
        };
        let digit = digit as usize;
        if zeros == -1 {
            if digit != 0 {
                return UNITS[digit];
            }
            zeros = 0;
        } else if digit != 0 {
            return if zeros == 0 {
                TENS[digit]
            } else {
                ZEROS[zeros as usize]
            };
        } else {
            zeros += 1;
            if zeros as usize == ZEROS.len() {
                return "";
            }
        }
    }
    if zeros >= 0 { "sıfır" } else { "" }
}

/// The part of a word before its apostrophe, as stems are written: "5G" is "5g".
fn apostrophe_stem(part: &str) -> String {
    normalize_circumflex(&normalize_apostrophes(&turkish::lower(part)).replace('\'', ""))
}

/// Whether `written` is `stem`, maybe without its diacritics: "Sisli" is "Şişli", but
/// "Şaş" isn't "Sas". Python: `_is_without_diacritics`.
fn is_without_diacritics(written: &str, stem: &str) -> bool {
    written.chars().count() == stem.chars().count()
        && written.chars().zip(stem.chars()).all(|(a, b)| {
            a == b || (ascii_counterpart(a) == Some(b) && !matches!(a, 'ç' | 'ğ' | 'ö' | 'ş' | 'ü'))
        })
}

/// Whether the analysis has the letters of the part before the apostrophe, and doesn't
/// only look like it without diacritics. With `either_i`, "ı" and "i" are the same
/// letter. Python: `_is_written_as`.
fn is_written_as(analysis: &WordAnalysis, stem: &str, either_i: bool) -> bool {
    let word: String = analysis
        .morphemes
        .iter()
        .map(|m| m.surface.as_str())
        .collect();
    if either_i {
        word.replace('ı', "i").starts_with(&stem.replace('ı', "i"))
    } else {
        word.starts_with(stem)
    }
}

/// Python: `_has_turkish_letters`.
fn has_turkish_letters(typed: &str) -> bool {
    typed.contains(['ç', 'ğ', 'ı', 'ö', 'ş', 'ü', 'Ç', 'Ğ', 'Ö', 'Ş', 'Ü'])
}

/// Whether the word has an "I" that can be an "i" too, as in "UNICEF". It can't in a
/// word typed with Turkish letters, such as "DİYARBAKIR". Python: `_has_either_i`.
fn has_either_i(typed: &str) -> bool {
    typed.contains('I') && !typed.contains('İ') && !has_turkish_letters(typed)
}

/// Splits a token such as "10'da" or "10da" into the number and its suffixes.
fn split_numeral(text: &str) -> (&str, &str) {
    if let Some((stem, ending)) = text.split_once('\'') {
        return (stem, ending);
    }
    let cut = text
        .char_indices()
        .rev()
        .find(|&(_, c)| c == '.' || c.is_ascii_digit())
        .map_or(0, |(i, c)| i + c.len_utf8());
    (&text[..cut], &text[cut..])
}

/// How a stem is read. A stem with a vowel is read as written, after
/// `replace_english_letters`. A stem without one is read letter by letter.
fn guess_pronunciation(stem: &str) -> Result<String, NumberTooLarge> {
    if contains_vowel(stem) {
        Ok(replace_english_letters(stem))
    } else {
        letter_pronunciation(stem)
    }
}

/// How a stem that isn't in the lexicon is read, which decides the vowels of its
/// suffixes.
fn guess_stem_pronunciation(
    raw_stem: &str,
    stem: &str,
    kind: &str,
) -> Result<String, NumberTooLarge> {
    if PROPER.contains(&kind) && raw_stem.chars().any(is_digit) {
        return letter_pronunciation(&turkish::lower(raw_stem).replace('.', ""));
    }
    if let Some(last_dot) = raw_stem.rfind('.') {
        if last_dot + 1 < raw_stem.len() {
            let last_part = normalize(&raw_stem[last_dot + 1..]);
            if !last_part.is_empty() && !contains_vowel(&last_part) {
                let prefix = normalize(&raw_stem[..last_dot]).replace('.', "");
                return Ok(prefix + &letter_pronunciation(&last_part)?);
            }
        }
    }
    if kind == "Abbrv" {
        return guess_for_abbreviation(stem);
    }
    guess_pronunciation(stem)
}

/// The secondary part of speech of the item made for a token of this type, or `None`
/// for the types that are analyzed as words.
fn token_kind(kind: TokenType) -> Option<&'static str> {
    Some(match kind {
        TokenType::Email => "Email",
        TokenType::Url => "Url",
        TokenType::HashTag => "HashTag",
        TokenType::Mention => "Mention",
        TokenType::Emoji | TokenType::Emoticon => "Emoticon",
        TokenType::RomanNumeral => "RomanNumeral",
        TokenType::Abbreviation => "Abbrv",
        TokenType::Date => "Date",
        TokenType::Time => "Clock",
        _ => return None,
    })
}

/// The graph state that the stem of a noun with this secondary part of speech starts
/// at, for an item that isn't in the lexicon.
fn root_state(secondary_pos: &str) -> &'static str {
    match secondary_pos {
        "Prop" | "Email" | "Url" | "HashTag" | "Mention" => "nounProper_S",
        "Abbrv" => "nounAbbrv_S",
        "Emoticon" | "RomanNumeral" => "nounNoSuffix_S",
        _ => "noun_S",
    }
}

fn too_large(_: NumberTooLarge) -> Error {
    Error("Number is out of bounds".to_owned())
}

/// Analyzes any word or token. `tokenizer` tells what kind of token a word is.
pub struct WordAnalyzer {
    pub analyzer: Analyzer,
    pub tokenizer: Tokenizer,
    ordinals: HashMap<String, String>,
    numerals: Vec<(Regex, &'static str)>,
    thousands: Regex,
    roman: Regex,
    compound_p3sg: u64,
    runtime: u64,
}

impl WordAnalyzer {
    /// Makes the analyzer. Each line of `ordinals` has a number word and its ordinal,
    /// such as `iki:ikinci`.
    pub fn new(analyzer: Analyzer, tokenizer: Tokenizer, ordinals: &str) -> Result<Self, Error> {
        let compile = |pattern: &str| {
            Regex::new(&format!("^(?:{pattern})$"))
                .or_else(|e| error(format!("A numeral pattern doesn't compile: {e}")))
        };
        let day = r"(?:0?[1-9]|[12]\d|3[01])";
        let month = r"(?:0?[1-9]|1[0-2])";
        let year = r"(?:\d{4}|\d{2})";
        // The pattern of each kind of number. A number can match several. "10.30" is
        // both a real number and a clock time.
        let numerals = vec![
            (compile(r"[+\-]?\d+")?, "Card"),
            (compile(r"[+\-]?\d+\.")?, "Ord"),
            (compile(r"[+\-]?\d+-\d+")?, "Range"),
            (compile(r"[+\-]?\d+/\d+")?, "Ratio"),
            (compile(r"[+\-]?\d+[.,]\d+")?, "Real"),
            (compile(r"[+\-]?%\d+(?:[.,]\d+)?")?, "Percent"),
            (
                compile(
                    r"(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?|(?:[01]\d|2[0-3]|[1-9])\.[0-5]\d",
                )?,
                "Clock",
            ),
            // Each separator has its own alternative, so that both separators of a
            // date are the same. The `regex` crate has no backreferences.
            (
                compile(&format!(r"{day}\.{month}\.{year}|{day}/{month}/{year}"))?,
                "Date",
            ),
        ];
        let ordinals = ordinals
            .lines()
            .filter_map(|line| line.split_once(':'))
            .map(|(number, ordinal)| (number.to_owned(), ordinal.to_owned()))
            .collect();
        Ok(WordAnalyzer {
            compound_p3sg: analyzer.root_attribute("CompoundP3sg"),
            runtime: analyzer.root_attribute("Runtime"),
            analyzer,
            tokenizer,
            ordinals,
            numerals,
            thousands: compile(r"[+-]?\d{1,3}(?:\.\d{3})+")?,
            roman: compile("(?i)(M{0,3})(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})")?,
        })
    }

    /// The analyzer with the zeyrek package's files, which are built into the crate.
    /// With `informal`, it also analyzes informal words.
    #[cfg(feature = "bundled")]
    pub fn bundled(informal: bool) -> Result<Self, Error> {
        WordAnalyzer::new(
            Analyzer::bundled(informal)?,
            Tokenizer::bundled()?,
            crate::bundled::ORDINALS,
        )
    }

    fn analyze_normalized(&self, word: &str) -> Result<Vec<WordAnalysis>, Error> {
        Ok(self
            .analyzer
            .analyze(word)?
            .iter()
            .map(WordAnalysis::of)
            .collect())
    }

    /// The parts of an analysis that the disambiguator's features and rules look at.
    /// Python: `_word` in `zeyrek/disambiguation.py`.
    pub fn features(&self, analysis: &WordAnalysis) -> Word {
        let item = &analysis.item;
        let morphemes = &analysis.morphemes;
        let mut boundaries = analysis.group_boundaries.clone();
        boundaries.push(morphemes.len());
        let mut groups: Vec<String> = boundaries
            .windows(2)
            .map(|pair| {
                morphemes[pair[0]..pair[1]]
                    .iter()
                    .map(|m| m.id.as_str())
                    .collect()
            })
            .collect();
        if let Some(name) = self.analyzer.secondary_pos_name(&item.secondary_pos) {
            groups[0].insert_str(0, name);
        }
        let surface: String = morphemes.iter().map(|m| m.surface.as_str()).collect();
        let proper_noun = item.secondary_pos == "Prop";
        Word {
            lemma_and_groups: format!("{}+{}", item.lemma, groups.join("+")),
            lemma: item.lemma.clone(),
            groups,
            is_verb: item.primary_pos == "Verb",
            ends_sentence: surface == ".",
            item: item.id.clone(),
            proper_noun,
            pos: analysis.pos.clone(),
            morphemes: morphemes.iter().map(|m| m.id.clone()).collect(),
        }
    }

    /// The analysis of the formal word of an analysis with informal morphemes, as
    /// Zemberek's `InformalAnalysisConverter.convert` finds it: the first word that the
    /// analysis's dictionary item makes with the formal morpheme in place of each
    /// informal one. "yapıcam", `yap:Verb+ıca:Fut_Informal+m:A1sg`, is "yapacağım".
    ///
    /// Returns the analysis itself, borrowed, when it has no informal morphemes, and
    /// `None` when the formal morphemes make no word or the item isn't in the lexicon.
    /// Python: `WordGenerator.to_formal`.
    pub fn to_formal<'a>(
        &self,
        analysis: &'a WordAnalysis,
    ) -> Result<Option<Cow<'a, WordAnalysis>>, Error> {
        let formal: Vec<Option<&str>> = analysis
            .morphemes
            .iter()
            .map(|morpheme| formal_morpheme(&morpheme.id))
            .collect();
        if formal.iter().all(Option::is_none) {
            return Ok(Some(Cow::Borrowed(analysis)));
        }
        let item = &analysis.item.id;
        if !self.analyzer.has_item(item) {
            return Ok(None);
        }
        let morphemes: Vec<&str> = analysis
            .morphemes
            .iter()
            .zip(formal)
            .map(|(morpheme, formal)| formal.unwrap_or(&morpheme.id))
            .collect();
        let generated = self.analyzer.generate_from_item(item, &morphemes)?;
        Ok(generated
            .first()
            .map(|formal| Cow::Owned(WordAnalysis::of(formal))))
    }

    /// The analyses of any word or token. Python: `MorphAnalyzer._analyze`.
    pub fn analyze(&self, word: &str) -> Result<Vec<WordAnalysis>, Error> {
        let only_letters = !word.is_empty() && word.chars().all(is_letter_of_word);
        // A word made only of letters is a single token, so it's only tokenized when
        // the lexicon doesn't have it.
        let mut token: Option<(String, TokenType)> = None;
        if !only_letters {
            let tokens = self.tokenizer.tokenize(word, false);
            if tokens.len() == 1 {
                let t = tokens[0];
                token = Some((word[t.start..t.end].to_owned(), t.kind));
            } else if !tokens.is_empty()
                && normalize_word(word).contains('\'')
                && !word.contains(' ')
            {
                token = Some((word.to_owned(), TokenType::WordAlphanumerical));
            } else {
                return Ok(Vec::new());
            }
        }
        let raw = normalize_word(word);
        if raw.is_empty() {
            return Ok(Vec::new());
        }
        // The search keeps the circumflexes, to check them against the stems.
        let normalized = normalize_circumflex(&raw);
        let mut analyses = if raw.contains('\'') && raw.chars().count() > 1 {
            self.analyze_with_apostrophe(&raw, word)?
        } else {
            self.analyze_normalized(&raw)?
        };
        if analyses.is_empty() {
            analyses = self.analyze_ottoman_link(&raw)?;
        }
        let token = match token {
            Some(token) => token,
            None if analyses.is_empty() => {
                let t = self.tokenizer.tokenize(word, false)[0];
                (word[t.start..t.end].to_owned(), t.kind)
            }
            None => (String::new(), TokenType::Unknown),
        };
        if analyses.is_empty() {
            analyses = self.analyze_unknown(&token.0, token.1)?;
            let apostrophe = raw.find('\'');
            if analyses.is_empty() && apostrophe.is_some_and(|i| 0 < i && i + 1 < raw.len()) {
                analyses = self.analyze_ottoman_word(&raw)?;
            }
            return Ok(analyses);
        }
        if normalized.find('\'').is_some_and(|i| i > 0)
            && word.chars().next().is_some_and(char::is_uppercase)
            && self.should_add_proper_nouns(&normalized, &analyses, word)
        {
            for proper in self.analyze_unknown(&token.0, token.1)? {
                if PROPER.contains(&proper.item.secondary_pos.as_str()) {
                    analyses.push(proper);
                }
            }
        }
        Ok(analyses)
    }

    /// The analyses of an Ottoman word such as "Mün'im" or "te'lif" without its
    /// apostrophe, which stands for a letter. The stem has to go on for two letters
    /// after the apostrophe, so "Matt'in" isn't "Matti" with -n, and "Levi's" isn't
    /// "Levis".
    fn analyze_ottoman_word(&self, word: &str) -> Result<Vec<WordAnalysis>, Error> {
        let Some((before, after)) = word.split_once('\'') else {
            return Ok(Vec::new());
        };
        if after.contains('\'') {
            return Ok(Vec::new());
        }
        let without = format!("{before}{after}");
        let mut analyses = self.analyze_normalized(&without)?;
        if analyses.is_empty() {
            analyses = self.analyze_ottoman_link(&without)?;
        }
        let letters = before.chars().count() + 2;
        analyses.retain(|analysis| analysis.stem.chars().count() >= letters);
        Ok(analyses)
    }

    /// The analyses of the noun in an Ottoman compound such as "bakiye-i", without the
    /// izafet after the hyphen.
    fn analyze_ottoman_link(&self, word: &str) -> Result<Vec<WordAnalysis>, Error> {
        let Some((noun, link)) = word.split_once('-') else {
            return Ok(Vec::new());
        };
        let is_link = matches!(link, "ı" | "i" | "u" | "ü" | "ul" | "ül");
        if !is_link || noun.is_empty() || !noun.chars().all(is_word_char) {
            return Ok(Vec::new());
        }
        self.analyze_normalized(noun)
    }

    /// Analyzes a word such as "Hastanesi'ne" without its apostrophes. Keeps the noun
    /// analyses whose stem is the part before the last apostrophe, or that have P3sg.
    /// `typed` is the word before it was lowercased.
    fn analyze_with_apostrophe(&self, word: &str, typed: &str) -> Result<Vec<WordAnalysis>, Error> {
        let Some(index) = word.rfind('\'') else {
            return Ok(Vec::new());
        };
        if index == 0 || index + 1 == word.len() {
            return Ok(Vec::new());
        }
        let stem = apostrophe_stem(&word[..index]);
        let is_stem = |other: &str| {
            if self.analyzer.ignore_diacritics {
                is_without_diacritics(&stem, other)
            } else {
                other == stem
            }
        };
        let mut analyses = self.analyze_normalized(&word.replace('\'', ""))?;
        analyses.retain(|a| {
            a.item.primary_pos == "Noun"
                && (is_stem(&a.stem) || a.morphemes.iter().any(|m| m.id == "P3sg"))
        });
        // The word has its diacritics, so "Eğitim'in" is "eğitim", not "Egitim".
        if self.analyzer.ignore_diacritics
            && has_turkish_letters(typed)
            && analyses.iter().any(|a| is_written_as(a, &stem, false))
        {
            analyses.retain(|a| is_written_as(a, &stem, false));
        }
        Ok(analyses)
    }

    /// Whether a word such as "Irak'ta" also gets a proper noun analysis besides
    /// "ırak" with "-ta". It does when no analysis has a secondary part of speech other
    /// than `Time`, and the part before the apostrophe is the stem of an analysis whose
    /// item isn't `CompoundP3sg`, or when they are all abbreviations that only look like
    /// the word without diacritics. `typed` is the word before it was lowercased.
    fn should_add_proper_nouns(&self, word: &str, analyses: &[WordAnalysis], typed: &str) -> bool {
        let Some(index) = word.rfind('\'') else {
            return false;
        };
        if index == 0 || index + 1 == word.len() {
            return false;
        }
        let stem = apostrophe_stem(&word[..index]);
        // "Sa'dan" can be a name, not only "Şa" without its diacritics.
        if analyses.iter().all(|a| {
            a.item.secondary_pos == "Abbrv" && !is_written_as(a, &stem, has_either_i(typed))
        }) {
            return true;
        }
        let mut has_common_stem = false;
        for analysis in analyses {
            if !matches!(analysis.item.secondary_pos.as_str(), "" | "Time") {
                return false;
            }
            if analysis.stem == stem && analysis.item.attributes & self.compound_p3sg == 0 {
                has_common_stem = true;
            }
        }
        has_common_stem
    }

    /// The analyses of a token that the lexicon doesn't have, with an item made for
    /// it. `kind` is the token's type from the tokenizer. Python:
    /// `UnknownTokenAnalyzer.analyze`.
    pub fn analyze_unknown(&self, text: &str, kind: TokenType) -> Result<Vec<WordAnalysis>, Error> {
        // Curly apostrophes, as in "Ali’nin", count as apostrophes too.
        let word = normalize_apostrophes(text);
        let Some(kind) = token_kind(kind) else {
            if word.contains('?') {
                return Ok(Vec::new());
            }
            if word.chars().any(is_digit) {
                let numerals = self.numeral(&word)?;
                if !numerals.is_empty() {
                    return Ok(numerals);
                }
            }
            let kind = if word.contains('.') { "Abbrv" } else { "Prop" };
            return self.analyze_word(&word, kind);
        };
        match kind {
            "RomanNumeral" => self.roman_numeral(&word),
            "Date" | "Clock" => self.numeral(&word),
            "HashTag" | "Email" | "Url" | "Mention" => self.analyze_word(&word, kind),
            _ => {
                let letters: String = word.chars().filter(|&c| is_letter(c)).collect();
                let item = item(&word, &word, "Noun", kind, &letters);
                self.with_item(item, &word, &word)
            }
        }
    }

    fn analyze_word(&self, word: &str, kind: &str) -> Result<Vec<WordAnalysis>, Error> {
        if word.contains('\'') {
            return self.with_apostrophe(word, kind);
        }
        if PROPER.contains(&kind) {
            // A word without an apostrophe gets no proper noun or abbreviation item.
            return Ok(Vec::new());
        }
        let normalized = normalize(&without_foreign_diacritics(word));
        let pronunciation = guess_pronunciation(&normalized.replace('.', "")).map_err(too_large)?;
        if !contains_vowel(&pronunciation) {
            return Ok(Vec::new());
        }
        let item = item(&normalized, &normalized, "Noun", kind, &pronunciation);
        self.with_item(item, &normalized, &normalized)
    }

    fn with_apostrophe(&self, word: &str, kind: &str) -> Result<Vec<WordAnalysis>, Error> {
        let Some(index) = word.rfind('\'') else {
            return Ok(Vec::new());
        };
        if index == 0 || index + 1 == word.len() {
            return Ok(Vec::new());
        }
        let (stem, ending) = (&word[..index], &word[index + 1..]);
        let clean_stem = stem.replace('\'', "");
        let proper = PROPER.contains(&kind);
        let stem_normalized = if proper && clean_stem.chars().any(is_digit) {
            normalize_circumflex(&turkish::lower(&clean_stem))
        } else {
            normalize(&clean_stem)
        }
        .replace('.', "");
        let pronunciation =
            guess_stem_pronunciation(&clean_stem, &stem_normalized, kind).map_err(too_large)?;
        if !contains_vowel(&pronunciation) {
            return Ok(Vec::new());
        }
        let lemma = if proper {
            capitalize(stem)
        } else {
            stem.to_owned()
        };
        let item = item(&lemma, &stem_normalized, "Noun", kind, &pronunciation);
        let word = stem_normalized.clone() + &normalize(ending);
        self.with_item(item, &stem_normalized, &word)
    }

    /// The analyses of `word` whose stem is `stem`: those of the lexicon's items, and
    /// those of `item` when the lexicon doesn't have it.
    fn with_item(
        &self,
        mut item: Item,
        stem: &str,
        word: &str,
    ) -> Result<Vec<WordAnalysis>, Error> {
        let mut analyses: Vec<WordAnalysis> = self
            .analyze_normalized(word)?
            .into_iter()
            .filter(|a| a.stem == stem)
            .collect();
        if !self.analyzer.has_item(&item.id) {
            item.attributes = self.runtime;
            let state = root_state(&item.secondary_pos);
            let temporary = Arc::new(self.analyzer.temporary_stem(item, stem, state)?);
            analyses.extend(
                self.analyzer
                    .analyze_with_stem(temporary, word)?
                    .iter()
                    .map(WordAnalysis::of),
            );
        }
        Ok(analyses)
    }

    /// The numeral analyses of a number word followed by `ending`.
    fn numeral_lemma(&self, lemma: &str, ending: &str) -> Result<Vec<WordAnalysis>, Error> {
        let lemma = if lemma == "dört" && ending.chars().next().is_some_and(is_vowel) {
            "dörd"
        } else {
            lemma
        };
        Ok(self
            .analyze_normalized(&format!("{lemma}{ending}"))?
            .into_iter()
            .filter(|a| a.item.primary_pos == "Num")
            .collect())
    }

    /// The analyses of a number, date or clock time, for each kind of number it
    /// matches. Each is analyzed as the last word of the number read aloud.
    fn numeral(&self, text: &str) -> Result<Vec<WordAnalysis>, Error> {
        let text = turkish::lower(text);
        let (stem, ending) = split_numeral(&text);
        let (kinds, lemma): (Vec<&str>, String) = if self.thousands.is_match(stem) {
            let digits = stem.trim_start_matches(['+', '-']).replace('.', "");
            (vec!["Card"], numeral_ending(&digits).to_owned())
        } else {
            let kinds = self
                .numerals
                .iter()
                .filter(|(pattern, _)| pattern.is_match(stem))
                .map(|&(_, kind)| kind)
                .collect();
            let lemma = match stem.strip_suffix('.') {
                Some(number) => self
                    .ordinals
                    .get(numeral_ending(number))
                    .cloned()
                    .unwrap_or_default(),
                None => numeral_ending(stem).to_owned(),
            };
            (kinds, lemma)
        };
        if kinds.is_empty() || lemma.is_empty() {
            return Ok(Vec::new());
        }
        let ending = normalize(ending);
        let mut results = Vec::new();
        for kind in kinds {
            let mut reading: &str = &lemma;
            let length = stem.chars().count();
            if kind == "Clock" && stem.ends_with("00") && (4..=5).contains(&length) {
                // "10.00" is read "on", not "sıfır".
                reading = numeral_ending(&stem[..stem.len() - 3]);
            }
            let mut item = item(stem, stem, "Num", kind, &format!("{text}{reading}"));
            item.attributes = self.runtime;
            for analysis in self.numeral_lemma(reading, &ending)? {
                results.push(analysis.copy_for(&item, stem));
            }
        }
        Ok(results)
    }

    /// The value of a Roman numeral, or `None` if the text isn't one.
    fn roman_to_decimal(&self, numeral: &str) -> Option<u32> {
        if numeral.is_empty() || !self.roman.is_match(numeral) {
            return None;
        }
        let (mut result, mut previous) = (0i64, 0i64);
        for c in numeral.chars().rev() {
            let value = match c.to_ascii_uppercase() {
                'I' => 1,
                'V' => 5,
                'X' => 10,
                'L' => 50,
                'C' => 100,
                'D' => 500,
                'M' => 1000,
                _ => return None,
            };
            result += if value < previous { -value } else { value };
            previous = value;
        }
        u32::try_from(result).ok()
    }

    /// The analyses of a Roman numeral, as the last word of its value read aloud. A
    /// dot after the numeral makes it an ordinal.
    fn roman_numeral(&self, text: &str) -> Result<Vec<WordAnalysis>, Error> {
        let (stem, ending) = text.split_once('\'').unwrap_or((text, ""));
        let Some(decimal) = self.roman_to_decimal(stem.strip_suffix('.').unwrap_or(stem)) else {
            return Ok(Vec::new());
        };
        let mut lemma = numeral_ending(&decimal.to_string()).to_owned();
        if stem.ends_with('.') {
            lemma = self.ordinals.get(&lemma).cloned().unwrap_or_default();
        }
        if lemma.is_empty() {
            return Ok(Vec::new());
        }
        let mut item = item(stem, stem, "Num", "RomanNumeral", &format!("{text}{lemma}"));
        item.attributes = self.runtime;
        Ok(self
            .numeral_lemma(&lemma, &normalize(ending))?
            .into_iter()
            .map(|analysis| analysis.copy_for(&item, stem))
            .collect())
    }
}

/// Whether a character is one of the letters in `LETTERS`. A word made only of these
/// is a single token.
fn is_letter_of_word(c: char) -> bool {
    c.is_ascii_alphabetic() || LETTERS[6..].contains(c)
}

#[cfg(all(test, feature = "bundled"))]
mod tests {
    use super::*;

    fn analyses(word: &str) -> Vec<(String, String, String)> {
        let analyzer = WordAnalyzer::bundled(false).unwrap();
        analyzer
            .analyze(word)
            .unwrap()
            .into_iter()
            .map(|a| (a.item.id, a.stem, a.suffix))
            .collect()
    }

    fn ids(word: &str) -> Vec<String> {
        analyses(word).into_iter().map(|(id, _, _)| id).collect()
    }

    #[test]
    fn tokens_the_lexicon_doesnt_have_get_items_of_their_own() {
        assert_eq!(ids("TBMM'de"), ["Tbmm_Noun_Abbrv"]);
        assert_eq!(ids("10.30'da"), ["10.30_Num_Real", "10.30_Num_Clock"]);
        assert_eq!(ids("25.12.2020'de"), ["25.12.2020_Num_Date"]);
        assert_eq!(ids("google.com'da"), ["google.com_Noun_Url"]);
        assert_eq!(ids(":)"), [":)_Noun_Emoticon"]);
        assert_eq!(
            analyses("1.000'den"),
            [("1.000_Num_Card".into(), "1.000".into(), "den".into())]
        );
    }

    #[test]
    fn a_common_word_with_an_apostrophe_is_a_proper_noun_too() {
        assert_eq!(ids("Irak'ta"), ["ırak_Noun", "Irak_Noun_Prop"]);
    }

    #[test]
    fn informal_analyses_convert_to_formal_words() {
        let analyzer = WordAnalyzer::bundled(true).unwrap();
        let formal = |word: &str| -> Vec<Option<String>> {
            let analyses = analyzer.analyze(word).unwrap();
            analyses
                .iter()
                .map(|analysis| match analyzer.to_formal(analysis).unwrap() {
                    Some(Cow::Borrowed(_)) => Some("unchanged".to_owned()),
                    Some(Cow::Owned(formal)) => Some(formal.stem + &formal.suffix),
                    None => None,
                })
                .collect()
        };
        assert_eq!(formal("yapıcam"), [Some("yapacağım".into())]);
        assert_eq!(
            formal("gidicem"),
            [Some("gideceğim".into()), Some("unchanged".into())]
        );
        // The participle "-iceğ" made a verb has no formal word, and neither has an
        // item that isn't in the lexicon.
        assert_eq!(formal("gidiceğim")[3], None);
        assert_eq!(formal("Zorbex'leşiyom"), [None]);
    }

    #[test]
    fn a_number_too_large_to_read_has_no_analyses() {
        let analyzer = WordAnalyzer::bundled(false).unwrap();
        let word = "1.000.000.000.000.000.000'de";
        assert!(analyzer.analyze(word).unwrap().is_empty());
    }
}
