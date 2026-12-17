//! Reads dictionaries in Zemberek's text format, with lines such as
//! `biyomedikal [P:Adj; A:InverseHarmony]`, and makes the stems of their items.
//!
//! [`read`] returns the items of a dictionary's text as a [`Dictionary`].
//! [`Stems::generate`] returns the stems of one item, each with the graph state it
//! starts at. [`additions`] does both for the items that a [`Lexicon`] doesn't have
//! and returns them as [`Additions`], with the rows they take in the lexicon.
//!
//! Python: `TextLexiconProcessor` in `zeyrek/lexicon.py` reads the items, and
//! `StemTransitionsMapBased` in `zeyrek/morphotactics.py` makes the stems.

use std::collections::HashMap;

use crate::data::{Error, Graph, Item, ItemRow, Lexicon, StateId, error};
use crate::phonetics::{
    self, CANNOT_TERMINATE, EXPECTS_CONSONANT, EXPECTS_VOWEL, LAST_LETTER_CONSONANT,
    LAST_LETTER_VOICELESS_STOP, LAST_LETTER_VOWEL, LAST_VOWEL_BACK, LAST_VOWEL_FRONTAL,
};
use crate::turkish;

const LAST_LETTER_DROPPED: u64 = 1 << 18;
const MODIFIED_PRONOUN: u64 = 1 << 16;
const UNMODIFIED_PRONOUN: u64 = 1 << 17;

/// The value of each primary part of speech, such as "Adj". Python: `PrimaryPos`.
const PRIMARY_POS: [&str; 14] = [
    "Noun", "Adj", "Adv", "Conj", "Interj", "Verb", "Pron", "Num", "Det", "Postp", "Ques", "Dup",
    "Punc", "Unk",
];

/// The secondary parts of speech that a `P:` chunk can name. "None" is one of them,
/// but naming it is an error. Python: `secondary_pos_set`.
const SECONDARY_POS: [&str; 32] = [
    "Unk",
    "Demons",
    "Time",
    "Quant",
    "Ques",
    "Prop",
    "Pers",
    "Reflex",
    "None",
    "Ord",
    "Card",
    "Percent",
    "Ratio",
    "Range",
    "Real",
    "Dist",
    "Clock",
    "Date",
    "Email",
    "Url",
    "Mention",
    "HashTag",
    "Emoticon",
    "RomanNumeral",
    "RegAbbrv",
    "Abbrv",
    "PCDat",
    "PCAcc",
    "PCIns",
    "PCNom",
    "PCGen",
    "PCAbl",
];

/// The ids of the items whose stems `Stems::special` makes.
const SPECIAL_ROOTS: [&str; 17] = [
    "içeri_Noun",
    "içeri_Adj",
    "şura_Noun",
    "bura_Noun",
    "ora_Noun",
    "dışarı_Noun",
    "yukarı_Noun",
    "yukarı_Adj",
    "ileri_Noun",
    "ben_Pron_Pers",
    "sen_Pron_Pers",
    "demek_Verb",
    "yemek_Verb",
    "imek_Verb",
    "birbiri_Pron_Quant",
    "çoğu_Pron_Quant",
    "birçoğu_Pron_Quant",
];

/// The ids of the items whose stems start at a state of their own, with the name of
/// that state. Python: `TurkishMorphotactics.item_root_states`.
const ITEM_ROOT_STATES: [(&str, &str); 14] = [
    ("değil_Verb", "nVerbDegil_S"),
    ("imek_Verb", "imekRoot_S"),
    ("su_Noun", "nounSuRoot_S"),
    ("akarsu_Noun", "nounSuRoot_S"),
    ("aksu_Noun", "nounSuRoot_S"),
    ("karasu_Noun", "nounSuRoot_S"),
    ("tatlısu_Noun", "nounSuRoot_S"),
    ("özsu_Noun", "nounSuRoot_S"),
    ("atıksu_Noun", "nounSuRoot_S"),
    ("pissu_Noun", "nounSuRoot_S"),
    ("bengisu_Noun", "nounSuRoot_S"),
    ("öyle_Adv", "advForVerbDeriv_ST"),
    ("böyle_Adv", "advForVerbDeriv_ST"),
    ("şöyle_Adv", "advForVerbDeriv_ST"),
];

/// The bit of each root attribute. The attribute at index `i` of the names given to
/// [`RootAttributes::new`] is bit `1 << i`, as in the lexicon cache.
pub(crate) struct RootAttributes {
    by_name: HashMap<String, u64>,
    aorist_i: u64,
    aorist_a: u64,
    progressive_vowel_drop: u64,
    passive_in: u64,
    causative_t: u64,
    voicing: u64,
    no_voicing: u64,
    inverse_harmony: u64,
    doubling: u64,
    last_vowel_drop: u64,
    compound_p3sg: u64,
    compound_p3sg_root: u64,
    reflexive: u64,
    reciprocal: u64,
    ext: u64,
    dummy: u64,
    pronunciation_guessed: u64,
    locale_en: u64,
    vulgar: u64,
}

impl RootAttributes {
    pub(crate) fn new(names: &[String]) -> Result<RootAttributes, Error> {
        let by_name: HashMap<String, u64> = names
            .iter()
            .enumerate()
            .map(|(i, name)| (name.clone(), 1 << i))
            .collect();
        let bit = |name: &str| match by_name.get(name) {
            Some(&bit) => Ok(bit),
            None => error(format!("The lexicon has no root attribute {name}")),
        };
        Ok(RootAttributes {
            aorist_i: bit("Aorist_I")?,
            aorist_a: bit("Aorist_A")?,
            progressive_vowel_drop: bit("ProgressiveVowelDrop")?,
            passive_in: bit("Passive_In")?,
            causative_t: bit("Causative_t")?,
            voicing: bit("Voicing")?,
            no_voicing: bit("NoVoicing")?,
            inverse_harmony: bit("InverseHarmony")?,
            doubling: bit("Doubling")?,
            last_vowel_drop: bit("LastVowelDrop")?,
            compound_p3sg: bit("CompoundP3sg")?,
            compound_p3sg_root: bit("CompoundP3sgRoot")?,
            reflexive: bit("Reflexive")?,
            reciprocal: bit("Reciprocal")?,
            ext: bit("Ext")?,
            dummy: bit("Dummy")?,
            pronunciation_guessed: bit("PronunciationGuessed")?,
            locale_en: bit("LocaleEn")?,
            vulgar: bit("Vulgar")?,
            by_name,
        })
    }

    /// The attributes of an `A:` chunk, such as `Voicing, NoQuote`. An unknown name is
    /// an error. Python: `parse_attr_data`.
    fn parse(&self, data: &str) -> Result<u64, Error> {
        let mut result = 0;
        for name in data.split(',').map(strip) {
            match self.by_name.get(name) {
                Some(bit) => result |= bit,
                None => {
                    return error(format!(
                        "Unrecognized attribute data {name} in data chunk:{data}"
                    ));
                }
            }
        }
        Ok(result)
    }

    /// The attributes that make `Stems::modified` change a stem.
    fn modifiers(&self) -> u64 {
        self.doubling
            | self.last_vowel_drop
            | self.progressive_vowel_drop
            | self.inverse_harmony
            | self.voicing
            | self.compound_p3sg
            | self.compound_p3sg_root
    }
}

fn strip(text: &str) -> &str {
    text.trim_matches(turkish::is_python_space)
}

/// An item read from a dictionary, with the data that making its stems needs and
/// [`Item`] doesn't have.
pub(crate) struct Parsed {
    pub item: Item,
    /// The pronunciations after the first one in the `Pr:` chunk, such as `ai` and
    /// `eya` in `AI [Pr:eyay,ai,eya]`.
    pub alternatives: Vec<String>,
    /// The item this one refers to, as an index into [`Dictionary::parsed`].
    pub reference: Option<usize>,
}

/// The items read from a dictionary's text.
/// Python: `TextLexiconProcessor.process_lines`.
pub(crate) struct Dictionary {
    /// Every item read. This includes items with the same id as an earlier item. The
    /// lexicon leaves those out, but other items can refer to them.
    pub parsed: Vec<Parsed>,
    /// The items that go into the lexicon, in order, as indices into `parsed`.
    pub items: Vec<usize>,
}

#[derive(Default)]
struct Metadata<'a> {
    pos: Option<&'a str>,
    attributes: Option<&'a str>,
    reference: Option<&'a str>,
    roots: Option<&'a str>,
    pronunciation: Option<&'a str>,
    index: Option<&'a str>,
}

/// The word of a line and its metadata. A malformed line is an error.
/// Python: `parse_line_data`.
fn parse_line(line: &str) -> Result<(&str, Metadata<'_>), Error> {
    let word = line.split(' ').next().unwrap_or("");
    if word.is_empty() {
        return error(format!("Line {line} has no word data"));
    }
    let mut metadata = Metadata::default();
    let meta = strip(&line[word.len()..]);
    if meta.is_empty() {
        return Ok((word, metadata));
    }
    if !meta.starts_with('[') || !meta.ends_with(']') {
        return error(format!(
            "Malformed metadata, missing brackets. Should be: [metadata]. Line: {line}"
        ));
    }
    let meta = if meta.len() < 2 {
        ""
    } else {
        &meta[1..meta.len() - 1]
    };
    for chunk in meta.split(';') {
        let parts: Vec<&str> = chunk.split(':').map(strip).collect();
        let [key, data] = parts[..] else {
            return error(format!(
                "Line {line} has malformed metadata chunk {chunk}. It should have a ':' symbol."
            ));
        };
        if data.is_empty() {
            return error(format!(
                "Line {line} has malformed metadata chunk {chunk} with no chunk data available"
            ));
        }
        let field = match key {
            "P" => &mut metadata.pos,
            "A" => &mut metadata.attributes,
            "Ref" => &mut metadata.reference,
            "Roots" => &mut metadata.roots,
            "Pr" => &mut metadata.pronunciation,
            "Index" => &mut metadata.index,
            "S" => continue,
            _ => return error(format!("'{key}' is not a valid MetaDataId")),
        };
        *field = Some(data);
    }
    Ok((word, metadata))
}

/// Parses the number of an `Index:` chunk. It takes decimal digits of any script, a
/// leading sign, and single underscores between digits, as Python's `int` does. A
/// number outside `i32` is an error.
fn parse_int(text: &str) -> Result<i32, Error> {
    let invalid = || error(format!("invalid literal for int() with base 10: '{text}'"));
    let stripped = strip(text);
    let (negative, digits) = match stripped.strip_prefix('-') {
        Some(rest) => (true, rest),
        None => (false, stripped.strip_prefix('+').unwrap_or(stripped)),
    };
    if digits.is_empty()
        || digits.starts_with('_')
        || digits.ends_with('_')
        || digits.contains("__")
    {
        return invalid();
    }
    let mut value: i64 = 0;
    for c in digits.chars().filter(|&c| c != '_') {
        let Some(digit) = turkish::decimal_value(c) else {
            return invalid();
        };
        value = value * 10 + i64::from(digit);
        if value > i64::from(i32::MAX) + 1 {
            return error(format!("The index {text} is too large"));
        }
    }
    let value = if negative { -value } else { value };
    i32::try_from(value).or_else(|_| error(format!("The index {text} is too large")))
}

fn is_verb(word: &str) -> bool {
    word.chars().count() > 3
        && (word.ends_with("mek") || word.ends_with("mak"))
        && word
            .chars()
            .next()
            .is_some_and(|c| turkish::LOWER_LETTERS.contains(c))
}

/// A verb without -mek or -mak, or the word itself if it isn't one.
/// Python: `without_infinitive`.
fn without_infinitive(word: &str) -> &str {
    if is_verb(word) {
        &word[..word.len() - 3]
    } else {
        word
    }
}

fn infer_secondary_pos(word: &str) -> &'static str {
    match word.chars().next() {
        Some(c) if turkish::UPPER_LETTERS.contains(c) => "Prop",
        _ => "",
    }
}

/// The values of the primary and secondary parts of speech in a `P:` chunk, such as
/// `Noun,Prop`. A part of speech the chunk doesn't name is inferred from the word.
/// Python: `get_pos_data`.
fn pos_data(pos: Option<&str>, word: &str) -> Result<(&'static str, &'static str), Error> {
    let infer_primary = || if is_verb(word) { "Verb" } else { "Noun" };
    let Some(pos) = pos else {
        return Ok((infer_primary(), infer_secondary_pos(word)));
    };
    let primary_value = |token: &str| PRIMARY_POS.iter().find(|&&p| p == token).copied();
    let secondary_value = |token: &str| SECONDARY_POS.iter().find(|&&s| s == token).copied();
    let tokens: Vec<&str> = pos.split(',').map(strip).collect();
    if tokens.len() > 2 {
        return error(format!(
            "Only two POS tokens are allowed in data chunk: {pos}"
        ));
    }
    for token in &tokens {
        if primary_value(token).is_none() && secondary_value(token).is_none() {
            return error(format!(
                "Unrecognized pos data [{token}] in data chunk: {pos}"
            ));
        }
    }
    let mut primary = None;
    let mut secondary = None;
    for token in &tokens {
        if let Some(value) = primary_value(token) {
            if primary.is_none() {
                primary = Some(value);
                continue;
            }
            if pos != "Pron,Ques" {
                return error(format!("Multiple primary pos in data chunk: {pos}"));
            }
            primary = Some("Pron");
            secondary = Some("Ques");
        } else if let Some(value) = secondary_value(token) {
            if secondary.is_some() {
                return error(format!("Multiple secondary pos in data chunk: {pos}"));
            }
            if value == "None" {
                return error("'None' is not a valid SecondaryPos");
            }
            secondary = Some(value);
        }
    }
    Ok((
        primary.unwrap_or_else(infer_primary),
        secondary.unwrap_or_else(|| infer_secondary_pos(word)),
    ))
}

/// The root of a lemma. It's the lemma in lowercase, without the `-mek` or `-mak` of
/// a verb, circumflexes, apostrophes and dots. Punctuation is its own root.
/// Python: `generate_root`.
fn generate_root(word: &str, primary: &str, english: bool) -> String {
    if primary == "Punc" {
        return word.to_owned();
    }
    let word = if primary == "Verb" {
        without_infinitive(word)
    } else {
        word
    };
    let lowered = if english {
        word.to_lowercase()
    } else {
        turkish::lower(word)
    };
    turkish::normalize_circumflex(&lowered).replace(['\'', '.'], "")
}

fn voice(c: char) -> char {
    match c {
        'ç' => 'c',
        'g' | 'k' => 'ğ',
        'p' => 'b',
        't' => 'd',
        other => other,
    }
}

/// Whether a verb stem is a compound with a verb of one syllable, such as "başvur". Its
/// causative is the one of that verb, "başvurdur", not "başvurt".
/// Python: `is_compound_verb`.
fn is_compound_verb(stem: &str) -> bool {
    ["ol", "gel", "kal", "gör", "bul"]
        .iter()
        .any(|verb| stem.ends_with(verb))
        || COMPOUND_VERBS.contains(&stem)
}

const COMPOUND_VERBS: [&str; 16] = [
    "başvur",
    "dışavur",
    "usavur",
    "elver",
    "sözver",
    "yerver",
    "boşver",
    "koyver",
    "koyuver",
    "salıver",
    "deyiver",
    "devral",
    "feyzal",
    "satınal",
    "yeral",
    "yapadur",
];

impl RootAttributes {
    /// Returns `attributes` with the attributes that a word's pronunciation and parts
    /// of speech imply added. `root` is the word as it's written. Python:
    /// `infer_morphemic_attributes`.
    fn infer(
        &self,
        word: &str,
        root: &str,
        primary: &str,
        secondary: &str,
        mut attributes: u64,
    ) -> Result<u64, Error> {
        let Some(last) = word.chars().next_back() else {
            return error("A dictionary item has no pronunciation");
        };
        let last_is_vowel = turkish::is_vowel(last);
        let vowels = word.chars().filter(|&c| turkish::is_vowel(c)).count();
        let has = |attributes: u64, bit: u64| attributes & bit != 0;
        if primary == "Verb" {
            if last_is_vowel {
                attributes |= self.progressive_vowel_drop | self.passive_in;
            }
            if vowels > 1 && !has(attributes, self.aorist_a) {
                attributes |= self.aorist_i;
            }
            if vowels == 1 && !has(attributes, self.aorist_i) {
                attributes |= self.aorist_a;
            }
            if last == 'l' {
                attributes |= self.passive_in;
            }
            if last_is_vowel || (matches!(last, 'l' | 'r') && vowels > 1 && !is_compound_verb(word))
            {
                attributes |= self.causative_t;
            }
        } else if matches!(primary, "Noun" | "Adj" | "Dup" | "Num") {
            let proper = matches!(secondary, "Prop" | "Abbrv");
            // "antique" is read "antik", but has no written letter to soften.
            let can_soften = root.chars().next_back().is_some_and(|c| voice(c) != c);
            let voiceless_stop = matches!(
                turkish::lower(&last.to_string()).as_str(),
                "ç" | "k" | "p" | "t"
            );
            if vowels > 1
                && can_soften
                && voiceless_stop
                && !proper
                && !has(attributes, self.no_voicing)
                && !has(attributes, self.inverse_harmony)
            {
                attributes |= self.voicing;
            }
            if word.ends_with("nk") || (word.ends_with("og") && vowels > 1) {
                if can_soften && !has(attributes, self.no_voicing) && !proper {
                    attributes |= self.voicing;
                }
            } else if vowels < 2 && !has(attributes, self.voicing) {
                attributes |= self.no_voicing;
            }
        }
        Ok(attributes)
    }
}

/// The id of an item, `lemma_Primary[_Secondary][_index]`, with the values of the
/// parts of speech. An index that isn't positive is left out.
/// Python: `DictionaryItem.generate_id`.
fn item_id(lemma: &str, primary: &str, secondary: &str, index: i32) -> String {
    let mut id = format!("{lemma}_{primary}");
    if !secondary.is_empty() {
        id.push('_');
        id.push_str(secondary);
    }
    if index > 0 {
        id.push('_');
        id.push_str(&index.to_string());
    }
    id
}

struct Processor<'a> {
    attributes: &'a RootAttributes,
    parsed: Vec<Parsed>,
    items: Vec<usize>,
    ids: HashMap<String, usize>,
    lemmas: HashMap<String, Vec<usize>>,
}

impl Processor<'_> {
    /// Adds an item to `parsed` and returns its index. The item also goes into the
    /// lexicon, unless an item with its id is already there. Python: `RootLexicon.add`.
    fn add(&mut self, parsed: Parsed) -> usize {
        let index = self.parsed.len();
        let id = parsed.item.id.clone();
        let lemma = parsed.item.lemma.clone();
        self.parsed.push(parsed);
        if let std::collections::hash_map::Entry::Vacant(entry) = self.ids.entry(id) {
            entry.insert(index);
            self.items.push(index);
            self.lemmas.entry(lemma).or_default().push(index);
        }
        index
    }

    /// Reads the item of a word and its metadata. Python: `_parse_dict_item`.
    fn parse_item(&self, word: &str, metadata: &Metadata) -> Result<Parsed, Error> {
        let (primary, secondary) = pos_data(metadata.pos, word)?;
        let english = metadata
            .attributes
            .is_some_and(|data| data.contains("LocaleEn"));
        let root = generate_root(word, primary, english);
        let mut index = match metadata.index {
            Some(index) => parse_int(index)?,
            None => 0,
        };
        let mut alternatives = Vec::new();
        let guessed = metadata.pronunciation.is_none();
        let pronunciation = match metadata.pronunciation {
            None => {
                let without_hyphens = root.replace('-', "");
                let source = if without_hyphens.is_empty() {
                    &root
                } else {
                    &without_hyphens
                };
                let guess = if primary == "Punc" {
                    Ok("a".to_owned())
                } else if secondary == "Abbrv" {
                    turkish::guess_for_abbreviation(source)
                } else if turkish::contains_vowel(source) {
                    Ok(turkish::replace_english_letters(source))
                } else if secondary == "Prop" && source.contains('y') {
                    // "Lynn" is read "linn", not letter by letter.
                    Ok(turkish::replace_english_letters(source).replace('y', "i"))
                } else {
                    turkish::letter_pronunciation(source)
                };
                guess.or_else(|_| error(format!("The number in {word} is too large")))?
            }
            Some(pronunciation) => {
                let lowered = if english {
                    pronunciation.to_lowercase()
                } else {
                    turkish::lower(pronunciation)
                };
                let mut parts = lowered
                    .split(',')
                    .map(strip)
                    .filter(|p| !p.is_empty())
                    .map(|p| {
                        if primary == "Verb" {
                            without_infinitive(p)
                        } else {
                            p
                        }
                    });
                let Some(first) = parts.next() else {
                    return error(format!("{word} has an empty pronunciation"));
                };
                alternatives = parts.map(str::to_owned).collect();
                first.to_owned()
            }
        };
        let given = match metadata.attributes {
            Some(data) => self.attributes.parse(data)?,
            None => 0,
        };
        let mut attributes =
            self.attributes
                .infer(&pronunciation, &root, primary, secondary, given)?;
        if guessed && matches!(secondary, "Prop" | "Abbrv") {
            attributes |= self.attributes.pronunciation_guessed;
        }
        loop {
            let id = item_id(word, primary, secondary, index);
            match self.ids.get(&id) {
                Some(&existing)
                    if (self.parsed[existing].item.attributes ^ attributes)
                        & !self.attributes.pronunciation_guessed
                        != 0 =>
                {
                    index += 1;
                }
                _ => break,
            }
        }
        Ok(Parsed {
            item: Item {
                id: item_id(word, primary, secondary, index),
                lemma: word.to_owned(),
                root,
                pronunciation,
                primary_pos: primary.to_owned(),
                secondary_pos: secondary.to_owned(),
                attributes,
                index,
                ref_item: None,
            },
            alternatives,
            reference: None,
        })
    }

    /// Reads every line of a dictionary's text and skips blank lines and comments.
    /// Lines with a `Ref:` or `Roots:` chunk are read after all the others.
    /// Python: `process_lines`.
    fn process(mut self, lines: &str) -> Result<Dictionary, Error> {
        let mut late = Vec::new();
        for line in lines.split('\n') {
            let line = strip(line);
            if line.is_empty() || line.starts_with("##") {
                continue;
            }
            let (word, metadata) = parse_line(line)?;
            if metadata.reference.is_none() && metadata.roots.is_none() {
                let parsed = self.parse_item(word, &metadata)?;
                self.add(parsed);
            } else {
                late.push((word, metadata));
            }
        }
        for (word, metadata) in &late {
            self.late_entry(word, metadata)?;
        }
        Ok(Dictionary {
            parsed: self.parsed,
            items: self.items,
        })
    }

    /// The key that puts the items a compound can end in, best first: nouns before other
    /// words, and verbs last. Python: `reference_order`.
    fn reference_order(&self, index: usize) -> (bool, u8, i32) {
        let item = &self.parsed[index].item;
        let part_of_speech = match (item.primary_pos.as_str(), item.secondary_pos.as_str()) {
            ("Noun", "") => 0,
            ("Noun", _) => 1,
            ("Verb", _) => 3,
            _ => 2,
        };
        (
            item.attributes & self.attributes.dummy != 0,
            part_of_speech,
            item.index,
        )
    }

    /// Reads a line with a `Ref:` or `Roots:` chunk.
    /// Python: `_process_late_entries`, for one entry.
    fn late_entry(&mut self, word: &str, metadata: &Metadata) -> Result<(), Error> {
        if let Some(reference) = metadata.reference {
            let reference = if reference.contains('_') {
                reference.to_owned()
            } else {
                format!("{reference}_Noun")
            };
            let mut parsed = self.parse_item(word, metadata)?;
            parsed.reference = self.ids.get(&reference).copied();
            self.add(parsed);
        }
        // A `Roots:` chunk marks a compound with P3sg in it, such as
        // "atkuyruğu [Roots:at-kuyruk]". It adds the compound and an item for its
        // root, "atkuyruk".
        let Some(roots) = metadata.roots else {
            return Ok(());
        };
        let (primary, secondary) = pos_data(metadata.pos, word)?;
        let item = match self.ids.get(&item_id(word, primary, secondary, 0)) {
            Some(&item) => item,
            None => {
                let parsed = self.parse_item(word, metadata)?;
                self.add(parsed)
            }
        };
        let root = turkish::normalize_circumflex(&roots.replace('-', ""));
        let last = roots.split_once('-').map_or(roots, |(_, last)| last);
        let referenced = self
            .lemmas
            .get(last)
            .and_then(|items| items.iter().min_by_key(|&&i| self.reference_order(i)));
        let (primary, secondary) = {
            let item = &self.parsed[item].item;
            (item.primary_pos.clone(), item.secondary_pos.clone())
        };
        let mut attributes = match referenced {
            Some(&referenced) => self.parsed[referenced].item.attributes,
            None => {
                let (pos_primary, pos_secondary) = pos_data(metadata.pos, word)?;
                self.attributes
                    .infer(&root, &root, pos_primary, pos_secondary, 0)?
            }
        };
        let a = self.attributes;
        attributes |= a.compound_p3sg_root;
        attributes |= self.parsed[item].item.attributes & (a.ext | a.vulgar);
        attributes |= a.dummy;
        attributes &= !a.voicing;
        let mut index = 0;
        while self
            .ids
            .contains_key(&item_id(&root, &primary, &secondary, index))
        {
            index += 1;
        }
        self.add(Parsed {
            item: Item {
                id: item_id(&root, &primary, &secondary, index),
                lemma: root.clone(),
                root: root.clone(),
                pronunciation: root,
                primary_pos: primary,
                secondary_pos: secondary,
                attributes,
                index,
                ref_item: None,
            },
            alternatives: Vec::new(),
            reference: Some(item),
        });
        Ok(())
    }
}

/// Reads the items of a dictionary's text. A malformed line is an error.
pub(crate) fn read(text: &str, attributes: &RootAttributes) -> Result<Dictionary, Error> {
    Processor {
        attributes,
        parsed: Vec::new(),
        items: Vec::new(),
        ids: HashMap::new(),
        lemmas: HashMap::new(),
    }
    .process(text)
}

/// A stem of an item: its surface, the graph state it starts at, and its phonetic
/// attributes. Python: `StemTransition`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct NewStem {
    pub surface: String,
    pub state: StateId,
    pub attributes: u64,
}

/// Makes the stems of items. Each stem starts at a state of the graph given to
/// [`Stems::new`].
pub(crate) struct Stems<'a> {
    attributes: &'a RootAttributes,
    states: HashMap<&'a str, StateId>,
}

impl<'a> Stems<'a> {
    pub(crate) fn new(graph: &'a Graph, attributes: &'a RootAttributes) -> Stems<'a> {
        let states = graph
            .states
            .iter()
            .enumerate()
            .map(|(i, state)| (state.name.as_str(), i as StateId))
            .collect();
        Stems { attributes, states }
    }

    fn state(&self, name: &str) -> Result<StateId, Error> {
        match self.states.get(name) {
            Some(&state) => Ok(state),
            None => error(format!("The graph has no state {name}")),
        }
    }

    /// The state that a stem of `item` with these phonetic attributes starts at.
    /// Python: `get_root_state`.
    fn root_state(&self, item: &Item, phonetic: u64) -> Result<StateId, Error> {
        if let Some((_, state)) = ITEM_ROOT_STATES.iter().find(|(id, _)| *id == item.id) {
            return self.state(state);
        }
        let a = self.attributes;
        let has = |bit: u64| item.attributes & bit != 0;
        let name = if phonetic & LAST_LETTER_DROPPED != 0 {
            "verbRoot_VowelDrop_S"
        } else if has(a.reciprocal) {
            "vImplicitRecipRoot_S"
        } else if has(a.reflexive) {
            "vImplicitReflexRoot_S"
        } else if has(a.compound_p3sg_root) {
            "nounCompoundRoot_S"
        } else {
            match (item.primary_pos.as_str(), item.secondary_pos.as_str()) {
                ("Noun", "Prop" | "Email" | "Url" | "HashTag" | "Mention") => "nounProper_S",
                ("Noun", "Abbrv") => "nounAbbrv_S",
                ("Noun", "Emoticon" | "RomanNumeral") => "nounNoSuffix_S",
                ("Noun", _) => "noun_S",
                ("Adj", _) => "adjectiveRoot_ST",
                ("Pron", "Pers") => "pronPers_S",
                ("Pron", "Demons") => "pronDemons_S",
                ("Pron", "Ques") => "pronQues_S",
                ("Pron", "Reflex") => "pronReflex_S",
                ("Pron", _) => "pronQuant_S",
                ("Adv", _) => "advRoot_ST",
                ("Conj", _) => "conjRoot_ST",
                ("Ques", _) => "questionRoot_S",
                ("Interj", _) => "interjRoot_ST",
                ("Verb", _) => "verbRoot_S",
                ("Punc", _) => "puncRoot_ST",
                ("Det", _) => "detRoot_ST",
                ("Postp", _) => "postpRoot_ST",
                ("Num", _) => "numeralRoot_ST",
                ("Dup", _) => "dupRoot_ST",
                _ => "noun_S",
            }
        };
        self.state(name)
    }

    /// Returns the stems of an item. `reference` is the item it refers to, if any.
    /// Python: `generate_transitions`.
    pub(crate) fn generate(
        &self,
        parsed: &Parsed,
        reference: Option<&Parsed>,
    ) -> Result<Vec<NewStem>, Error> {
        let item = &parsed.item;
        if SPECIAL_ROOTS.contains(&item.id.as_str()) {
            return self.special(item);
        }
        let variant = self.unmodified_last_vowel_drop_variant(item, reference);
        let stems = if item.attributes & self.attributes.modifiers() != 0 {
            let mut stems = self.modified(item)?;
            // The variant "avuç [Index:1; Ref:avuç_Noun]" keeps only its voiced stem
            // "avuc": "avuç" is already a stem of avuç_Noun.
            if variant && item.attributes & self.attributes.voicing != 0 && stems.len() == 2 {
                stems.remove(0);
            }
            stems
        } else {
            let mut phonetic = phonetics::calculate(&item.pronunciation, 0);
            if variant {
                phonetic |= EXPECTS_VOWEL | CANNOT_TERMINATE;
            }
            vec![NewStem {
                surface: item.root.clone(),
                state: self.root_state(item, phonetics::calculate(&item.pronunciation, 0))?,
                attributes: phonetic,
            }]
        };
        self.spelling_variants(parsed, stems)
    }

    /// Whether the item is the variant that keeps the vowel of a word that drops it,
    /// such as "keşif [Index:1; Ref:keşif_Noun]", which makes "keşifi" beside "keşfi". Python:
    /// `is_unmodified_last_vowel_drop_variant`.
    fn unmodified_last_vowel_drop_variant(&self, item: &Item, reference: Option<&Parsed>) -> bool {
        let drops = self.attributes.last_vowel_drop;
        reference.is_some_and(|reference| {
            let reference = &reference.item;
            reference.attributes & drops != 0
                && item.attributes & drops == 0
                && item.root == reference.root
        })
    }

    /// Returns `stems` with the stems of the item's other pronunciations added. For an
    /// English item, it also adds the stems of its Turkish spellings.
    /// Python: `add_spelling_variants`.
    fn spelling_variants(
        &self,
        parsed: &Parsed,
        stems: Vec<NewStem>,
    ) -> Result<Vec<NewStem>, Error> {
        let item = &parsed.item;
        let english = item.attributes & self.attributes.locale_en != 0;
        if parsed.alternatives.is_empty() && !english {
            return Ok(stems);
        }
        let mut result: Vec<NewStem> = Vec::new();
        // Two stems of one item are the same when their surfaces and attributes are.
        let push = |result: &mut Vec<NewStem>, stem: NewStem| {
            let same = |s: &NewStem| s.surface == stem.surface && s.attributes == stem.attributes;
            if !result.iter().any(same) {
                result.push(stem);
            }
        };
        for stem in stems {
            push(&mut result, stem);
        }
        for pronunciation in &parsed.alternatives {
            let attributes = phonetics::calculate(pronunciation, 0) | CANNOT_TERMINATE;
            let stem = NewStem {
                surface: item.root.clone(),
                state: self.root_state(item, attributes)?,
                attributes,
            };
            push(&mut result, stem);
        }
        if english {
            let turkish = turkish::normalize_circumflex(&turkish::lower(&item.lemma))
                .replace(['\'', '.'], "");
            let length = turkish.chars().count();
            for stem in result.clone() {
                let mut surfaces = vec![stem.surface.replace('i', "ı")];
                if length == stem.surface.chars().count() {
                    surfaces.push(turkish.clone());
                }
                surfaces.sort();
                surfaces.dedup();
                for surface in surfaces {
                    if surface != stem.surface {
                        let variant = NewStem {
                            surface,
                            ..stem.clone()
                        };
                        push(&mut result, variant);
                    }
                }
            }
        }
        Ok(result)
    }

    /// Returns the stem of an item and the stem its attributes change it to, such as
    /// "kitab" for "kitap". If the two are the same, it returns one.
    /// Python: `generate_modified_root_nodes`.
    fn modified(&self, item: &Item) -> Result<Vec<NewStem>, Error> {
        let a = self.attributes;
        // The stem changes as it's written, and its sounds as it's read: "tweetle" is
        // "tweetl" in "tweetliyor", with the vowels of "tvitl".
        let mut letters: Vec<char> = item.root.chars().collect();
        let mut original = phonetics::calculate(&item.pronunciation, 0);
        let mut modified = original;
        let mut unmodified_state = None;
        let mut modified_state = None;
        let short = || error(format!("The root of {} is too short", item.id));
        for bit in (0..64).map(|i| 1u64 << i) {
            if item.attributes & bit == 0 {
                continue;
            }
            if bit == a.voicing {
                // This is the last letter of the root, even if a vowel drop already
                // changed `letters`.
                let Some(last) = item.root.chars().next_back() else {
                    return short();
                };
                let mut voiced = voice(last);
                if last == voiced {
                    return error(format!(
                        "Voicing letter is not proper in {}: {last} - {voiced}",
                        item.lemma
                    ));
                }
                if item.lemma.ends_with("nk") {
                    voiced = 'g';
                }
                let Some(letter) = letters.last_mut() else {
                    return short();
                };
                *letter = voiced;
                modified &= !LAST_LETTER_VOICELESS_STOP;
                // A name keeps its last letter before an apostrophe: "Kürdü", "Kürt'ü".
                if item.secondary_pos != "Prop" {
                    original |= EXPECTS_CONSONANT;
                }
                modified |= EXPECTS_VOWEL | CANNOT_TERMINATE;
            } else if bit == a.doubling {
                let Some(&last) = letters.last() else {
                    return short();
                };
                letters.push(last);
                original |= EXPECTS_CONSONANT;
                modified |= EXPECTS_VOWEL | CANNOT_TERMINATE;
            } else if bit == a.last_vowel_drop {
                let Some(&last) = letters.last() else {
                    return short();
                };
                if turkish::is_vowel(last) {
                    letters.pop();
                    modified |= EXPECTS_CONSONANT | CANNOT_TERMINATE;
                } else {
                    if letters.len() < 2 {
                        return short();
                    }
                    letters.remove(letters.len() - 2);
                    if item.primary_pos != "Verb" {
                        original |= EXPECTS_CONSONANT;
                    } else {
                        unmodified_state = Some(self.state("verbLastVowelDropUnmodRoot_S")?);
                        modified_state = Some(self.state("verbLastVowelDropModRoot_S")?);
                    }
                }
                modified |= EXPECTS_VOWEL | CANNOT_TERMINATE;
            } else if bit == a.inverse_harmony {
                original = (original | LAST_VOWEL_FRONTAL) & !LAST_VOWEL_BACK;
                modified = (modified | LAST_VOWEL_FRONTAL) & !LAST_VOWEL_BACK;
            } else if bit == a.progressive_vowel_drop && letters.len() > 1 {
                letters.pop();
                let mut shortened = item.pronunciation.clone();
                shortened.pop();
                if turkish::contains_vowel(&shortened) {
                    modified = phonetics::calculate(&shortened, 0);
                } else {
                    modified = (modified | LAST_LETTER_CONSONANT) & !LAST_LETTER_VOWEL;
                }
                modified |= LAST_LETTER_DROPPED;
            }
        }
        let original = NewStem {
            surface: item.root.clone(),
            state: match unmodified_state {
                Some(state) => state,
                None => self.root_state(item, original)?,
            },
            attributes: original,
        };
        let modified = NewStem {
            surface: letters.into_iter().collect(),
            state: match modified_state {
                Some(state) => state,
                None => self.root_state(item, modified)?,
            },
            attributes: modified,
        };
        // Two stems of one item are the same when their surfaces and attributes are.
        if original.surface == modified.surface && original.attributes == modified.attributes {
            Ok(vec![original])
        } else {
            Ok(vec![original, modified])
        }
    }

    /// Returns the stems of the items in [`SPECIAL_ROOTS`]. Their stems change in ways
    /// their attributes don't describe, such as "ban" for "ben" in "bana".
    /// Python: `handle_special_roots`.
    fn special(&self, item: &Item) -> Result<Vec<NewStem>, Error> {
        let calculate = |surface: &str| phonetics::calculate(surface, 0);
        let original = calculate(&item.pronunciation);
        let stem = |surface: &str, state: StateId, attributes: u64| NewStem {
            surface: surface.to_owned(),
            state,
            attributes,
        };
        let root = item.root.as_str();
        let stems = match item.id.as_str() {
            "içeri_Noun" | "içeri_Adj" | "dışarı_Noun" | "yukarı_Noun" | "ileri_Noun"
            | "yukarı_Adj" | "şura_Noun" | "bura_Noun" | "ora_Noun" => {
                let state = match item.primary_pos.as_str() {
                    "Noun" => self.state("nounLastVowelDropRoot_S")?,
                    "Adj" | "Postp" => self.state("adjLastVowelDropRoot_S")?,
                    _ => return error(format!("No root morpheme state found for {}", item.id)),
                };
                let end = root.char_indices().next_back().map_or(0, |(i, _)| i);
                let shortened = &root[..end];
                vec![
                    stem(root, self.root_state(item, original)?, original),
                    stem(
                        shortened,
                        state,
                        calculate(shortened) | EXPECTS_CONSONANT | CANNOT_TERMINATE,
                    ),
                ]
            }
            "ben_Pron_Pers" | "sen_Pron_Pers" => {
                let modified = if item.lemma == "ben" { "ban" } else { "san" };
                vec![
                    stem(
                        root,
                        self.root_state(item, original)?,
                        original | UNMODIFIED_PRONOUN,
                    ),
                    stem(
                        modified,
                        self.state("pronPers_Mod_S")?,
                        calculate(modified) | MODIFIED_PRONOUN,
                    ),
                ]
            }
            "demek_Verb" | "yemek_Verb" => {
                let state = self.state("vDeYeRoot_S")?;
                let modified = if item.lemma == "demek" { "di" } else { "yi" };
                vec![
                    stem(root, state, original),
                    stem(modified, state, calculate(modified)),
                ]
            }
            "imek_Verb" => vec![stem(root, self.state("imekRoot_S")?, original)],
            id => {
                let modified = match id {
                    "birbiri_Pron_Quant" => "birbir",
                    "çoğu_Pron_Quant" => "çok",
                    _ => "birçok",
                };
                vec![
                    stem(
                        root,
                        self.state("pronQuant_S")?,
                        original | UNMODIFIED_PRONOUN,
                    ),
                    stem(
                        modified,
                        self.state("pronQuantModified_S")?,
                        calculate(modified) | MODIFIED_PRONOUN,
                    ),
                ]
            }
        };
        Ok(stems)
    }
}

/// The items of a dictionary that a lexicon doesn't have, and their stems.
pub(crate) struct Additions {
    pub items: Vec<Item>,
    /// Each stem, with the row of its item.
    pub stems: Vec<(NewStem, ItemRow)>,
}

/// Reads a dictionary's text and returns the items that `lexicon` doesn't have, with
/// their stems. The new items take the rows after the lexicon's own, in the order
/// they're read. Python: `MorphAnalyzer.add_dictionary`.
pub(crate) fn additions(text: &str, lexicon: &Lexicon, graph: &Graph) -> Result<Additions, Error> {
    let attributes = RootAttributes::new(&lexicon.root_attributes)?;
    let dictionary = read(text, &attributes)?;
    let generator = Stems::new(graph, &attributes);
    let new: Vec<usize> = dictionary
        .items
        .iter()
        .copied()
        .filter(|&i| {
            !lexicon
                .rows_by_id
                .contains_key(&dictionary.parsed[i].item.id)
        })
        .collect();
    let rows: HashMap<&str, ItemRow> = new
        .iter()
        .enumerate()
        .map(|(k, &i)| {
            let row = (lexicon.items.len() + k) as ItemRow;
            (dictionary.parsed[i].item.id.as_str(), row)
        })
        .collect();
    let row_of = |id: &str| rows.get(id).or_else(|| lexicon.rows_by_id.get(id)).copied();
    let mut additions = Additions {
        items: Vec::with_capacity(new.len()),
        stems: Vec::new(),
    };
    for &i in &new {
        let parsed = &dictionary.parsed[i];
        let reference = parsed.reference.map(|r| &dictionary.parsed[r]);
        let row = row_of(&parsed.item.id).expect("a row for each new item");
        for stem in generator.generate(parsed, reference)? {
            additions.stems.push((stem, row));
        }
        let mut item = parsed.item.clone();
        item.ref_item = reference.and_then(|r| row_of(&r.item.id));
        additions.items.push(item);
    }
    Ok(additions)
}

#[cfg(all(test, feature = "bundled"))]
mod tests {
    use super::*;
    use crate::Analyzer;

    const DICTIONARIES: [&str; 6] = [
        "master-dictionary.dict",
        "non-tdk.dict",
        "proper.dict",
        "proper-from-corpus.dict",
        "abbreviations.dict",
        "person-names.dict",
    ];

    fn default_text() -> String {
        let folder = concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../src/zeyrek/resources/tr/"
        );
        DICTIONARIES
            .iter()
            .map(|name| std::fs::read_to_string(format!("{folder}{name}")).unwrap())
            .collect::<Vec<_>>()
            .join("\n")
    }

    /// The default dictionaries give the items and stems of the lexicon cache, in the
    /// same order. zeyrek builds the cache from these dictionaries.
    #[test]
    fn the_default_dictionaries_give_the_lexicon_cache() {
        let analyzer = Analyzer::bundled(false).unwrap();
        let cache = &analyzer.lexicon;
        let empty = Lexicon {
            items: Vec::new(),
            rows_by_id: HashMap::new(),
            stems: Vec::new(),
            stems_by_surface: HashMap::new(),
            root_attributes: cache.root_attributes.clone(),
            secondary_pos: cache.secondary_pos.clone(),
            secondary_pos_names: cache.secondary_pos_names.clone(),
            dummy: cache.dummy,
            locale_en: cache.locale_en,
        };
        let additions = additions(&default_text(), &empty, &analyzer.graph).unwrap();
        assert_eq!(additions.items.len(), cache.items.len());
        for (made, cached) in additions.items.iter().zip(&cache.items) {
            assert_eq!(
                (
                    &made.id,
                    &made.lemma,
                    &made.root,
                    &made.pronunciation,
                    &made.primary_pos,
                    &made.secondary_pos,
                    made.attributes,
                    made.index,
                    made.ref_item,
                ),
                (
                    &cached.id,
                    &cached.lemma,
                    &cached.root,
                    &cached.pronunciation,
                    &cached.primary_pos,
                    &cached.secondary_pos,
                    cached.attributes,
                    cached.index,
                    cached.ref_item,
                ),
            );
        }
        assert_eq!(additions.stems.len(), cache.stems.len());
        for (row, ((made, item), cached)) in additions.stems.iter().zip(&cache.stems).enumerate() {
            assert_eq!(
                (&*made.surface, made.state, made.attributes, *item),
                (
                    &*cached.surface,
                    analyzer.graph.stem_states[row],
                    cached.attributes,
                    cached.item
                ),
                "stem {row} of {}",
                cache.items[cached.item as usize].id
            );
        }
    }

    #[test]
    fn lines_without_metadata_are_nouns_or_verbs() {
        let analyzer = Analyzer::bundled(false).unwrap();
        let text = "zıpzıplamak\nZıpırgül\nblorg\n## a comment\n\n";
        let additions = additions(text, &analyzer.lexicon, &analyzer.graph).unwrap();
        let ids: Vec<&str> = additions.items.iter().map(|i| i.id.as_str()).collect();
        assert_eq!(
            ids,
            ["zıpzıplamak_Verb", "Zıpırgül_Noun_Prop", "blorg_Noun"]
        );
        assert_eq!(additions.items[0].root, "zıpzıpla");
    }

    #[test]
    fn malformed_lines_are_errors() {
        let analyzer = Analyzer::bundled(false).unwrap();
        for text in [
            "kelime [P:Noun",
            "kelime [P Noun]",
            "kelime [P:Yok]",
            "kelime [A:Yok]",
        ] {
            assert!(
                additions(text, &analyzer.lexicon, &analyzer.graph).is_err(),
                "{text}"
            );
        }
    }
}
