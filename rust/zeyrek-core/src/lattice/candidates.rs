//! The candidate spellings of a token, from the analyses of an analyzer of informal
//! Turkish that ignores diacritics. Python: `_Candidate` and `_Morphology` in
//! `zeyrek/lattice_deasciifier.py`.

use std::collections::HashMap;
use std::num::NonZeroUsize;
use std::ops::Deref;
use std::sync::Mutex;

use lru::LruCache;

use super::model::LexiconPriors;
use super::scores::hash_string;
use super::text::{
    Casing, JString, Token, ascii_lower, contains_circumflex, detect_casing, has_letter_elongation,
    high_vowel, is, is_camel_case, is_compatible, is_digit, is_front_vowel, is_rounded_vowel,
    is_vowel, j, restore_numeral_apostrophe, spoken_number_stem, squeeze_elongations, to_string,
    unsqueeze, vowel_index,
};
use crate::{Analysis, Analyzer, Item, POS_MORPHEMES, spelling, turkish, words};

/// Zemberek's `PrimaryPos`, in its order, which the features use.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Pos {
    Noun,
    Adjective,
    Adverb,
    Conjunction,
    Interjection,
    Verb,
    Pronoun,
    Numeral,
    Determiner,
    PostPositive,
    Question,
    Duplicator,
    Punctuation,
    Unknown,
}

const POSES: [(Pos, &str); 14] = [
    (Pos::Noun, "Noun"),
    (Pos::Adjective, "Adj"),
    (Pos::Adverb, "Adv"),
    (Pos::Conjunction, "Conj"),
    (Pos::Interjection, "Interj"),
    (Pos::Verb, "Verb"),
    (Pos::Pronoun, "Pron"),
    (Pos::Numeral, "Num"),
    (Pos::Determiner, "Det"),
    (Pos::PostPositive, "Postp"),
    (Pos::Question, "Ques"),
    (Pos::Duplicator, "Dup"),
    (Pos::Punctuation, "Punc"),
    (Pos::Unknown, "Unk"),
];

impl Pos {
    fn of(value: &str) -> Pos {
        POSES
            .iter()
            .find(|(_, v)| *v == value)
            .map_or(Pos::Unknown, |&(pos, _)| pos)
    }

    fn value(self) -> &'static str {
        POSES[self as usize].1
    }
}

const CASES: [&str; 7] = ["Acc", "Dat", "Loc", "Abl", "Gen", "Ins", "Equ"];
const POSSESSIVES: [&str; 6] = ["P1sg", "P2sg", "P3sg", "P1pl", "P2pl", "P3pl"];
const PROPER_NOUN: &str = "Prop";
const ABBREVIATION: &str = "Abbrv";

/// What a candidate's analysis says. A candidate without one is out of vocabulary.
#[derive(Clone, Debug)]
pub(super) struct Tags {
    pub(super) pos: Pos,
    /// The value of the item's secondary part of speech, such as "Prop", or "".
    pub(super) secondary_pos: String,
    pub(super) last_group_pos: Pos,
    pub(super) case: &'static str,
    pub(super) possessive: &'static str,
    pub(super) plural: bool,
    pub(super) informal: bool,
    pub(super) negative_or_imperative: bool,
    pub(super) question: bool,
    pub(super) oov: bool,
    /// How many characters at the start keep the token's letters.
    pub(super) foreign_stem: usize,
    pub(super) group_count: usize,
}

impl Default for Tags {
    fn default() -> Tags {
        Tags {
            pos: Pos::Unknown,
            secondary_pos: String::new(),
            last_group_pos: Pos::Unknown,
            case: "Nom",
            possessive: "Pnon",
            plural: false,
            informal: false,
            negative_or_imperative: false,
            question: false,
            oov: true,
            foreign_stem: 0,
            group_count: 1,
        }
    }
}

/// A spelling of a token, with what its analysis says and the hashes its features are
/// made of.
#[derive(Clone, Debug)]
pub(super) struct Candidate {
    pub(super) surface: JString,
    pub(super) lemma: JString,
    tags: Tags,
    pub(super) surface_hash: u64,
    pub(super) lemma_hash: u64,
    pub(super) base_lemma_hash: u64,
    pub(super) morph_tag_hash: u64,
    pub(super) case_hash: u64,
    /// The class of the surface's last vowel: 1 for a and ı, 2 for e, i, â and î, 3
    /// for o and u, 4 for ö, ü and û, or 0 without a vowel.
    pub(super) vowel_harmony: u64,
    pub(super) content_word: bool,
}

impl Deref for Candidate {
    type Target = Tags;

    fn deref(&self) -> &Tags {
        &self.tags
    }
}

fn last_vowel_harmony(word: &[u16]) -> u64 {
    for &c in word.iter().rev() {
        match char::from_u32(u32::from(c)) {
            Some('a' | 'ı') => return 1,
            Some('e' | 'i' | 'â' | 'î') => return 2,
            Some('o' | 'u') => return 3,
            Some('ö' | 'ü' | 'û') => return 4,
            _ => {}
        }
    }
    0
}

impl Candidate {
    pub(super) fn new(surface: JString, lemma: JString, tags: Tags) -> Candidate {
        let lemma_hash = hash_string(&lemma);
        let base_lemma = super::text::strip_circumflex(&lemma);
        let base_lemma_hash = if base_lemma == lemma {
            lemma_hash
        } else {
            hash_string(&base_lemma)
        };
        let morph_tag = if tags.oov {
            "OOV".to_owned()
        } else {
            let secondary = if tags.secondary_pos.is_empty() {
                "None"
            } else {
                &tags.secondary_pos
            };
            let mut tag = [
                tags.pos.value(),
                secondary,
                tags.last_group_pos.value(),
                tags.case,
                tags.possessive,
            ]
            .join(":");
            if tags.plural {
                tag.push_str(":PL");
            }
            if tags.negative_or_imperative {
                tag.push_str(":NEG");
            }
            if tags.question {
                tag.push_str(":Q");
            }
            tag
        };
        let content_word = if surface.len() < 3 {
            false
        } else if tags.oov {
            surface.len() >= 4
        } else {
            matches!(
                tags.pos,
                Pos::Noun | Pos::Verb | Pos::Adjective | Pos::Adverb
            )
        };
        Candidate {
            surface_hash: hash_string(&surface),
            lemma_hash,
            base_lemma_hash,
            morph_tag_hash: hash_string(&j(&morph_tag)),
            case_hash: hash_string(&j(tags.case)),
            vowel_harmony: last_vowel_harmony(&surface),
            content_word,
            surface,
            lemma,
            tags,
        }
    }

    /// A word the lexicon doesn't have, written as it is.
    pub(super) fn unknown(surface: JString, foreign_stem: usize) -> Candidate {
        Candidate::new(
            surface.clone(),
            surface,
            Tags {
                foreign_stem,
                ..Tags::default()
            },
        )
    }

    /// The start and end of a sentence.
    pub(super) fn boundary() -> Candidate {
        Candidate::new(
            j("<s>"),
            j("<s>"),
            Tags {
                group_count: 0,
                ..Tags::default()
            },
        )
    }

    fn abbreviation(surface: &str) -> Candidate {
        Candidate::new(
            j(surface),
            j(surface),
            Tags {
                pos: Pos::Noun,
                secondary_pos: ABBREVIATION.to_owned(),
                last_group_pos: Pos::Noun,
                oov: false,
                ..Tags::default()
            },
        )
    }

    fn with_surface(&self, surface: JString, informal: bool, question: bool) -> Candidate {
        Candidate::new(
            surface,
            self.lemma.clone(),
            Tags {
                informal,
                question,
                oov: false,
                foreign_stem: 0,
                ..self.tags.clone()
            },
        )
    }

    pub(super) fn is_proper_noun(&self) -> bool {
        self.secondary_pos == PROPER_NOUN
    }

    pub(super) fn is_abbreviation(&self) -> bool {
        self.secondary_pos == ABBREVIATION
    }
}

pub(super) fn add_if_new(candidates: &mut Vec<Candidate>, candidate: Candidate) -> bool {
    if candidates.iter().any(|c| c.surface == candidate.surface) {
        return false;
    }
    candidates.push(candidate);
    true
}

/// Whether every analysis is long, a reduplication or an abbreviation.
pub(super) fn is_obscure_only(candidates: &[Candidate]) -> bool {
    !candidates
        .iter()
        .any(|c| c.group_count <= 3 && c.pos != Pos::Duplicator && !c.is_abbreviation())
}

/// A regular noun for each last vowel and ending (a vowel, a voiced consonant, a
/// voiceless one), whose analysis gives the suffixes after a word the lexicon doesn't
/// have.
const PROTOTYPE_STEMS: [[&str; 3]; 8] = [
    ["oda", "dal", "at"],
    ["kale", "bel", "et"],
    ["kapı", "kıl", "kış"],
    ["kedi", "dil", "iş"],
    ["koro", "kol", "not"],
    ["banliyö", "göl", "çöp"],
    ["kutu", "kul", "kuş"],
    ["ütü", "gül", "üç"],
];
const GLUED_CLITICS: [&str; 18] = [
    "misiniz", "musunuz", "miyiz", "muyuz", "miyim", "muyum", "misin", "musun", "midir", "mudur",
    "miydi", "muydu", "mi", "mu", "da", "de", "ta", "te",
];
/// Prefixes of the dictionaries' proper nouns that start with a Turkish "I", such as
/// "Isparta". Others that start with "ı" are English names lowercased as Turkish, such
/// as "ıstanbul".
const DOTLESS_PROPER_PREFIXES: [&str; 16] = [
    "ığ",
    "ıhl",
    "ıld",
    "ılgaz",
    "ılgın",
    "ılı",
    "ırak",
    "ıraz",
    "ırg",
    "ırmak",
    "ısfahan",
    "ısparta",
    "ıstranca",
    "ıstıranca",
    "ışı",
    "ıtr",
];

fn lower(word: &str) -> JString {
    j(&spelling::lower(word))
}

/// What the candidates need from an analysis.
struct Parsed<'a> {
    item: &'a Item,
    /// The stem as the word has it.
    stem: JString,
    ids: Vec<&'a str>,
    group_count: usize,
    last_group_pos: Pos,
    informal: bool,
}

impl<'a> Parsed<'a> {
    fn of(analyzer: &'a Analyzer, analysis: &Analysis<'a>) -> Parsed<'a> {
        let item = &analyzer.lexicon.items[analysis.item_row() as usize];
        let parts = analysis.morpheme_parts();
        let mut ids = Vec::with_capacity(parts.len());
        let mut group_start = 0;
        let mut group_count = 1;
        for (i, &(id, _, derivative)) in parts.iter().enumerate() {
            if derivative {
                group_count += 1;
                group_start = i;
            }
            ids.push(id);
        }
        let last_group_pos = ids[group_start..]
            .iter()
            .find(|id| POS_MORPHEMES.contains(id))
            .map_or(Pos::Unknown, |id| Pos::of(id));
        Parsed {
            item,
            stem: lower(parts.first().map_or("", |part| part.1)),
            informal: ids.iter().any(|id| id.ends_with("_Informal")),
            ids,
            group_count,
            last_group_pos,
        }
    }

    fn normalized_lemma(&self) -> JString {
        let lemma = &self.item.lemma;
        if self.item.primary_pos == "Verb" {
            let size = lemma.chars().count().saturating_sub(3);
            lower(&lemma.chars().take(size).collect::<String>())
        } else {
            lower(lemma)
        }
    }

    fn is_corrupted_dotless_proper_noun(&self) -> bool {
        is_corrupted_dotless_proper_noun(self.item)
    }

    /// Whether the analysis is a dictionary item no plain word should have: an
    /// abbreviation with suffixes ("tuslarla"), a proper noun made a verb ("acmış"),
    /// or an English proper noun with a Turkish "ı".
    fn is_false_friend(&self) -> bool {
        (self.item.secondary_pos == ABBREVIATION && self.ids.len() > 1)
            || (self.item.secondary_pos == PROPER_NOUN && self.last_group_pos == Pos::Verb)
            || self.is_corrupted_dotless_proper_noun()
    }
}

fn is_corrupted_dotless_proper_noun(item: &Item) -> bool {
    item.secondary_pos == PROPER_NOUN
        && item.root.starts_with('ı')
        && !DOTLESS_PROPER_PREFIXES
            .iter()
            .any(|prefix| item.root.starts_with(prefix))
}

/// The surface with the circumflexes of the lemma, or `None` if that changes nothing.
fn project_circumflex(surface: &[u16], lemma: &[u16]) -> Option<JString> {
    if !contains_circumflex(lemma) {
        return None;
    }
    let mut projected = surface.to_vec();
    for (i, &l) in lemma.iter().enumerate().take(surface.len()) {
        if matches!(char::from_u32(u32::from(l)), Some('â' | 'î' | 'û'))
            && surface[i] == super::text::strip_circumflex(&[l])[0]
        {
            projected[i] = l;
        }
    }
    (projected != surface).then_some(projected)
}

/// The candidates of each surface, keeping the most preferred analysis of each.
#[derive(Default)]
struct Collector {
    candidates: Vec<(Candidate, i32)>,
    places: HashMap<JString, usize>,
}

impl Collector {
    fn is_empty(&self) -> bool {
        self.candidates.is_empty()
    }

    fn into_candidates(self) -> Vec<Candidate> {
        self.candidates.into_iter().map(|(c, _)| c).collect()
    }
}

fn word_prototype(spoken: &[u16]) -> &'static str {
    let lower = lower(&to_string(spoken));
    let vowel_class = lower.iter().rev().find_map(|&c| vowel_index(c));
    let Some(vowel_class) = vowel_class else {
        return if lower.last() == Some(&u16::from(b'k')) {
            "oda"
        } else {
            "kale"
        };
    };
    let last = *lower.last().expect("a vowel");
    let ending = if is_vowel(last) {
        0
    } else if "fstkçşhp".encode_utf16().any(|c| c == last) {
        2
    } else {
        1
    };
    PROTOTYPE_STEMS[vowel_class][ending]
}

fn is_initialism(lower: &[u16]) -> bool {
    if lower.len() <= 2 || !lower.iter().any(|&c| is_vowel(c)) {
        return true;
    }
    !is_vowel(lower[lower.len() - 1]) && !is_vowel(lower[lower.len() - 2])
}

/// Nouns whose suffixes a word takes: one for how the word is read and, for an
/// uppercase acronym, one for how its last letter is read.
fn prototypes(spoken: &[u16], upper_acronym: bool) -> Vec<&'static str> {
    if spoken.is_empty() {
        return vec!["kale"];
    }
    let mut digits_start = spoken.len();
    while digits_start > 0 && is_digit(spoken[digits_start - 1]) {
        digits_start -= 1;
    }
    if digits_start < spoken.len() {
        return vec![word_prototype(&spoken_number_stem(&spoken[digits_start..]))];
    }
    let lower = lower(&to_string(spoken));
    let word = word_prototype(&lower);
    if !upper_acronym {
        return vec![word];
    }
    let letter = if lower.last() == Some(&u16::from(b'k')) {
        "oda"
    } else {
        "kale"
    };
    if letter == word {
        vec![word]
    } else if is_initialism(&lower) {
        vec![letter, word]
    } else {
        vec![word, letter]
    }
}

fn harmonize_clitic(clitic: &str, front: bool, rounded: bool) -> JString {
    if matches!(clitic, "da" | "de" | "ta" | "te") {
        let mut out = j(&clitic[..1]);
        out.push(u16::from(if front { b'e' } else { b'a' }));
        return out;
    }
    let high = high_vowel(front, rounded);
    clitic
        .encode_utf16()
        .map(|c| {
            if c == u16::from(b'i') || c == u16::from(b'u') {
                high
            } else {
                c
            }
        })
        .collect()
}

fn last_vowel_is(word: &str, test: fn(u16) -> bool, default: bool) -> bool {
    j(word)
        .iter()
        .rev()
        .find(|&&c| is_vowel(c))
        .map_or(default, |&c| test(c))
}

const UPPERCASE_YOK: &str = "yök";
const VULGAR_SURFACE_CACHE: NonZeroUsize = NonZeroUsize::new(4096).unwrap();

pub(super) struct Morphology {
    analyzer: Analyzer,
    vulgar: u64,
    runtime: u64,
    ext: u64,
    vulgar_surfaces: Mutex<LruCache<JString, bool>>,
}

impl Morphology {
    /// The analyzer must be one of informal Turkish.
    pub(super) fn new(analyzer: Analyzer) -> Morphology {
        Morphology {
            vulgar: analyzer.root_attribute("Vulgar"),
            runtime: analyzer.root_attribute("Runtime"),
            ext: analyzer.root_attribute("Ext"),
            analyzer,
            vulgar_surfaces: Mutex::new(LruCache::new(VULGAR_SURFACE_CACHE)),
        }
    }

    fn is_vulgar_item(&self, item: &Item) -> bool {
        item.attributes & self.vulgar != 0
            || item.ref_item.is_some_and(|row| {
                self.analyzer.lexicon.items[row as usize].attributes & self.vulgar != 0
            })
    }

    fn preference(&self, parsed: &Parsed, surface_has_circumflex: bool) -> i32 {
        let item = parsed.item;
        let mut score =
            -(parsed.group_count as i32) * 10 + (item.lemma.chars().count().min(8) as i32) * 2;
        if parsed.informal {
            score -= 8;
        }
        if item.secondary_pos == PROPER_NOUN {
            score -= 4;
        }
        if item.secondary_pos == ABBREVIATION {
            score -= 6;
        }
        if item.attributes & self.ext != 0 {
            score -= 4;
        }
        if surface_has_circumflex == contains_circumflex(&parsed.normalized_lemma()) {
            score += 4;
        }
        score
    }

    fn candidate(
        &self,
        surface: JString,
        parsed: &Parsed,
        circumflex: bool,
        foreign_stem: usize,
    ) -> Candidate {
        let item = parsed.item;
        let mut tags = Tags {
            pos: Pos::of(&item.primary_pos),
            secondary_pos: item.secondary_pos.clone(),
            last_group_pos: parsed.last_group_pos,
            informal: parsed.informal,
            question: item.primary_pos == "Ques" || parsed.ids.contains(&"Ques"),
            oov: false,
            foreign_stem,
            group_count: parsed.group_count,
            ..Tags::default()
        };
        for &id in &parsed.ids {
            if let Some(case) = CASES.iter().find(|&&case| case == id) {
                tags.case = case;
            } else if let Some(possessive) = POSSESSIVES.iter().find(|&&p| p == id) {
                tags.possessive = possessive;
            } else if id == "A3pl" {
                tags.plural = true;
            } else if matches!(id, "Neg" | "Imp" | "Without") {
                tags.negative_or_imperative = true;
            }
        }
        let lemma = spelling::lower(&item.lemma);
        let lemma = if circumflex {
            lemma
        } else {
            turkish::normalize_circumflex(&lemma)
        };
        Candidate::new(surface, j(&lemma), tags)
    }

    fn collect(
        &self,
        collector: &mut Collector,
        surface: JString,
        parsed: &Parsed,
        circumflex: bool,
        foreign_stem: usize,
    ) {
        let score = self.preference(parsed, circumflex);
        if let Some(&place) = collector.places.get(&surface) {
            if score < collector.candidates[place].1 {
                return;
            }
            collector.candidates[place] = (
                self.candidate(surface, parsed, circumflex, foreign_stem),
                score,
            );
            return;
        }
        collector
            .places
            .insert(surface.clone(), collector.candidates.len());
        let candidate = self.candidate(surface, parsed, circumflex, foreign_stem);
        collector.candidates.push((candidate, score));
    }

    fn analyze_ascii(&self, word: &[u16]) -> Vec<Analysis<'_>> {
        if word.is_empty() {
            return Vec::new();
        }
        let word = to_string(word);
        let without_dots = word.replace('.', "");
        let query = if without_dots.is_empty() {
            &word
        } else {
            &without_dots
        };
        self.analyzer.analyze_paths(query, true).unwrap_or_default()
    }

    /// The words, in lowercase, that the item of an analysis makes with its
    /// morphemes. Candidates take their letters from these, as in Zemberek, and not
    /// from the analysis: "isadamlari" is `işadam:Noun+lar:A3pl+ı:P3sg`, but
    /// "işadamı" makes no word with these morphemes.
    fn generated(&self, parsed: &Parsed) -> Vec<JString> {
        let generated = self
            .analyzer
            .generate_from_item(&parsed.item.id, &parsed.ids)
            .unwrap_or_default();
        generated
            .iter()
            .map(|analysis| {
                let text: String = analysis
                    .morpheme_parts()
                    .iter()
                    .map(|part| part.1)
                    .collect();
                lower(&text)
            })
            .collect()
    }

    pub(super) fn generate(&self, token: &Token, priors: &LexiconPriors) -> Vec<Candidate> {
        if token.immutable {
            return vec![Candidate::unknown(
                token.ascii_lower.clone(),
                token.original.len(),
            )];
        }
        if token.numeral_apostrophe && token.apostrophe_index > 0 {
            let restored = restore_numeral_apostrophe(token);
            if is_compatible(&token.original, &restored, token.has_pinned_turkish) {
                let lemma = token.original[..token.apostrophe()].to_vec();
                return vec![Candidate::new(
                    restored,
                    lemma,
                    Tags {
                        pos: Pos::Numeral,
                        last_group_pos: Pos::Numeral,
                        oov: false,
                        foreign_stem: token.apostrophe(),
                        ..Tags::default()
                    },
                )];
            }
        }
        if token.has_apostrophe() {
            return self.apostrophe_candidates(token, priors);
        }

        let mut out = Vec::new();
        if token.casing == Casing::Upper {
            if let Some(acronym) = priors.acronym(&token.ascii_lower) {
                if is_compatible(&token.original, acronym, token.has_pinned_turkish) {
                    return vec![Candidate::abbreviation(&to_string(acronym))];
                }
            }
            if is(&token.ascii_lower, "yok")
                && is_compatible(&token.original, &j(UPPERCASE_YOK), token.has_pinned_turkish)
            {
                out.push(Candidate::abbreviation(UPPERCASE_YOK));
            }
        }
        if priors.is_foreign_ascii_keep(&token.ascii_lower, token.casing)
            && is_compatible(
                &token.original,
                &token.ascii_lower,
                token.has_pinned_turkish,
            )
        {
            out.push(Candidate::unknown(
                token.ascii_lower.clone(),
                token.original.len(),
            ));
            if out.len() == 1 {
                return out;
            }
        }

        let pins = token
            .has_pinned_turkish
            .then_some(token.original.as_slice());
        let base = self.plain_with_fallbacks(&token.ascii_lower, pins);
        if !token.has_pinned_turkish && out.is_empty() && !base.is_empty() {
            return base;
        }
        for candidate in base {
            if !token.has_pinned_turkish || is_compatible(&token.original, &candidate.surface, true)
            {
                add_if_new(&mut out, candidate);
            }
        }
        out
    }

    /// The candidates of a word without an apostrophe, or of the word with its
    /// elongated letters shortened, with a question or "de" clitic split off, or with
    /// a doubled last letter dropped.
    pub(super) fn plain_with_fallbacks(
        &self,
        ascii: &[u16],
        pins: Option<&[u16]>,
    ) -> Vec<Candidate> {
        let base = self.plain(ascii);
        if !base.is_empty()
            && !base
                .iter()
                .all(|c| c.is_proper_noun() || c.is_abbreviation())
        {
            return base;
        }
        let fits = |surface: &[u16]| pins.is_none_or(|pins| is_compatible(pins, surface, true));
        let mut out = base;
        if out.is_empty() && has_letter_elongation(ascii) {
            for max_run in [1, 2] {
                if !out.is_empty() {
                    break;
                }
                let (squeezed, spans) = squeeze_elongations(ascii, max_run);
                for candidate in self.plain(&squeezed) {
                    let projected = unsqueeze(&candidate.surface, &spans);
                    if fits(&projected) {
                        let informal = candidate.informal;
                        let question = candidate.question;
                        add_if_new(
                            &mut out,
                            candidate.with_surface(projected, informal, question),
                        );
                    }
                }
            }
        }
        let n = ascii.len();
        if n >= 5 {
            self.add_glued_clitics(ascii, pins, &mut out);
        }
        if out.is_empty()
            && n >= 5
            && ascii[n - 1] == ascii[n - 2]
            && (u16::from(b'a')..=u16::from(b'z')).contains(&ascii[n - 1])
        {
            for candidate in self.plain(&ascii[..n - 1]) {
                if candidate.group_count > 2 || candidate.informal {
                    continue;
                }
                let mut projected = candidate.surface.clone();
                projected.push(*candidate.surface.last().expect("a letter"));
                if fits(&projected) {
                    let question = candidate.question;
                    add_if_new(&mut out, candidate.with_surface(projected, true, question));
                }
            }
        }
        out
    }

    /// The candidates of an ASCII word from its analyses, those with the fewest
    /// inflectional groups and the formal ones first.
    pub(super) fn plain(&self, ascii: &[u16]) -> Vec<Candidate> {
        let mut collector = Collector::default();
        for analysis in self.analyze_ascii(ascii) {
            let parsed = Parsed::of(&self.analyzer, &analysis);
            if self.is_vulgar_item(parsed.item) || parsed.is_false_friend() {
                continue;
            }
            for surface in self.generated(&parsed) {
                if surface.len() != ascii.len() || ascii_lower(&surface) != ascii {
                    continue;
                }
                if parsed.informal && self.is_vulgar_surface(&surface) {
                    continue;
                }
                let circumflex = project_circumflex(&surface, &parsed.normalized_lemma());
                self.collect(&mut collector, surface, &parsed, false, 0);
                if let Some(circumflex) = circumflex {
                    if ascii_lower(&circumflex) == ascii {
                        self.collect(&mut collector, circumflex, &parsed, true, 0);
                    }
                }
            }
        }
        let mut candidates = collector.into_candidates();
        candidates.sort_by_key(|c| (c.group_count, c.informal));
        candidates
    }

    /// Candidates of a word the lexicon doesn't have, followed by an apostrophe and a
    /// suffix, with the vowels the suffix takes after a noun that ends like it:
    /// "Altınkapı'nin" is "Altınkapı'nın".
    #[allow(clippy::too_many_arguments)]
    pub(super) fn harmonize_suffix(
        &self,
        stem: &[u16],
        apostrophe: u16,
        suffix_ascii: &[u16],
        spoken: &[u16],
        foreign_stem: usize,
        original: &[u16],
        pin_dotless_i: bool,
        upper_acronym: bool,
    ) -> Vec<Candidate> {
        for prototype in prototypes(spoken, upper_acronym) {
            let prototype = j(prototype);
            let prototype_ascii = ascii_lower(&prototype);
            let mut probe = prototype_ascii.clone();
            probe.extend_from_slice(suffix_ascii);
            let mut collector = Collector::default();
            for analysis in self.analyze_ascii(&probe) {
                let parsed = Parsed::of(&self.analyzer, &analysis);
                if ascii_lower(&parsed.stem) != prototype_ascii {
                    continue;
                }
                for surface in self.generated(&parsed) {
                    if surface.len() == probe.len() && surface.starts_with(&prototype) {
                        let mut full = stem.to_vec();
                        full.push(apostrophe);
                        full.extend_from_slice(&surface[prototype.len()..]);
                        if is_compatible(original, &full, pin_dotless_i) {
                            self.collect(&mut collector, full, &parsed, false, foreign_stem);
                        }
                    }
                }
            }
            if !collector.is_empty() {
                return collector.into_candidates();
            }
        }
        Vec::new()
    }

    fn apostrophe_candidates(&self, token: &Token, priors: &LexiconPriors) -> Vec<Candidate> {
        let index = token.apostrophe();
        let apostrophe = token.original[index];
        let stem_original = &token.original[..index];
        let stem_ascii = &token.ascii_lower[..index];
        let suffix_ascii = &token.ascii_lower[index + 1..];
        let stem_casing = detect_casing(stem_original, stem_original.len());
        let pin = token.has_pinned_turkish;

        if stem_casing == Casing::Upper {
            if let Some(acronym) = priors.acronym(stem_ascii) {
                let found = self.harmonize_suffix(
                    acronym,
                    apostrophe,
                    suffix_ascii,
                    acronym,
                    0,
                    &token.original,
                    pin,
                    true,
                );
                if !found.is_empty() {
                    return found;
                }
            }
        }
        if priors.is_foreign_ascii_keep(stem_ascii, stem_casing) {
            let found = self.harmonize_suffix(
                stem_ascii,
                apostrophe,
                suffix_ascii,
                stem_ascii,
                stem_original.len(),
                &token.original,
                pin,
                stem_casing == Casing::Upper,
            );
            if !found.is_empty() {
                return found;
            }
        }

        let mut joined = stem_ascii.to_vec();
        joined.extend_from_slice(suffix_ascii);
        let mut collector = Collector::default();
        let with_apostrophe = |surface: &[u16]| {
            let mut out = surface[..index].to_vec();
            out.push(apostrophe);
            out.extend_from_slice(&surface[index..]);
            out
        };
        for analysis in self.analyze_ascii(&joined) {
            let parsed = Parsed::of(&self.analyzer, &analysis);
            if self.is_vulgar_item(parsed.item) {
                continue;
            }
            let analysis_stem = ascii_lower(&parsed.stem);
            if analysis_stem.len() > stem_ascii.len() || !stem_ascii.starts_with(&analysis_stem) {
                continue;
            }
            if analysis_stem.len() < stem_ascii.len() && !parsed.ids.contains(&"P3sg") {
                continue;
            }
            if parsed.is_corrupted_dotless_proper_noun() {
                continue;
            }
            for surface in self.generated(&parsed) {
                if surface.len() != joined.len() {
                    continue;
                }
                let full = with_apostrophe(&surface);
                if is_compatible(&token.original, &full, pin) {
                    self.collect(&mut collector, full, &parsed, false, 0);
                }
                if let Some(circumflex) = project_circumflex(&surface, &parsed.normalized_lemma()) {
                    let full = with_apostrophe(&circumflex);
                    if is_compatible(&token.original, &full, pin) {
                        self.collect(&mut collector, full, &parsed, true, 0);
                    }
                }
            }
        }
        if !collector.is_empty() {
            return collector.into_candidates();
        }

        let mut merged = Vec::new();
        for stem in self.plain(stem_ascii) {
            for candidate in self.harmonize_suffix(
                &stem.surface,
                apostrophe,
                suffix_ascii,
                &stem.surface,
                0,
                &token.original,
                pin,
                false,
            ) {
                add_if_new(&mut merged, candidate);
            }
        }
        if !merged.is_empty() {
            return merged;
        }
        if is_camel_case(stem_original) {
            return self.harmonize_suffix(
                stem_ascii,
                apostrophe,
                suffix_ascii,
                stem_ascii,
                stem_original.len(),
                &token.original,
                pin,
                false,
            );
        }
        Vec::new()
    }

    fn add_glued_clitics(&self, ascii: &[u16], pins: Option<&[u16]>, out: &mut Vec<Candidate>) {
        for clitic in GLUED_CLITICS {
            let clitic_units = j(clitic);
            if ascii.len() <= clitic_units.len() + 2 || !ascii.ends_with(&clitic_units) {
                continue;
            }
            let mut added = false;
            for stem in self.plain(&ascii[..ascii.len() - clitic_units.len()]) {
                let prototype = word_prototype(&stem.surface);
                let front = last_vowel_is(prototype, is_front_vowel, true);
                let rounded = last_vowel_is(prototype, is_rounded_vowel, false);
                let mut full = stem.surface.clone();
                full.extend(harmonize_clitic(clitic, front, rounded));
                if pins.is_none_or(|pins| is_compatible(pins, &full, true))
                    && add_if_new(out, stem.with_surface(full, true, clitic.starts_with('m')))
                {
                    added = true;
                }
            }
            if added {
                return;
            }
        }
    }

    /// Whether a word is vulgar in all its formal analyses, or in its informal ones
    /// when it has no formal one.
    pub(super) fn is_vulgar_surface(&self, surface: &[u16]) -> bool {
        if surface.len() < 2 {
            return false;
        }
        if let Some(&known) = self.vulgar_surfaces.lock().expect("a cache").get(surface) {
            return known;
        }
        let vulgar = self.find_vulgar_surface(surface);
        self.vulgar_surfaces
            .lock()
            .expect("a cache")
            .put(surface.to_vec(), vulgar);
        vulgar
    }

    fn find_vulgar_surface(&self, surface: &[u16]) -> bool {
        let query = spelling::lower(&to_string(surface));
        let without_dots = query.replace('.', "");
        let query = if without_dots.is_empty() {
            query
        } else {
            without_dots
        };
        let query =
            turkish::normalize_circumflex(&words::normalize_apostrophes(&query)).replace('\'', "");
        if query.is_empty() {
            return false;
        }
        let (mut formal_vulgar, mut informal_vulgar, mut informal_clean) = (false, false, false);
        for analysis in self.analyzer.analyze(&query).unwrap_or_default() {
            let parsed = Parsed::of(&self.analyzer, &analysis);
            if parsed.item.attributes & self.runtime != 0
                || parsed.is_corrupted_dotless_proper_noun()
                || parsed.is_false_friend()
            {
                continue;
            }
            let vulgar = self.is_vulgar_item(parsed.item);
            if !parsed.informal {
                if !vulgar {
                    return false;
                }
                formal_vulgar = true;
            } else if vulgar {
                informal_vulgar = true;
            } else {
                informal_clean = true;
            }
        }
        formal_vulgar || (informal_vulgar && !informal_clean)
    }
}
