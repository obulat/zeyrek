//! Python bindings of zeyrek-core, as the module `zeyrek_core`. zeyrek searches the
//! morphotactics graph with it when it's installed; `zeyrek/rust_search.py` turns
//! its paths into zeyrek's objects. `zeyrek/disambiguation.py` chooses the analyses
//! of a sentence with its `Weights`.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

/// The row of the path's stem in the lexicon cache, and each state it reaches, as
/// its index in `state_names`, with the letters it adds.
type Path = (u32, Vec<(u16, String)>);

/// The parts of a `SingleAnalysis`, as `analysis_of` makes them: the row of its
/// dictionary item, its stem and the rest of the word, the state that adds each
/// morpheme and the letters it adds, the index where each inflectional group
/// starts, and the parts of its disambiguation features.
type AnalysisParts = (u32, String, String, Vec<u16>, Vec<String>, Vec<u16>, Word);

fn parts(analysis: &zeyrek_core::Analysis) -> AnalysisParts {
    let (steps, boundaries) = analysis.morpheme_steps();
    let stem = steps.first().map_or("", |&(_, surface)| surface).to_owned();
    let suffix: String = steps.iter().skip(1).map(|&(_, surface)| surface).collect();
    let (states, surfaces) = steps
        .iter()
        .map(|&(state, surface)| (state, surface.to_owned()))
        .unzip();
    let word = Word(analysis.word());
    (
        analysis.item_row(),
        stem,
        suffix,
        states,
        surfaces,
        boundaries,
        word,
    )
}

fn path(analysis: &zeyrek_core::Analysis) -> Path {
    let steps = analysis
        .steps()
        .map(|(state, surface)| (state, surface.to_owned()))
        .collect();
    (analysis.stem_row(), steps)
}

fn value_error(error: zeyrek_core::Error) -> PyErr {
    PyValueError::new_err(error.to_string())
}

#[pyclass(frozen, module = "zeyrek_core")]
struct Analyzer(zeyrek_core::Analyzer);

#[pymethods]
impl Analyzer {
    #[new]
    #[pyo3(signature = (lexicon_cache, graph_files, ignore_diacritics = false))]
    fn new(
        lexicon_cache: &[u8],
        graph_files: Vec<(String, String)>,
        ignore_diacritics: bool,
    ) -> PyResult<Self> {
        let files: Vec<(&str, &str)> = graph_files
            .iter()
            .map(|(name, text)| (name.as_str(), text.as_str()))
            .collect();
        let analyzer = zeyrek_core::Analyzer::new(lexicon_cache, &files).map_err(value_error)?;
        Ok(Analyzer(if ignore_diacritics {
            analyzer.ignoring_diacritics()
        } else {
            analyzer
        }))
    }

    fn state_names(&self) -> Vec<String> {
        self.0.state_names().map(str::to_owned).collect()
    }

    fn paths(&self, py: Python<'_>, word: &str) -> PyResult<Vec<Path>> {
        py.detach(|| {
            self.0
                .paths(word)
                .map(|paths| paths.iter().map(path).collect())
        })
        .map_err(value_error)
    }

    /// The analyses of a word, each as the parts of its `SingleAnalysis` and of its
    /// disambiguation features.
    fn analyze(&self, py: Python<'_>, word: &str) -> PyResult<Vec<AnalysisParts>> {
        py.detach(|| {
            self.0
                .analyze(word)
                .map(|analyses| analyses.iter().map(parts).collect())
        })
        .map_err(value_error)
    }
}

/// The parts of an analysis the disambiguation features are made of, and the parts
/// zeyrek's rules look at.
#[pyclass(frozen, module = "zeyrek_core")]
struct Word(zeyrek_core::Word);

#[pymethods]
impl Word {
    #[new]
    #[pyo3(signature = (
        lemma,
        groups,
        lemma_and_groups,
        is_verb,
        ends_sentence,
        upper_proper,
        lower_proper,
        item = String::new(),
        proper_noun = false,
        pos = String::new(),
        morphemes = Vec::new(),
    ))]
    #[allow(clippy::too_many_arguments)]
    fn new(
        lemma: String,
        groups: Vec<String>,
        lemma_and_groups: String,
        is_verb: bool,
        ends_sentence: bool,
        upper_proper: bool,
        lower_proper: bool,
        item: String,
        proper_noun: bool,
        pos: String,
        morphemes: Vec<String>,
    ) -> Self {
        Word(zeyrek_core::Word {
            lemma,
            groups,
            lemma_and_groups,
            is_verb,
            ends_sentence,
            upper_proper,
            lower_proper,
            item,
            proper_noun,
            pos,
            morphemes,
        })
    }

    #[getter]
    fn item(&self) -> &str {
        &self.0.item
    }

    #[getter]
    fn proper_noun(&self) -> bool {
        self.0.proper_noun
    }

    #[getter]
    fn pos(&self) -> &str {
        &self.0.pos
    }

    #[getter]
    fn morphemes(&self) -> Vec<String> {
        self.0.morphemes.clone()
    }

    #[getter]
    fn lemma(&self) -> &str {
        &self.0.lemma
    }

    #[getter]
    fn groups(&self) -> Vec<String> {
        self.0.groups.clone()
    }

    #[getter]
    fn lemma_and_groups(&self) -> &str {
        &self.0.lemma_and_groups
    }

    #[getter]
    fn is_verb(&self) -> bool {
        self.0.is_verb
    }

    #[getter]
    fn ends_sentence(&self) -> bool {
        self.0.ends_sentence
    }

    #[getter]
    fn upper_proper(&self) -> bool {
        self.0.upper_proper
    }

    #[getter]
    fn lower_proper(&self) -> bool {
        self.0.lower_proper
    }
}

#[pyclass(frozen, module = "zeyrek_core")]
struct Weights(zeyrek_core::Weights);

#[pymethods]
impl Weights {
    #[new]
    fn new(model: &[u8]) -> PyResult<Self> {
        zeyrek_core::Weights::new(model)
            .map(Weights)
            .map_err(value_error)
    }

    fn __len__(&self) -> usize {
        self.0.len()
    }

    fn get(&self, feature: &str) -> f32 {
        self.0.get(feature)
    }

    fn best_path(&self, sentence: Vec<Vec<PyRef<'_, Word>>>) -> PyResult<Vec<usize>> {
        let words: Vec<Vec<&zeyrek_core::Word>> = sentence
            .iter()
            .map(|candidates| candidates.iter().map(|word| &word.0).collect())
            .collect();
        self.0.best_path(&words).map_err(value_error)
    }

    /// The index of the chosen analysis of each word of a sentence, or `None` for a
    /// word without analyses, with zeyrek's rules around the search.
    fn best_analyses(
        &self,
        tokens: Vec<String>,
        analyses: Vec<Vec<PyRef<'_, Word>>>,
    ) -> PyResult<Vec<Option<usize>>> {
        let tokens: Vec<&str> = tokens.iter().map(String::as_str).collect();
        let words: Vec<Vec<&zeyrek_core::Word>> = analyses
            .iter()
            .map(|word| word.iter().map(|analysis| &analysis.0).collect())
            .collect();
        self.0.best_analyses(&tokens, &words).map_err(value_error)
    }
}

/// Turns byte offsets of a text, in increasing order, into character offsets.
struct CharOffsets<'a> {
    text: &'a str,
    byte: usize,
    char: usize,
}

impl CharOffsets<'_> {
    fn of(&mut self, byte: usize) -> usize {
        self.char += self.text[self.byte..byte].chars().count();
        self.byte = byte;
        self.char
    }
}

/// zeyrek's tokenizer and sentence extractor, as `zeyrek.tokenization` has them.
#[pyclass(frozen, module = "zeyrek_core")]
struct Tokenizer(zeyrek_core::Tokenizer);

#[pymethods]
impl Tokenizer {
    #[new]
    fn new(abbreviations: &str, model: &[u8]) -> PyResult<Self> {
        zeyrek_core::Tokenizer::new(abbreviations, model)
            .map(Tokenizer)
            .map_err(value_error)
    }

    /// The tokens of a text, each as its text, the name of its type, and where it
    /// starts and ends, in characters.
    #[pyo3(signature = (text, keep_spaces = false))]
    fn tokenize(
        &self,
        py: Python<'_>,
        text: &str,
        keep_spaces: bool,
    ) -> Vec<(String, &'static str, usize, usize)> {
        py.detach(|| {
            let mut offsets = CharOffsets {
                text,
                byte: 0,
                char: 0,
            };
            self.0
                .tokenize(text, keep_spaces)
                .iter()
                .map(|token| {
                    let start = offsets.of(token.start);
                    let end = offsets.of(token.end);
                    (
                        text[token.start..token.end].to_owned(),
                        token.kind.name(),
                        start,
                        end,
                    )
                })
                .collect()
        })
    }

    /// Where each sentence of a text starts and ends, in characters.
    fn sentence_spans(&self, py: Python<'_>, text: &str) -> Vec<(usize, usize)> {
        py.detach(|| {
            let mut offsets = CharOffsets {
                text,
                byte: 0,
                char: 0,
            };
            self.0
                .sentence_spans(text)
                .iter()
                .map(|&(start, end)| (offsets.of(start), offsets.of(end)))
                .collect()
        })
    }
}

/// An analysis of a word, with the fields of `SingleAnalysis` and its item: the
/// item's id, lemma, root, parts of speech, pronunciation and index, the stem, the
/// suffix, each morpheme with its letters, the groups and the last part of speech.
type WordParts = (
    String,
    String,
    String,
    String,
    String,
    String,
    i32,
    String,
    String,
    Vec<(String, String)>,
    Vec<usize>,
    String,
);

fn word_parts(analysis: zeyrek_core::WordAnalysis) -> WordParts {
    let item = analysis.item;
    (
        item.id,
        item.lemma,
        item.root,
        item.primary_pos,
        item.secondary_pos,
        item.pronunciation,
        item.index,
        analysis.stem,
        analysis.suffix,
        analysis
            .morphemes
            .into_iter()
            .map(|morpheme| (morpheme.id, morpheme.surface))
            .collect(),
        analysis.group_boundaries,
        analysis.pos,
    )
}

/// A formatter of `zeyrek.formatters`, which writes an analysis as a string.
#[pyclass(frozen, module = "zeyrek_core")]
struct Formatter(zeyrek_core::Formatter);

#[pymethods]
impl Formatter {
    /// The formatter of a class of `zeyrek.formatters`, by the class name without
    /// `Formatter`, such as `Oflazer`, with the arguments it takes.
    #[new]
    #[pyo3(signature = (
        kind, add_surface = true, use_root = false, add_morphemes = true, style = "leipzig"
    ))]
    fn new(
        kind: &str,
        add_surface: bool,
        use_root: bool,
        add_morphemes: bool,
        style: &str,
    ) -> PyResult<Self> {
        use zeyrek_core::Formatter as F;
        let style = match style {
            "leipzig" => zeyrek_core::Style::Leipzig,
            "turkish" => zeyrek_core::Style::Turkish,
            "russian" => zeyrek_core::Style::Russian,
            _ => return Err(PyValueError::new_err(format!("Unknown style {style:?}"))),
        };
        Ok(Formatter(match kind {
            "Default" => F::Default { add_surface },
            "Morphemes" => F::Morphemes { add_surface },
            "Oflazer" => F::Oflazer { use_root },
            "Sequence" if add_surface || add_morphemes => F::Sequence {
                add_surface,
                add_morphemes,
            },
            "Sequence" => {
                return Err(PyValueError::new_err(
                    "A SequenceFormatter needs surfaces, morphemes or both",
                ))
            }
            "StemEnding" => F::StemEnding,
            "UD" => F::Ud { add_surface },
            "Readable" => F::Readable(style),
            _ => return Err(PyValueError::new_err(format!("Unknown formatter {kind:?}"))),
        }))
    }

    /// The formatter `MorphAnalyzer.formatters` has by this name, such as `UD`.
    #[staticmethod]
    fn named(name: &str) -> PyResult<Self> {
        zeyrek_core::Formatter::named(name)
            .map(Formatter)
            .ok_or_else(|| PyValueError::new_err(format!("Unknown formatter {name:?}")))
    }
}

/// zeyrek's analysis of any word, as `MorphAnalyzer._analyze` does it.
#[pyclass(frozen, module = "zeyrek_core")]
struct WordAnalyzer(zeyrek_core::WordAnalyzer);

#[pymethods]
impl WordAnalyzer {
    #[new]
    #[pyo3(signature = (
        lexicon_cache, graph_files, abbreviations, boundary_model, ordinals,
        ignore_diacritics = false,
    ))]
    fn new(
        lexicon_cache: &[u8],
        graph_files: Vec<(String, String)>,
        abbreviations: &str,
        boundary_model: &[u8],
        ordinals: &str,
        ignore_diacritics: bool,
    ) -> PyResult<Self> {
        let files: Vec<(&str, &str)> = graph_files
            .iter()
            .map(|(name, text)| (name.as_str(), text.as_str()))
            .collect();
        let mut analyzer =
            zeyrek_core::Analyzer::new(lexicon_cache, &files).map_err(value_error)?;
        if ignore_diacritics {
            analyzer = analyzer.ignoring_diacritics();
        }
        let tokenizer =
            zeyrek_core::Tokenizer::new(abbreviations, boundary_model).map_err(value_error)?;
        zeyrek_core::WordAnalyzer::new(analyzer, tokenizer, ordinals)
            .map(WordAnalyzer)
            .map_err(value_error)
    }

    /// Each analysis of a word, as a formatter writes it.
    fn formatted(
        &self,
        py: Python<'_>,
        word: &str,
        formatter: &Formatter,
    ) -> PyResult<Vec<String>> {
        py.detach(|| self.0.analyze(word))
            .map(|analyses| analyses.iter().map(|a| formatter.0.format(a)).collect())
            .map_err(value_error)
    }

    /// The analyses of a word, as `MorphAnalyzer._parse` finds them.
    fn analyze(&self, py: Python<'_>, word: &str) -> PyResult<Vec<WordParts>> {
        py.detach(|| self.0.analyze(word))
            .map(|analyses| analyses.into_iter().map(word_parts).collect())
            .map_err(value_error)
    }
}

#[pymodule]
#[pyo3(name = "zeyrek_core")]
fn zeyrek_core_module(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<Analyzer>()?;
    module.add_class::<Word>()?;
    module.add_class::<Weights>()?;
    module.add_class::<Tokenizer>()?;
    module.add_class::<WordAnalyzer>()?;
    module.add_class::<Formatter>()
}
