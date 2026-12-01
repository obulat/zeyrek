//! Splitting Turkish text into sentences and tokens, as `zeyrek/tokenization.py`
//! does: a port of Zemberek's `TurkishTokenizer` and `TurkishSentenceExtractor`.
//!
//! The tokenizer follows the rules of Zemberek's lexer grammar, `TurkishLexer.g4`: at
//! each position the longest match wins, and of matches of the same length, the rule
//! that comes first. Each rule's patterns are the ones Python has; the `regex` crate
//! reports the match Python's `re.match` does, as both prefer the alternatives in
//! order. The sentence extractor decides at each ".", "!", "?" and "…" whether a
//! sentence ends there, with a few rules and Zemberek's trained model,
//! `sentence-boundary-model.bin`.
//!
//! Offsets are in bytes. Python counts characters instead, so the binding converts
//! them.

use std::collections::{HashMap, HashSet};
use std::sync::{Arc, Mutex, PoisonError};

use regex::Regex;
use rustc_hash::FxHashMap;

use crate::data::{error, Error};
use crate::turkish::{
    contains_vowel, is_digit, is_python_space, lower as turkish_lower, LOWER_VOWELS, UPPER_VOWELS,
};

/// The kinds of tokens, as Zemberek's lexer names them.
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
    /// The name of the type, as `TokenType` in Python has it.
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

/// A token of a text, which is `text[start..end]`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Token {
    pub kind: TokenType,
    pub start: usize,
    pub end: usize,
}

const LETTERS: &str = "a-zA-ZçğıöşüâîûÇĞİÖŞÜÂÎÛ";
const CAPITALS: &str = "A-ZÇĞİÖŞÜÂÎÛ";
const APOSTROPHE: &str = "'’";
/// Unicode's Extended_Pictographic characters, as Zemberek's lexer reads them.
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

/// The rules of the lexer, in the grammar's order. Each has a character class of
/// the characters its tokens can start with, and its patterns, of which the longest
/// match wins.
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

/// The tokenizer and the sentence extractor, with their data: the abbreviations,
/// and the weights of the sentence boundary model.
pub struct Tokenizer {
    /// The patterns of every rule, in order, with the type of their tokens.
    patterns: Vec<(TokenType, Regex)>,
    /// The character class each rule's tokens start with, and its patterns.
    starts: Vec<(Regex, std::ops::Range<usize>)>,
    /// The patterns that can match at a character, by character.
    patterns_at: Mutex<FxHashMap<char, Arc<[usize]>>>,
    /// The abbreviations a word and a dot after it make, such as "Prof.".
    lexer_abbreviations: HashSet<String>,
    /// Words a dot after which doesn't end a sentence, such as "Prof".
    segmenter_abbreviations: HashSet<String>,
    weights: HashMap<String, f32>,
}

fn compile(pattern: &str) -> Result<Regex, Error> {
    Regex::new(&format!("^(?s:{pattern})"))
        .or_else(|e| error(format!("A tokenizer pattern doesn't compile: {e}")))
}

impl Tokenizer {
    /// The tokenizer of zeyrek's `abbreviations.txt` and Zemberek's
    /// `sentence-boundary-model.bin`, which are in `zeyrek/resources/tokenization`.
    pub fn new(abbreviations: &str, model: &[u8]) -> Result<Tokenizer, Error> {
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
            lexer_abbreviations: lexer_abbreviations(abbreviations),
            segmenter_abbreviations: segmenter_abbreviations(abbreviations),
            weights: boundary_weights(model)?,
        })
    }

    /// The tokenizer with zeyrek's files, built into the crate.
    #[cfg(feature = "bundled")]
    pub fn bundled() -> Result<Tokenizer, Error> {
        Tokenizer::new(
            include_str!(concat!(
                env!("CARGO_MANIFEST_DIR"),
                "/../../src/zeyrek/resources/tokenization/abbreviations.txt"
            )),
            include_bytes!(concat!(
                env!("CARGO_MANIFEST_DIR"),
                "/../../src/zeyrek/resources/tokenization/sentence-boundary-model.bin"
            )),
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
        while let Some(c) = text[position..].chars().next() {
            let (mut kind, mut end) = (TokenType::Unknown, position + c.len_utf8());
            for &i in self.patterns_at(c).iter() {
                let (pattern_kind, pattern) = &self.patterns[i];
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

    /// The tokens of `text`, without the spaces and line breaks unless
    /// `keep_spaces`, as `tokenize` makes them. A word with a dot after it that
    /// makes an abbreviation, such as "Prof.", is one token.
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

    /// Where each sentence of `text` starts and ends, without the spaces around it,
    /// as `sentence_spans` finds them. Each line is a paragraph, and in a paragraph
    /// the model decides whether a sentence ends at each ".", "!", "?" and "…".
    pub fn sentence_spans(&self, text: &str) -> Vec<(usize, usize)> {
        let mut spans = Vec::new();
        for (offset, paragraph) in paragraphs(text) {
            let chars: Vec<char> = paragraph.chars().collect();
            // Where each character starts in the paragraph, and where it ends.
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

    /// The sentences of a paragraph, as `_sentence_spans` finds them, in characters.
    fn paragraph_spans(&self, paragraph: &[char]) -> Vec<(usize, usize)> {
        let mut spans = Vec::new();
        let mut begin = 0;
        for (j, &c) in paragraph.iter().enumerate() {
            if !BOUNDARY_CHARS.contains(c) {
                continue;
            }
            let boundary = Boundary::new(paragraph, j);
            if boundary.is_not_boundary(&self.segmenter_abbreviations) {
                continue;
            }
            if self.score(&boundary.features()) > 0.0 {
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

    /// The sum of the weights of the features, as Python's `sum` adds floats since
    /// Python 3.12: with Neumaier's compensated summation.
    fn score(&self, features: &[String]) -> f64 {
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

/// The lines of a text, as `[^\n\r]+` finds them, with where each starts.
fn paragraphs(text: &str) -> impl Iterator<Item = (usize, &str)> {
    let mut offset = 0;
    text.split(['\n', '\r']).filter_map(move |line| {
        let start = offset;
        offset += line.len() + 1;
        (!line.is_empty()).then_some((start, line))
    })
}

/// The characters `_JAVA_TRIMMED` strips: every character up to the space.
fn is_java_trimmed(c: char) -> bool {
    c <= ' '
}

/// Java's `Character.isWhitespace`, which doesn't count no-break spaces.
fn is_space(c: char) -> bool {
    is_python_space(c) && !matches!(c, '\u{a0}' | '\u{2007}' | '\u{202f}')
}

fn meta_char(c: char) -> char {
    if c.is_uppercase() {
        if UPPER_VOWELS.contains(c) {
            'V'
        } else {
            'C'
        }
    } else if c.is_lowercase() {
        if LOWER_VOWELS.contains(c) {
            'v'
        } else {
            'c'
        }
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

/// The context of a possible sentence boundary at `text[pointer]`, as `_Boundary`
/// has it. A character that isn't there, before the start or after the end, is
/// "_".
struct Boundary {
    c: char,
    previous: String,
    next: String,
    previous_two: String,
    next_two: String,
    left_chunk: Vec<char>,
    left_chunk_until_boundary: Vec<char>,
    right_chunk: Vec<char>,
    word: Vec<char>,
    word_without_punctuation: Vec<char>,
    next_word_first: Option<char>,
}

/// Where the chunk before `position` starts, after a space or `c`, as
/// `_find_backwards` finds it, or 0.
fn find_backwards(text: &[char], position: usize, c: char) -> usize {
    text[..position]
        .iter()
        .rposition(|&t| t == ' ' || t == c)
        .map_or(0, |i| i + 1)
}

fn find_forwards(text: &[char], position: usize) -> usize {
    text[position + 1..]
        .iter()
        .position(|&t| t == ' ')
        .map_or(text.len(), |i| position + 1 + i)
}

impl Boundary {
    fn new(text: &[char], pointer: usize) -> Boundary {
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
        let previous_space = find_backwards(text, pointer, ' ');
        let left_chunk = text[previous_space..pointer].to_vec();
        let previous_boundary = find_backwards(text, pointer, '.');
        let left_chunk_until_boundary = if previous_boundary == previous_space {
            left_chunk.clone()
        } else {
            text[previous_boundary..pointer].to_vec()
        };
        let next_space = find_forwards(text, pointer);
        let last = pointer + 1 >= n;
        let right_chunk = if last {
            Vec::new()
        } else {
            text[pointer + 1..next_space].to_vec()
        };
        let end = if last { pointer + 1 } else { next_space };
        let word = text[previous_space..end].to_vec();
        let mut word_without_punctuation = left_chunk.clone();
        word_without_punctuation.extend_from_slice(&right_chunk);
        let next_word_first = text.get(next_space + 1).copied().filter(|&c| c != ' ');
        Boundary {
            c: text[pointer],
            previous,
            next,
            previous_two,
            next_two,
            left_chunk,
            left_chunk_until_boundary,
            right_chunk,
            word,
            word_without_punctuation,
            next_word_first,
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
        let word = text(&self.word);
        let until_boundary = text(&self.left_chunk_until_boundary);
        self.left_chunk_until_boundary.len() == 1
            || (self.previous == "." && self.left_chunk.len() == 2)
            || (self.previous_char().is_some_and(is_digit)
                && self.next_char().is_some_and(is_digit))
            || self.next == "'"
            || next_is_boundary
            || abbreviations.contains(&word)
            || abbreviations.contains(&until_boundary)
            || WEB_WORDS.iter().any(|web| word.contains(web))
    }

    fn features(&self) -> Vec<String> {
        let upper = |c: Option<char>| c.is_some_and(char::is_uppercase);
        let mut features = vec![
            format!("1:{}", upper(self.previous_char())),
            format!("1b:{}", self.next_char().is_some_and(is_space)),
            format!("1a:{}", self.previous),
            format!("1b:{}", self.next),
            format!("2p:{}", self.previous_two),
            format!("2n:{}", self.next_two),
        ];
        if let Some(&first) = self.word.first() {
            features.push(format!("7c:{}", first.is_uppercase()));
            features.push(format!("9c:{}", meta_chars(&self.word)));
        }
        if let Some(&first) = self.right_chunk.first() {
            features.push(format!("7r:{}", first.is_uppercase()));
            features.push(format!("9r:{}", meta_chars(&self.right_chunk)));
            if !contains_vowel(&text(&self.right_chunk)) {
                features.push("rcc:true".to_owned());
            }
        }
        if let Some(first) = self.next_word_first {
            features.push(format!("7n:{}", first.is_uppercase()));
        }
        if !self.left_chunk.is_empty()
            && !contains_vowel(&text(&self.left_chunk))
            && !self.left_chunk.iter().any(|&c| is_digit(c))
        {
            features.push("lcc:true".to_owned());
        }
        let word = &self.word_without_punctuation;
        if !word.is_empty() {
            if word.iter().all(|&c| c.is_uppercase()) {
                features.push("11u:true".to_owned());
            }
            if word.iter().all(|&c| is_digit(c)) {
                features.push("11d:true".to_owned());
            }
        }
        features
    }
}

/// `_lexer_abbreviations`: the abbreviations a word and a dot after it make.
fn lexer_abbreviations(abbreviations: &str) -> HashSet<String> {
    let mut result = HashSet::new();
    for line in abbreviations.lines() {
        for part in line.split(is_python_space).filter(|part| !part.is_empty()) {
            if part.ends_with('.') {
                result.insert(part.to_owned());
                if !contains_vowel(part) {
                    result.insert(turkish_lower(part));
                }
            }
        }
    }
    result
}

/// `_segmenter_abbreviations`: words a dot after which doesn't end a sentence.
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

/// The weights of the sentence boundary model: a count, then each feature, written
/// by Java's `DataOutputStream.writeUTF`, and its weight as a 32-bit float.
fn boundary_weights(model: &[u8]) -> Result<HashMap<String, f32>, Error> {
    let too_short = || error("The sentence boundary model ends too soon.");
    let take = |offset: usize, count: usize| model.get(offset..offset + count);
    let Some(count) = take(0, 4) else {
        return too_short();
    };
    let count = i32::from_be_bytes(count.try_into().expect("4 bytes"));
    let mut weights = HashMap::new();
    let mut offset = 4;
    for _ in 0..count {
        let Some(length) = take(offset, 2) else {
            return too_short();
        };
        let length = usize::from(u16::from_be_bytes(length.try_into().expect("2 bytes")));
        let Some(bytes) = take(offset + 2, length) else {
            return too_short();
        };
        let feature = java_utf(bytes)?;
        let Some(weight) = take(offset + 2 + length, 4) else {
            return too_short();
        };
        weights.insert(
            feature,
            f32::from_be_bytes(weight.try_into().expect("4 bytes")),
        );
        offset += 2 + length + 4;
    }
    Ok(weights)
}

/// A string in Java's modified UTF-8, which writes each UTF-16 unit on its own.
fn java_utf(bytes: &[u8]) -> Result<String, Error> {
    let mut units = Vec::with_capacity(bytes.len());
    let mut i = 0;
    let bad = || error("The sentence boundary model has a string that isn't UTF-8.");
    while i < bytes.len() {
        let b = u16::from(bytes[i]);
        let continuation = |k: usize| match bytes.get(i + k) {
            Some(&c) if c & 0xC0 == 0x80 => Some(u16::from(c & 0x3F)),
            _ => None,
        };
        let (unit, size) = if b < 0x80 {
            (b, 1)
        } else if b & 0xE0 == 0xC0 {
            let Some(c1) = continuation(1) else {
                return bad();
            };
            (((b & 0x1F) << 6) | c1, 2)
        } else if b & 0xF0 == 0xE0 {
            let (Some(c1), Some(c2)) = (continuation(1), continuation(2)) else {
                return bad();
            };
            (((b & 0x0F) << 12) | (c1 << 6) | c2, 3)
        } else {
            return bad();
        };
        units.push(unit);
        i += size;
    }
    String::from_utf16(&units).or_else(|_| bad())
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
