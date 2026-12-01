//! The Viterbi search of `Disambiguator._search` in `zeyrek/disambiguation.py`, with
//! the weights of Zemberek's model, `model_15k_v25.bin`.
//!
//! The scores add up the model's 32-bit weights as 64-bit floats in the order the
//! Python code adds them, so both choose the same analyses, ties included.

use std::sync::{Mutex, MutexGuard, PoisonError};

use rustc_hash::FxHashMap;

use crate::data::{error, Error};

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
    cache: Mutex<Cache>,
}

/// The parts of an analysis the features are made of, as `_Word` in Python has them.
#[derive(Clone)]
pub struct Word {
    pub lemma: String,
    pub groups: Vec<String>,
    pub lemma_and_groups: String,
    pub is_verb: bool,
    pub ends_sentence: bool,
    pub upper_proper: bool,
    pub lower_proper: bool,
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
        }
    }
}

struct Reader<'a> {
    data: &'a [u8],
    offset: usize,
}

impl Reader<'_> {
    fn bytes(&mut self, count: usize) -> Result<&[u8], Error> {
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

    fn u32(&mut self) -> Result<u32, Error> {
        let bytes = self.bytes(4)?;
        Ok(u32::from_be_bytes(bytes.try_into().expect("4 bytes")))
    }

    fn count(&mut self) -> Result<usize, Error> {
        let value = self.u32()? as i32;
        usize::try_from(value).or_else(|_| error(format!("A count is negative: {value}.")))
    }

    fn ints(&mut self, count: usize) -> Result<Vec<i32>, Error> {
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

fn java_hash(units: &[u16]) -> u32 {
    units.iter().fold(0u32, |h, &unit| {
        h.wrapping_mul(31).wrapping_add(u32::from(unit))
    })
}

fn mphf_hash(units: &[u16], seed: u32) -> u32 {
    let start = if seed > 0 { seed } else { MPHF_SEED };
    let d = units.iter().fold(start, |d, &unit| {
        (d ^ u32::from(unit)).wrapping_mul(MPHF_MULTIPLIER)
    });
    d & 0x7FFF_FFFF
}

impl Weights {
    /// Reads a model file such as `model_15k_v25.bin`.
    pub fn new(model: &[u8]) -> Result<Weights, Error> {
        let mut reader = Reader {
            data: model,
            offset: 0,
        };
        if reader.u32()? != MAGIC {
            return error("This is not a Zemberek model file.");
        }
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
            cache: Mutex::default(),
        })
    }

    /// How many features the model has.
    pub fn len(&self) -> usize {
        self.data.len() / 2
    }

    pub fn is_empty(&self) -> bool {
        self.data.is_empty()
    }

    fn index(&self, units: &[u16]) -> Option<usize> {
        let initial_hash = mphf_hash(units, 0);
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
        self.get_units(&units)
    }

    /// The weight of a feature written in UTF-16, as Java's strings are, which the
    /// model hashes.
    fn get_units(&self, units: &[u16]) -> f32 {
        let fingerprint = (java_hash(units) & 0x7FF_FFFF) as i32;
        let Some(index) = self.index(units).map(|index| index * 2) else {
            return 0.0;
        };
        match self.data.get(index..index + 2) {
            Some(&[stored, weight]) if stored == fingerprint => f32::from_bits(weight as u32),
            _ => 0.0,
        }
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
        let mut cache = self.cache.lock().unwrap_or_else(PoisonError::into_inner);
        if cache.weights.len() >= CACHE_SIZE || cache.strings.len() >= CACHE_SIZE {
            cache.clear();
        }
        let mut scorer = Scorer {
            weights: self,
            cache,
            feature: Vec::new(),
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
        for position in 2..words.len() {
            let (firsts, previous_words, candidates) =
                (&words[position - 2], &words[position - 1], &words[position]);
            let unigrams: Vec<f64> = candidates
                .iter()
                .map(|word| scorer.unigram(word, position == 2))
                .collect();
            let mut bigrams: Vec<Option<Vec<f64>>> = vec![None; previous_words.len()];
            let mut slots: Vec<Option<usize>> = vec![None; previous_words.len() * candidates.len()];
            let mut next: Vec<State> = Vec::new();
            let states = positions.last().expect("a state");
            for (s, state) in states.iter().enumerate() {
                let (first, previous) = (&firsts[state.j], &previous_words[state.k]);
                let bigrams = bigrams[state.k].get_or_insert_with(|| {
                    candidates
                        .iter()
                        .map(|word| scorer.bigram(previous, word))
                        .collect()
                });
                let trigrams = scorer.trigrams(first, previous, candidates);
                for k in 0..candidates.len() {
                    let total = state.score + unigrams[k] + bigrams[k] + trigrams[k];
                    let slot = &mut slots[state.k * candidates.len() + k];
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

    /// Writes a feature as the model has it, such as `3:kitap+Noun+A3sg-oku+Verb`, in
    /// UTF-16.
    fn write(&self, Feature(kind, a, b, c): Feature, out: &mut Vec<u16>) {
        let text = |out: &mut Vec<u16>, text: &str| out.extend(text.bytes().map(u16::from));
        let string =
            |out: &mut Vec<u16>, id: u32| out.extend_from_slice(&self.strings[id as usize]);
        let (prefix, strings): (&str, &[u32]) = match kind {
            Kind::LemmaAndGroups => ("4:", &[a]),
            Kind::Lemma => ("10:", &[a]),
            Kind::GroupCount => {
                text(out, "22:");
                return number(out, a);
            }
            Kind::Group => {
                text(out, "20:");
                number(out, a);
                text(out, "-");
                return string(out, b);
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
        text(out, prefix);
        for (i, &id) in strings.iter().enumerate() {
            if i > 0 {
                text(out, "-");
            }
            string(out, id);
        }
    }
}

/// Writes a number in decimal digits.
fn number(out: &mut Vec<u16>, n: u32) {
    let start = out.len();
    let mut n = n;
    loop {
        out.push(u16::from(b'0') + (n % 10) as u16);
        n /= 10;
        if n == 0 {
            break;
        }
    }
    out[start..].reverse();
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
    cache: MutexGuard<'a, Cache>,
    /// The feature being looked up, written into the same buffer each time.
    feature: Vec<u16>,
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
        self.feature.clear();
        self.cache.write(feature, &mut self.feature);
        let weight = self.weights.get_units(&self.feature);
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

    fn trigrams(
        &mut self,
        first: &Candidate,
        previous: &Candidate,
        candidates: &[Candidate],
    ) -> Vec<f64> {
        let first_score = self.weight(Kind::FirstLemma, &[first.lemma]);
        let (first_last, previous_last) = (first.last_group(), previous.last_group());
        candidates
            .iter()
            .map(|word| {
                let lemmas = self.weight(
                    Kind::Trigram,
                    &[first.lemma_and_groups, word.lemma_and_groups],
                );
                let mut groups = 0.0;
                for &group in &word.groups {
                    groups += self.weight(Kind::GroupTrigram, &[first_last, previous_last, group]);
                }
                lemmas + first_score + groups
            })
            .collect()
    }
}

#[cfg(all(test, feature = "bundled"))]
mod tests {
    use super::*;

    const MODEL: &[u8] = include_bytes!(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../src/zeyrek/resources/tr/ambiguity/model_15k_v25.bin"
    ));

    fn word(lemma: &str, groups: &[&str]) -> Word {
        Word {
            lemma: lemma.to_owned(),
            groups: groups.iter().map(|&g| g.to_owned()).collect(),
            lemma_and_groups: format!("{lemma}+{}", groups.join("+")),
            is_verb: false,
            ends_sentence: false,
            upper_proper: false,
            lower_proper: false,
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
            cache.write(feature, &mut units);
            String::from_utf16(&units).unwrap()
        };
        assert_eq!(written(Feature(Kind::Group, 12, noun, 0)), "20:12-Noun");
        assert_eq!(written(Feature(Kind::GroupCount, 0, 0, 0)), "22:0");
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
