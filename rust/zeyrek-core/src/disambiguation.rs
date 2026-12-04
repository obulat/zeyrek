//! The Viterbi search of `Disambiguator._search` in `zeyrek/disambiguation.py`, with
//! the weights of Zemberek's model, `model_15k_v25.bin`.
//!
//! The scores add up the model's 32-bit weights as 64-bit floats in the order the
//! Python code adds them, so both choose the same analyses, ties included.

use std::sync::{Mutex, PoisonError};

use rustc_hash::FxHashMap;

use crate::data::{Error, error};
use crate::rules;

const MAGIC: u32 = 0xCAFE_BEEF;
const MPHF_SEED: u32 = 0x811C_9DC5;
const MPHF_MULTIPLIER: u32 = 16_777_619;
/// The cache starts over when it has this many weights or strings. Python's cache
/// keeps as many weights.
const CACHE_SIZE: usize = 1_000_000;

struct HashLevel {
    key_count: u32,
    seeds: Vec<u8>,
    failed_indexes: Vec<i32>,
}

/// The feature weights of Zemberek's `LossyIntLookup`, as `Weights` in Python reads
/// them.
pub struct Weights {
    data: Vec<i32>,
    levels: Vec<HashLevel>,
    /// The weights that searches looked up, since the same features come up again.
    /// Each search takes a cache from this list and puts it back when it's done, so
    /// searches on other threads don't wait for each other.
    caches: Mutex<Vec<Cache>>,
}

/// The parts of an analysis that the model's features are made of, and the parts the
/// rules in `rules` look at. Python: `_Word`.
#[derive(Clone)]
pub struct Word {
    pub lemma: String,
    pub groups: Vec<String>,
    pub lemma_and_groups: String,
    pub is_verb: bool,
    pub ends_sentence: bool,
    pub upper_proper: bool,
    pub lower_proper: bool,
    /// The id of the dictionary item, such as `kitap_Noun`.
    pub item: String,
    /// Whether the dictionary item is a proper noun.
    pub proper_noun: bool,
    /// The part of speech of the last inflectional group, such as `Noun` or `Adj`.
    pub pos: String,
    /// The id of each morpheme, without `Nom` and `Pnon`.
    pub morphemes: Vec<String>,
}

impl Word {
    fn boundary(token: &str, ends_sentence: bool) -> Word {
        Word {
            lemma: token.to_owned(),
            groups: vec![token.to_owned()],
            lemma_and_groups: format!("{token}+{token}"),
            is_verb: false,
            ends_sentence,
            upper_proper: false,
            lower_proper: false,
            item: String::new(),
            proper_noun: false,
            pos: String::new(),
            morphemes: Vec::new(),
        }
    }

    /// The stand-in analysis that the search uses for a word without analyses.
    /// Python: `_unknown`.
    fn unknown(token: &str) -> Word {
        Word {
            lemma: "UNK".to_owned(),
            groups: vec!["UnknownSecUnknown".to_owned()],
            lemma_and_groups: "UNK+UnknownSecUnknown".to_owned(),
            ends_sentence: token == ".",
            ..Word::boundary("", false)
        }
    }
}

/// Reads the big-endian values of a model file that Java wrote. `dependency.rs`
/// adds the methods that read the parser model's floats, strings and matrices.
pub(crate) struct Reader<'a> {
    data: &'a [u8],
    offset: usize,
}

impl<'a> Reader<'a> {
    pub(crate) fn new(data: &'a [u8]) -> Reader<'a> {
        Reader { data, offset: 0 }
    }
}

impl Reader<'_> {
    pub(crate) fn bytes(&mut self, count: usize) -> Result<&[u8], Error> {
        let end = self
            .offset
            .checked_add(count)
            .filter(|&end| end <= self.data.len());
        let Some(end) = end else {
            return error("The model file ends too soon.");
        };
        let bytes = &self.data[self.offset..end];
        self.offset = end;
        Ok(bytes)
    }

    pub(crate) fn u32(&mut self) -> Result<u32, Error> {
        let bytes = self.bytes(4)?;
        Ok(u32::from_be_bytes(bytes.try_into().expect("4 bytes")))
    }

    pub(crate) fn count(&mut self) -> Result<usize, Error> {
        let value = self.u32()? as i32;
        usize::try_from(value).or_else(|_| error(format!("A count is negative: {value}.")))
    }

    pub(crate) fn ints(&mut self, count: usize) -> Result<Vec<i32>, Error> {
        let size = count.checked_mul(4);
        let Some(size) = size else {
            return error("A count is too large.");
        };
        Ok(self
            .bytes(size)?
            .chunks_exact(4)
            .map(|chunk| i32::from_be_bytes(chunk.try_into().expect("4 bytes")))
            .collect())
    }
}

fn mphf_hash(units: &(impl Units + ?Sized), seed: u32) -> u32 {
    let mut d = if seed > 0 { seed } else { MPHF_SEED };
    units.each(|unit| d = (d ^ u32::from(unit)).wrapping_mul(MPHF_MULTIPLIER));
    d & 0x7FFF_FFFF
}

/// Text as UTF-16 code units, which the hashes read one at a time.
trait Units {
    fn each(&self, f: impl FnMut(u16));
}

impl Units for [u16] {
    fn each(&self, mut f: impl FnMut(u16)) {
        for &unit in self {
            f(unit);
        }
    }
}

impl Weights {
    /// Reads a model file such as `model_15k_v25.bin`.
    pub fn new(model: &[u8]) -> Result<Weights, Error> {
        let mut reader = Reader::new(model);
        if reader.u32()? != MAGIC {
            return error("This is not a Zemberek model file.");
        }
        // Zemberek wrote the model in Java. It finds a feature by hashes of the
        // feature's UTF-16 code units, and checks the match with a fingerprint from
        // Java's `String.hashCode`. Lookups must hash features the same way, as
        // `get_units` does.
        let length = reader.count()?;
        let data = reader.ints(length)?;
        let level_count = reader.count()?;
        let mut levels = Vec::with_capacity(level_count);
        for _ in 0..level_count {
            let key_count = reader.u32()?;
            let bucket_count = reader.count()?;
            let seeds = reader.bytes(bucket_count)?.to_vec();
            let failed_count = reader.count()?;
            let failed_indexes = reader.ints(failed_count)?;
            if key_count == 0 || seeds.is_empty() {
                return error("A hash level of the model is empty.");
            }
            levels.push(HashLevel {
                key_count,
                seeds,
                failed_indexes,
            });
        }
        if data.len() % 2 != 0 {
            return error("The model's data has an odd length.");
        }
        Ok(Weights {
            data,
            levels,
            caches: Mutex::default(),
        })
    }

    /// How many features the model has.
    pub fn len(&self) -> usize {
        self.data.len() / 2
    }

    pub fn is_empty(&self) -> bool {
        self.data.is_empty()
    }

    /// The index of a feature in the data, from its hash without a seed.
    fn index(&self, units: &(impl Units + ?Sized), initial_hash: u32) -> Option<usize> {
        for (i, level) in self.levels.iter().enumerate() {
            let seed = level.seeds[initial_hash as usize % level.seeds.len()];
            if seed != 0 {
                let index = (mphf_hash(units, u32::from(seed)) % level.key_count) as usize;
                return if i == 0 {
                    Some(index)
                } else {
                    let index = *self.levels[i - 1].failed_indexes.get(index)?;
                    usize::try_from(index).ok()
                };
            }
        }
        None
    }

    /// The weight of a feature, or 0 if the model doesn't have it.
    pub fn get(&self, feature: &str) -> f32 {
        let units: Vec<u16> = feature.encode_utf16().collect();
        self.get_units(units.as_slice())
    }

    /// The weight of a feature given as UTF-16 code units.
    fn get_units(&self, units: &(impl Units + ?Sized)) -> f32 {
        // Java's `String.hashCode`, for the fingerprint, and the hash without a seed,
        // in one pass over the units.
        let (mut java, mut initial) = (0u32, MPHF_SEED);
        units.each(|unit| {
            java = java.wrapping_mul(31).wrapping_add(u32::from(unit));
            initial = (initial ^ u32::from(unit)).wrapping_mul(MPHF_MULTIPLIER);
        });
        let fingerprint = (java & 0x7FF_FFFF) as i32;
        let Some(index) = self
            .index(units, initial & 0x7FFF_FFFF)
            .map(|index| index * 2)
        else {
            return 0.0;
        };
        match self.data.get(index..index + 2) {
            Some(&[stored, weight]) if stored == fingerprint => f32::from_bits(weight as u32),
            _ => 0.0,
        }
    }

    /// The index of the chosen analysis of each word of a sentence, or `None` for a
    /// word without analyses. Before the search, `rules::drop_lowercase_proper_nouns`
    /// removes candidates. When `rules::agreement_rules` then limits the candidates,
    /// the sentence is searched again with them. Python:
    /// `Disambiguator.best_analyses`.
    ///
    /// Returns an error when `tokens` and `analyses` have different lengths.
    pub fn best_analyses(
        &self,
        tokens: &[&str],
        analyses: &[Vec<&Word>],
    ) -> Result<Vec<Option<usize>>, Error> {
        if tokens.len() != analyses.len() {
            return error("Each token needs a list of analyses.");
        }
        let candidates = rules::drop_lowercase_proper_nouns(tokens, analyses);
        let best = self.search(tokens, analyses, &candidates)?;
        match rules::agreement_rules(tokens, analyses, &candidates, &best) {
            Some(constrained) => self.search(tokens, analyses, &constrained),
            None => Ok(best),
        }
    }

    /// The index of the chosen analysis of each word. For each word, `candidates` has
    /// the indexes of the analyses the search may choose from. A word without
    /// candidates is searched as an unknown word and gets `None`. Python:
    /// `Disambiguator._search`.
    fn search(
        &self,
        tokens: &[&str],
        analyses: &[Vec<&Word>],
        candidates: &[Vec<usize>],
    ) -> Result<Vec<Option<usize>>, Error> {
        let unknown: Vec<Option<Word>> = tokens
            .iter()
            .zip(candidates)
            .map(|(token, word)| word.is_empty().then(|| Word::unknown(token)))
            .collect();
        let sentence: Vec<Vec<&Word>> = candidates
            .iter()
            .enumerate()
            .map(|(i, word)| match &unknown[i] {
                Some(unknown) => vec![unknown],
                None => word.iter().map(|&k| analyses[i][k]).collect(),
            })
            .collect();
        let path = self.best_path(&sentence)?;
        Ok(candidates
            .iter()
            .zip(path)
            .map(|(word, k)| word.get(k).copied())
            .collect())
    }

    /// The index of the best analysis of each word of a sentence, given the
    /// candidates of each word: a Viterbi search over pairs of consecutive
    /// candidates, as the features look at three words at a time.
    pub fn best_path(&self, sentence: &[Vec<&Word>]) -> Result<Vec<usize>, Error> {
        if sentence.iter().any(Vec::is_empty) {
            return error("Each word needs at least one candidate.");
        }
        if sentence.iter().flatten().any(|word| word.groups.is_empty()) {
            return error("Each candidate needs at least one group.");
        }
        let mut cache = self
            .caches
            .lock()
            .unwrap_or_else(PoisonError::into_inner)
            .pop()
            .unwrap_or_default();
        if cache.weights.len() >= CACHE_SIZE || cache.strings.len() >= CACHE_SIZE {
            cache.clear();
        }
        let mut scorer = Scorer {
            weights: self,
            cache,
        };
        let begin = Word::boundary("<s>", false);
        let end = Word::boundary("</s>", true);
        let mut words: Vec<Vec<Candidate>> = vec![
            vec![scorer.candidate(&begin)],
            vec![scorer.candidate(&begin)],
        ];
        for candidates in sentence {
            words.push(
                candidates
                    .iter()
                    .map(|word| scorer.candidate(word))
                    .collect(),
            );
        }
        words.push(vec![scorer.candidate(&end)]);

        // The states at each position, in the order Python's dict has them: the
        // indexes of the last two candidates, the best score, and the state before.
        struct State {
            j: usize,
            k: usize,
            score: f64,
            back: usize,
        }
        let mut positions: Vec<Vec<State>> = vec![vec![State {
            j: 0,
            k: 0,
            score: 0.0,
            back: 0,
        }]];
        // Scores that several states share, in buffers that each position reuses.
        // `bigrams` has the scores of the candidates after each previous word.
        // `first_scores` has the weight of each first word's lemma, and `lemmas` the
        // weights of each first word's lemma and groups with each candidate's. These
        // are looked up the first time a state needs them.
        let mut unigrams: Vec<f64> = Vec::new();
        let mut bigrams: Vec<f64> = Vec::new();
        let mut has_bigrams: Vec<bool> = Vec::new();
        let mut first_scores: Vec<Option<f64>> = Vec::new();
        let mut lemmas: Vec<f64> = Vec::new();
        let mut groups: Vec<f64> = Vec::new();
        let mut slots: Vec<Option<usize>> = Vec::new();
        for position in 2..words.len() {
            let (firsts, previous_words, candidates) =
                (&words[position - 2], &words[position - 1], &words[position]);
            let n = candidates.len();
            unigrams.clear();
            unigrams.extend(
                candidates
                    .iter()
                    .map(|word| scorer.unigram(word, position == 2)),
            );
            has_bigrams.clear();
            has_bigrams.resize(previous_words.len(), false);
            bigrams.resize(previous_words.len() * n, 0.0);
            first_scores.clear();
            first_scores.resize(firsts.len(), None);
            lemmas.resize(firsts.len() * n, 0.0);
            slots.clear();
            slots.resize(previous_words.len() * n, None);
            let mut next: Vec<State> = Vec::new();
            let states = positions.last().expect("a state");
            for (s, state) in states.iter().enumerate() {
                let (first, previous) = (&firsts[state.j], &previous_words[state.k]);
                let bigrams = &mut bigrams[state.k * n..(state.k + 1) * n];
                if !has_bigrams[state.k] {
                    has_bigrams[state.k] = true;
                    for (score, word) in bigrams.iter_mut().zip(candidates) {
                        *score = scorer.bigram(previous, word);
                    }
                }
                let lemmas = &mut lemmas[state.j * n..(state.j + 1) * n];
                let first_score = *first_scores[state.j]
                    .get_or_insert_with(|| scorer.lemma_trigrams(first, candidates, lemmas));
                scorer.group_trigrams(first, previous, candidates, &mut groups);
                for k in 0..candidates.len() {
                    // The parts are added in the order Python adds them, so the float
                    // sums are the same.
                    let trigram = lemmas[k] + first_score + groups[k];
                    let total = state.score + unigrams[k] + bigrams[k] + trigram;
                    let slot = &mut slots[state.k * n + k];
                    match *slot {
                        Some(n) if total <= next[n].score => {}
                        Some(n) => {
                            next[n].score = total;
                            next[n].back = s;
                        }
                        None => {
                            *slot = Some(next.len());
                            next.push(State {
                                j: state.k,
                                k,
                                score: total,
                                back: s,
                            });
                        }
                    }
                }
            }
            positions.push(next);
        }

        let last = positions.last().expect("a state");
        let mut best = 0;
        for (n, state) in last.iter().enumerate() {
            if state.score > last[best].score {
                best = n;
            }
        }
        // Each state's `k` is the candidate it chose at its position; the first is
        // the start, and the last is the end of the sentence.
        let mut path = Vec::with_capacity(sentence.len());
        let mut n = best;
        for states in positions[1..].iter().rev() {
            path.push(states[n].k);
            n = states[n].back;
        }
        path.reverse();
        path.pop();
        Ok(path)
    }
}

/// The weights that searches looked up, by feature, and an id for each string that
/// features are made of: the lemmas, groups, and lemmas with groups of the words.
/// The strings are kept in UTF-16, so a feature the cache doesn't have is written
/// as the model hashes it without converting its strings each time.
#[derive(Default)]
struct Cache {
    weights: FxHashMap<Feature, f32>,
    ids: FxHashMap<Box<str>, u32>,
    strings: Vec<Box<[u16]>>,
}

/// A feature of the model: its kind, and the ids of its strings or a number.
/// `Cache::write` writes it as the model has it.
#[derive(Clone, Copy, PartialEq, Eq, Hash)]
struct Feature(Kind, u32, u32, u32);

#[derive(Clone, Copy, PartialEq, Eq, Hash)]
enum Kind {
    LemmaAndGroups,
    Lemma,
    GroupCount,
    Group,
    InitialProper,
    Proper,
    ProperLemma,
    LowerProper,
    Bigram,
    LemmaBigram,
    PreviousLemma,
    GroupBigram,
    EndsVerb,
    Trigram,
    FirstLemma,
    GroupTrigram,
}

impl Cache {
    fn id(&mut self, string: &str) -> u32 {
        if let Some(&id) = self.ids.get(string) {
            return id;
        }
        let id = self.strings.len() as u32;
        self.ids.insert(string.into(), id);
        self.strings.push(string.encode_utf16().collect());
        id
    }

    fn clear(&mut self) {
        self.weights.clear();
        self.ids.clear();
        self.strings.clear();
    }

    /// A feature as the model has it, such as `3:kitap+Noun+A3sg-oku+Verb`.
    fn feature(&self, feature: Feature) -> Written<'_> {
        Written {
            strings: &self.strings,
            feature,
        }
    }
}

/// A feature as the model has it, read unit by unit from the cache's strings without
/// building the whole string.
struct Written<'a> {
    strings: &'a [Box<[u16]>],
    feature: Feature,
}

impl Units for Written<'_> {
    fn each(&self, mut f: impl FnMut(u16)) {
        let Feature(kind, a, b, c) = self.feature;
        let (prefix, strings): (&str, &[u32]) = match kind {
            Kind::LemmaAndGroups => ("4:", &[a]),
            Kind::Lemma => ("10:", &[a]),
            Kind::GroupCount => {
                text(&mut f, "22:");
                return number(&mut f, a);
            }
            Kind::Group => {
                text(&mut f, "20:");
                number(&mut f, a);
                text(&mut f, "-");
                return self.strings[b as usize].each(f);
            }
            Kind::InitialProper => ("P:INIT_PROPER:", &[a]),
            Kind::Proper => ("P:PROPER", &[]),
            Kind::ProperLemma => ("P:PROPER:", &[a]),
            Kind::LowerProper => ("P:LOWER_PROPER", &[]),
            Kind::Bigram => ("3:", &[a, b]),
            Kind::LemmaBigram => ("9:", &[a, b]),
            Kind::PreviousLemma => ("10b:", &[a]),
            Kind::GroupBigram => ("17:", &[a, b]),
            Kind::EndsVerb => ("P:ENDSVERB", &[]),
            Kind::Trigram => ("2:", &[a, b]),
            Kind::FirstLemma => ("10c:", &[a]),
            Kind::GroupTrigram => ("15:", &[a, b, c]),
        };
        text(&mut f, prefix);
        for (i, &id) in strings.iter().enumerate() {
            if i > 0 {
                text(&mut f, "-");
            }
            self.strings[id as usize].each(&mut f);
        }
    }
}

/// Passes each byte of ASCII text to `f` as a UTF-16 unit.
fn text(f: &mut impl FnMut(u16), text: &str) {
    for byte in text.bytes() {
        f(u16::from(byte));
    }
}

/// Passes the decimal digits of a number to `f`, the most significant first.
fn number(f: &mut impl FnMut(u16), n: u32) {
    let mut place = 1;
    while place <= n / 10 {
        place *= 10;
    }
    while place > 0 {
        f(u16::from(b'0') + (n / place % 10) as u16);
        place /= 10;
    }
}

/// A word of a search, as the ids of its strings.
struct Candidate<'a> {
    word: &'a Word,
    lemma: u32,
    lemma_and_groups: u32,
    groups: Vec<u32>,
}

impl Candidate<'_> {
    fn last_group(&self) -> u32 {
        *self.groups.last().expect("a group")
    }
}

/// Scores the candidates of a search from the weights of their features, looking in
/// the cache before the model.
struct Scorer<'a> {
    weights: &'a Weights,
    cache: Cache,
}

impl Drop for Scorer<'_> {
    fn drop(&mut self) {
        let cache = std::mem::take(&mut self.cache);
        self.weights
            .caches
            .lock()
            .unwrap_or_else(PoisonError::into_inner)
            .push(cache);
    }
}

impl<'w> Scorer<'_> {
    fn candidate(&mut self, word: &'w Word) -> Candidate<'w> {
        Candidate {
            word,
            lemma: self.cache.id(&word.lemma),
            lemma_and_groups: self.cache.id(&word.lemma_and_groups),
            groups: word
                .groups
                .iter()
                .map(|group| self.cache.id(group))
                .collect(),
        }
    }

    fn weight(&mut self, kind: Kind, ids: &[u32]) -> f64 {
        let id = |i: usize| ids.get(i).copied().unwrap_or(0);
        let feature = Feature(kind, id(0), id(1), id(2));
        if let Some(&weight) = self.cache.weights.get(&feature) {
            return f64::from(weight);
        }
        let weight = self.weights.get_units(&self.cache.feature(feature));
        self.cache.weights.insert(feature, weight);
        f64::from(weight)
    }

    // The scores below add the weights in the order `Disambiguator` adds them, and
    // each sum of the weights of a word's groups starts at 0 as Python's `sum` does.

    fn unigram(&mut self, word: &Candidate, sentence_initial: bool) -> f64 {
        let mut score = self.weight(Kind::LemmaAndGroups, &[word.lemma_and_groups])
            + self.weight(Kind::Lemma, &[word.lemma])
            + self.weight(Kind::GroupCount, &[word.groups.len() as u32]);
        let mut groups = 0.0;
        for (k, &group) in word.groups.iter().enumerate() {
            groups += self.weight(Kind::Group, &[k as u32, group]);
        }
        score += groups;
        if word.word.upper_proper {
            score += if sentence_initial {
                self.weight(Kind::InitialProper, &[word.lemma])
            } else {
                self.weight(Kind::Proper, &[]) + self.weight(Kind::ProperLemma, &[word.lemma])
            };
        } else if word.word.lower_proper {
            score += self.weight(Kind::LowerProper, &[]);
        }
        score
    }

    fn bigram(&mut self, previous: &Candidate, word: &Candidate) -> f64 {
        let mut score = self.weight(
            Kind::Bigram,
            &[previous.lemma_and_groups, word.lemma_and_groups],
        ) + self.weight(Kind::LemmaBigram, &[previous.lemma, word.lemma])
            + self.weight(Kind::PreviousLemma, &[previous.lemma]);
        let mut groups = 0.0;
        for &group in &word.groups {
            groups += self.weight(Kind::GroupBigram, &[previous.last_group(), group]);
        }
        score += groups;
        if word.word.ends_sentence && previous.word.is_verb {
            score += self.weight(Kind::EndsVerb, &[]);
        }
        score
    }

    /// Writes into `scores` the weight of the first word's lemma and groups with each
    /// candidate's. Returns the weight of the first word's lemma.
    fn lemma_trigrams(
        &mut self,
        first: &Candidate,
        candidates: &[Candidate],
        scores: &mut [f64],
    ) -> f64 {
        for (score, word) in scores.iter_mut().zip(candidates) {
            *score = self.weight(
                Kind::Trigram,
                &[first.lemma_and_groups, word.lemma_and_groups],
            );
        }
        self.weight(Kind::FirstLemma, &[first.lemma])
    }

    /// Writes into `scores`, for each candidate, the sum of the weights of its groups
    /// after the last groups of the first two words.
    fn group_trigrams(
        &mut self,
        first: &Candidate,
        previous: &Candidate,
        candidates: &[Candidate],
        scores: &mut Vec<f64>,
    ) {
        let (first_last, previous_last) = (first.last_group(), previous.last_group());
        scores.clear();
        scores.extend(candidates.iter().map(|word| {
            let mut groups = 0.0;
            for &group in &word.groups {
                groups += self.weight(Kind::GroupTrigram, &[first_last, previous_last, group]);
            }
            groups
        }));
    }
}

#[cfg(all(test, feature = "bundled"))]
mod tests {
    use super::*;

    const MODEL: &[u8] = crate::bundled::DISAMBIGUATION_MODEL;

    fn word(lemma: &str, groups: &[&str]) -> Word {
        Word {
            lemma: lemma.to_owned(),
            groups: groups.iter().map(|&g| g.to_owned()).collect(),
            lemma_and_groups: format!("{lemma}+{}", groups.join("+")),
            is_verb: false,
            ends_sentence: false,
            upper_proper: false,
            lower_proper: false,
            item: lemma.to_owned(),
            proper_noun: false,
            pos: groups.first().map_or("", |g| g).to_owned(),
            morphemes: groups.iter().map(|&g| g.to_owned()).collect(),
        }
    }

    #[test]
    fn weights_are_the_ones_python_reads() {
        let weights = Weights::new(MODEL).unwrap();
        assert_eq!(weights.len(), 350_093);
        assert_eq!(weights.get("10:kitap").to_bits(), 0x3ff6_a23a);
        assert_eq!(weights.get("P:ENDSVERB").to_bits(), 0x3ffa_16af);
        assert_eq!(weights.get("yok böyle bir özellik"), 0.0);
    }

    #[test]
    fn features_are_written_as_the_model_has_them() {
        let mut cache = Cache::default();
        let (noun, kitap, oku) = (
            cache.id("Noun"),
            cache.id("kitap+Noun"),
            cache.id("oku+Verb"),
        );
        let written = |feature| {
            let mut units = Vec::new();
            cache.feature(feature).each(|unit| units.push(unit));
            String::from_utf16(&units).unwrap()
        };
        assert_eq!(written(Feature(Kind::Group, 12, noun, 0)), "20:12-Noun");
        assert_eq!(written(Feature(Kind::GroupCount, 0, 0, 0)), "22:0");
        assert_eq!(written(Feature(Kind::GroupCount, 10, 0, 0)), "22:10");
        assert_eq!(
            written(Feature(Kind::Bigram, kitap, oku, 0)),
            "3:kitap+Noun-oku+Verb"
        );
        assert_eq!(
            written(Feature(Kind::GroupTrigram, noun, noun, noun)),
            "15:Noun-Noun-Noun"
        );
        assert_eq!(written(Feature(Kind::EndsVerb, 0, 0, 0)), "P:ENDSVERB");
    }

    #[test]
    fn other_files_are_errors() {
        assert!(Weights::new(b"ZYLX").is_err());
        assert!(Weights::new(&MODEL[..1000]).is_err());
    }

    #[test]
    fn the_path_has_a_candidate_of_each_word() {
        let weights = Weights::new(MODEL).unwrap();
        let (noun, verb) = (word("kitap", &["Noun"]), word("kitap", &["Verb"]));
        let path = weights
            .best_path(&[vec![&noun, &verb], vec![&noun]])
            .unwrap();
        assert_eq!(path.len(), 2);
        assert_eq!(path[1], 0);
        assert!(weights.best_path(&[vec![&noun], vec![]]).is_err());
        assert!(weights.best_path(&[vec![&word("kitap", &[])]]).is_err());
    }
}
