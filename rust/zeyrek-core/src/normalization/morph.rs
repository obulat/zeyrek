//! The analyses the normalizer asks about candidate words: by the formal analyzer,
//! by the informal one, and by the informal one ignoring diacritics. Also the formal
//! spelling of informal words, proper nouns with their apostrophe, and vowel harmony.
//! Zemberek: `LatticeMorphologySupport`.

use std::collections::HashMap;
use std::hash::Hash;
use std::sync::{Arc, Mutex};

use super::knowledge::Knowledge;
use super::types::{
    from, index_of, last_index_of, len, sub, to_ascii, tr_capitalize, tr_lower,
    HEAD_SYNTAX_FINITE_OR_CONVERB, HEAD_SYNTAX_NOMINAL, HEAD_SYNTAX_OTHER,
    HEAD_SYNTAX_PRON_ADV_CONJ, SRC_FORMAL_MORPH, SRC_INFORMAL_EXACT, SRC_INFORMAL_MORPH,
};
use crate::data::Item;
use crate::phonetics::ascii_counterpart;
use crate::words::{WordAnalysis, WordAnalyzer};

pub(super) const DETACHED_NUM_SUFFIXES: &[&str] = &[
    "da", "de", "ta", "te", "dan", "den", "tan", "ten", "a", "e", "ya", "ye", "ı", "i", "u", "ü",
    "yı", "yi", "yu", "yü", "ın", "in", "un", "ün", "nın", "nin", "nun", "nün", "la", "le", "yla",
    "yle", "ar", "er", "şar", "şer", "ıncı", "inci", "uncu", "üncü", "ncı", "nci", "ncu", "ncü",
    "sini", "sını", "sunu", "sünü", "ini", "ını", "unu", "ünü", "si", "sı", "su", "sü", "nde",
    "nda", "nden", "ndan", "lı", "li", "lu", "lü", "lık", "lik", "luk", "lük", "lılar", "liler",
    "lular", "lüler", "lar", "ler", "dı", "di", "du", "dü", "tı", "ti", "tu", "tü", "dır", "dir",
    "dur", "dür", "tır", "tir", "tur", "tür",
];

pub(super) const DETACHED_WORD_APOSTROPHE_SUFFIXES: &[&str] = &[
    "da", "de", "ta", "te", "dan", "den", "tan", "ten", "a", "e", "ya", "ye", "ı", "i", "u", "ü",
    "yı", "yi", "yu", "yü", "ın", "in", "un", "ün", "nın", "nin", "nun", "nün", "ini", "ını",
    "unu", "ünü", "si", "sı", "su", "sü", "nde", "nda", "nden", "ndan", "la", "le", "yla", "yle",
    "lı", "li", "lu", "lü", "lık", "lik", "luk", "lük", "lılar", "liler", "lular", "lüler", "lar",
    "ler", "dı", "di", "du", "dü", "tı", "ti", "tu", "tü",
];

const NEG_VERB_ASCII_INFIXES: &[&str] = &[
    "miyor", "muyor", "mayacak", "meyecek", "micak", "micek", "mucak", "mucek",
];

const NEG_VERB_ASCII_SUFFIXES: &[&str] = &[
    "miyo", "muyo", "miyolar", "muyolar", "mazlar", "mezler", "mazsin", "mezsin",
];

/// The parts of speech in the order of Zemberek's `PrimaryPos`.
const PRIMARY_POS: &[&str] = &[
    "Noun", "Adj", "Adv", "Conj", "Interj", "Verb", "Pron", "Num", "Det", "Postp", "Ques", "Dup",
    "Punc", "Unk",
];

const CACHE_LIMIT: usize = 65_536;

/// What the formal analyses of a word say about it.
#[derive(Clone, Copy, Debug)]
pub(super) struct MorphSummary {
    pub(super) coarse_tag: i16,
    pub(super) syntax_class: i8,
    pub(super) verb_person: i8,
    pub(super) verb_polarity: i8,
    pub(super) is_regular: bool,
    pub(super) is_proper_or_abbr: bool,
    pub(super) is_strict_regular_common: bool,
    pub(super) is_vulgar_only: bool,
}

/// A formal spelling of a word by its analyses.
#[derive(Clone, Debug)]
pub(super) struct MorphItem {
    /// The spelling of a proper noun, capitalized and with its apostrophe.
    pub(super) fixed_proper_surface: Option<String>,
    pub(super) norm_lower: String,
    pub(super) sources: u32,
    pub(super) suffix_precision: f32,
    pub(super) edit_cost: f32,
    pub(super) diacritic_diffs: i32,
}

/// A map that stops growing at `CACHE_LIMIT` entries.
struct Cache<K, V>(Mutex<HashMap<K, V>>);

impl<K: Eq + Hash, V: Clone> Cache<K, V> {
    fn new() -> Self {
        Cache(Mutex::new(HashMap::new()))
    }

    fn get_or(&self, key: K, compute: impl FnOnce() -> V) -> V
    where
        K: Clone,
    {
        if let Some(v) = self.0.lock().expect("not poisoned").get(&key) {
            return v.clone();
        }
        let v = compute();
        let mut map = self.0.lock().expect("not poisoned");
        if map.len() < CACHE_LIMIT {
            map.insert(key, v.clone());
        }
        v
    }
}

/// An analyzer and the root attributes the normalizer checks.
pub(super) struct Morphology {
    pub(super) words: WordAnalyzer,
    analyses: Cache<String, Arc<Vec<WordAnalysis>>>,
}

impl Morphology {
    pub(super) fn new(words: WordAnalyzer) -> Morphology {
        Morphology {
            words,
            analyses: Cache::new(),
        }
    }

    /// The analyses of a word, as Zemberek's `TurkishMorphology.analyze` gives them,
    /// without the unknown analysis.
    pub(super) fn analyze(&self, word: &str) -> Arc<Vec<WordAnalysis>> {
        self.analyses.get_or(word.to_owned(), || {
            Arc::new(self.words.analyze(word).unwrap_or_default())
        })
    }
}

pub(super) struct MorphSupport {
    pub(super) strict: Morphology,
    exact_informal: Morphology,
    pub(super) informal_ascii: Morphology,
    knowledge: Arc<Knowledge>,
    vulgar: u64,
    ext: u64,
    no_quote: u64,
    locale_en: u64,
    inverse_harmony: u64,
    summaries: Cache<String, MorphSummary>,
    valid_words: Cache<String, Option<String>>,
    realizations: Cache<String, Arc<Vec<MorphItem>>>,
    question_vowels: Cache<String, Option<char>>,
}

fn has(item: &Item, attribute: u64) -> bool {
    item.attributes & attribute != 0
}

fn pos_index(pos: &str) -> Option<usize> {
    PRIMARY_POS.iter().position(|&p| p == pos)
}

/// The tag of a part of speech and a case: the position of the part of speech in
/// `PrimaryPos` plus one, shifted by four bits, and the case's number.
pub(super) fn encode_morph_tag(pos: Option<&str>, case: Option<&str>) -> i16 {
    let p = pos.and_then(pos_index).map_or(0, |i| i as i16 + 1);
    (p << 4) | case.map_or(0, case_code)
}

fn case_code(id: &str) -> i16 {
    match id {
        "Nom" => 1,
        "Acc" => 2,
        "Dat" => 3,
        "Loc" => 4,
        "Abl" => 5,
        "Gen" => 6,
        "Ins" => 7,
        _ => 0,
    }
}

fn verb_person_code(id: &str) -> i8 {
    match id {
        "A1sg" => 1,
        "A2sg" => 2,
        "A3sg" => 3,
        "A1pl" => 4,
        "A2pl" => 5,
        "A3pl" => 6,
        _ => 0,
    }
}

fn syntax_role(root_pos: &str, final_pos: &str) -> i8 {
    match final_pos {
        "Verb" => HEAD_SYNTAX_FINITE_OR_CONVERB,
        "Adv" if root_pos == "Verb" => HEAD_SYNTAX_FINITE_OR_CONVERB,
        "Pron" | "Adv" | "Conj" | "Postp" => HEAD_SYNTAX_PRON_ADV_CONJ,
        "Noun" | "Adj" | "Num" => HEAD_SYNTAX_NOMINAL,
        _ => HEAD_SYNTAX_OTHER,
    }
}

pub(super) fn is_proper_noun(item: &Item) -> bool {
    item.secondary_pos == "Prop"
}

pub(super) fn is_abbreviation(item: &Item) -> bool {
    item.secondary_pos == "Abbrv"
}

fn has_ending(a: &WordAnalysis) -> bool {
    !a.suffix.is_empty()
}

fn contains_informal_morpheme(a: &WordAnalysis) -> bool {
    a.morphemes.iter().any(|m| m.id.ends_with("_Informal"))
}

/// Whether two words of the same length differ at most by the dots and cedillas of
/// their letters: Zemberek's `equalsIgnoreDiacritics`.
pub(super) fn equals_ignore_diacritics(a: &str, b: &str) -> bool {
    len(a) == len(b)
        && a.chars()
            .zip(b.chars())
            .all(|(x, y)| x == y || ascii_counterpart(x) == Some(y))
}

/// Whether the candidate writes a "ç", "ğ", "ö", "ş" or "ü" of the source without its
/// mark, the words having the same length.
pub(super) fn strips_explicit_diacritic(source: &str, candidate: &str) -> bool {
    len(source) == len(candidate)
        && source.chars().zip(candidate.chars()).any(|(s, c)| {
            matches!(
                (s, c),
                ('ç', 'c')
                    | ('Ç', 'C')
                    | ('ğ', 'g')
                    | ('Ğ', 'G')
                    | ('ö', 'o')
                    | ('Ö', 'O')
                    | ('ş', 's')
                    | ('Ş', 'S')
                    | ('ü', 'u')
                    | ('Ü', 'U')
            )
        })
}

/// Whether the candidate, lowercased, writes a "ç", "ğ", "ö", "ş" or "ü" among the
/// first three letters of the source without its mark.
pub(super) fn strips_explicit_stem_diacritic(source: &str, candidate: &str) -> bool {
    let candidate = tr_lower(candidate);
    let n = 3.min(len(source)).min(len(&candidate));
    n > 0 && strips_explicit_diacritic(sub(source, 0, n), sub(&candidate, 0, n))
}

/// The last vowel of a word, lowercase, or `None` when it has none or its last vowel
/// is uppercase, as in Zemberek's `getLastVowel`.
pub(super) fn last_turkish_vowel(s: &str) -> Option<char> {
    let c = s.chars().rev().find(|&c| crate::turkish::is_vowel(c))?;
    "aeıioöuüâîû".contains(c).then_some(c)
}

/// Whether a vowel is a front vowel. "û" counts as a back vowel.
pub(super) fn is_front_vowel(v: char) -> bool {
    matches!(v, 'e' | 'i' | 'ö' | 'ü' | 'î')
}

fn front_harmonized_twin(v: char) -> char {
    match v {
        'a' | 'â' => 'e',
        'ı' => 'i',
        'o' => 'ö',
        'u' | 'û' => 'ü',
        _ => v,
    }
}

fn question_high_vowel(v: char) -> Option<char> {
    match v {
        'e' | 'i' | 'î' => Some('i'),
        'ö' | 'ü' => Some('ü'),
        'o' | 'u' | 'û' => Some('u'),
        'a' | 'ı' | 'â' => Some('ı'),
        _ => None,
    }
}

impl MorphSupport {
    pub(super) fn new(
        strict: WordAnalyzer,
        exact_informal: WordAnalyzer,
        informal_ascii: WordAnalyzer,
        knowledge: Arc<Knowledge>,
    ) -> MorphSupport {
        let attribute = |name: &str| strict.analyzer.root_attribute(name);
        MorphSupport {
            vulgar: attribute("Vulgar"),
            ext: attribute("Ext"),
            no_quote: attribute("NoQuote"),
            locale_en: attribute("LocaleEn"),
            inverse_harmony: attribute("InverseHarmony"),
            strict: Morphology::new(strict),
            exact_informal: Morphology::new(exact_informal),
            informal_ascii: Morphology::new(informal_ascii),
            knowledge,
            summaries: Cache::new(),
            valid_words: Cache::new(),
            realizations: Cache::new(),
            question_vowels: Cache::new(),
        }
    }

    pub(super) fn strict_analyses(&self, word: &str) -> Arc<Vec<WordAnalysis>> {
        self.strict.analyze(word)
    }

    /// Whether an analysis's item is in the lexicon: Zemberek's `isKnownLexical`. The
    /// items made for unknown tokens aren't.
    pub(super) fn is_known_lexical(&self, a: &WordAnalysis) -> bool {
        self.strict.words.analyzer.has_item(&a.item.id)
    }

    fn is_regular_word(&self, a: &WordAnalysis) -> bool {
        self.is_known_lexical(a) && !is_proper_noun(&a.item) && !is_abbreviation(&a.item)
    }

    fn is_ext_interjection(&self, item: &Item) -> bool {
        item.primary_pos == "Interj" && has(item, self.ext)
    }

    pub(super) fn is_vulgar_analysis(&self, a: &WordAnalysis) -> bool {
        let items = &self.strict.words.analyzer.lexicon.items;
        has(&a.item, self.vulgar)
            || a.item
                .ref_item
                .and_then(|row| items.get(row as usize))
                .is_some_and(|r| has(r, self.vulgar))
    }

    pub(super) fn summarize(&self, word: &str) -> MorphSummary {
        self.summaries
            .get_or(word.to_owned(), || self.compute_summary(word))
    }

    fn compute_summary(&self, word: &str) -> MorphSummary {
        let apostrophe = index_of(word, '\'').filter(|&a| a > 0);
        let query = match apostrophe {
            Some(a) => format!("{}{}", sub(word, 0, a), from(word, a + 1)),
            None => word.to_owned(),
        };
        let analyses = self.strict.analyze(&query);
        let (mut best_regular, mut best_any) = (None, None);
        let (mut neg_verb, mut pos_verb, mut non_verb) = (false, false, false);
        let (mut vulgar, mut clean_lexical) = (false, false);
        for a in analyses.iter() {
            if self.is_known_lexical(a) {
                if self.is_vulgar_analysis(a) {
                    vulgar = true;
                } else {
                    clean_lexical = true;
                }
            }
            best_any.get_or_insert(a);
            if self.is_regular_word(a) && !self.is_ext_interjection(&a.item) {
                best_regular.get_or_insert(a);
                if a.pos == "Verb" {
                    if a.morphemes
                        .iter()
                        .any(|m| m.id == "Neg" || m.id == "Unable")
                    {
                        neg_verb = true;
                    } else {
                        pos_verb = true;
                    }
                } else {
                    non_verb = true;
                }
            }
        }
        let Some(chosen) = best_regular.or(best_any) else {
            let attested = self.knowledge.clean_lm.unigram_count(word) >= 8;
            return MorphSummary {
                coarse_tag: 0,
                syntax_class: if attested {
                    HEAD_SYNTAX_NOMINAL
                } else {
                    HEAD_SYNTAX_OTHER
                },
                verb_person: 0,
                verb_polarity: 0,
                is_regular: attested,
                is_proper_or_abbr: apostrophe.is_some(),
                is_strict_regular_common: false,
                is_vulgar_only: false,
            };
        };
        let polarity = if !non_verb && neg_verb != pos_verb {
            if neg_verb {
                -1
            } else {
                1
            }
        } else {
            0
        };
        let item = &chosen.item;
        let is_verb = chosen.pos == "Verb";
        let mut last_case = None;
        let mut person = 0;
        for m in &chosen.morphemes {
            if case_code(&m.id) != 0 {
                last_case = Some(m.id.as_str());
            }
            if is_verb {
                let p = verb_person_code(&m.id);
                if p != 0 {
                    person = p;
                }
            }
        }
        let has_regular = best_regular.is_some();
        let proper_no_quote_derivative = is_proper_noun(item)
            && has_ending(chosen)
            && !self.proper_noun_takes_apostrophe(chosen);
        MorphSummary {
            coarse_tag: encode_morph_tag(Some(&chosen.pos), last_case),
            syntax_class: syntax_role(&item.primary_pos, &chosen.pos),
            verb_person: person,
            verb_polarity: polarity,
            is_regular: has_regular || proper_no_quote_derivative,
            is_proper_or_abbr: is_abbreviation(item)
                || (is_proper_noun(item) && !proper_no_quote_derivative),
            is_strict_regular_common: apostrophe.is_none() && has_regular,
            is_vulgar_only: vulgar && !clean_lexical,
        }
    }

    pub(super) fn has_regular_strict_analysis(&self, word: &str) -> bool {
        !word.is_empty() && !word.contains('\'') && self.summarize(word).is_strict_regular_common
    }

    pub(super) fn is_vulgar_only(&self, word: &str) -> bool {
        !word.is_empty() && self.summarize(word).is_vulgar_only
    }

    pub(super) fn contains_vulgar_word(&self, norm_lower: &str) -> bool {
        norm_lower.split(' ').any(|part| self.is_vulgar_only(part))
    }

    pub(super) fn is_strict_proper_or_abbr_only(&self, word: &str) -> bool {
        let mut proper = false;
        for a in self.strict.analyze(word).iter() {
            if !self.is_known_lexical(a) {
                continue;
            }
            if is_proper_noun(&a.item) || is_abbreviation(&a.item) {
                if !has_ending(a) {
                    proper = true;
                }
            } else {
                return false;
            }
        }
        proper
    }

    pub(super) fn is_bare_imperative_verb_only(&self, word: &str) -> bool {
        let mut bare_verb = false;
        for a in self.strict.analyze(word).iter() {
            if !self.is_known_lexical(a) {
                continue;
            }
            if a.item.primary_pos == "Verb" && !has_ending(a) {
                bare_verb = true;
            } else {
                return false;
            }
        }
        bare_verb
    }

    pub(super) fn is_verb_root_candidate(&self, stem: &str) -> bool {
        self.informal_ascii
            .analyze(stem)
            .iter()
            .any(|a| self.is_known_lexical(a) && a.item.primary_pos == "Verb" && !has_ending(a))
    }

    pub(super) fn is_known_strict_abbreviation(&self, word: &str) -> bool {
        self.strict
            .analyze(word)
            .iter()
            .any(|a| self.is_known_lexical(a) && !has_ending(a) && is_abbreviation(&a.item))
    }

    /// Whether a raw word looks like a negative verb, by its analyses or its ASCII
    /// letters.
    pub(super) fn has_raw_negative_verb_cue(&self, raw_lower: &str) -> bool {
        if len(raw_lower) < 5 {
            return false;
        }
        let summary = self.summarize(raw_lower);
        if summary.verb_polarity != 0 {
            return summary.verb_polarity < 0;
        }
        let ascii = to_ascii(raw_lower);
        if NEG_VERB_ASCII_INFIXES.iter().any(|i| ascii.contains(i))
            || NEG_VERB_ASCII_SUFFIXES.iter().any(|s| ascii.ends_with(s))
        {
            return true;
        }
        if (ascii.ends_with("marlar") || ascii.ends_with("merler")) && len(raw_lower) >= 8 {
            return self.is_verb_root_candidate(sub(raw_lower, 0, len(raw_lower) - 6));
        }
        false
    }

    /// The formal spellings of a word: those of its informal analyses, then the six
    /// most frequent of those that ignore its missing diacritics.
    pub(super) fn morph_realizations(&self, low: &str) -> Arc<Vec<MorphItem>> {
        self.realizations
            .get_or(low.to_owned(), || Arc::new(self.compute_realizations(low)))
    }

    fn compute_realizations(&self, low: &str) -> Vec<MorphItem> {
        let mut out: Vec<MorphItem> = self
            .exact_informal_realizations(low, low, usize::MAX)
            .into_iter()
            .map(|nl| MorphItem {
                fixed_proper_surface: None,
                edit_cost: super::generator::weighted_edit_cost(low, &nl),
                diacritic_diffs: super::generator::count_diacritic_diffs(low, &nl),
                norm_lower: nl,
                sources: SRC_INFORMAL_EXACT | SRC_INFORMAL_MORPH,
                suffix_precision: 0.93,
            })
            .collect();
        let mut pool: Vec<MorphItem> = Vec::new();
        self.for_each_ascii_realization(low, low, |a, nl, informal| {
            if informal {
                pool.push(MorphItem {
                    fixed_proper_surface: None,
                    norm_lower: nl.to_owned(),
                    sources: SRC_INFORMAL_MORPH,
                    suffix_precision: 0.82,
                    edit_cost: super::generator::weighted_edit_cost(low, nl),
                    diacritic_diffs: super::generator::count_diacritic_diffs(low, nl),
                });
                return;
            }
            let proper = is_proper_noun(&a.item);
            if nl != low || proper {
                let fixed = if proper {
                    self.format_proper_or_abbr(a, Some(nl))
                } else {
                    None
                };
                let final_low = fixed.as_deref().map_or_else(|| nl.to_owned(), tr_lower);
                pool.push(MorphItem {
                    edit_cost: super::generator::weighted_edit_cost(low, &final_low),
                    diacritic_diffs: super::generator::count_diacritic_diffs(low, &final_low),
                    fixed_proper_surface: fixed,
                    norm_lower: final_low,
                    sources: SRC_FORMAL_MORPH,
                    suffix_precision: 0.0,
                });
            }
        });
        if pool.len() > 1 {
            let lm = &self.knowledge.clean_lm;
            pool.sort_by(|x, y| {
                let px = lm.unigram_log_prob(Some(&x.norm_lower));
                let py = lm.unigram_log_prob(Some(&y.norm_lower));
                py.total_cmp(&px)
            });
        }
        out.extend(pool.into_iter().take(6));
        out
    }

    /// A valid spelling of a candidate word, or `None`: the word itself if it's a
    /// regular formal word, the formal word of its informal analysis, or the most
    /// frequent formal word that its letters make with diacritics, or else the first
    /// proper noun they make.
    pub(super) fn realize_valid_word(&self, candidate: &str) -> Option<String> {
        if candidate.is_empty() {
            return None;
        }
        self.valid_words
            .get_or(candidate.to_owned(), || self.compute_valid_word(candidate))
    }

    fn compute_valid_word(&self, candidate: &str) -> Option<String> {
        if self.has_regular_strict_analysis(candidate) {
            return Some(candidate.to_owned());
        }
        if let Some(informal) = self.first_exact_informal(candidate, candidate) {
            return Some(informal);
        }
        let lm = &self.knowledge.clean_lm;
        let mut best_regular: Option<(String, f32)> = None;
        let mut fallback_proper: Option<String> = None;
        self.for_each_ascii_realization(candidate, candidate, |a, nl, _| {
            if is_abbreviation(&a.item) {
                return;
            }
            if !is_proper_noun(&a.item) {
                let lp = lm.unigram_log_prob(Some(nl));
                if best_regular.as_ref().map_or(true, |(_, best)| lp > *best) {
                    best_regular = Some((nl.to_owned(), lp));
                }
            } else if fallback_proper.is_none() {
                fallback_proper = Some(nl.to_owned());
            }
        });
        best_regular.map(|(w, _)| w).or(fallback_proper)
    }

    pub(super) fn first_exact_informal(&self, query: &str, raw: &str) -> Option<String> {
        self.exact_informal_realizations(query, raw, 1)
            .into_iter()
            .next()
    }

    fn exact_informal_realizations(&self, query: &str, raw: &str, limit: usize) -> Vec<String> {
        let mut out = Vec::new();
        for a in self.exact_informal.analyze(query).iter() {
            if !self.is_known_lexical(a)
                || !contains_informal_morpheme(a)
                || self.is_ext_interjection(&a.item)
                || self.is_vulgar_analysis(a)
            {
                continue;
            }
            if let Some(surface) = self.to_formal_surface(a) {
                if !strips_explicit_stem_diacritic(raw, &surface) {
                    out.push(tr_lower(&surface));
                    if out.len() >= limit {
                        break;
                    }
                }
            }
        }
        out
    }

    /// The formal word of an analysis with informal morphemes: Zemberek's
    /// `InformalAnalysisConverter.convert`.
    fn to_formal_surface(&self, a: &WordAnalysis) -> Option<String> {
        let formal = self.strict.words.to_formal(a).ok()??;
        Some(format!("{}{}", formal.stem, formal.suffix))
    }

    /// Calls `consumer` with each analysis of a word that ignores its missing
    /// diacritics, the formal word it makes and whether the analysis is informal.
    pub(super) fn for_each_ascii_realization(
        &self,
        query: &str,
        raw: &str,
        mut consumer: impl FnMut(&WordAnalysis, &str, bool),
    ) {
        for a in self.informal_ascii.analyze(query).iter() {
            if !self.is_known_lexical(a) || self.is_vulgar_analysis(a) {
                continue;
            }
            if self.is_ext_interjection(&a.item) {
                continue;
            }
            if contains_informal_morpheme(a) {
                if let Some(surface) = self.to_formal_surface(a) {
                    if !strips_explicit_stem_diacritic(raw, &surface) {
                        consumer(a, &tr_lower(&surface), true);
                    }
                }
            } else if !is_abbreviation(&a.item) {
                let ids: Vec<&str> = a.morphemes.iter().map(|m| m.id.as_str()).collect();
                let generated = self
                    .strict
                    .words
                    .analyzer
                    .generate_from_item(&a.item.id, &ids)
                    .unwrap_or_default();
                for g in &generated {
                    let surface: String = g.morpheme_parts().iter().map(|(_, s, _)| *s).collect();
                    if equals_ignore_diacritics(query, &surface) {
                        let nl = tr_lower(&surface);
                        if !strips_explicit_diacritic(raw, &nl) {
                            consumer(a, &nl, false);
                        }
                    }
                }
            }
        }
    }

    /// A proper noun capitalized, with an apostrophe before its suffixes where the
    /// spelling rules want one, or an abbreviation in uppercase. `None` for other
    /// words. `generated` is the word the analysis generated, in lowercase.
    pub(super) fn format_proper_or_abbr(
        &self,
        a: &WordAnalysis,
        generated: Option<&str>,
    ) -> Option<String> {
        let item = &a.item;
        let english = has(item, self.locale_en);
        let ending = analysis_ending(a, generated);
        let lemma = item.normalized_lemma();
        if is_abbreviation(item) {
            let upper = if english {
                lemma.to_uppercase()
            } else {
                crate::spelling::upper(lemma)
            };
            return Some(if ending.is_empty() {
                upper
            } else {
                format!("{upper}'{ending}")
            });
        }
        if !is_proper_noun(item) {
            return None;
        }
        let title = tr_capitalize(lemma);
        if ending.is_empty() {
            return Some(title);
        }
        if self.proper_noun_takes_apostrophe(a) {
            return Some(format!("{title}'{ending}"));
        }
        if let Some(generated) = generated {
            return Some(tr_capitalize(generated));
        }
        let stem = if has(item, self.no_quote) {
            lemma
        } else {
            &a.stem
        };
        Some(tr_capitalize(&format!("{stem}{ending}")))
    }

    /// Whether a proper noun's suffixes need an apostrophe: they do unless the item
    /// has `NoQuote` or the first suffix with letters is the plural or derivational.
    pub(super) fn proper_noun_takes_apostrophe(&self, a: &WordAnalysis) -> bool {
        if !has_ending(a) || has(&a.item, self.no_quote) {
            return false;
        }
        a.morphemes
            .iter()
            .skip(1)
            .find(|m| !m.surface.is_empty())
            .is_some_and(|m| m.id != "A3pl" && !m.derivational)
    }

    /// The vowel of the question clitic after a word: "ı", "i", "u" or "ü", or `None`
    /// when the word's analyses disagree or it has no vowel.
    pub(super) fn expected_question_vowel(&self, prev: &str) -> Option<char> {
        if prev.is_empty() {
            return None;
        }
        if let Some(a) = last_index_of(prev, '\'') {
            if a == 0 || a + 1 >= len(prev) {
                return None;
            }
            let suffix = from(prev, a + 1);
            if !DETACHED_NUM_SUFFIXES.contains(&suffix)
                && !DETACHED_WORD_APOSTROPHE_SUFFIXES.contains(&suffix)
            {
                return None;
            }
            return last_turkish_vowel(suffix).and_then(question_high_vowel);
        }
        self.question_vowels
            .get_or(prev.to_owned(), || self.compute_question_vowel(prev))
    }

    fn compute_question_vowel(&self, prev: &str) -> Option<char> {
        let (mut inverse, mut normal) = (false, false);
        for a in self.strict.analyze(prev).iter() {
            let item = &a.item;
            if !self.is_regular_word(a)
                || has(item, self.locale_en)
                || self.is_ext_interjection(item)
            {
                continue;
            }
            if !has_ending(a) && has(item, self.inverse_harmony) {
                inverse = true;
            } else {
                normal = true;
            }
        }
        if inverse == normal {
            return None;
        }
        let mut v = last_turkish_vowel(prev)?;
        if inverse {
            v = front_harmonized_twin(v);
        }
        question_high_vowel(v)
    }
}

/// The suffixes of an analysis, as they are in the generated word when there is one.
fn analysis_ending(a: &WordAnalysis, generated: Option<&str>) -> String {
    let ending = &a.suffix;
    if let Some(generated) = generated {
        if !ending.is_empty() {
            let lemma = tr_lower(a.item.normalized_lemma());
            let stem_len = if generated.starts_with(&lemma) {
                len(&lemma)
            } else {
                len(generated).min(len(&a.stem))
            };
            if stem_len < len(generated) {
                return from(generated, stem_len).to_owned();
            }
        }
    }
    ending.clone()
}
