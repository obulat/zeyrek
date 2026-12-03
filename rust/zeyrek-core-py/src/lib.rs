//! The Python module `zeyrek_core`, zeyrek's analyzer in Rust.
//!
//! - `Analyzer` finds the analyses of a word in the morphotactics graph, and `Weights`
//!   chooses the analyses of a sentence with the disambiguation model. zeyrek uses
//!   them when zeyrek-core is installed, in `zeyrek/rust_search.py` and
//!   `zeyrek/disambiguation.py`.
//! - `Tokenizer` splits a text into tokens and sentences, and `WordAnalyzer` analyzes
//!   any word or token.
//! - `MorphAnalyzer` analyzes, disambiguates and lemmatizes text, and returns `Parse`,
//!   `WordAnalysis` and `SentenceAnalysis` named tuples. `Formatter` writes an
//!   analysis as a string.
//! - `deasciify` restores the Turkish letters of text typed without them, and
//!   `SpellChecker` checks spelling and suggests corrections.

use std::ffi::CString;
use std::path::PathBuf;
use std::sync::OnceLock;

use pyo3::exceptions::{PyKeyError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyList, PyTuple};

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

/// The parts of an analysis that the disambiguation features are made of, and the
/// parts that the rules before and after the search check.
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
    /// word without analyses. Before the search, a lowercase word loses its
    /// proper-noun analyses if it has others and the sentence has capital letters.
    /// After it, the agreement rules can correct a choice with a second search.
    /// Raises `ValueError` if `tokens` and `analyses` differ in length.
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

/// Splits a text into tokens and sentences. Python: `zeyrek.tokenization`.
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

/// An analysis of a word: its dictionary item's id, lemma, root, primary and
/// secondary part of speech, pronunciation and index, then the stem, the suffix,
/// each morpheme id with its letters, the index of the morpheme each inflectional
/// group starts with, and the part of speech of the last group.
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

/// Writes an analysis as a string, in a format of `zeyrek.formatters`.
#[pyclass(frozen, module = "zeyrek_core")]
struct Formatter(zeyrek_core::Formatter);

#[pymethods]
impl Formatter {
    /// The formatter of a class of `zeyrek.formatters`, named without `Formatter`,
    /// such as `Oflazer`, with the arguments of that class. Raises `ValueError` for
    /// an unknown name or style, or a `Sequence` without surfaces and morphemes.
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

    /// The formatter of this name in `MorphAnalyzer.formatters`, such as `UD`.
    /// Raises `ValueError` for an unknown name.
    #[staticmethod]
    fn named(name: &str) -> PyResult<Self> {
        zeyrek_core::Formatter::named(name)
            .map(Formatter)
            .ok_or_else(|| PyValueError::new_err(format!("Unknown formatter {name:?}")))
    }
}

/// Analyzes any word or token, including those the lexicon doesn't have, such as
/// proper nouns, numbers and URLs. Python: `MorphAnalyzer._analyze`.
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

    /// The analyses of a word, as `WordParts`. Python: `MorphAnalyzer._parse`.
    fn analyze(&self, py: Python<'_>, word: &str) -> PyResult<Vec<WordParts>> {
        py.detach(|| self.0.analyze(word))
            .map(|analyses| analyses.into_iter().map(word_parts).collect())
            .map_err(value_error)
    }
}

/// The Python source of the named tuples the analyzer returns. They have the fields
/// of the result types of `zeyrek.morphology`.
const RESULT_TYPES: &str = r#"
from typing import NamedTuple


class Parse(NamedTuple):
    """One analysis of a word: the word, its lemma, its part of speech, its
    morphemes, and the analysis as the formatter writes it."""

    word: str
    lemma: str
    pos: str
    morphemes: list
    formatted: str

    def __contains__(self, item):
        return item in self.morphemes

    def __len__(self):
        return len(self.morphemes)


class WordAnalysis(NamedTuple):
    """A word in a sentence, where it starts and ends, its most likely analysis, and
    all its analyses."""

    word: str
    start: int
    end: int
    best: Parse
    analyses: list


class SentenceAnalysis(NamedTuple):
    """A sentence, where it starts and ends, and the analyses of its words."""

    text: str
    start: int
    end: int
    words: list
"#;

fn formatter_of(value: &Bound<'_, PyAny>) -> PyResult<zeyrek_core::Formatter> {
    if value.is_none() {
        return Ok(zeyrek_core::Formatter::Default { add_surface: true });
    }
    if let Ok(formatter) = value.cast::<Formatter>() {
        return Ok(formatter.get().0);
    }
    let name: String = value.extract()?;
    zeyrek_core::Formatter::named(&name).ok_or_else(|| PyKeyError::new_err(name))
}

/// A morphological analyzer of Turkish. It has the options and methods of
/// `zeyrek.MorphAnalyzer`.
#[pyclass(module = "zeyrek_core")]
struct MorphAnalyzer {
    inner: zeyrek_core::MorphAnalyzer,
    parse: Py<PyAny>,
    word_analysis: Py<PyAny>,
    sentence_analysis: Py<PyAny>,
    /// `tuple.__new__`. Called with a named tuple class, it makes an instance without
    /// running the class's Python `__new__`.
    tuple_new: Py<PyAny>,
}

impl MorphAnalyzer {
    /// An instance of the named tuple class `cls`, equal to `cls(*values)`.
    fn named<'py>(
        &self,
        py: Python<'py>,
        cls: &Py<PyAny>,
        values: impl IntoPyObject<'py, Target = PyTuple>,
    ) -> PyResult<Bound<'py, PyAny>> {
        self.tuple_new.bind(py).call1((cls, values))
    }

    fn parse<'py>(
        &self,
        py: Python<'py>,
        parse: zeyrek_core::Parse,
    ) -> PyResult<Bound<'py, PyAny>> {
        let values = (
            parse.word,
            parse.lemma,
            parse.pos,
            PyList::new(py, parse.morphemes)?,
            parse.formatted,
        );
        self.named(py, &self.parse, values)
    }

    fn parses<'py>(
        &self,
        py: Python<'py>,
        parses: Vec<zeyrek_core::Parse>,
    ) -> PyResult<Bound<'py, PyList>> {
        let items = parses
            .into_iter()
            .map(|parse| self.parse(py, parse))
            .collect::<PyResult<Vec<_>>>()?;
        PyList::new(py, items)
    }
}

#[pymethods]
impl MorphAnalyzer {
    /// An analyzer with the options of `zeyrek.MorphAnalyzer`. It reads its data
    /// files from the folder `resources`, by default the `resources` folder of the
    /// installed zeyrek package. Raises `KeyError` for an unknown formatter name, and
    /// `ValueError` if a file can't be read.
    #[new]
    #[pyo3(signature = (
        formatter = None, return_all_lemmas = false, cache_size = 10_000, informal = false,
        ignore_diacritics = false, resources = None,
    ))]
    fn new(
        py: Python<'_>,
        formatter: Option<&Bound<'_, PyAny>>,
        return_all_lemmas: bool,
        cache_size: usize,
        informal: bool,
        ignore_diacritics: bool,
        resources: Option<std::path::PathBuf>,
    ) -> PyResult<Self> {
        let formatter = match formatter {
            Some(value) => formatter_of(value)?,
            None => zeyrek_core::Formatter::Default { add_surface: true },
        };
        let folder = match resources {
            Some(folder) => folder,
            None => zeyrek_resources(py)?,
        };
        let options = zeyrek_core::Options {
            formatter,
            return_all_lemmas,
            cache_size,
            informal,
            ignore_diacritics,
        };
        let inner = py
            .detach(|| {
                let resources = zeyrek_core::Resources::from_folder(&folder)?;
                zeyrek_core::MorphAnalyzer::new(&resources, options)
            })
            .map_err(value_error)?;
        let module = py.import("zeyrek_core")?;
        Ok(MorphAnalyzer {
            inner,
            parse: module.getattr("Parse")?.unbind(),
            word_analysis: module.getattr("WordAnalysis")?.unbind(),
            sentence_analysis: module.getattr("SentenceAnalysis")?.unbind(),
            tuple_new: py.get_type::<PyTuple>().getattr("__new__")?.unbind(),
        })
    }

    /// How the `formatted` field of each `Parse` is written. It can be set to a
    /// formatter's name, a `Formatter`, or `None` for the default.
    #[getter]
    fn formatter(&self) -> Formatter {
        Formatter(self.inner.formatter)
    }

    #[setter]
    fn set_formatter(&mut self, value: &Bound<'_, PyAny>) -> PyResult<()> {
        self.inner.formatter = formatter_of(value)?;
        Ok(())
    }

    #[getter]
    fn return_all_lemmas(&self) -> bool {
        self.inner.return_all_lemmas
    }

    #[setter]
    fn set_return_all_lemmas(&mut self, value: bool) {
        self.inner.return_all_lemmas = value;
    }

    /// The analyses of one word, without tokenizing it.
    fn analyze_word<'py>(&self, py: Python<'py>, word: &str) -> PyResult<Bound<'py, PyList>> {
        let parses = py
            .detach(|| self.inner.analyze_word(word))
            .map_err(value_error)?;
        self.parses(py, parses)
    }

    /// The analyses of each word of a text.
    fn analyze<'py>(&self, py: Python<'py>, text: &str) -> PyResult<Bound<'py, PyList>> {
        let words = py
            .detach(|| self.inner.analyze(text))
            .map_err(value_error)?;
        let items = words
            .into_iter()
            .map(|parses| self.parses(py, parses))
            .collect::<PyResult<Vec<_>>>()?;
        PyList::new(py, items)
    }

    /// The most likely analysis of each word of a text.
    fn disambiguate<'py>(&self, py: Python<'py>, text: &str) -> PyResult<Bound<'py, PyList>> {
        let parses = py
            .detach(|| self.inner.disambiguate(text))
            .map_err(value_error)?;
        self.parses(py, parses)
    }

    /// The sentences of a text, with each word's most likely analysis and all its
    /// analyses, and where each sentence and word is in the text.
    fn analyze_sentences<'py>(&self, py: Python<'py>, text: &str) -> PyResult<Bound<'py, PyList>> {
        let sentences = py
            .detach(|| self.inner.analyze_sentences(text))
            .map_err(value_error)?;
        let mut offsets = CharOffsets {
            text,
            byte: 0,
            char: 0,
        };
        let mut items = Vec::with_capacity(sentences.len());
        for sentence in sentences {
            let start = offsets.of(sentence.start);
            let mut words = Vec::with_capacity(sentence.words.len());
            for word in sentence.words {
                let (word_start, word_end) = (offsets.of(word.start), offsets.of(word.end));
                let values = (
                    word.word,
                    word_start,
                    word_end,
                    self.parse(py, word.best)?,
                    self.parses(py, word.analyses)?,
                );
                words.push(self.named(py, &self.word_analysis, values)?);
            }
            let end = offsets.of(sentence.end);
            let values = (sentence.text, start, end, PyList::new(py, words)?);
            items.push(self.named(py, &self.sentence_analysis, values)?);
        }
        PyList::new(py, items)
    }

    /// The lemma of each word of a text, or with `return_all_lemmas`, each word and
    /// every lemma it can have.
    fn lemmatize<'py>(&self, py: Python<'py>, text: &str) -> PyResult<Bound<'py, PyList>> {
        match py
            .detach(|| self.inner.lemmatize(text))
            .map_err(value_error)?
        {
            zeyrek_core::Lemmas::Best(lemmas) => PyList::new(py, lemmas),
            zeyrek_core::Lemmas::All(words) => PyList::new(py, words),
        }
    }

    /// The lemmas of a word for each of its analyses, from the root to the stem
    /// after the last derivational suffix.
    fn derived_lemmas(&self, py: Python<'_>, word: &str) -> PyResult<Vec<Vec<String>>> {
        py.detach(|| self.inner.derived_lemmas(word))
            .map_err(value_error)
    }

    /// The most likely analysis of each word of a sentence that is already split into
    /// words, or `None` for a word without analyses. zeyrek's benchmarks call it.
    /// Python: `MorphAnalyzer._best_analyses`.
    fn _best_analyses<'py>(
        &self,
        py: Python<'py>,
        words: Vec<String>,
    ) -> PyResult<Vec<Option<Bound<'py, PyAny>>>> {
        let words: Vec<&str> = words.iter().map(String::as_str).collect();
        let best = py
            .detach(|| self.inner.best_parses(&words))
            .map_err(value_error)?;
        best.into_iter()
            .map(|parse| parse.map(|parse| self.parse(py, parse)).transpose())
            .collect()
    }

    /// Adds the words of a dictionary file that the lexicon doesn't have. The file has
    /// a word on each line, in the format of Zemberek's dictionaries, such as
    /// `biyomedikal [P:Adj]`. Raises `OSError` if the file can't be read, and
    /// `ValueError` for a line that isn't in that format.
    fn add_dictionary(&mut self, path_to_dictionary: PathBuf) -> PyResult<()> {
        let text = std::fs::read_to_string(path_to_dictionary)?;
        self.inner.add_dictionary(&text).map_err(value_error)
    }
}

/// The path of the installed zeyrek package's `resources` folder, which the binding
/// reads its data files from.
fn zeyrek_resources(py: Python<'_>) -> PyResult<PathBuf> {
    Ok(py
        .import("importlib.resources")?
        .call_method1("files", ("zeyrek",))?
        .call_method1("joinpath", ("resources",))?
        .str()?
        .extract::<String>()?
        .into())
}

static DEASCIIFIER: OnceLock<zeyrek_core::Deasciifier> = OnceLock::new();

/// Restores the Turkish letters of text typed with ASCII letters only. Whether each
/// c, g, i, o, s and u gets its Turkish letter depends on up to `context_size`
/// letters on each side of it. Python: `zeyrek.deasciifier.deasciify`.
#[pyfunction]
#[pyo3(signature = (text, context_size = 10))]
fn deasciify(py: Python<'_>, text: &str, context_size: usize) -> PyResult<String> {
    let deasciifier = match DEASCIIFIER.get() {
        Some(deasciifier) => deasciifier,
        None => {
            let path = zeyrek_resources(py)?.join("deasciifier/patterns.tsv");
            let patterns = std::fs::read_to_string(path)?;
            let deasciifier = zeyrek_core::Deasciifier::new(&patterns).map_err(value_error)?;
            DEASCIIFIER.get_or_init(|| deasciifier)
        }
    };
    Ok(py.detach(|| deasciifier.deasciify(text, context_size)))
}

static UNIGRAM_MODEL: OnceLock<zeyrek_core::UnigramModel> = OnceLock::new();
static ENDINGS: OnceLock<String> = OnceLock::new();

/// Reads the file `name` of the zeyrek package's Turkish resources with `read` the
/// first time, and keeps the value in `cell`.
fn read_once<'a, T: Send>(
    py: Python<'_>,
    cell: &'a OnceLock<T>,
    name: &str,
    read: impl FnOnce(&[u8]) -> Result<T, zeyrek_core::Error> + Send,
) -> PyResult<&'a T> {
    if let Some(value) = cell.get() {
        return Ok(value);
    }
    let data = std::fs::read(zeyrek_resources(py)?.join("tr").join(name))?;
    let value = py.detach(|| read(&data)).map_err(value_error)?;
    Ok(cell.get_or_init(|| value))
}

/// Checks the spelling of Turkish words and suggests corrections, from the stems of
/// a `MorphAnalyzer`. Python: `zeyrek.SpellChecker`.
#[pyclass(module = "zeyrek_core")]
struct SpellChecker {
    inner: zeyrek_core::SpellChecker,
    #[pyo3(get)]
    analyzer: Py<MorphAnalyzer>,
}

#[pymethods]
impl SpellChecker {
    /// The checker of an analyzer's stems, by default those of a new `MorphAnalyzer`.
    #[new]
    #[pyo3(signature = (analyzer = None))]
    fn new(py: Python<'_>, analyzer: Option<Py<MorphAnalyzer>>) -> PyResult<Self> {
        let analyzer = match analyzer {
            Some(analyzer) => analyzer,
            None => Py::new(
                py,
                MorphAnalyzer::new(py, None, false, 10_000, false, false, None)?,
            )?,
        };
        let endings = read_once(py, &ENDINGS, "endings.gz", zeyrek_core::gunzip)?;
        let inner = {
            let borrowed = analyzer.borrow(py);
            zeyrek_core::SpellChecker::new(&borrowed.inner, endings)
        };
        Ok(SpellChecker { inner, analyzer })
    }

    /// Whether a word is spelled right: whether one of its analyses, written in the
    /// word's case and with its apostrophe, is the word itself.
    fn check(&self, py: Python<'_>, word: &str) -> PyResult<bool> {
        let analyzer = self.analyzer.borrow(py);
        let analyzer = &analyzer.inner;
        py.detach(|| self.inner.check(analyzer, word))
            .map_err(value_error)
    }

    /// Words one edit away from a word, most likely first.
    fn suggest(&self, py: Python<'_>, word: &str) -> PyResult<Vec<String>> {
        let model = read_once(
            py,
            &UNIGRAM_MODEL,
            "lm-unigram.gz",
            zeyrek_core::UnigramModel::from_gzip,
        )?;
        let analyzer = self.analyzer.borrow(py);
        let analyzer = &analyzer.inner;
        py.detach(|| self.inner.suggest(analyzer, model, word))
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
    module.add_class::<Formatter>()?;
    module.add_class::<MorphAnalyzer>()?;
    module.add_class::<SpellChecker>()?;
    module.add_function(wrap_pyfunction!(deasciify, module)?)?;
    let py = module.py();
    let code = CString::new(RESULT_TYPES).expect("no NUL");
    let types = PyModule::from_code(
        py,
        &code,
        &CString::new("zeyrek_core/results.py").expect("no NUL"),
        &CString::new("zeyrek_core.results").expect("no NUL"),
    )?;
    for name in ["Parse", "WordAnalysis", "SentenceAnalysis"] {
        let class = types.getattr(name)?;
        class.setattr("__module__", "zeyrek_core")?;
        module.add(name, class)?;
    }
    Ok(())
}
