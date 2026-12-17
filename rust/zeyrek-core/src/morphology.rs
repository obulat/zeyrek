//! The morphological analyzer and the types its methods return.
//!
//! [`MorphAnalyzer::new`] builds an analyzer from [`Resources`] and [`Options`].
//! [`MorphAnalyzer::analyze_word`] returns every [`Parse`] of one word, and
//! [`MorphAnalyzer::analyze`] every parse of each word of a text.
//! [`MorphAnalyzer::disambiguate`] returns the most likely parse of each word in its
//! sentence, and [`MorphAnalyzer::best_parses`] does the same for a sentence already
//! split into words. [`MorphAnalyzer::best_analyses`] returns those analyses with
//! their morphemes. [`MorphAnalyzer::analyze_sentences`] returns each [`Sentence`]
//! of a text with its words. [`MorphAnalyzer::lemmatize`] returns the [`Lemmas`] of
//! a text, and [`MorphAnalyzer::derived_lemmas`] the lemmas of each analysis of a
//! word. [`MorphAnalyzer::generate`] and [`MorphAnalyzer::generate_from_item`]
//! generate words from a stem or a dictionary item and a list of morphemes, and
//! [`MorphAnalyzer::to_formal`] converts the analyses of an informal word to the
//! formal word.
//! [`MorphAnalyzer::add_dictionary`] adds words to the lexicon.
//!
//! Python: `zeyrek.MorphAnalyzer`.

use std::borrow::Cow;
use std::path::Path;
use std::sync::{Arc, PoisonError, RwLock};

use rayon::prelude::*;

use crate::cache::Cache;
use crate::data::{Error, error};
use crate::words::WordAnalysis;
use crate::{Analysis, Analyzer, Formatter, Tokenizer, Weights, Word, WordAnalyzer};

/// One analysis of a word. Python: `zeyrek.Parse`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Parse {
    /// The word as it was written.
    pub word: String,
    /// The dictionary form of the word, such as `yazmak` for `yazıldı`.
    pub lemma: String,
    /// The part of speech of the word's last inflectional group.
    pub pos: String,
    /// The short names of the word's morphemes, such as `Noun`, `A3pl` and `Abl`.
    pub morphemes: Vec<String>,
    /// The analysis as the analyzer's formatter writes it.
    pub formatted: String,
}

/// A word in a sentence, with its analyses. The word is `text[start..end]` of the
/// analyzed text, with byte offsets. Python: `zeyrek.morphology.WordAnalysis`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct WordInSentence {
    pub word: String,
    pub start: usize,
    pub end: usize,
    /// The most likely analysis of the word in its sentence.
    pub best: Parse,
    /// Every analysis of the word, as [`MorphAnalyzer::analyze_word`] returns them.
    pub analyses: Vec<Parse>,
}

/// A sentence and the analyses of its words. The sentence is `text[start..end]` of
/// the analyzed text, with byte offsets. Python: `zeyrek.morphology.SentenceAnalysis`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Sentence {
    pub text: String,
    pub start: usize,
    pub end: usize,
    pub words: Vec<WordInSentence>,
}

/// The lemmas of a text that [`MorphAnalyzer::lemmatize`] returns.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Lemmas {
    /// The lemma of the most likely analysis of each word.
    Best(Vec<String>),
    /// Each word and every lemma it can have, with `return_all_lemmas`.
    All(Vec<(String, Vec<String>)>),
}

/// The contents of the files the analyzer reads. They are the lexicon cache, the
/// formal and informal morphotactic graphs, the abbreviations, the ordinals, and
/// Zemberek's sentence boundary and disambiguation models.
pub struct Resources {
    pub lexicon_cache: Vec<u8>,
    pub graph: String,
    pub informal_graph: String,
    pub abbreviations: String,
    pub sentence_boundary_model: Vec<u8>,
    pub ordinals: String,
    pub disambiguation_model: Vec<u8>,
}

impl Resources {
    /// Reads the files from a folder with the layout of zeyrek's `resources` folder.
    /// Returns an error when a file can't be read or a text file isn't UTF-8.
    pub fn from_folder(folder: &Path) -> Result<Resources, Error> {
        let bytes = |path: &str| {
            std::fs::read(folder.join(path))
                .or_else(|e| error(format!("Can't read {path} in {}: {e}", folder.display())))
        };
        let text = |path: &str| {
            String::from_utf8(bytes(path)?).or_else(|_| error(format!("{path} isn't UTF-8")))
        };
        Ok(Resources {
            lexicon_cache: bytes("tr/lexicon.cache")?,
            graph: text("tr/morphotactics.txt")?,
            informal_graph: text("tr/morphotactics-informal.txt")?,
            abbreviations: text("tokenization/abbreviations.txt")?,
            sentence_boundary_model: bytes("tokenization/sentence-boundary-model.bin")?,
            ordinals: text("tr/turkish-ordinal-numbers.txt")?,
            disambiguation_model: bytes("tr/ambiguity/model_15k_v25.bin")?,
        })
    }
}

/// The options of [`MorphAnalyzer::new`]. The defaults are those of Python's
/// `zeyrek.MorphAnalyzer`.
#[derive(Clone, Copy, Debug)]
pub struct Options {
    /// How to write the `formatted` field of each [`Parse`].
    pub formatter: Formatter,
    /// Whether [`MorphAnalyzer::lemmatize`] returns every lemma of each word.
    pub return_all_lemmas: bool,
    /// How many words' analyses to keep. 0 keeps none.
    pub cache_size: usize,
    /// Whether to analyze informal, spoken Turkish too, such as "geliyom".
    pub informal: bool,
    /// Whether to analyze words as if they had the diacritics they're missing, such
    /// as "siraci" as "sıracı" and "şıracı".
    pub ignore_diacritics: bool,
    /// Whether to analyze a word that the dictionaries list, but that a shorter
    /// root and a suffix also make, from that root, as "yürüttü" from "yürümek".
    pub inner_roots: bool,
}

impl Default for Options {
    fn default() -> Options {
        Options {
            formatter: Formatter::Default { add_surface: true },
            return_all_lemmas: false,
            cache_size: 10_000,
            informal: false,
            ignore_diacritics: false,
            inner_roots: false,
        }
    }
}

/// Where a sentence starts and ends, its tokens, and their best analyses.
type SentenceTokens = (usize, usize, Vec<crate::Token>, Vec<Option<WordAnalysis>>);

/// An analysis of a word, with the features the disambiguation model scores.
pub(crate) struct Analyzed {
    pub(crate) analysis: WordAnalysis,
    features: Word,
}

/// Analyzes Turkish words and texts. Python: `zeyrek.MorphAnalyzer`.
pub struct MorphAnalyzer {
    pub(crate) words: WordAnalyzer,
    weights: Weights,
    /// How to write the `formatted` field of each [`Parse`].
    pub formatter: Formatter,
    /// Whether [`MorphAnalyzer::lemmatize`] returns every lemma of each word.
    pub return_all_lemmas: bool,
    /// Whether a word that a shorter root and a suffix also make is analyzed from
    /// that root.
    pub inner_roots: bool,
    /// The analyses of the words analyzed before, as many as the `cache_size` option.
    /// Words that are already there are read together, by the threads that analyze
    /// the sentences of a text.
    cache: RwLock<Cache<Arc<[Analyzed]>>>,
}

/// The lemma, then the stem up to the end of each derivational suffix, without
/// repeats. A verb's lemma loses its infinitive suffix. Python: `_derived_lemmas`.
// Ported from `SingleAnalysis.getLemmas` in Zemberek 0.22.0.
fn derived_lemmas(analysis: &WordAnalysis) -> Vec<String> {
    let mut lemmas = vec![analysis.item.normalized_lemma().to_owned()];
    let surfaces: Vec<&str> = analysis
        .morphemes
        .iter()
        .map(|m| m.surface.as_str())
        .collect();
    let mut boundaries = analysis.group_boundaries.clone();
    boundaries.push(surfaces.len());
    let mut stem: String = surfaces[..boundaries[1]].concat();
    // The stem as it's written with no suffix after it: "çocuk" for "çocuğ", but
    // "dağ" and "zeytinyağ" keep the "ğ" of their roots.
    let root_end = analysis.item.root.chars().next_back();
    let mut bare = match (stem.strip_suffix('ğ'), root_end) {
        (Some(rest), Some(last @ ('k' | 'g'))) => format!("{rest}{last}"),
        _ => stem.clone(),
    };
    for pair in boundaries[1..].windows(2) {
        let (start, end) = (pair[0], pair[1]);
        let suffix = surfaces[start];
        let lemma = if suffix.is_empty() {
            bare.clone()
        } else {
            let word = format!("{stem}{suffix}");
            match word.strip_suffix('ğ') {
                // "çocukluğ-umuz" is "çocukluk" without its suffixes.
                Some(rest) => format!("{rest}k"),
                None => word,
            }
        };
        if !lemmas.contains(&lemma) {
            lemmas.push(lemma.clone());
        }
        let group = surfaces[start..end].concat();
        if !group.is_empty() {
            stem.push_str(&group);
            bare = if group == suffix { lemma } else { stem.clone() };
        }
    }
    lemmas
}

fn is_proper(analysis: &WordAnalysis) -> bool {
    matches!(analysis.item.secondary_pos.as_str(), "Prop" | "Abbrv")
}

/// Whether `other` derives the stem that `analysis` starts from with a suffix, and
/// then has the same morphemes. A derivation without letters doesn't count.
/// Python: `_derives`.
fn derives(other: &WordAnalysis, analysis: &WordAnalysis) -> bool {
    let morphemes = &other.morphemes;
    let stem = &analysis.morphemes[0].surface;
    other.group_boundaries[1..].iter().any(|&start| {
        !morphemes[start].surface.is_empty()
            && morphemes[..=start]
                .iter()
                .map(|m| m.surface.as_str())
                .collect::<String>()
                == *stem
            && morphemes[start + 1..]
                .iter()
                .map(|m| &m.id)
                .eq(analysis.morphemes.iter().map(|m| &m.id))
            && morphemes[start + 2..]
                .iter()
                .map(|m| &m.surface)
                .eq(analysis.morphemes[1..].iter().map(|m| &m.surface))
    })
}

/// The analysis among `analyses` that reads the word as `analysis` does, from its
/// inner root. Each step goes to the analysis that derives the stem of the one
/// before with the fewest letters added, until none does. Proper nouns and
/// abbreviations keep their own analyses. Python: `_inner_root`.
fn inner_root<'a>(mut analysis: &'a WordAnalysis, analyses: &'a [Analyzed]) -> &'a WordAnalysis {
    if is_proper(analysis) {
        return analysis;
    }
    loop {
        let root_length = |a: &WordAnalysis| a.morphemes[0].surface.chars().count();
        // The first of the longest roots, as Python's `max` takes it.
        let mut closest: Option<&WordAnalysis> = None;
        for other in analyses.iter().map(|a| &a.analysis) {
            if !is_proper(other)
                && root_length(other) < root_length(analysis)
                && closest.is_none_or(|c| root_length(other) > root_length(c))
                && derives(other, analysis)
            {
                closest = Some(other);
            }
        }
        match closest {
            Some(other) => analysis = other,
            None => return analysis,
        }
    }
}

impl MorphAnalyzer {
    /// The analyses of a word, without those that `inner_roots` replaces.
    fn analyses<'a>(&self, analyses: &'a [Analyzed]) -> Vec<&'a WordAnalysis> {
        analyses
            .iter()
            .map(|a| &a.analysis)
            .filter(|&a| !self.inner_roots || std::ptr::eq(inner_root(a, analyses), a))
            .collect()
    }

    pub fn new(resources: &Resources, options: Options) -> Result<MorphAnalyzer, Error> {
        let mut graphs = vec![("morphotactics.txt", resources.graph.as_str())];
        if options.informal {
            graphs.push((
                "morphotactics-informal.txt",
                resources.informal_graph.as_str(),
            ));
        }
        let mut analyzer = Analyzer::new(&resources.lexicon_cache, &graphs)?;
        if options.ignore_diacritics {
            analyzer = analyzer.ignoring_diacritics();
        }
        let tokenizer =
            Tokenizer::new(&resources.abbreviations, &resources.sentence_boundary_model)?;
        Ok(MorphAnalyzer {
            words: WordAnalyzer::new(analyzer, tokenizer, &resources.ordinals)?,
            weights: Weights::new(&resources.disambiguation_model)?,
            formatter: options.formatter,
            return_all_lemmas: options.return_all_lemmas,
            inner_roots: options.inner_roots,
            cache: RwLock::new(Cache::new(options.cache_size)),
        })
    }

    /// The analyses of a word, from the cache when the word was analyzed before.
    /// Python: `MorphAnalyzer._parse`.
    pub(crate) fn parse(&self, word: &str) -> Result<Arc<[Analyzed]>, Error> {
        let cached = self
            .cache
            .read()
            .unwrap_or_else(PoisonError::into_inner)
            .get(word);
        if let Some(analyses) = cached {
            return Ok(analyses);
        }
        let analyses: Arc<[Analyzed]> = self
            .words
            .analyze(word)?
            .into_iter()
            .map(|analysis| Analyzed {
                features: self.words.features(&analysis),
                analysis,
            })
            .collect();
        self.cache
            .write()
            .unwrap_or_else(PoisonError::into_inner)
            .insert(word.to_owned(), analyses.clone());
        Ok(analyses)
    }

    fn to_parse(&self, word: &str, analysis: Option<&WordAnalysis>) -> Parse {
        let Some(analysis) = analysis else {
            return Parse {
                word: word.to_owned(),
                lemma: "Unk".to_owned(),
                pos: "Unk".to_owned(),
                morphemes: vec!["Unk".to_owned()],
                formatted: "Unk".to_owned(),
            };
        };
        Parse {
            word: word.to_owned(),
            lemma: analysis.item.lemma.clone(),
            pos: analysis.pos.clone(),
            morphemes: analysis.morphemes.iter().map(|m| m.id.clone()).collect(),
            formatted: self.formatter.format(analysis),
        }
    }

    /// The analyses of one word, without tokenizing it, or a single `Unk` parse if
    /// it has none.
    pub fn analyze_word(&self, word: &str) -> Result<Vec<Parse>, Error> {
        let analyses = self.parse(word)?;
        if analyses.is_empty() {
            return Ok(vec![self.to_parse(word, None)]);
        }
        Ok(self
            .analyses(&analyses)
            .into_iter()
            .map(|a| self.to_parse(word, Some(a)))
            .collect())
    }

    fn tokens<'t>(&self, text: &'t str) -> Vec<&'t str> {
        self.words
            .tokenizer
            .tokenize(text, false)
            .iter()
            .map(|token| &text[token.start..token.end])
            .collect()
    }

    /// The analyses of each word of a text.
    pub fn analyze(&self, text: &str) -> Result<Vec<Vec<Parse>>, Error> {
        self.tokens(text)
            .into_par_iter()
            .map(|word| self.analyze_word(word))
            .collect()
    }

    /// The most likely analysis of each word of a sentence, or `None` for a word
    /// without analyses. Python: `MorphAnalyzer._best_analyses`.
    pub fn best_analyses(&self, words: &[&str]) -> Result<Vec<Option<WordAnalysis>>, Error> {
        let analyses: Vec<Arc<[Analyzed]>> = words
            .iter()
            .map(|word| self.parse(word))
            .collect::<Result<_, _>>()?;
        let features: Vec<Vec<&Word>> = analyses
            .iter()
            .map(|word| word.iter().map(|a| &a.features).collect())
            .collect();
        let best = self.weights.best_analyses(words, &features)?;
        Ok(best
            .iter()
            .zip(&analyses)
            .map(|(k, word)| {
                k.map(|k| {
                    let best = &word[k].analysis;
                    match self.inner_roots {
                        true => inner_root(best, word).clone(),
                        false => best.clone(),
                    }
                })
            })
            .collect())
    }

    /// The most likely analysis of each word of a sentence that is already split into
    /// words, or `None` for a word without analyses. Python:
    /// `MorphAnalyzer._best_analyses`.
    // zeyrek's benchmarks score annotated corpora with this method.
    pub fn best_parses(&self, words: &[&str]) -> Result<Vec<Option<Parse>>, Error> {
        Ok(self
            .best_analyses(words)?
            .iter()
            .zip(words)
            .map(|(analysis, word)| analysis.as_ref().map(|a| self.to_parse(word, Some(a))))
            .collect())
    }

    /// Splits a text into sentences and finds the best analyses of each sentence's
    /// words. `each` turns a sentence's start, end, tokens and best analyses into a
    /// result. The sentences are analyzed in parallel, and the results keep their
    /// order. Python: `MorphAnalyzer._sentences`.
    fn sentences<T: Send>(
        &self,
        text: &str,
        each: impl Fn(SentenceTokens) -> Result<T, Error> + Sync,
    ) -> Result<Vec<T>, Error> {
        let tokenizer = &self.words.tokenizer;
        tokenizer
            .sentence_spans(text)
            .into_par_iter()
            .map(|(start, end)| {
                let sentence = &text[start..end];
                let tokens = tokenizer.tokenize(sentence, false);
                let words: Vec<&str> = tokens.iter().map(|t| &sentence[t.start..t.end]).collect();
                let best = self.best_analyses(&words)?;
                each((start, end, tokens, best))
            })
            .collect()
    }

    /// The most likely analysis of each word of a text, chosen from the words around
    /// it with Zemberek's disambiguation model. Before the choice, a lowercase word
    /// loses its proper noun analyses when it has others and the sentence has capital
    /// letters. After it, the agreement rules in `rules.rs` can correct choices that
    /// depend on words further away than the model sees.
    pub fn disambiguate(&self, text: &str) -> Result<Vec<Parse>, Error> {
        let sentences = self.sentences(text, |(start, end, tokens, best)| {
            let sentence = &text[start..end];
            Ok(tokens
                .iter()
                .zip(&best)
                .map(|(token, analysis)| {
                    self.to_parse(&sentence[token.start..token.end], analysis.as_ref())
                })
                .collect::<Vec<_>>())
        })?;
        Ok(sentences.into_iter().flatten().collect())
    }

    /// The sentences of a text, and each word's most likely analysis and all its
    /// analyses, with where each sentence and word is in the text.
    pub fn analyze_sentences(&self, text: &str) -> Result<Vec<Sentence>, Error> {
        self.sentences(text, |(start, end, tokens, best)| {
            let sentence = &text[start..end];
            let mut words = Vec::with_capacity(tokens.len());
            for (token, analysis) in tokens.iter().zip(&best) {
                let word = &sentence[token.start..token.end];
                words.push(WordInSentence {
                    word: word.to_owned(),
                    start: start + token.start,
                    end: start + token.end,
                    best: self.to_parse(word, analysis.as_ref()),
                    analyses: self.analyze_word(word)?,
                });
            }
            Ok(Sentence {
                text: sentence.to_owned(),
                start,
                end,
                words,
            })
        })
    }

    /// The lemma of each word of a text, from its most likely analysis in its
    /// sentence. With `return_all_lemmas`, every lemma each word can have instead. A
    /// word without analyses is its own lemma.
    pub fn lemmatize(&self, text: &str) -> Result<Lemmas, Error> {
        if !self.return_all_lemmas {
            let sentences = self.sentences(text, |(start, end, tokens, best)| {
                let sentence = &text[start..end];
                Ok(tokens
                    .iter()
                    .zip(&best)
                    .map(|(token, analysis)| match analysis {
                        Some(analysis) => analysis.item.lemma.clone(),
                        None => sentence[token.start..token.end].to_owned(),
                    })
                    .collect::<Vec<_>>())
            })?;
            return Ok(Lemmas::Best(sentences.into_iter().flatten().collect()));
        }
        let result = self
            .tokens(text)
            .into_par_iter()
            .map(|word| {
                let mut lemmas: Vec<String> = Vec::new();
                for analysis in self.analyses(&self.parse(word)?) {
                    if !lemmas.contains(&analysis.item.lemma) {
                        lemmas.push(analysis.item.lemma.clone());
                    }
                }
                if lemmas.is_empty() {
                    lemmas.push(word.to_owned());
                }
                Ok((word.to_owned(), lemmas))
            })
            .collect::<Result<_, Error>>()?;
        Ok(Lemmas::All(result))
    }

    /// The lemmas of a word for each of its analyses, from the root to the stem
    /// after the last derivational suffix.
    pub fn derived_lemmas(&self, word: &str) -> Result<Vec<Vec<String>>, Error> {
        let mut result: Vec<Vec<String>> = Vec::new();
        for analyzed in self.parse(word)?.iter() {
            let lemmas = derived_lemmas(&analyzed.analysis);
            if !result.contains(&lemmas) {
                result.push(lemmas);
            }
        }
        Ok(result)
    }

    /// The words that the morphemes make with each stem that `stem` starts with, as
    /// [`Analyzer::generate`] finds them. The `word` of each parse is the generated
    /// word.
    pub fn generate(&self, stem: &str, morphemes: &[&str]) -> Result<Vec<Parse>, Error> {
        let analyses = self.words.analyzer.generate(stem, morphemes)?;
        Ok(self.generated(&analyses))
    }

    /// The words that the stems of the item with the id `item_id` make with the
    /// morphemes, as [`Analyzer::generate_from_item`] finds them. The `word` of each
    /// parse is the generated word.
    pub fn generate_from_item(
        &self,
        item_id: &str,
        morphemes: &[&str],
    ) -> Result<Vec<Parse>, Error> {
        let analyses = self.words.analyzer.generate_from_item(item_id, morphemes)?;
        Ok(self.generated(&analyses))
    }

    /// Converts each analysis of an informal word to the formal word, as
    /// [`WordAnalyzer::to_formal`] does: one item for each parse that
    /// [`MorphAnalyzer::analyze_word`] returns, in its order. An analysis without
    /// informal morphemes keeps its parse, and the `word` of a converted one is the
    /// formal word, as generation writes it: in lowercase, without an apostrophe. An
    /// item is `None` when the formal morphemes make no word.
    pub fn to_formal(&self, word: &str) -> Result<Vec<Option<Parse>>, Error> {
        let analyses = self.parse(word)?;
        if analyses.is_empty() {
            return Ok(vec![Some(self.to_parse(word, None))]);
        }
        analyses
            .iter()
            .map(|analyzed| {
                Ok(match self.words.to_formal(&analyzed.analysis)? {
                    None => None,
                    Some(Cow::Borrowed(analysis)) => Some(self.to_parse(word, Some(analysis))),
                    Some(Cow::Owned(formal)) => Some(self.generated_parse(&formal)),
                })
            })
            .collect()
    }

    fn generated(&self, analyses: &[Analysis]) -> Vec<Parse> {
        analyses
            .iter()
            .map(|analysis| self.generated_parse(&WordAnalysis::of(analysis)))
            .collect()
    }

    /// The parse of a generated analysis, whose `word` is the generated word.
    fn generated_parse(&self, analysis: &WordAnalysis) -> Parse {
        let word = format!("{}{}", analysis.stem, analysis.suffix);
        self.to_parse(&word, Some(analysis))
    }

    /// Adds the words of a dictionary to the analyzer and empties the cache. The text
    /// has a word on each line in Zemberek's dictionary format, with its attributes in
    /// brackets, such as `biyomedikal [P:Adj; A:InverseHarmony]`. Words the lexicon
    /// already has are skipped. Python: `MorphAnalyzer.add_dictionary`, which reads a
    /// file.
    pub fn add_dictionary(&mut self, text: &str) -> Result<(), Error> {
        self.words.analyzer.add_dictionary(text)?;
        self.cache
            .get_mut()
            .unwrap_or_else(PoisonError::into_inner)
            .clear();
        Ok(())
    }
}
