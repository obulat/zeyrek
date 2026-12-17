//! Spell checking: whether a word is spelled right, and the words it may be a
//! misspelling of.
//!
//! [`SpellChecker::new`] builds a checker from an analyzer and a list of endings.
//! [`SpellChecker::check`] returns whether a word is spelled right, and
//! [`SpellChecker::suggest`] returns the words it may be a misspelling of, most likely
//! first. [`UnigramModel`] has the log probabilities that rank the suggestions.
//! [`SpellChecker::suggest_in_context`] ranks them by the words around the word
//! instead, with the log probabilities of word pairs in [`BigramModel`]. [`gunzip`]
//! reads the gzip data that the models and the endings come in.
//!
//! A word is spelled right if one of its analyses, written out with the word's case
//! and apostrophe, is the word itself. To suggest corrections, the checker walks a
//! letter graph of the analyzer's stems, each of which any ending can follow. It finds
//! the words within `MAX_PENALTY` edits: a letter deleted, added, replaced, or swapped
//! with the next one. The words the analyzer accepts are ranked by their log
//! probability in the unigram model and by how far they are from the misspelling.
//!
//! Python: `zeyrek/spelling.py`.

use std::collections::{HashMap, HashSet};
use std::io::Read;

use crate::Analyzer;
use crate::data::{Error, Item, error};
use crate::morphology::MorphAnalyzer;
use crate::python_chars;
use crate::turkish;
use crate::words::WordAnalysis;

const EDIT_DISTANCE_WEIGHT: f64 = 2.4;
const DIACRITIC_DIFF_WEIGHT: f64 = 0.65;
/// The most edits between a word and a suggestion for it. Each edit adds 1 to a
/// path's penalty.
const MAX_PENALTY: u8 = 1;

const APOSTROPHES: &str = "′´`’‘'";
const LETTERS: &str = "abcçdefgğhıijklmnoöprsştuüvyzxwqâîû";

/// Decompresses gzip data into text. Data that isn't gzip or UTF-8 is an error.
pub fn gunzip(data: &[u8]) -> Result<String, Error> {
    String::from_utf8(gunzip_bytes(data)?)
        .or_else(|e| error(format!("Can't read a gzip file: {e}")))
}

/// Decompresses gzip data. Data that isn't gzip is an error.
pub(crate) fn gunzip_bytes(data: &[u8]) -> Result<Vec<u8>, Error> {
    let mut bytes = Vec::new();
    flate2::read::GzDecoder::new(data)
        .read_to_end(&mut bytes)
        .or_else(|e| error(format!("Can't read a gzip file: {e}")))?;
    Ok(bytes)
}

/// The word in lowercase, with "I" as the dotless "ı" and "İ" as "i".
/// Python: `_lower`.
pub(crate) fn lower(word: &str) -> String {
    let dotted: String = word
        .chars()
        .map(|c| match c {
            'I' => 'ı',
            'İ' => 'i',
            c => c,
        })
        .collect();
    dotted.to_lowercase()
}

/// The word in uppercase, with "ı" as "I" and "i" as the dotted "İ".
/// Python: `_upper`.
pub(crate) fn upper(word: &str) -> String {
    let dotted: String = word
        .chars()
        .map(|c| match c {
            'ı' => 'I',
            'i' => 'İ',
            c => c,
        })
        .collect();
    dotted.to_uppercase()
}

/// The word in lowercase with each character that isn't a letter, "." or "-" as "?":
/// Zemberek's `TurkishAlphabet.normalize`. Python: `_normalize`.
pub(crate) fn normalize(word: &str) -> Vec<char> {
    lower(word)
        .chars()
        .map(|c| {
            if LETTERS.contains(c) || c == '.' || c == '-' {
                c
            } else {
                '?'
            }
        })
        .collect()
}

/// The word with its first letter in uppercase and the rest in lowercase, as
/// [`upper`] and [`lower`] write them. Python: `_capitalize`.
pub(crate) fn capitalize(word: &str) -> String {
    let split = word.chars().next().map_or(0, char::len_utf8);
    upper(&word[..split]) + &lower(&word[split..])
}

pub(crate) fn to_ascii(c: char) -> char {
    match c {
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
    }
}

fn strip_apostrophes(word: &str) -> String {
    word.chars().filter(|&c| !APOSTROPHES.contains(c)).collect()
}

fn straighten_apostrophes(word: &str) -> String {
    word.chars()
        .map(|c| if APOSTROPHES.contains(c) { '\'' } else { c })
        .collect()
}

/// The index of the first `needle` in `word`, counted in characters.
fn find(word: &str, needle: char) -> Option<usize> {
    word.chars().position(|c| c == needle)
}

/// The log probability of each word in a unigram language model.
/// Python: `_UnigramModel`.
pub struct UnigramModel {
    probabilities: HashMap<String, f64>,
    unknown: f64,
    /// Converts a natural logarithm to the model's base.
    scale: f64,
}

impl UnigramModel {
    /// Reads the text of a model. The first line has the base of its logarithms after a
    /// tab. Each line after it has a log probability, a tab, and the words with that
    /// probability separated by spaces. A model without a probability for unknown
    /// words is an error.
    pub fn new(text: &str) -> Result<UnigramModel, Error> {
        let mut lines = text.split_terminator('\n');
        let base = lines
            .next()
            .and_then(|line| line.split('\t').nth(1))
            .and_then(|base| base.trim().parse::<f64>().ok());
        let Some(base) = base else {
            return error("The unigram model has no base");
        };
        let mut probabilities = HashMap::new();
        for line in lines {
            let fields: Vec<&str> = line.split('\t').collect();
            let [probability, words] = fields[..] else {
                return error(format!("The unigram model has a bad line: {line}"));
            };
            let Ok(probability) = probability.trim().parse::<f64>() else {
                return error(format!("The unigram model has a bad line: {line}"));
            };
            for word in words.split(' ') {
                probabilities.insert(word.to_owned(), probability);
            }
        }
        let Some(&unknown) = probabilities.get("<unk>") else {
            return error("The unigram model has no <unk>");
        };
        Ok(UnigramModel {
            probabilities,
            unknown,
            scale: log_scale(base),
        })
    }

    /// Reads a model from gzip data.
    pub fn from_gzip(data: &[u8]) -> Result<UnigramModel, Error> {
        UnigramModel::new(&gunzip(data)?)
    }

    /// The log probability of a word, or the one for unknown words if the model
    /// doesn't have it.
    pub fn probability(&self, word: &str) -> f64 {
        *look_up(&self.probabilities, word).unwrap_or(&self.unknown)
    }
}

/// Converts a natural logarithm to the base of a model's logarithms.
fn log_scale(base: f64) -> f64 {
    if base > 1.0001 { 1.0 / base.ln() } else { 1.0 }
}

/// A word's entry in a language model's vocabulary. A word with an apostrophe after
/// its first letter is a proper noun, so it's looked up capitalized first, then in
/// lowercase. Other words are looked up in lowercase. Python: `_look_up`.
fn look_up<'a, T>(table: &'a HashMap<String, T>, word: &str) -> Option<&'a T> {
    let word = straighten_apostrophes(word);
    if find(&word, '\'').is_some_and(|i| i > 0) {
        if let Some(found) = table.get(&capitalize(&word)) {
            return Some(found);
        }
    }
    table.get(&lower(&word))
}

/// Zemberek's back-off bigram model: the log probability of a word after another. A
/// pair the model doesn't have gets the first word's back-off weight plus the second
/// word's own log probability. Python: `_BigramModel`.
pub struct BigramModel {
    ids: HashMap<String, u32>,
    unigrams: Vec<f64>,
    backoffs: Vec<f64>,
    /// The pairs the model has, sorted for a binary search, which takes less memory
    /// than a hash map. `probabilities` has their log probabilities.
    pairs: Vec<(u32, u32)>,
    probabilities: Vec<f64>,
    unknown: u32,
    start: u32,
    end: u32,
    /// Converts a natural logarithm to the model's base.
    scale: f64,
    /// The factor that converts the model's `f32` values to natural logarithms, as
    /// Zemberek's normalizer does when it loads the model with the base `(float) Math.E`.
    to_natural: f32,
}

impl BigramModel {
    /// Reads the text of a model, in the format `scripts/build_bigram_lm.py` writes:
    /// the base of the logarithms and the number of words, a line for each word with
    /// its log probability and back-off weight, then, for each word that has words
    /// after it in the model, a line with its id and those words.
    pub fn new(text: &str) -> Result<BigramModel, Error> {
        let bad = |line: &str| error(format!("The bigram model has a bad line: {line}"));
        let mut lines = text.split_terminator('\n');
        let header: Vec<&str> = lines.next().unwrap_or("").split('\t').collect();
        let (Some(Ok(base)), Some(Ok(size))) = (
            header.get(1).map(|base| base.parse::<f64>()),
            header.get(3).map(|size| size.parse::<u32>()),
        ) else {
            return error("The bigram model has no base or size");
        };
        let mut ids = HashMap::new();
        let mut unigrams = Vec::new();
        let mut backoffs = Vec::new();
        for id in 0..size {
            let line = lines.next().unwrap_or("");
            let fields: Vec<&str> = line.split('\t').collect();
            let [word, probability, backoff] = fields[..] else {
                return bad(line);
            };
            let (Ok(probability), Ok(backoff)) = (probability.parse(), backoff.parse()) else {
                return bad(line);
            };
            ids.insert(word.to_owned(), id);
            unigrams.push(probability);
            backoffs.push(backoff);
        }
        let mut pairs = Vec::new();
        let mut probabilities = Vec::new();
        for line in lines {
            let Some((left, following)) = line.split_once('\t') else {
                return bad(line);
            };
            let Ok(left) = left.parse::<u32>() else {
                return bad(line);
            };
            let mut right = 0;
            for entry in following.split(' ') {
                let parsed = entry
                    .split_once(':')
                    .and_then(|(d, p)| Some((d.parse::<u32>().ok()?, p.parse::<f64>().ok()?)));
                let Some((difference, probability)) = parsed else {
                    return bad(line);
                };
                right += difference;
                if pairs.last().is_some_and(|&last| last >= (left, right)) {
                    return error(format!("The bigram model's pairs aren't sorted: {line}"));
                }
                pairs.push((left, right));
                probabilities.push(probability);
            }
        }
        pairs.shrink_to_fit();
        probabilities.shrink_to_fit();
        let id = |token: &str| match ids.get(token) {
            Some(&id) => Ok(id),
            None => error(format!("The bigram model has no {token}")),
        };
        Ok(BigramModel {
            unknown: id("<unk>")?,
            start: id("<s>")?,
            end: id("</s>")?,
            ids,
            unigrams,
            backoffs,
            pairs,
            probabilities,
            scale: log_scale(base),
            to_natural: (base.ln() / f64::from(std::f32::consts::E).ln()) as f32,
        })
    }

    /// Reads a model from gzip data.
    pub fn from_gzip(data: &[u8]) -> Result<BigramModel, Error> {
        BigramModel::new(&gunzip(data)?)
    }

    fn index(&self, word: &str) -> u32 {
        *look_up(&self.ids, word).unwrap_or(&self.unknown)
    }

    /// Whether the model has the word, exactly as it's written.
    pub(crate) fn contains_word(&self, word: &str) -> bool {
        self.ids.contains_key(word)
    }

    /// The natural log probability of `cur` after `prev` in `f32`, as Zemberek's
    /// normalizer computes it: each stored value is converted before they're added.
    /// `None` is the start or the end of the sentence.
    pub(crate) fn natural_log_probability(&self, prev: Option<&str>, cur: Option<&str>) -> f32 {
        let left = prev.map_or(self.start, |w| self.index(w));
        let right = cur.map_or(self.end, |w| self.index(w));
        let m = self.to_natural;
        match self.pairs.binary_search(&(left, right)) {
            Ok(i) => self.probabilities[i] as f32 * m,
            Err(_) => {
                self.backoffs[left as usize] as f32 * m + self.unigrams[right as usize] as f32 * m
            }
        }
    }

    fn probability(&self, left: u32, right: u32) -> f64 {
        match self.pairs.binary_search(&(left, right)) {
            Ok(i) => self.probabilities[i],
            Err(_) => self.backoffs[left as usize] + self.unigrams[right as usize],
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Case {
    Default,
    Lower,
    Upper,
    Title,
    UpperRootLowerEnding,
    Mixed,
}

/// The case a word is written in. Characters that aren't letters don't count.
/// "Ankara'ya" is in title case, and "ANKARA'ya" has an uppercase root and a lowercase
/// ending. Python: `_guess_case`.
pub(crate) fn guess_case(word: &[char]) -> Case {
    let mut first_upper = false;
    let (mut lower, mut upper, mut letters) = (0, 0, 0);
    for (i, &c) in word.iter().enumerate() {
        if !python_chars::is_alpha(c) {
            continue;
        }
        if i == 0 {
            first_upper = python_chars::is_upper(c);
            if first_upper {
                upper += 1;
            } else {
                lower += 1;
            }
        } else if python_chars::is_upper(c) {
            upper += 1;
        } else if python_chars::is_lower(c) {
            lower += 1;
        }
        letters += 1;
    }
    if letters == 0 {
        return Case::Default;
    }
    if letters == lower {
        return Case::Lower;
    }
    if letters == upper {
        return Case::Upper;
    }
    if first_upper && letters == lower + 1 {
        return Case::Title;
    }
    if let Some(apostrophe) = word.iter().position(|&c| c == '\'') {
        if 0 < apostrophe
            && apostrophe + 1 < word.len()
            && guess_case(&word[..apostrophe]) == Case::Upper
            && guess_case(&word[apostrophe + 1..]) == Case::Lower
        {
            return Case::UpperRootLowerEnding;
        }
    }
    Case::Mixed
}

/// The typographic or straight apostrophe that a word has after its first character,
/// if any. The typographic one is checked first. Python: `_apostrophe_of`.
pub(crate) fn apostrophe_of(word: &str) -> Option<char> {
    ['’', '\'']
        .into_iter()
        .find(|&a| find(word, a).is_some_and(|i| i > 0))
}

/// Counts the letters of two words that differ only in their marks, such as "ı" and
/// "i". Case and apostrophes don't count. For words of the same length, every letter
/// is compared. Otherwise only the start and the end that the words share, apart from
/// such marks, are compared. Python: `_diacritic_differences`.
fn diacritic_differences(source: &str, target: &str) -> usize {
    let a: Vec<char> = lower(&strip_apostrophes(source)).chars().collect();
    let b: Vec<char> = lower(&strip_apostrophes(target)).chars().collect();
    let differs = |x: char, y: char| x != y && to_ascii(x) == to_ascii(y);
    if a.len() == b.len() {
        return a.iter().zip(&b).filter(|&(&x, &y)| differs(x, y)).count();
    }
    let mut differences = 0;
    let mut left = 0;
    for (&x, &y) in a.iter().zip(&b) {
        if to_ascii(x) != to_ascii(y) {
            break;
        }
        differences += usize::from(x != y);
        left += 1;
    }
    let (mut right_a, mut right_b) = (a.len(), b.len());
    while right_a > left && right_b > left {
        let (x, y) = (a[right_a - 1], b[right_b - 1]);
        if to_ascii(x) != to_ascii(y) {
            break;
        }
        differences += usize::from(x != y);
        right_a -= 1;
        right_b -= 1;
    }
    differences
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Kind {
    Empty,
    Stem,
    Ending,
}

/// A letter in the graph. The node of a word's last letter has the word.
struct Node {
    children: Vec<(char, u32)>,
    kind: Kind,
    word: Option<Box<str>>,
    /// Whether endings can follow this node. They follow the last letter of each stem.
    endings: bool,
}

impl Node {
    fn new() -> Node {
        Node {
            children: Vec::new(),
            kind: Kind::Empty,
            word: None,
            endings: false,
        }
    }

    fn child(&self, letter: char) -> Option<u32> {
        self.children
            .iter()
            .find(|&&(l, _)| l == letter)
            .map(|&(_, child)| child)
    }
}

/// A path through the graph. It has the node it reached, its penalty, and the index of
/// the next input letter. It also has the nodes where it finished a stem and an
/// ending, if it did.
#[derive(Clone, Copy, PartialEq, Eq, Hash)]
struct Hypothesis {
    node: u32,
    penalty: u8,
    index: usize,
    word: Option<u32>,
    ending: Option<u32>,
}

/// A spell checker with a letter graph of an analyzer's stems and of the endings that
/// can follow them. Python: `zeyrek.SpellChecker`.
pub struct SpellChecker {
    nodes: Vec<Node>,
    endings_root: u32,
    vulgar: u64,
    formatter: SurfaceFormatter,
}

/// Writes the word of an analysis, with the apostrophe and the case it needs.
/// Zemberek: `WordAnalysisSurfaceFormatter`.
pub(crate) struct SurfaceFormatter {
    no_quote: u64,
    runtime: u64,
    locale_en: u64,
}

fn has(item: &Item, attribute: u64) -> bool {
    item.attributes & attribute != 0
}

impl SurfaceFormatter {
    pub(crate) fn new(analyzer: &Analyzer) -> SurfaceFormatter {
        SurfaceFormatter {
            no_quote: analyzer.root_attribute("NoQuote"),
            runtime: analyzer.root_attribute("Runtime"),
            locale_en: analyzer.root_attribute("LocaleEn"),
        }
    }

    /// Whether a suffix after the item's lemma needs an apostrophe. Proper nouns and
    /// abbreviations without `NoQuote`, runtime numbers, dates, clock times, e-mail and
    /// web addresses, mentions and hashtags need one. Python: `_apostrophe_required`.
    pub(crate) fn apostrophe_required(&self, item: &Item) -> bool {
        !has(item, self.no_quote)
            && (matches!(
                item.secondary_pos.as_str(),
                "Prop" | "Abbrv" | "Date" | "Clock" | "Email" | "Url" | "Mention" | "HashTag"
            ) || (item.primary_pos == "Num" && has(item, self.runtime)))
    }

    /// The word without its suffixes: the lemma of a name or an abbreviation, which has
    /// its capital letters, and the stem of another word, such as "kitab" of "kitabı".
    /// Python: `_base`.
    fn base<'a>(&self, analysis: &'a WordAnalysis) -> &'a str {
        let item = &analysis.item;
        if self.apostrophe_required(item) || has(item, self.no_quote) {
            item.normalized_lemma()
        } else {
            &analysis.stem
        }
    }

    /// A name or an abbreviation has an apostrophe before its suffixes: "Ankara'ya".
    /// Python: `_join`.
    fn join(&self, item: &Item, base: &str, suffix: &str, apostrophe: Option<char>) -> String {
        if !suffix.is_empty() && self.apostrophe_required(item) {
            format!("{base}{}{suffix}", apostrophe.unwrap_or('\''))
        } else {
            format!("{base}{suffix}")
        }
    }

    /// The word of an analysis written in `case`, or an empty string when it
    /// can't be: for `Case::Mixed`, and for `Case::UpperRootLowerEnding` when the
    /// suffix takes no apostrophe. English items use the Unicode case rules, and the others use the
    /// Turkish rules for "i". Python: `_surface_in_case`.
    pub(crate) fn surface_in_case(
        &self,
        analysis: &WordAnalysis,
        case: Case,
        apostrophe: Option<char>,
    ) -> String {
        let english = has(&analysis.item, self.locale_en);
        let to_lower = |word: &str| {
            if english {
                word.to_lowercase()
            } else {
                lower(word)
            }
        };
        let to_upper = |word: &str| {
            if english {
                word.to_uppercase()
            } else {
                upper(word)
            }
        };
        // Suffixes are Turkish after an English word too: "Twitter'ın" is "TWITTER'IN".
        let (item, base, suffix) = (&analysis.item, self.base(analysis), &analysis.suffix);
        match case {
            Case::Default => self.join(item, base, suffix, apostrophe),
            Case::Lower => self.join(item, &to_lower(base), &lower(suffix), apostrophe),
            Case::Upper => self.join(item, &to_upper(base), &upper(suffix), apostrophe),
            Case::Title => capitalize(&self.join(item, base, suffix, apostrophe)),
            Case::UpperRootLowerEnding => {
                if !suffix.is_empty() && !self.apostrophe_required(item) {
                    return String::new();
                }
                let root = to_upper(item.normalized_lemma());
                self.join(item, &root, suffix, apostrophe)
            }
            Case::Mixed => String::new(),
        }
    }
}

const ROOT: u32 = 0;

impl SpellChecker {
    /// Builds a checker from an analyzer's stems and a list of endings, one per line.
    /// Stems of punctuation and abbreviations are left out. Words added to the
    /// analyzer later aren't in the checker.
    pub fn new(analyzer: &MorphAnalyzer, endings: &str) -> SpellChecker {
        let words = &analyzer.words.analyzer;
        let lexicon = &words.lexicon;
        let mut checker = SpellChecker {
            nodes: vec![Node::new(), Node::new()],
            endings_root: 1,
            vulgar: words.root_attribute("Vulgar"),
            formatter: SurfaceFormatter::new(words),
        };
        let mut stem_nodes = Vec::new();
        for stem in &lexicon.stems {
            let item = &lexicon.items[stem.item as usize];
            if !stem.surface.is_empty()
                && item.primary_pos != "Punc"
                && item.secondary_pos != "Abbrv"
            {
                stem_nodes.push(checker.add_word(ROOT, &stem.surface, Kind::Stem));
            }
        }
        for line in endings.split('\n') {
            let line = line.strip_suffix('\r').unwrap_or(line);
            if !line.trim_matches(turkish::is_python_space).is_empty() {
                checker.add_word(checker.endings_root, line, Kind::Ending);
            }
        }
        for node in stem_nodes {
            checker.nodes[node as usize].endings = true;
        }
        checker
    }

    fn add_word(&mut self, root: u32, word: &str, kind: Kind) -> u32 {
        let mut node = root;
        for letter in word.chars() {
            node = match self.nodes[node as usize].child(letter) {
                Some(child) => child,
                None => {
                    let child = self.nodes.len() as u32;
                    self.nodes.push(Node::new());
                    self.nodes[node as usize].children.push((letter, child));
                    child
                }
            };
        }
        let last = &mut self.nodes[node as usize];
        last.kind = kind;
        last.word = Some(word.into());
        node
    }

    /// The children of `node` for a letter. If endings can follow `node`, this includes
    /// the child of the endings' root for that letter. Python: `matching_children`.
    fn matching_children(&self, node: u32, letter: char) -> impl Iterator<Item = u32> + '_ {
        let node = &self.nodes[node as usize];
        let endings = node
            .endings
            .then(|| self.nodes[self.endings_root as usize].child(letter))
            .flatten();
        node.child(letter).into_iter().chain(endings)
    }

    /// Every child of `node`, and the children of the endings' root if endings can
    /// follow it. Python: `all_children`.
    fn all_children(&self, node: u32) -> impl Iterator<Item = u32> + '_ {
        let node = &self.nodes[node as usize];
        let endings: &[(char, u32)] = if node.endings {
            &self.nodes[self.endings_root as usize].children
        } else {
            &[]
        };
        node.children.iter().chain(endings).map(|&(_, child)| child)
    }

    /// The path moved to `node`, with `penalty` added and the next input letter at
    /// `index`. If `word_node` ends a stem or an ending, the path records it.
    /// Python: `_Hypothesis.to`.
    fn to(
        &self,
        hypothesis: &Hypothesis,
        node: u32,
        penalty: u8,
        index: usize,
        word_node: Option<u32>,
    ) -> Hypothesis {
        let (mut word, mut ending) = (hypothesis.word, hypothesis.ending);
        if let Some(word_node) = word_node {
            let found = &self.nodes[word_node as usize];
            if found.word.is_some() {
                match found.kind {
                    Kind::Stem => word = Some(word_node),
                    Kind::Ending => ending = Some(word_node),
                    Kind::Empty => {}
                }
            }
        }
        Hypothesis {
            node,
            penalty: hypothesis.penalty + penalty,
            index,
            word,
            ending,
        }
    }

    fn finish(&self, hypothesis: &Hypothesis, finished: &mut HashMap<String, u8>) {
        let part = |node: Option<u32>| {
            node.and_then(|n| self.nodes[n as usize].word.as_deref())
                .unwrap_or("")
        };
        let word = format!("{}{}", part(hypothesis.word), part(hypothesis.ending));
        let best = finished.entry(word).or_insert(hypothesis.penalty);
        *best = (*best).min(hypothesis.penalty);
    }

    /// The words of the graph within `MAX_PENALTY` edits of `text`, with their
    /// penalties. They're sorted by penalty, then by the word.
    /// Python: `_Decoder.suggestions`.
    fn decode(&self, text: &[char]) -> Vec<(String, u8)> {
        let mut finished = HashMap::new();
        let start = Hypothesis {
            node: ROOT,
            penalty: 0,
            index: 0,
            word: None,
            ending: None,
        };
        let mut current = self.expand(&start, text, &mut finished);
        while !current.is_empty() {
            let mut following = HashSet::new();
            for hypothesis in &current {
                following.extend(self.expand(hypothesis, text, &mut finished));
            }
            current = following;
        }
        let mut words: Vec<(String, u8)> = finished.into_iter().collect();
        words.sort_by(|a, b| (a.1, &a.0).cmp(&(b.1, &b.0)));
        words
    }

    /// Returns the paths one step on from `hypothesis`. A step reads the next letter,
    /// replaces it, skips it, inserts a letter before it, or swaps it with the letter
    /// after it. Every step but reading costs an edit. A path that ends a word at the
    /// end of the input goes into `finished` with its penalty.
    /// Python: `_Decoder._expand`.
    fn expand(
        &self,
        hypothesis: &Hypothesis,
        text: &[char],
        finished: &mut HashMap<String, u8>,
    ) -> HashSet<Hypothesis> {
        let mut following = HashSet::new();
        // The index of the next letter in `text`.
        let next = hypothesis.index;
        let in_bounds = next < text.len();
        let at_end = next + 1 == text.len();
        let node = hypothesis.node;

        if in_bounds {
            for child in self.matching_children(node, text[next]) {
                let new = self.to(hypothesis, child, 0, next + 1, Some(child));
                following.insert(new);
                if at_end && self.nodes[child as usize].word.is_some() {
                    self.finish(&new, finished);
                }
            }
        } else if self.nodes[node as usize].word.is_some() {
            self.finish(hypothesis, finished);
        }

        if hypothesis.penalty >= MAX_PENALTY {
            return following;
        }
        let children: Vec<u32> = self.all_children(node).collect();

        if in_bounds && hypothesis.penalty < MAX_PENALTY {
            // A substitution costs an edit even when the child has the same letter.
            // Zemberek counts it the same way.
            for &child in &children {
                let new = self.to(hypothesis, child, 1, next + 1, Some(child));
                if !at_end {
                    following.insert(new);
                } else if self.nodes[child as usize].word.is_some() {
                    self.finish(&new, finished);
                }
            }
        }

        if in_bounds {
            following.insert(self.to(hypothesis, node, 1, next + 1, None));
        }
        for &child in &children {
            following.insert(self.to(hypothesis, child, 1, hypothesis.index, Some(child)));
        }
        if in_bounds && text.len() > 2 && next + 1 < text.len() {
            self.transpose(hypothesis, text, next, &mut following, finished);
        }
        following
    }

    /// Adds the paths that read the letters at `index` and `index + 1` in swapped
    /// order. Python: `_Decoder._transpose`.
    fn transpose(
        &self,
        hypothesis: &Hypothesis,
        text: &[char],
        index: usize,
        following: &mut HashSet<Hypothesis>,
        finished: &mut HashMap<String, u8>,
    ) {
        let at_end = index + 2 == text.len();
        for first in self.matching_children(hypothesis.node, text[index + 1]) {
            for second in self.matching_children(first, text[index]) {
                let through = (self.nodes[first as usize].kind == Kind::Stem).then_some(first);
                let new = self.to(hypothesis, second, 1, index + 2, through);
                let new = self.to(&new, second, 0, index + 2, Some(second));
                if at_end {
                    if self.nodes[second as usize].word.is_some() {
                        self.finish(&new, finished);
                    }
                    if new.penalty < MAX_PENALTY {
                        following.insert(new);
                    }
                } else {
                    following.insert(new);
                }
            }
        }
    }

    /// Whether the word of an analysis can be written in `case`. Proper nouns and
    /// abbreviations can't be all lowercase, and only they can have an uppercase root
    /// and a lowercase ending. No word is in `Case::Mixed`.
    /// Python: `_can_be_written_in`.
    fn can_be_written_in(analysis: &WordAnalysis, case: Case) -> bool {
        let proper = matches!(analysis.item.secondary_pos.as_str(), "Prop" | "Abbrv");
        match case {
            Case::Lower => !proper,
            Case::UpperRootLowerEnding => proper,
            case => case != Case::Mixed,
        }
    }

    /// Whether an item, or the item it refers to, is vulgar. Python: `_is_vulgar`.
    fn is_vulgar(&self, analyzer: &MorphAnalyzer, item: &Item) -> bool {
        let items = &analyzer.words.analyzer.lexicon.items;
        has(item, self.vulgar)
            || item
                .ref_item
                .and_then(|row| items.get(row as usize))
                .is_some_and(|referenced| has(referenced, self.vulgar))
    }

    /// Whether a word is spelled right. It is if one of its analyses, written in the
    /// word's case and with its apostrophe, is the word itself. An error of the
    /// analyzer is returned.
    pub fn check(&self, analyzer: &MorphAnalyzer, word: &str) -> Result<bool, Error> {
        let case = guess_case(&word.chars().collect::<Vec<_>>());
        let apostrophe = apostrophe_of(word);
        Ok(analyzer.parse(word)?.iter().any(|analyzed| {
            let analysis = &analyzed.analysis;
            Self::can_be_written_in(analysis, case)
                && self.formatter.surface_in_case(analysis, case, apostrophe) == word
        }))
    }

    /// The words the analyzer accepts within `MAX_PENALTY` edits of a word, with their
    /// penalties, in the order they're found. An edit that only changes the marks of a
    /// letter costs less than the others. Python: `_candidates`.
    fn candidates(
        &self,
        analyzer: &MorphAnalyzer,
        word: &str,
    ) -> Result<Vec<(String, f64)>, Error> {
        let stripped = strip_apostrophes(word);
        let normalized = normalize(&stripped);
        let case = match guess_case(&word.chars().collect::<Vec<_>>()) {
            Case::Mixed | Case::Lower => Case::Default,
            case => case,
        };
        let apostrophe = apostrophe_of(word);
        let mut penalties: Vec<(String, f64)> = Vec::new();
        let mut places: HashMap<String, usize> = HashMap::new();
        for (candidate, edits) in self.decode(&normalized) {
            for analyzed in analyzer.parse(&candidate)?.iter() {
                let analysis = &analyzed.analysis;
                // Vulgar words pass `check`, but aren't suggested.
                if self.is_vulgar(analyzer, &analysis.item) {
                    continue;
                }
                let surface = self.formatter.surface_in_case(analysis, case, apostrophe);
                if surface.is_empty() {
                    continue;
                }
                let differences = diacritic_differences(&stripped, &surface) as f64;
                let penalty = EDIT_DISTANCE_WEIGHT * (f64::from(edits) - differences).max(0.0)
                    + DIACRITIC_DIFF_WEIGHT * differences;
                match places.get(&surface) {
                    Some(&place) => {
                        if penalty < penalties[place].1 {
                            penalties[place].1 = penalty;
                        }
                    }
                    None => {
                        places.insert(surface.clone(), penalties.len());
                        penalties.push((surface, penalty));
                    }
                }
            }
        }
        Ok(penalties)
    }

    /// The words that a word may be a misspelling of, most likely first. A word's score
    /// is its log probability in `model` minus its scaled edit penalty.
    pub fn suggest(
        &self,
        analyzer: &MorphAnalyzer,
        model: &UnigramModel,
        word: &str,
    ) -> Result<Vec<String>, Error> {
        let scored = self
            .candidates(analyzer, word)?
            .into_iter()
            .map(|(surface, penalty)| {
                let score = model.probability(&surface) - model.scale * penalty;
                (surface, score)
            })
            .collect();
        Ok(ranked(scored))
    }

    /// The suggestions of [`SpellChecker::suggest`], ranked by the words around the
    /// word instead. A word's score is the log probability in `model` of it after
    /// `left` plus that of `right` after it, minus its scaled edit penalty. `None`
    /// is the start or the end of a sentence. Python:
    /// `SpellChecker.suggest_in_context`.
    pub fn suggest_in_context(
        &self,
        analyzer: &MorphAnalyzer,
        model: &BigramModel,
        word: &str,
        left: Option<&str>,
        right: Option<&str>,
    ) -> Result<Vec<String>, Error> {
        let left = left.map_or(model.start, |left| model.index(left));
        let right = right.map_or(model.end, |right| model.index(right));
        let scored = self
            .candidates(analyzer, word)?
            .into_iter()
            .map(|(surface, penalty)| {
                let id = model.index(&surface);
                let probability = model.probability(left, id) + model.probability(id, right);
                (surface, probability - model.scale * penalty)
            })
            .collect();
        Ok(ranked(scored))
    }
}

/// The words, highest score first. The sort is stable, so words with equal scores
/// stay in the order `candidates` found them. Python: `_ranked`.
fn ranked(mut scored: Vec<(String, f64)>) -> Vec<String> {
    scored.sort_by(|a, b| b.1.total_cmp(&a.1));
    scored.into_iter().map(|(surface, _)| surface).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    const MODEL: &str = "log_base\t10.0\twords\t5\n\
        <s>\t-99.0\t-1.0\n\
        </s>\t-1.5\t0.0\n\
        <unk>\t-6.0\t0.0\n\
        kar\t-4.0\t-0.5\n\
        Ankara'da\t-3.0\t-0.25\n\
        0\t3:-2.0\n\
        3\t1:-3.5 3:-1.25\n";

    #[test]
    fn bigram_model_has_its_pairs_and_backs_off_for_others() {
        let model = BigramModel::new(MODEL).unwrap();
        let kar = model.index("KAR");
        assert_eq!(model.probability(model.start, kar), -2.0);
        assert_eq!(model.probability(kar, model.end), -3.5);
        assert_eq!(model.probability(kar, model.index("ANKARA’DA")), -1.25);
        assert_eq!(model.index("kış"), model.unknown);
        assert_eq!(model.probability(kar, model.unknown), -0.5 - 6.0);
    }

    #[test]
    fn bigram_model_without_its_special_words_is_an_error() {
        assert!(BigramModel::new("log_base\t10.0\twords\t1\nkar\t-4.0\t0.0\n").is_err());
        assert!(BigramModel::new("log_base\t10.0\n").is_err());
    }
}
