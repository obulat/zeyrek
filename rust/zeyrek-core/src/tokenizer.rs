//! Splits Turkish text into tokens and sentences.
//!
//! [`Tokenizer::new`] builds a tokenizer from an abbreviation list and a sentence
//! boundary model, and [`Tokenizer::bundled`] builds it from the copies in the crate.
//! [`Tokenizer::tokenize`] returns the [`Token`]s of a text, each with its
//! [`TokenType`] and its byte offsets. [`Tokenizer::sentence_spans`] returns the byte
//! offsets of each sentence.
//!
//! Tokens come from lexer rules that are tried in order. At each position the longest
//! match wins. When two rules match the same length, the earlier rule wins. Sentences
//! are found one line at a time. At each character of `BOUNDARY_CHARS`,
//! `Boundary::is_not_boundary` first rules out positions such as the dots in
//! abbreviations, numbers and web addresses. Then Zemberek's trained model decides
//! whether a sentence ends there.
//!
//! Ported from Zemberek's `TurkishTokenizer` and `TurkishSentenceExtractor`. Python:
//! `zeyrek/tokenization.py`.
//!
//! The rules and their patterns follow Zemberek's lexer grammar,
//! [`TurkishLexer.g4`](https://github.com/ahmetaa/zemberek-nlp/blob/v0.21.0/tokenization/src/main/resources/tokenization/TurkishLexer.g4).
//! The patterns have no lookaround or backreferences, and both the `regex` crate and
//! Python's `re` take the first alternative that matches. So a pattern matches the same
//! text in both. Python counts offsets in characters, and the binding converts the byte
//! offsets.

use std::collections::{HashMap, HashSet};
use std::sync::{Arc, Mutex, PoisonError};

use regex::Regex;
use rustc_hash::FxHashMap;

use crate::binary::Reader;
use crate::data::{Error, error};
use crate::turkish::{
    LOWER_VOWELS, UPPER_VOWELS, contains_vowel, is_digit, is_python_space, is_vowel,
    lower as turkish_lower,
};

/// The kind of a token. Each kind is named after a rule of Zemberek's lexer grammar.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TokenType {
    SpaceTab,
    NewLine,
    Time,
    Date,
    PercentNumeral,
    Number,
    Url,
    Email,
    HashTag,
    Mention,
    MetaTag,
    Emoji,
    Emoticon,
    RomanNumeral,
    AbbreviationWithDots,
    Abbreviation,
    Word,
    WordAlphanumerical,
    WordWithSymbol,
    Punctuation,
    UnknownWord,
    Unknown,
}

impl TokenType {
    /// The name of the kind, such as "URL" for `TokenType::Url`. Python's `TokenType`
    /// has the same names.
    pub fn name(self) -> &'static str {
        match self {
            TokenType::SpaceTab => "SpaceTab",
            TokenType::NewLine => "NewLine",
            TokenType::Time => "Time",
            TokenType::Date => "Date",
            TokenType::PercentNumeral => "PercentNumeral",
            TokenType::Number => "Number",
            TokenType::Url => "URL",
            TokenType::Email => "Email",
            TokenType::HashTag => "HashTag",
            TokenType::Mention => "Mention",
            TokenType::MetaTag => "MetaTag",
            TokenType::Emoji => "Emoji",
            TokenType::Emoticon => "Emoticon",
            TokenType::RomanNumeral => "RomanNumeral",
            TokenType::AbbreviationWithDots => "AbbreviationWithDots",
            TokenType::Abbreviation => "Abbreviation",
            TokenType::Word => "Word",
            TokenType::WordAlphanumerical => "WordAlphanumerical",
            TokenType::WordWithSymbol => "WordWithSymbol",
            TokenType::Punctuation => "Punctuation",
            TokenType::UnknownWord => "UnknownWord",
            TokenType::Unknown => "Unknown",
        }
    }
}

/// A token of a text. Its text is `text[start..end]`, with `start` and `end` in bytes.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Token {
    pub kind: TokenType,
    pub start: usize,
    pub end: usize,
}

const LETTERS: &str = "a-zA-ZçğıöşüâîûÇĞİÖŞÜÂÎÛ";
const CAPITALS: &str = "A-ZÇĞİÖŞÜÂÎÛ";
const APOSTROPHE: &str = "'’";
/// The Extended_Pictographic characters that Zemberek's lexer matches as emoji.
const PICTOGRAPHIC: &str = concat!(
    "\u{203c}\u{2049}\u{2139}\u{2194}-\u{2199}\u{21a9}\u{21aa}\u{231a}\u{231b}\u{2328}",
    "\u{2388}\u{23cf}\u{23e9}-\u{23f3}\u{23f8}-\u{23fa}\u{24c2}\u{25aa}\u{25ab}\u{25b6}",
    "\u{25c0}\u{25fb}-\u{25fe}\u{2600}-\u{2605}\u{2607}-\u{2612}\u{2614}-\u{2685}",
    "\u{2690}-\u{2705}\u{2708}-\u{2712}\u{2714}\u{2716}\u{271d}\u{2721}\u{2728}\u{2733}",
    "\u{2734}\u{2744}\u{2747}\u{274c}\u{274e}\u{2753}-\u{2755}\u{2757}\u{2763}-\u{2767}",
    "\u{2795}-\u{2797}\u{27a1}\u{27b0}\u{27bf}\u{2934}\u{2935}\u{2b05}-\u{2b07}\u{2b1b}",
    "\u{2b1c}\u{2b50}\u{2b55}\u{3030}\u{303d}\u{3297}\u{3299}",
    "\u{1f000}-\u{1f0ff}\u{1f10d}-\u{1f10f}\u{1f12f}\u{1f16c}-\u{1f171}",
    "\u{1f17e}\u{1f17f}\u{1f18e}\u{1f191}-\u{1f19a}\u{1f1ad}-\u{1f1e5}",
    "\u{1f201}-\u{1f20f}\u{1f21a}\u{1f22f}\u{1f232}-\u{1f23a}",
    "\u{1f23c}-\u{1f23f}\u{1f249}-\u{1f3fa}\u{1f400}-\u{1f53d}",
    "\u{1f546}-\u{1f64f}\u{1f680}-\u{1f6ff}\u{1f774}-\u{1f77f}",
    "\u{1f7d5}-\u{1f7ff}\u{1f80c}-\u{1f80f}\u{1f848}-\u{1f84f}",
    "\u{1f85a}-\u{1f85f}\u{1f888}-\u{1f88f}\u{1f8ae}-\u{1f8ff}",
    "\u{1f90c}-\u{1f93a}\u{1f93c}-\u{1f945}\u{1f947}-\u{1faff}",
    "\u{1fc00}-\u{1fffd}",
);
const PUNCTUATION_CHARS: &str = "<>‘…=.,!?%$&*+@:;®™©℠|~`°±×÷§–—₺€£¥";
const HOUR: &str = "(?:[01][0-9]|2[0-3])";
const MINUTE: &str = "[0-5][0-9]";
const YEAR: &str = "(?:1[7-9][0-9][0-9]|20[0-9][0-9]|[0-9][0-9])";
const EMOTICONS: [&str; 27] = [
    ":)",
    ":-)",
    ":-]",
    ":D",
    ":-D",
    "8-)",
    ";)",
    ";‑)",
    ":(",
    ":-(",
    ":'(",
    ":')",
    ":P",
    ":p",
    ":|",
    "=|",
    "=)",
    "=(",
    ":‑/",
    ":/",
    ":^)",
    "¯\\_(ツ)_/¯",
    "O_o",
    "o_O",
    "O_O",
    "\\o/",
    "<3",
];
const BOUNDARY_CHARS: &str = ".!?…";
const WEB_WORDS: [&str; 10] = [
    "http:", ".html", "www", ".tr", ".edu", ".com", ".net", ".gov", ".org", "@",
];
/// Escapes the characters that are special in a character class.
fn class_escape(chars: &str) -> String {
    let mut escaped = String::new();
    for c in chars.chars() {
        if matches!(c, '\\' | '[' | ']' | '^' | '-' | '&' | '~') {
            escaped.push('\\');
        }
        escaped.push(c);
    }
    escaped
}

/// The rules of the lexer, in the order of Zemberek's grammar. Each rule has its token
/// type, a character class that its tokens start with, and its patterns. The longest
/// match of the patterns wins.
fn rules() -> Vec<(TokenType, String, Vec<String>)> {
    let alnum = format!("0-9{LETTERS}");
    let suffix = format!("(?:[{APOSTROPHE}][{LETTERS}]+)");
    let url_char = format!("[{alnum}\\-_/?&+;=\\[\\]%#~:]");
    let url_fragment = format!("(?:{url_char}(?:{url_char}|\\.)*{url_char}|{url_char})");
    let email_part = format!("[{alnum}_]+");
    let emoji_base =
        format!("[{PICTOGRAPHIC}\u{1f3fb}-\u{1f3ff}][\u{fe0e}\u{fe0f}\u{1f3fb}-\u{1f3ff}]*");
    let punctuation = class_escape(PUNCTUATION_CHARS);
    let numbers: Vec<String> = vec![
        format!("[+\\-]?[0-9]+[.,][0-9]+(?:[Ee][+\\-]?[0-9]+)?{suffix}?"),
        format!("[+\\-]?[0-9]+[Ee][+\\-]?[0-9]+{suffix}?"),
        format!("[+\\-]?[0-9]+{suffix}?"),
        format!("[+\\-]?[0-9]+/[0-9]+{suffix}?"),
        format!("(?:[0-9]+\\.)+[0-9]+{suffix}?"),
        format!("(?:[0-9]+,)+[0-9]+{suffix}?"),
        format!("[0-9]+\\.?{suffix}?"),
    ];
    let not_unknown = format!(
        " \\t\\u00a0\\n\\r{punctuation}\\\\\\-()/\\[\\]{{}}\\^{APOSTROPHE}\"”“»«{PICTOGRAPHIC}\
         ☀☘☝☹☺♥♻✌✔❣❤➡"
    );
    let emoticon_starts: String = EMOTICONS
        .iter()
        .filter_map(|emoticon| emoticon.chars().next())
        .collect();
    vec![
        (
            TokenType::SpaceTab,
            "[ \\t\\u00a0]".into(),
            vec!["[ \\t\\u00a0]+".into()],
        ),
        (
            TokenType::NewLine,
            "[\\n\\r]".into(),
            vec!["[\\n\\r]".into()],
        ),
        (
            TokenType::Time,
            "[0-2]".into(),
            vec![format!("{HOUR}[:.]{MINUTE}(?:[:.]{MINUTE})?{suffix}?")],
        ),
        (
            TokenType::Date,
            "[0-9]".into(),
            vec![
                format!("[0-3]?[0-9]\\.[0-1]?[0-9]\\.{YEAR}{suffix}?"),
                format!("[0-3]?[0-9]/[0-1]?[0-9]/{YEAR}{suffix}?"),
            ],
        ),
        (
            TokenType::PercentNumeral,
            "%".into(),
            numbers.iter().map(|number| format!("%{number}")).collect(),
        ),
        (TokenType::Number, "[+\\-0-9]".into(), numbers.clone()),
        (
            TokenType::Url,
            "[0-9a-zA-Z_]".into(),
            vec![
                format!("https?://{url_fragment}{suffix}?"),
                format!("(?:https?://)?www\\.{url_fragment}{suffix}?"),
                format!(
                    "[0-9a-zA-Z_]+\\.(?:com|org|edu|gov|net|info)(?:\\.tr)?\
                     (?:/{url_fragment})?{suffix}?"
                ),
            ],
        ),
        (
            TokenType::Email,
            format!("[{alnum}_]"),
            vec![format!(
                "{email_part}(?:[.\\-+]{email_part})*@{email_part}\
                 (?:-{email_part})*(?:\\.{email_part}(?:-{email_part})*)+{suffix}?"
            )],
        ),
        (
            TokenType::HashTag,
            "#".into(),
            vec![format!("#[{alnum}_]+{suffix}?")],
        ),
        (
            TokenType::Mention,
            "@".into(),
            vec![format!("@[{alnum}_]+{suffix}?")],
        ),
        (
            TokenType::MetaTag,
            "<".into(),
            vec![format!("<[{alnum}_]+>")],
        ),
        (
            TokenType::Emoji,
            format!("[\u{1f1e6}-\u{1f1ff}{PICTOGRAPHIC}\u{1f3fb}-\u{1f3ff}]"),
            vec![
                "[\u{1f1e6}-\u{1f1ff}][\u{1f1e6}-\u{1f1ff}]".into(),
                format!("{emoji_base}(?:\u{200d}{emoji_base})*"),
            ],
        ),
        (
            TokenType::Emoticon,
            format!("[{}]", class_escape(&emoticon_starts)),
            EMOTICONS.iter().map(|e| regex::escape(e)).collect(),
        ),
        (
            TokenType::RomanNumeral,
            "[IVX]".into(),
            vec![format!("[IVX]+\\.?{suffix}?")],
        ),
        (
            TokenType::AbbreviationWithDots,
            format!("[{CAPITALS}]"),
            vec![format!("(?:[{CAPITALS}]\\.)+[{CAPITALS}]?{suffix}?")],
        ),
        (
            TokenType::Word,
            format!("[{LETTERS}]"),
            vec![format!("[{LETTERS}]+")],
        ),
        (
            TokenType::WordAlphanumerical,
            format!("[{alnum}]"),
            vec![format!("[{alnum}]+")],
        ),
        (
            TokenType::WordWithSymbol,
            format!("[{alnum}]"),
            vec![
                format!("[{alnum}]+(?:-[{alnum}]+)+{suffix}?"),
                format!("[{alnum}]+{suffix}+"),
            ],
        ),
        (
            TokenType::Punctuation,
            format!("[{APOSTROPHE}\"”“»«{punctuation}\\\\\\-/()\\[\\]{{}}\\^]"),
            vec![
                format!("[{APOSTROPHE}\"”“»«]"),
                "\\.\\.\\.".into(),
                "\\(!\\)".into(),
                "\\(\\?\\)".into(),
                format!("[{punctuation}\\\\\\-/()\\[\\]{{}}\\^]"),
            ],
        ),
        (
            TokenType::UnknownWord,
            format!("[^{not_unknown}]"),
            vec![format!(
                "[^{not_unknown}]+(?:[{APOSTROPHE}][^{not_unknown}]+)*"
            )],
        ),
        (TokenType::Unknown, ".".into(), vec![".".into()]),
    ]
}

/// Splits text into tokens and sentences. It has the abbreviation list and the weights
/// of the sentence boundary model.
pub struct Tokenizer {
    /// The patterns of every rule, in order, with the type of their tokens.
    patterns: Vec<(TokenType, Regex)>,
    /// For each rule, the character class its tokens start with, and the indexes of its
    /// patterns in `patterns`.
    starts: Vec<(Regex, std::ops::Range<usize>)>,
    /// The indexes of the patterns whose tokens can start with a character, cached by
    /// character.
    patterns_at: Mutex<FxHashMap<char, Arc<[usize]>>>,
    /// What an e-mail address can have before its "@".
    local_part: Regex,
    /// The abbreviations a word and a dot after it make, such as "Prof.".
    lexer_abbreviations: HashSet<String>,
    /// Words after which a dot doesn't end a sentence, such as "Prof".
    segmenter_abbreviations: HashSet<String>,
    weights: HashMap<String, f32>,
    /// The length of the longest feature in `weights`, in characters.
    longest_feature: usize,
}

fn compile(pattern: &str) -> Result<Regex, Error> {
    Regex::new(&format!("^(?s:{pattern})"))
        .or_else(|e| error(format!("A tokenizer pattern doesn't compile: {e}")))
}

impl Tokenizer {
    /// Builds a tokenizer from an abbreviation list, one abbreviation per line, and the
    /// bytes of a sentence boundary model. Returns an error if the model ends too soon
    /// or has a string that isn't modified UTF-8, or if a pattern doesn't compile.
    pub fn new(abbreviations: &str, model: &[u8]) -> Result<Tokenizer, Error> {
        let weights = boundary_weights(model)?;
        let longest_feature = weights
            .keys()
            .map(|key| key.chars().count())
            .max()
            .unwrap_or(0);
        let mut patterns = Vec::new();
        let mut starts = Vec::new();
        for (kind, start, rule_patterns) in rules() {
            let first = patterns.len();
            for pattern in rule_patterns {
                patterns.push((kind, compile(&pattern)?));
            }
            starts.push((compile(&format!("{start}$"))?, first..patterns.len()));
        }
        Ok(Tokenizer {
            patterns,
            starts,
            patterns_at: Mutex::default(),
            local_part: compile(&format!("[0-9{LETTERS}_.+\\-]*"))?,
            lexer_abbreviations: lexer_abbreviations(abbreviations),
            segmenter_abbreviations: segmenter_abbreviations(abbreviations),
            weights,
            longest_feature,
        })
    }

    /// Builds the tokenizer from the abbreviation list and the sentence boundary model
    /// that are built into the crate.
    #[cfg(feature = "bundled")]
    pub fn bundled() -> Result<Tokenizer, Error> {
        Tokenizer::new(
            crate::bundled::ABBREVIATIONS,
            crate::bundled::SENTENCE_BOUNDARY_MODEL,
        )
    }

    /// The indexes of the patterns of the rules whose tokens can start with `c`.
    fn patterns_at(&self, c: char) -> Arc<[usize]> {
        let mut cache = self
            .patterns_at
            .lock()
            .unwrap_or_else(PoisonError::into_inner);
        cache
            .entry(c)
            .or_insert_with(|| {
                let mut buffer = [0; 4];
                let text = c.encode_utf8(&mut buffer);
                self.starts
                    .iter()
                    .filter(|(start, _)| start.is_match(text))
                    .flat_map(|(_, patterns)| patterns.clone())
                    .collect()
            })
            .clone()
    }

    fn lex(&self, text: &str) -> Vec<Token> {
        let mut tokens = Vec::new();
        let mut position = 0;
        let mut local_part_end = 0;
        while let Some(c) = text[position..].chars().next() {
            // An e-mail address can start only in a run of the characters of a local
            // part that ends at an "@". Finding where the run ends once, rather than
            // letting the pattern scan to it from each letter, keeps lexing "a.a.a.…"
            // linear.
            if position >= local_part_end {
                local_part_end = position
                    + self
                        .local_part
                        .find(&text[position..])
                        .map_or(0, |found| found.end());
            }
            let can_be_email = text[local_part_end..].starts_with('@');
            let (mut kind, mut end) = (TokenType::Unknown, position + c.len_utf8());
            for &i in self.patterns_at(c).iter() {
                let (pattern_kind, pattern) = &self.patterns[i];
                if *pattern_kind == TokenType::Email && !can_be_email {
                    continue;
                }
                let Some(found) = pattern.find(&text[position..]) else {
                    continue;
                };
                let found_end = position + found.end();
                if found_end > end {
                    (kind, end) = (*pattern_kind, found_end);
                } else if found_end == end && kind == TokenType::Unknown {
                    kind = *pattern_kind;
                }
            }
            tokens.push(Token {
                kind,
                start: position,
                end,
            });
            position = end;
        }
        tokens
    }

    /// Returns the tokens of `text`. Spaces and line breaks are left out unless
    /// `keep_spaces` is true. A word and the dot after it are one `Abbreviation` token
    /// when together they are a known abbreviation, such as "Prof.".
    pub fn tokenize(&self, text: &str, keep_spaces: bool) -> Vec<Token> {
        let tokens = self.lex(text);
        let mut result = Vec::with_capacity(tokens.len());
        let mut i = 0;
        while i < tokens.len() {
            let mut token = tokens[i];
            if let Some(following) = tokens.get(i + 1) {
                if token.kind == TokenType::Word
                    && &text[following.start..following.end] == "."
                    && self
                        .lexer_abbreviations
                        .contains(&text[token.start..following.end])
                {
                    token = Token {
                        kind: TokenType::Abbreviation,
                        start: token.start,
                        end: following.end,
                    };
                    i += 1;
                }
            }
            i += 1;
            if keep_spaces || !matches!(token.kind, TokenType::SpaceTab | TokenType::NewLine) {
                result.push(token);
            }
        }
        result
    }

    /// Returns the byte offsets where each sentence of `text` starts and ends, without
    /// the whitespace and control characters around it. A sentence never spans two
    /// lines. Within a line, the model decides at each sentence-ending punctuation mark
    /// whether a sentence ends there.
    pub fn sentence_spans(&self, text: &str) -> Vec<(usize, usize)> {
        let mut spans = Vec::new();
        for (offset, paragraph) in paragraphs(text) {
            let chars: Vec<char> = paragraph.chars().collect();
            // The byte offset of each character in the paragraph, then the paragraph's
            // length.
            let mut bytes: Vec<usize> = paragraph.char_indices().map(|(i, _)| i).collect();
            bytes.push(paragraph.len());
            for (start, end) in self.paragraph_spans(&chars) {
                let sentence = &chars[start..end];
                let Some(first) = sentence.iter().position(|&c| !is_java_trimmed(c)) else {
                    continue;
                };
                let last = sentence
                    .iter()
                    .rposition(|&c| !is_java_trimmed(c))
                    .expect("a character");
                spans.push((
                    offset + bytes[start + first],
                    offset + bytes[start + last + 1],
                ));
            }
        }
        spans
    }

    /// The start and end of each sentence of a paragraph, in characters. Python:
    /// `_sentence_spans`.
    fn paragraph_spans(&self, paragraph: &[char]) -> Vec<(usize, usize)> {
        let mut spans = Vec::new();
        let mut begin = 0;
        let mut chunk: Option<Chunk> = None;
        let mut previous_dot = None;
        for (j, &c) in paragraph.iter().enumerate() {
            if !BOUNDARY_CHARS.contains(c) {
                continue;
            }
            if chunk.as_ref().is_none_or(|chunk| j >= chunk.end) {
                chunk = Some(Chunk::new(paragraph, j, &self.segmenter_abbreviations));
            }
            let chunk = chunk.as_ref().expect("a chunk");
            let boundary = Boundary::new(paragraph, chunk, j, previous_dot);
            if c == '.' {
                previous_dot = Some(j);
            }
            if boundary.is_not_boundary(&self.segmenter_abbreviations) {
                continue;
            }
            if self.score(&boundary.features(self.longest_feature)) > 0.0 {
                if j + 1 > begin {
                    spans.push((begin, j + 1));
                }
                begin = j + 1;
            }
        }
        if begin < paragraph.len() {
            spans.push((begin, paragraph.len()));
        }
        spans
    }

    /// The sum of the weights of the features, with Neumaier's compensated summation.
    fn score(&self, features: &[String]) -> f64 {
        // Python's `sum` adds floats this way since Python 3.12. A plain sum can round
        // differently and put a score near 0 on the other side.
        let (mut sum, mut compensation) = (0.0f64, 0.0f64);
        for feature in features {
            let x = f64::from(self.weights.get(feature).copied().unwrap_or(0.0));
            let t = sum + x;
            if sum.abs() >= x.abs() {
                compensation += (sum - t) + x;
            } else {
                compensation += (x - t) + sum;
            }
            sum = t;
        }
        if compensation != 0.0 && compensation.is_finite() {
            sum += compensation;
        }
        sum
    }
}

/// The lines of a text that aren't empty, with the byte offset each one starts at.
fn paragraphs(text: &str) -> impl Iterator<Item = (usize, &str)> {
    let mut offset = 0;
    text.split(['\n', '\r']).filter_map(move |line| {
        let start = offset;
        offset += line.len() + 1;
        (!line.is_empty()).then_some((start, line))
    })
}

/// Whether Java's `String.trim` strips `c`.
fn is_java_trimmed(c: char) -> bool {
    c <= ' '
}

/// Whether `c` is whitespace, not counting no-break spaces. This is Java's
/// `Character.isWhitespace`, which the model's features were computed with.
fn is_space(c: char) -> bool {
    is_python_space(c) && !matches!(c, '\u{a0}' | '\u{2007}' | '\u{202f}')
}

fn meta_char(c: char) -> char {
    if c.is_uppercase() {
        if UPPER_VOWELS.contains(c) { 'V' } else { 'C' }
    } else if c.is_lowercase() {
        if LOWER_VOWELS.contains(c) { 'v' } else { 'c' }
    } else if is_digit(c) {
        'd'
    } else if is_space(c) {
        ' '
    } else if BOUNDARY_CHARS.contains(c) {
        c
    } else {
        '-'
    }
}

fn meta_chars(text: &[char]) -> String {
    text.iter().map(|&c| meta_char(c)).collect()
}

fn text(chars: &[char]) -> String {
    chars.iter().collect()
}

/// The feature `name` of the shape of `chars`, or `None` if it's longer than
/// `longest`, the longest feature of the model. Such a feature has no weight, and
/// leaving it out keeps a long chunk from being copied at each of its boundaries.
fn shape_feature(name: &str, chars: &[char], longest: usize) -> Option<String> {
    (name.len() + 1 + chars.len() <= longest).then(|| format!("{name}:{}", meta_chars(chars)))
}

/// The text of a paragraph between two spaces, with what the possible sentence
/// boundaries in it share. Working it out once, rather than at each boundary, keeps a
/// chunk such as "!!!…" linear. Python: `_Chunk`.
struct Chunk {
    start: usize,
    end: usize,
    is_abbreviation: bool,
    has_web_word: bool,
    /// The first vowel or digit, or `end` if there is none.
    first_vowel_or_digit: usize,
    last_vowel: Option<usize>,
    /// Whether the chunk is all uppercase, or all digits, without the boundary: the
    /// boundary character is neither, so it must be the only character that isn't.
    is_upper: bool,
    is_digits: bool,
    next_word_first: Option<char>,
}

impl Chunk {
    /// The chunk around `text[pointer]`.
    fn new(text: &[char], pointer: usize, abbreviations: &HashSet<String>) -> Chunk {
        let start = text[..pointer]
            .iter()
            .rposition(|&c| c == ' ')
            .map_or(0, |i| i + 1);
        let end = text[pointer..]
            .iter()
            .position(|&c| c == ' ')
            .map_or(text.len(), |i| pointer + i);
        let chars = &text[start..end];
        let word = self::text(chars);
        let all_but_one = |test: fn(char) -> bool| {
            chars.len() > 1 && chars.iter().filter(|&&c| !test(c)).count() == 1
        };
        Chunk {
            start,
            end,
            is_abbreviation: abbreviations.contains(&word),
            has_web_word: WEB_WORDS.iter().any(|web| word.contains(web)),
            first_vowel_or_digit: chars
                .iter()
                .position(|&c| LOWER_VOWELS.contains(c) || is_digit(c))
                .map_or(end, |i| start + i),
            last_vowel: chars
                .iter()
                .rposition(|&c| LOWER_VOWELS.contains(c))
                .map(|i| start + i),
            is_upper: all_but_one(char::is_uppercase),
            is_digits: all_but_one(is_digit),
            next_word_first: text.get(end + 1).copied().filter(|&c| c != ' '),
        }
    }
}

/// The text around a possible sentence boundary at `text[pointer]`, in `chunk`, with
/// the last dot before it at `previous_dot`. A position before the start or after the
/// end of the text is written as "_". Python: `_Boundary`.
struct Boundary<'a> {
    text: &'a [char],
    chunk: &'a Chunk,
    pointer: usize,
    previous_dot: Option<usize>,
    c: char,
    previous: String,
    next: String,
    previous_two: String,
    next_two: String,
}

impl<'a> Boundary<'a> {
    fn new(
        text: &'a [char],
        chunk: &'a Chunk,
        pointer: usize,
        previous_dot: Option<usize>,
    ) -> Boundary<'a> {
        let n = text.len();
        let previous = if pointer > 0 {
            text[pointer - 1].to_string()
        } else {
            "_".to_owned()
        };
        let next = if pointer + 1 < n {
            text[pointer + 1].to_string()
        } else {
            "_".to_owned()
        };
        let previous_two = if pointer >= 2 {
            self::text(&text[pointer - 2..pointer])
        } else {
            "__".to_owned()
        };
        let next_two = if pointer + 3 <= n {
            self::text(&text[pointer + 1..pointer + 3])
        } else {
            "__".to_owned()
        };
        Boundary {
            text,
            chunk,
            pointer,
            previous_dot,
            c: text[pointer],
            previous,
            next,
            previous_two,
            next_two,
        }
    }

    fn previous_char(&self) -> Option<char> {
        (self.previous != "_").then(|| self.previous.chars().next().expect("a char"))
    }

    fn next_char(&self) -> Option<char> {
        (self.next != "_").then(|| self.next.chars().next().expect("a char"))
    }

    fn is_not_boundary(&self, abbreviations: &HashSet<String>) -> bool {
        let next_is_boundary = self.next_char().is_some_and(|c| BOUNDARY_CHARS.contains(c));
        if self.c != '.' {
            return self.next == "'" || self.next == ")" || next_is_boundary;
        }
        let chunk = self.chunk;
        // Only dots get here, and the dots of a chunk split it, so these slices add up
        // to its length.
        let since_dot = self
            .previous_dot
            .map_or(chunk.start, |dot| chunk.start.max(dot + 1));
        let since_dot = &self.text[since_dot..self.pointer];
        since_dot.len() == 1
            || (self.previous == "." && self.pointer - chunk.start == 2)
            || (self.previous_char().is_some_and(is_digit)
                && self.next_char().is_some_and(is_digit))
            || self.next == "'"
            || next_is_boundary
            || chunk.is_abbreviation
            || abbreviations.contains(&text(since_dot))
            || chunk.has_web_word
    }

    /// The features of the boundary, leaving out the ones longer than `longest`.
    fn features(&self, longest: usize) -> Vec<String> {
        let upper = |c: Option<char>| c.is_some_and(char::is_uppercase);
        let chunk = self.chunk;
        let mut features = vec![
            format!("1:{}", upper(self.previous_char())),
            format!("1b:{}", self.next_char().is_some_and(is_space)),
            format!("1a:{}", self.previous),
            format!("1b:{}", self.next),
            format!("2p:{}", self.previous_two),
            format!("2n:{}", self.next_two),
            format!("7c:{}", self.text[chunk.start].is_uppercase()),
        ];
        features.extend(shape_feature(
            "9c",
            &self.text[chunk.start..chunk.end],
            longest,
        ));
        let right = self.pointer + 1;
        if right < chunk.end {
            features.push(format!("7r:{}", self.text[right].is_uppercase()));
            features.extend(shape_feature("9r", &self.text[right..chunk.end], longest));
            if chunk.last_vowel.is_none_or(|vowel| vowel < right) {
                features.push("rcc:true".to_owned());
            }
        }
        if let Some(first) = chunk.next_word_first {
            features.push(format!("7n:{}", first.is_uppercase()));
        }
        if chunk.start < self.pointer && self.pointer <= chunk.first_vowel_or_digit {
            features.push("lcc:true".to_owned());
        }
        if chunk.is_upper {
            features.push("11u:true".to_owned());
        }
        if chunk.is_digits {
            features.push("11d:true".to_owned());
        }
        features
    }
}

/// The abbreviations in the list that end with a dot, such as "Prof.". An abbreviation
/// without a vowel in either case, such as "Dr.", is added in lowercase too. Python:
/// `_lexer_abbreviations`.
fn lexer_abbreviations(abbreviations: &str) -> HashSet<String> {
    let mut result = HashSet::new();
    for line in abbreviations.lines() {
        for part in line.split(is_python_space).filter(|part| !part.is_empty()) {
            if part.ends_with('.') {
                result.insert(part.to_owned());
                if !part.chars().any(is_vowel) {
                    result.insert(turkish_lower(part));
                }
            }
        }
    }
    result
}

/// The words after which a dot doesn't end a sentence. Each line of the list gives a
/// word, with its spaces and its last dot removed. The word is kept if the line ends
/// with a dot or the word starts with a capital letter. A word without a lowercase
/// vowel is added in lowercase too. Python: `_segmenter_abbreviations`.
fn segmenter_abbreviations(abbreviations: &str) -> HashSet<String> {
    let mut result = HashSet::new();
    for line in abbreviations.lines() {
        let line = line.trim_matches(is_python_space);
        if line.is_empty() {
            continue;
        }
        let joined: String = line.chars().filter(|&c| !is_python_space(c)).collect();
        let abbreviation = joined.strip_suffix('.').unwrap_or(&joined).to_owned();
        if line.ends_with('.') || abbreviation.chars().next().is_some_and(char::is_uppercase) {
            result.insert(abbreviation.clone());
        }
        if !contains_vowel(&abbreviation) {
            result.insert(turkish_lower(&abbreviation));
        }
    }
    result
}

/// Reads the weights of the sentence boundary model: a count, then each feature's name,
/// written by Java's `DataOutputStream.writeUTF`, and its weight.
fn boundary_weights(model: &[u8]) -> Result<HashMap<String, f32>, Error> {
    let mut reader = Reader::new(model, "sentence boundary model");
    (0..reader.count()?)
        .map(|_| Ok((reader.utf()?, reader.float()?)))
        .collect()
}

#[cfg(all(test, feature = "bundled"))]
mod tests {
    use super::*;

    fn texts(text: &str, keep_spaces: bool) -> Vec<(&str, &'static str)> {
        let tokenizer = Tokenizer::bundled().unwrap();
        tokenizer
            .tokenize(text, keep_spaces)
            .iter()
            .map(|token| (&text[token.start..token.end], token.kind.name()))
            .collect()
    }

    #[test]
    fn tokens_are_the_ones_python_makes() {
        assert_eq!(
            texts("Prof. Dr. Ali'nin 2. kitabı.", false),
            [
                ("Prof.", "Abbreviation"),
                ("Dr.", "Abbreviation"),
                ("Ali'nin", "WordWithSymbol"),
                ("2.", "Number"),
                ("kitabı", "Word"),
                (".", "Punctuation"),
            ]
        );
        assert_eq!(
            texts("Saat 10:30'da www.zeyrek.com 😀 :)", true)
                .iter()
                .map(|&(_, kind)| kind)
                .collect::<Vec<_>>(),
            [
                "Word", "SpaceTab", "Time", "SpaceTab", "URL", "SpaceTab", "Emoji", "SpaceTab",
                "Emoticon"
            ]
        );
    }

    #[test]
    fn sentences_are_the_ones_python_finds() {
        let tokenizer = Tokenizer::bundled().unwrap();
        let text = "Prof. Dr. Ali geldi. Saat 10.30'da gitti!\n  Ne güzel…";
        let sentences: Vec<&str> = tokenizer
            .sentence_spans(text)
            .iter()
            .map(|&(start, end)| &text[start..end])
            .collect();
        assert_eq!(
            sentences,
            ["Prof. Dr. Ali geldi.", "Saat 10.30'da gitti!", "Ne güzel…"]
        );
    }

    #[test]
    fn the_character_classes_are_pythons() {
        assert!(is_python_space('\u{1c}') && !'\u{1c}'.is_whitespace());
        assert!(is_digit('²') && is_digit('٣') && !is_digit('½') && !is_digit('a'));
        assert_eq!(turkish_lower("İSTANBUL"), "istanbul");
        assert!(contains_vowel("ali") && !contains_vowel("ALİ"));
    }
}
