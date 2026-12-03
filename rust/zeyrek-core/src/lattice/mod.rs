//! Restoring the Turkish letters of text, with a lattice of candidate words: Zemberek's
//! `LatticeDeasciifier`. Python: `zeyrek/lattice_deasciifier.py`, which describes the
//! steps.
//!
//! Text is handled as UTF-16 code units and scores as `f32`, as in Java, so that the
//! features hash to the same values and the scores add up to the same sums.

mod candidates;
mod letters;
mod model;
mod scores;
mod text;

use std::num::NonZeroUsize;
use std::str::FromStr;
use std::sync::{Arc, Mutex};

use lru::LruCache;

use candidates::{Candidate, Morphology, add_if_new, is_obscure_only};
use model::{ConfusionSet, Model};
use text::{
    APOSTROPHE, Casing, DOTLESS_I, JString, Token, apply_casing_and_pins,
    contains_non_dotless_diacritic, contains_pinned, is, is_compatible, strip_circumflex, tokenize,
    turkish_lower,
};

use crate::Analyzer;
use crate::data::{Error, error};

/// Which circumflexes (â, î, û) the deasciifier writes. Circumflexes already in the
/// text are always kept.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum CircumflexMode {
    /// No new circumflexes.
    None,
    /// Only those that tell words apart, as in "kâr" and "kar" or "hâlâ" and "hala".
    #[default]
    DisambiguationOnly,
    /// Every circumflex the dictionaries or the corpus have.
    Full,
}

impl FromStr for CircumflexMode {
    type Err = Error;

    /// Reads a mode by its value in Python: "none", "disambiguation_only" or "full".
    fn from_str(name: &str) -> Result<CircumflexMode, Error> {
        match name {
            "none" => Ok(CircumflexMode::None),
            "disambiguation_only" => Ok(CircumflexMode::DisambiguationOnly),
            "full" => Ok(CircumflexMode::Full),
            _ => error(format!("No circumflex mode {name}")),
        }
    }
}

const DISAMBIGUATING_CIRCUMFLEX_LEMMAS: [&str; 20] = [
    "kâr", "hâlâ", "âdet", "âmâ", "dâhi", "dâhice", "âşık", "hâkim", "âlem", "yâr", "şûra", "tâbi",
    "vâris", "resmî", "askerî", "millî", "tarihî", "dinî", "ilmî", "edebî",
];
const PLAIN_TOKEN_CACHE: NonZeroUsize = NonZeroUsize::new(1024).unwrap();
const BEAM_WIDTH: usize = 4;

/// The candidates of a token, with their corpus priors and letter model scores.
struct Column {
    candidates: Vec<Candidate>,
    priors: Vec<f32>,
    letters: Vec<f32>,
}

impl Column {
    fn new(candidates: Vec<Candidate>, priors: Vec<f32>, letters: Vec<f32>) -> Column {
        Column {
            candidates,
            priors,
            letters,
        }
    }

    fn ambiguous(&self) -> bool {
        self.candidates.len() >= 2
    }
}

/// The analyses of a lowercase word without Turkish letters or an apostrophe; and,
/// unless it has none or only obscure ones and no corpus spellings, its candidates
/// with their priors.
struct PlainToken {
    base: Vec<Candidate>,
    resolved: Option<(Vec<Candidate>, Vec<f32>)>,
}

struct Hypothesis<'a> {
    previous: &'a Candidate,
    current: &'a Candidate,
    /// The index of `current` in its column.
    index: usize,
    score: f32,
    parent: Option<usize>,
}

/// Restores the Turkish letters of text typed without them, word by word, with the
/// analyses of each word and the words around it. Python:
/// `zeyrek.LatticeDeasciifier`.
///
/// Letters that are already Turkish stay as they are, and so do URLs, e-mail
/// addresses, mentions, and words with digits and no apostrophe, such as "covid19".
pub struct LatticeDeasciifier {
    model: Model,
    morphology: Morphology,
    boundary: Candidate,
    plain_tokens: Mutex<LruCache<JString, Arc<PlainToken>>>,
}

impl LatticeDeasciifier {
    /// Reads Zemberek's model, `lattice_deasciifier.bin`. The analyzer must be one of
    /// informal Turkish, as `Analyzer::bundled(true)` is.
    pub fn new(analyzer: Analyzer, model: &[u8]) -> Result<LatticeDeasciifier, Error> {
        Ok(LatticeDeasciifier {
            model: Model::read(model)?,
            morphology: Morphology::new(analyzer),
            boundary: Candidate::boundary(),
            plain_tokens: Mutex::new(LruCache::new(PLAIN_TOKEN_CACHE)),
        })
    }

    /// A deasciifier with the files of the zeyrek package, which the `bundled`
    /// feature builds into the crate.
    #[cfg(feature = "bundled")]
    pub fn bundled() -> Result<LatticeDeasciifier, Error> {
        LatticeDeasciifier::new(
            Analyzer::bundled(true)?,
            crate::bundled::LATTICE_DEASCIIFIER_MODEL,
        )
    }

    /// Returns the text with its Turkish letters restored. Words the dictionaries
    /// don't have get the spelling that the model of letters and vowel harmony finds
    /// most likely.
    pub fn deasciify(&self, text: &str, circumflex: CircumflexMode) -> String {
        self.restore(text, true, circumflex)
    }

    /// Returns the text with the Turkish letters of the words the dictionaries know
    /// restored, and the other words as they are.
    pub fn deasciify_known_words(&self, text: &str, circumflex: CircumflexMode) -> String {
        self.restore(text, false, circumflex)
    }

    fn restore(&self, text: &str, unknown_words: bool, mode: CircumflexMode) -> String {
        let units: JString = text.encode_utf16().collect();
        let mut tokens = tokenize(&units);
        if tokens.is_empty() {
            return text.to_owned();
        }
        let lattice = self.lattice(&units, &mut tokens);
        let chosen = self.decode(&tokens, &lattice);

        let mut out = Vec::with_capacity(units.len());
        let mut cursor = 0;
        for ((token, column), &index) in tokens.iter().zip(&lattice).zip(&chosen) {
            let candidate = &column.candidates[index];
            if token.immutable || (!unknown_words && candidate.oov) {
                continue;
            }
            let strip = match mode {
                CircumflexMode::None => true,
                CircumflexMode::DisambiguationOnly => !DISAMBIGUATING_CIRCUMFLEX_LEMMAS
                    .iter()
                    .any(|lemma| is(&candidate.lemma, lemma)),
                CircumflexMode::Full => false,
            };
            let surface = if strip {
                strip_circumflex(&candidate.surface)
            } else {
                candidate.surface.clone()
            };
            let restored = apply_casing_and_pins(token, &surface, candidate.foreign_stem);
            if restored != token.original {
                out.extend_from_slice(&units[cursor..token.start]);
                out.extend_from_slice(&restored);
                cursor = token.end;
            }
        }
        if out.is_empty() {
            return text.to_owned();
        }
        out.extend_from_slice(&units[cursor..]);
        String::from_utf16_lossy(&out)
    }

    fn lattice(&self, text: &[u16], tokens: &mut [Token]) -> Vec<Column> {
        if !contains_non_dotless_diacritic(text)
            && text.contains(&DOTLESS_I)
            && self.has_corrupted_dotless_i(tokens)
        {
            // Text lowercased as Turkish from uppercase ASCII ("ISTANBUL IYI MI" as
            // "ıstanbul ıyı mı") has "ı" for any "i".
            for token in tokens.iter_mut() {
                if !token.immutable && token.original.contains(&DOTLESS_I) {
                    *token = token.without_dotless_i_pin();
                }
            }
        }

        let mut lattice = Vec::with_capacity(tokens.len());
        for token in tokens.iter() {
            if token.immutable {
                let keep = Candidate::unknown(token.ascii_lower.clone(), token.original.len());
                lattice.push(Column::new(vec![keep], vec![0.0], vec![0.0]));
                continue;
            }
            if !token.is_plain_cacheable() {
                lattice.push(self.column(text, token, None));
                continue;
            }
            let plain = self.plain_token(&token.ascii_lower);
            match &plain.resolved {
                Some((resolved, priors))
                    if token.casing == Casing::Lower || token.sentence_start =>
                {
                    let letters = self.letter_scores(text, token, resolved);
                    lattice.push(Column::new(resolved.clone(), priors.clone(), letters));
                }
                _ => lattice.push(self.column(text, token, Some(plain.base.clone()))),
            }
        }
        lattice
    }

    fn letter_scores(&self, text: &[u16], token: &Token, candidates: &[Candidate]) -> Vec<f32> {
        if candidates.len() >= 2 {
            letters::letter_scores(&self.model.letters, text, token, candidates)
        } else {
            vec![0.0]
        }
    }

    fn plain_token(&self, ascii: &[u16]) -> Arc<PlainToken> {
        if let Some(cached) = self.plain_tokens.lock().expect("a cache").get(ascii) {
            return cached.clone();
        }
        let priors = &self.model.priors;
        let plain = if priors.is_foreign_ascii_keep(ascii, Casing::Lower) {
            let keep = vec![Candidate::unknown(ascii.to_vec(), ascii.len())];
            PlainToken {
                base: keep.clone(),
                resolved: Some((keep, vec![0.0])),
            }
        } else {
            let base = self.morphology.plain_with_fallbacks(ascii, None);
            let confusion = priors.confusion(ascii, Casing::Lower, false);
            let mut resolved = None;
            if confusion.is_some() || (!base.is_empty() && !is_obscure_only(&base)) {
                let mut merged = base.clone();
                self.merge_confusions(&mut merged, confusion, ascii, false);
                if !merged.is_empty() {
                    let priors = scores::empirical_priors(&merged, confusion);
                    resolved = Some((merged, priors));
                }
            }
            PlainToken { base, resolved }
        };
        let plain = Arc::new(plain);
        if ascii.len() <= 24 {
            self.plain_tokens
                .lock()
                .expect("a cache")
                .put(ascii.to_vec(), plain.clone());
        }
        plain
    }

    /// The candidates of any token: its analyses, its corpus spellings, and the letter
    /// model's spellings when those are missing or doubtful.
    fn column(&self, text: &[u16], token: &Token, base: Option<Vec<Candidate>>) -> Column {
        let priors = &self.model.priors;
        let pin = token.has_pinned_turkish;
        let mut candidates = base.unwrap_or_else(|| self.morphology.generate(token, priors));
        let confusion = priors.confusion(&token.ascii_lower, token.casing, token.sentence_start);
        self.merge_confusions(&mut candidates, confusion, &token.original, pin);

        if candidates.is_empty()
            || (confusion.is_none() && self.needs_letter_model(token, &candidates))
        {
            if candidates.is_empty() && !token.numeral_apostrophe && token.has_apostrophe() {
                self.add_unlisted_apostrophe_candidates(text, token, &mut candidates);
            }
            let limit = if candidates.is_empty() { 2 } else { 1 };
            let lower = turkish_lower(&token.original);
            let has_candidates = !candidates.is_empty();
            for (surface, _) in letters::decode_letters(&self.model.letters, text, token, limit) {
                if self.skip_vulgar(&surface, &lower, has_candidates) {
                    break;
                }
                if is_compatible(&token.original, &surface, pin) {
                    add_if_new(&mut candidates, Candidate::unknown(surface, 0));
                }
            }
            if !token.has_apostrophe()
                && ((!token.sentence_start && token.casing == Casing::Title)
                    || token.casing == Casing::Upper)
                && is_compatible(&token.original, &token.ascii_lower, pin)
            {
                add_if_new(
                    &mut candidates,
                    Candidate::unknown(token.ascii_lower.clone(), token.original.len()),
                );
            }
        }

        if candidates.is_empty() {
            let fallback = if pin {
                turkish_lower(&token.original)
            } else {
                token.ascii_lower.clone()
            };
            candidates.push(Candidate::unknown(fallback, 0));
        }

        let token_priors =
            if confusion.is_some() || !token.has_apostrophe() || token.numeral_apostrophe {
                scores::empirical_priors(&candidates, confusion)
            } else {
                scores::stem_priors(&candidates, token, priors)
            };
        let letters = self.letter_scores(text, token, &candidates);
        Column::new(candidates, token_priors, letters)
    }

    fn skip_vulgar(&self, surface: &[u16], lower: &[u16], has_candidates: bool) -> bool {
        (surface != lower || has_candidates) && self.morphology.is_vulgar_surface(surface)
    }

    fn merge_confusions(
        &self,
        candidates: &mut Vec<Candidate>,
        confusion: Option<&ConfusionSet>,
        original: &[u16],
        pin_dotless_i: bool,
    ) {
        let Some(confusion) = confusion else {
            return;
        };
        let lower = turkish_lower(original);
        let has_candidates = !candidates.is_empty();
        for surface in &confusion.surfaces {
            if is_compatible(original, surface, pin_dotless_i)
                && !self.skip_vulgar(surface, &lower, has_candidates)
            {
                add_if_new(candidates, Candidate::unknown(surface.clone(), 0));
            }
        }
    }

    /// Candidates of a word with an apostrophe whose stem nobody knows: the letter
    /// model's spellings of the stem, with the suffix harmonized after each.
    fn add_unlisted_apostrophe_candidates(
        &self,
        text: &[u16],
        token: &Token,
        candidates: &mut Vec<Candidate>,
    ) {
        let index = token.apostrophe();
        let stem_original = &token.original[..index];
        let stem_token = Token {
            start: token.start,
            end: token.start + index,
            original: stem_original.to_vec(),
            ascii_lower: token.ascii_lower[..index].to_vec(),
            casing: token.casing,
            apostrophe_index: -1,
            numeral_apostrophe: false,
            immutable: false,
            sentence_start: token.sentence_start,
            right_punct: APOSTROPHE,
            has_pinned_turkish: token.has_pinned_turkish && contains_pinned(stem_original),
        };
        let apostrophe = token.original[index];
        let suffix_ascii = &token.ascii_lower[index + 1..];
        for (stem, _) in letters::decode_letters(&self.model.letters, text, &stem_token, 2) {
            for candidate in self.morphology.harmonize_suffix(
                &stem,
                apostrophe,
                suffix_ascii,
                &stem,
                0,
                &token.original,
                token.has_pinned_turkish,
                false,
            ) {
                add_if_new(candidates, candidate);
            }
        }
    }

    fn needs_letter_model(&self, token: &Token, candidates: &[Candidate]) -> bool {
        if token.casing == Casing::Upper && self.model.priors.acronym(&token.ascii_lower).is_some()
        {
            return false;
        }
        if is_obscure_only(candidates) {
            return true;
        }
        if !token.sentence_start && token.casing == Casing::Title && !token.has_apostrophe() {
            return !candidates.iter().any(Candidate::is_proper_noun);
        }
        false
    }

    fn has_corrupted_dotless_i(&self, tokens: &[Token]) -> bool {
        let priors = &self.model.priors;
        tokens.iter().any(|token| {
            if token.immutable || !token.original.contains(&DOTLESS_I) {
                return false;
            }
            let pinned = self.morphology.generate(token, priors);
            if !pinned.is_empty() && !is_obscure_only(&pinned) {
                return false;
            }
            let unpinned = self
                .morphology
                .generate(&token.without_dotless_i_pin(), priors);
            !unpinned.is_empty() && !is_obscure_only(&unpinned)
        })
    }

    /// The index of the chosen candidate of each token.
    fn decode(&self, tokens: &[Token], lattice: &[Column]) -> Vec<usize> {
        if !lattice.iter().any(Column::ambiguous) {
            return vec![0; lattice.len()];
        }
        let unary = self.unary_scores(tokens, lattice);
        let mut chosen = self.beam_search(lattice, &unary);
        self.refine(lattice, &unary, &mut chosen);
        chosen
    }

    fn unary_scores(&self, tokens: &[Token], lattice: &[Column]) -> Vec<Vec<f32>> {
        let sentence_end = tokens[tokens.len() - 1].right_punct;
        let capitalized = tokens[0].casing == Casing::Title;
        lattice
            .iter()
            .enumerate()
            .map(|(i, column)| {
                if !column.ambiguous() {
                    return Vec::new();
                }
                column
                    .candidates
                    .iter()
                    .enumerate()
                    .map(|(ci, candidate)| {
                        let prior = scores::prior_score(
                            i,
                            tokens,
                            capitalized,
                            candidate,
                            column.priors[ci],
                            column.letters[ci],
                            &self.model.priors,
                        );
                        let features = scores::unary_features(
                            i,
                            tokens,
                            sentence_end,
                            capitalized,
                            candidate,
                            column.letters[ci],
                        );
                        prior + self.model.sentences.sum(&features)
                    })
                    .collect()
            })
            .collect()
    }

    /// Chooses the candidates from left to right, keeping the best few sequences by
    /// their candidates' scores and the pairs and trigrams they make.
    fn beam_search(&self, lattice: &[Column], unary: &[Vec<f32>]) -> Vec<usize> {
        let weights = &self.model.sentences;
        let mut hypotheses = vec![Hypothesis {
            previous: &self.boundary,
            current: &self.boundary,
            index: 0,
            score: 0.0,
            parent: None,
        }];
        let mut beam = vec![0];
        let mut features = Vec::with_capacity(16);
        for (i, column) in lattice.iter().enumerate() {
            let candidates = &column.candidates;
            if candidates.len() == 1 && (beam.len() == 1 || (i >= 1 && !lattice[i - 1].ambiguous()))
            {
                let mut parent = beam[0];
                let mut score = hypotheses[parent].score;
                if beam.len() > 1 {
                    // The one hypothesis kept at an unambiguous token after another unambiguous
                    // one.
                    score = f32::NEG_INFINITY;
                    for &h in &beam {
                        let hypothesis = &hypotheses[h];
                        features.clear();
                        scores::trigram_features(
                            hypothesis.previous,
                            hypothesis.current,
                            &candidates[0],
                            &mut features,
                        );
                        let total = hypothesis.score + weights.sum(&features);
                        if total > score {
                            score = total;
                            parent = h;
                        }
                    }
                }
                hypotheses.push(Hypothesis {
                    previous: hypotheses[parent].current,
                    current: &candidates[0],
                    index: 0,
                    score,
                    parent: Some(parent),
                });
                beam = vec![hypotheses.len() - 1];
                continue;
            }
            let mut next_beam: Vec<usize> = Vec::with_capacity(BEAM_WIDTH + 1);
            for &h in &beam {
                let (previous, current, base) = {
                    let hypothesis = &hypotheses[h];
                    (hypothesis.previous, hypothesis.current, hypothesis.score)
                };
                for (ci, candidate) in candidates.iter().enumerate() {
                    let unary = if candidates.len() > 1 {
                        unary[i][ci]
                    } else {
                        0.0
                    };
                    features.clear();
                    scores::transition_features(previous, current, candidate, &mut features);
                    let score = base + unary + weights.sum(&features);
                    if next_beam.len() == BEAM_WIDTH
                        && score <= hypotheses[next_beam[BEAM_WIDTH - 1]].score
                    {
                        continue;
                    }
                    let mut place = next_beam.len();
                    while place > 0 && score > hypotheses[next_beam[place - 1]].score {
                        place -= 1;
                    }
                    hypotheses.push(Hypothesis {
                        previous: current,
                        current: candidate,
                        index: ci,
                        score,
                        parent: Some(h),
                    });
                    next_beam.insert(place, hypotheses.len() - 1);
                    next_beam.truncate(BEAM_WIDTH);
                }
            }
            beam = next_beam;
        }
        let mut chosen = vec![0; lattice.len()];
        let mut h = beam[0];
        for i in (0..lattice.len()).rev() {
            chosen[i] = hypotheses[h].index;
            h = hypotheses[h].parent.expect("a hypothesis for each token");
        }
        chosen
    }

    /// Changes ambiguous tokens' candidates by the candidates on both sides and the
    /// content words further away: from right to left, where Turkish has its verbs and
    /// heads, then from left to right if anything changed.
    fn refine(&self, lattice: &[Column], unary: &[Vec<f32>], chosen: &mut [usize]) {
        let weights = &self.model.sentences;
        let n = lattice.len();
        let mut sequence: Vec<&Candidate> = lattice
            .iter()
            .zip(chosen.iter())
            .map(|(column, &index)| &column.candidates[index])
            .collect();
        let mut features = Vec::with_capacity(32);
        let right_to_left: Vec<usize> = (0..n).rev().collect();
        let left_to_right: Vec<usize> = (0..n).collect();
        for order in [right_to_left, left_to_right] {
            let mut changed = false;
            for i in order {
                let column = &lattice[i];
                if !column.ambiguous() {
                    continue;
                }
                let mut best = chosen[i];
                let mut best_score = f32::NEG_INFINITY;
                for (ci, candidate) in column.candidates.iter().enumerate() {
                    let score = scores::score_in_sequence(
                        i,
                        &sequence,
                        candidate,
                        unary[i][ci],
                        weights,
                        &self.boundary,
                        &mut features,
                    );
                    if score > best_score {
                        best_score = score;
                        best = ci;
                    }
                }
                if best != chosen[i] {
                    chosen[i] = best;
                    sequence[i] = &column.candidates[best];
                    changed = true;
                }
            }
            if !changed {
                break;
            }
        }
    }
}

#[cfg(all(test, feature = "bundled"))]
mod tests {
    use super::*;

    fn deasciifier() -> &'static LatticeDeasciifier {
        static DEASCIIFIER: std::sync::OnceLock<LatticeDeasciifier> = std::sync::OnceLock::new();
        DEASCIIFIER.get_or_init(|| LatticeDeasciifier::bundled().expect("the bundled files"))
    }

    #[test]
    fn restores_words_by_the_words_around_them() {
        let text = "Ruzgar sert esiyor ama hala disarida yuruyus yapan insanlar var.";
        assert_eq!(
            deasciifier().deasciify(text, CircumflexMode::DisambiguationOnly),
            "Rüzgar sert esiyor ama hâlâ dışarıda yürüyüş yapan insanlar var."
        );
        assert_eq!(
            deasciifier().deasciify(text, CircumflexMode::None),
            "Rüzgar sert esiyor ama hala dışarıda yürüyüş yapan insanlar var."
        );
        assert_eq!(
            deasciifier().deasciify(text, CircumflexMode::Full),
            "Rüzgâr sert esiyor ama hâlâ dışarıda yürüyüş yapan insanlar var."
        );
    }

    #[test]
    fn keeps_unknown_words_when_asked() {
        let text = "gelemiyom bugun, yapcam yarin, napiyosun";
        assert_eq!(
            deasciifier().deasciify(text, CircumflexMode::default()),
            "gelemiyom bugün, yapcam yarın, napıyosun"
        );
        assert_eq!(
            deasciifier().deasciify_known_words(text, CircumflexMode::default()),
            "gelemiyom bugün, yapcam yarın, napiyosun"
        );
    }

    #[test]
    fn takes_the_letters_of_known_words_from_the_words_their_items_make() {
        // "isadamlari" is `işadam:Noun+lar:A3pl+ı:P3sg`, a word "işadamı" doesn't
        // make, so "isadamlarina" and "isadamlarinada" are unknown.
        let text = "bazi isadamlarinada";
        assert_eq!(
            deasciifier().deasciify_known_words(text, CircumflexMode::None),
            "bazı isadamlarinada"
        );
        assert_eq!(
            deasciifier().deasciify(text, CircumflexMode::None),
            "bazı işadamlarinada"
        );
    }

    #[test]
    fn keeps_text_without_words() {
        for text in ["", "   ", "123 -- :)", "😀 😀"] {
            assert_eq!(
                deasciifier().deasciify(text, CircumflexMode::default()),
                text
            );
        }
    }

    #[test]
    fn reads_circumflex_modes_by_their_python_names() {
        assert_eq!(
            "full".parse::<CircumflexMode>().ok(),
            Some(CircumflexMode::Full)
        );
        assert!("FULL".parse::<CircumflexMode>().is_err());
    }
}
