//! The Python module `zeyrek_rs`, zeyrek's analyzer in Rust. `zeyrek.MorphAnalyzer`
//! and `zeyrek.SpellChecker` use it when it's installed. It reads its data files from
//! the installed zeyrek package.
//!
//! - `Tokenizer` splits a text into tokens and sentences, and `WordAnalyzer` analyzes
//!   any word or token.
//! - `MorphAnalyzer` analyzes, disambiguates and lemmatizes text, and returns `Parse`,
//!   `WordAnalysis` and `SentenceAnalysis` named tuples. `Formatter` writes an
//!   analysis as a string.
//! - `deasciify` and `LatticeDeasciifier` restore the Turkish letters of text typed
//!   without them, and `SpellChecker` checks spelling and suggests corrections.
//! - `SentenceNormalizer` rewrites noisy sentences in standard Turkish.

use std::ffi::CString;
use std::path::PathBuf;
use std::sync::OnceLock;

use pyo3::exceptions::{PyKeyError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyList, PyTuple};

fn value_error(error: zeyrek_core::Error) -> PyErr {
    PyValueError::new_err(error.to_string())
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
#[pyclass(frozen, module = "zeyrek_rs")]
struct Tokenizer(zeyrek_core::Tokenizer);

#[pymethods]
impl Tokenizer {
    /// The tokenizer of zeyrek's abbreviations and Zemberek's sentence boundary
    /// model.
    #[new]
    fn new(py: Python<'_>) -> PyResult<Self> {
        let resources = resources(py)?;
        zeyrek_core::Tokenizer::new(&resources.abbreviations, &resources.sentence_boundary_model)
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
#[pyclass(frozen, module = "zeyrek_rs")]
struct Formatter(zeyrek_core::Formatter);

#[pymethods]
impl Formatter {
    /// The formatter of a class of `zeyrek.formatters`, named without `Formatter`,
    /// such as `Oflazer`, with the arguments of that class. Raises `ValueError` for
    /// an unknown name, style, dialect or separator, or a `Sequence` without surfaces
    /// and morphemes.
    #[new]
    #[pyo3(signature = (
        kind,
        add_surface = true,
        use_root = false,
        add_morphemes = true,
        style = "leipzig",
        dialect = None,
        add_lemma_and_surface = true,
        separator = " ",
    ))]
    #[allow(clippy::too_many_arguments)]
    fn new(
        kind: &str,
        add_surface: bool,
        use_root: bool,
        add_morphemes: bool,
        style: &str,
        dialect: Option<&str>,
        add_lemma_and_surface: bool,
        separator: &str,
    ) -> PyResult<Self> {
        use zeyrek_core::Formatter as F;
        let style = match style {
            "leipzig" => zeyrek_core::Style::Leipzig,
            "turkish" => zeyrek_core::Style::Turkish,
            "russian" => zeyrek_core::Style::Russian,
            _ => return Err(PyValueError::new_err(format!("Unknown style {style:?}"))),
        };
        let unknown_dialect =
            |dialect: &str| PyValueError::new_err(format!("Unknown dialect {dialect:?}"));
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
                ));
            }
            "StemEnding" => F::StemEnding,
            "UD" => F::Ud { add_surface },
            "Readable" => F::Readable(style),
            "Conllu" => F::Conllu(match dialect.unwrap_or("boun") {
                "boun" => zeyrek_core::Dialect::Boun,
                "imst" => zeyrek_core::Dialect::Imst,
                dialect => return Err(unknown_dialect(dialect)),
            }),
            "Apertium" => F::Apertium,
            "UniMorph" => F::UniMorph {
                add_lemma_and_surface,
            },
            "StrictOflazer" => F::StrictOflazer(match dialect.unwrap_or("metu_sabanci") {
                "metu_sabanci" => zeyrek_core::OflazerDialect::MetuSabanci,
                "oflazer94" => zeyrek_core::OflazerDialect::Oflazer94,
                "sak2008" => zeyrek_core::OflazerDialect::Sak2008,
                "starlang" => zeyrek_core::OflazerDialect::Starlang,
                dialect => return Err(unknown_dialect(dialect)),
            }),
            "Segmented" => F::Segmented {
                plus: match separator {
                    " " => false,
                    " + " => true,
                    _ => {
                        return Err(PyValueError::new_err(format!(
                            "Unknown separator {separator:?}"
                        )));
                    }
                },
            },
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
#[pyclass(frozen, module = "zeyrek_rs")]
struct WordAnalyzer(zeyrek_core::WordAnalyzer);

#[pymethods]
impl WordAnalyzer {
    /// The analyzer of `MorphAnalyzer(informal=..., ignore_diacritics=...)`.
    #[new]
    #[pyo3(signature = (informal = false, ignore_diacritics = false))]
    fn new(py: Python<'_>, informal: bool, ignore_diacritics: bool) -> PyResult<Self> {
        let resources = resources(py)?;
        let mut graphs = vec![("morphotactics.txt", resources.graph.as_str())];
        if informal {
            graphs.push(("morphotactics-informal.txt", &resources.informal_graph));
        }
        let mut analyzer =
            zeyrek_core::Analyzer::new(&resources.lexicon_cache, &graphs).map_err(value_error)?;
        if ignore_diacritics {
            analyzer = analyzer.ignoring_diacritics();
        }
        let tokenizer = zeyrek_core::Tokenizer::new(
            &resources.abbreviations,
            &resources.sentence_boundary_model,
        )
        .map_err(value_error)?;
        zeyrek_core::WordAnalyzer::new(analyzer, tokenizer, &resources.ordinals)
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

/// A UD word: its form, lemma, UPOS, XPOS and features.
type UdWordParts = (String, String, String, String, String);

fn ud_words(words: &[UdWordParts]) -> Vec<zeyrek_core::UdWord<'_>> {
    words
        .iter()
        .map(|(form, lemma, upos, xpos, feats)| {
            (
                form.as_str(),
                lemma.as_str(),
                upos.as_str(),
                xpos.as_str(),
                feats.as_str(),
            )
        })
        .collect()
}

/// The fields of `zeyrek.biaffine.Confidence`.
type ConfidenceParts = (
    usize,
    String,
    f32,
    f32,
    f32,
    f32,
    Option<usize>,
    Option<String>,
    Option<String>,
);

/// The neural network of Zemberek's dependency parser. Python:
/// `zeyrek.biaffine.BiaffineModel`.
#[pyclass(frozen, module = "zeyrek_rs")]
struct DependencyModel(zeyrek_core::DependencyModel);

#[pymethods]
impl DependencyModel {
    /// Reads a model file in Zemberek's format, gzipped or not. Raises `OSError` if
    /// the file can't be read, and `ValueError` if it isn't a model.
    #[new]
    fn new(py: Python<'_>, path: PathBuf) -> PyResult<Self> {
        let bytes = std::fs::read(path)?;
        py.detach(|| zeyrek_core::DependencyModel::new(&bytes))
            .map(DependencyModel)
            .map_err(value_error)
    }

    /// The head and relation of each UD word, given as its form, lemma, UPOS, XPOS
    /// and features: the head's id, from 1, or 0 for the root.
    fn parse(&self, py: Python<'_>, words: Vec<UdWordParts>) -> Vec<(usize, String)> {
        py.detach(|| self.0.parse(&ud_words(&words)))
    }

    /// The head and relation of each word, with how sure the network is of them, as
    /// the fields of `zeyrek.biaffine.Confidence`.
    fn confidences(&self, py: Python<'_>, words: Vec<UdWordParts>) -> Vec<ConfidenceParts> {
        py.detach(|| self.0.confidences(&ud_words(&words)))
            .into_iter()
            .map(|c| {
                (
                    c.head,
                    c.deprel,
                    c.head_probability,
                    c.deprel_probability,
                    c.head_margin,
                    c.deprel_margin,
                    c.other_head,
                    c.other_head_deprel,
                    c.other_deprel,
                )
            })
            .collect()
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
#[pyclass(module = "zeyrek_rs")]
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

    fn optional_parses<'py>(
        &self,
        py: Python<'py>,
        parses: Vec<Option<zeyrek_core::Parse>>,
    ) -> PyResult<Vec<Option<Bound<'py, PyAny>>>> {
        parses
            .into_iter()
            .map(|parse| parse.map(|parse| self.parse(py, parse)).transpose())
            .collect()
    }
}

#[pymethods]
impl MorphAnalyzer {
    /// An analyzer with the options of `zeyrek.MorphAnalyzer`. Raises `KeyError` for
    /// an unknown formatter name. `result_types` are the named tuple classes it
    /// returns instead of its own `Parse`, `WordAnalysis` and `SentenceAnalysis`,
    /// such as zeyrek's.
    #[new]
    #[pyo3(signature = (
        formatter = None, return_all_lemmas = false, cache_size = 10_000, informal = false,
        ignore_diacritics = false, result_types = None, inner_roots = false,
    ))]
    #[allow(clippy::too_many_arguments)]
    fn new(
        py: Python<'_>,
        formatter: Option<&Bound<'_, PyAny>>,
        return_all_lemmas: bool,
        cache_size: usize,
        informal: bool,
        ignore_diacritics: bool,
        result_types: Option<(Py<PyAny>, Py<PyAny>, Py<PyAny>)>,
        inner_roots: bool,
    ) -> PyResult<Self> {
        let formatter = match formatter {
            Some(value) => formatter_of(value)?,
            None => zeyrek_core::Formatter::Default { add_surface: true },
        };
        let options = zeyrek_core::Options {
            formatter,
            return_all_lemmas,
            cache_size,
            informal,
            ignore_diacritics,
            inner_roots,
        };
        let folder = zeyrek_resources(py)?;
        let inner = py
            .detach(|| {
                let resources = zeyrek_core::Resources::from_folder(&folder)?;
                zeyrek_core::MorphAnalyzer::new(&resources, options)
            })
            .map_err(value_error)?;
        let (parse, word_analysis, sentence_analysis) = match result_types {
            Some(types) => types,
            None => {
                let module = py.import("zeyrek_rs")?;
                (
                    module.getattr("Parse")?.unbind(),
                    module.getattr("WordAnalysis")?.unbind(),
                    module.getattr("SentenceAnalysis")?.unbind(),
                )
            }
        };
        Ok(MorphAnalyzer {
            inner,
            parse,
            word_analysis,
            sentence_analysis,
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

    #[getter]
    fn inner_roots(&self) -> bool {
        self.inner.inner_roots
    }

    #[setter]
    fn set_inner_roots(&mut self, value: bool) {
        self.inner.inner_roots = value;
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

    /// The words that the morphemes make with the dictionary items that `stem` names,
    /// as parses whose `word` is the generated word. Raises `ValueError` for a morpheme
    /// the graph doesn't have.
    fn generate<'py>(
        &self,
        py: Python<'py>,
        stem: &str,
        morphemes: Vec<String>,
    ) -> PyResult<Bound<'py, PyList>> {
        let morphemes: Vec<&str> = morphemes.iter().map(String::as_str).collect();
        let parses = py
            .detach(|| self.inner.generate(stem, &morphemes))
            .map_err(value_error)?;
        self.parses(py, parses)
    }

    /// The words that the stems of a dictionary item make with the morphemes, as
    /// parses whose `word` is the generated word. Raises `ValueError` for an unknown
    /// item id, or a morpheme the graph doesn't have.
    fn generate_from_item<'py>(
        &self,
        py: Python<'py>,
        item_id: &str,
        morphemes: Vec<String>,
    ) -> PyResult<Bound<'py, PyList>> {
        let morphemes: Vec<&str> = morphemes.iter().map(String::as_str).collect();
        let parses = py
            .detach(|| self.inner.generate_from_item(item_id, &morphemes))
            .map_err(value_error)?;
        self.parses(py, parses)
    }

    /// One item for each parse of `analyze_word`, in its order: the parse of the formal
    /// word, written in lowercase, the parse itself for an analysis without informal
    /// morphemes, or `None` when the formal morphemes make no word.
    fn to_formal<'py>(
        &self,
        py: Python<'py>,
        word: &str,
    ) -> PyResult<Vec<Option<Bound<'py, PyAny>>>> {
        let parses = py
            .detach(|| self.inner.to_formal(word))
            .map_err(value_error)?;
        self.optional_parses(py, parses)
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
        self.optional_parses(py, best)
    }

    /// The most likely analysis of each word of a sentence that is already split into
    /// words, as `WordParts`, or `None` for a word without analyses.
    /// `zeyrek.DependencyParser` reads the morphemes of each.
    fn _best_word_parts(
        &self,
        py: Python<'_>,
        words: Vec<String>,
    ) -> PyResult<Vec<Option<WordParts>>> {
        let words: Vec<&str> = words.iter().map(String::as_str).collect();
        let best = py
            .detach(|| self.inner.best_analyses(&words))
            .map_err(value_error)?;
        Ok(best
            .into_iter()
            .map(|analysis| analysis.map(word_parts))
            .collect())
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

/// The files of the installed zeyrek package that the analyzer reads.
fn resources(py: Python<'_>) -> PyResult<zeyrek_core::Resources> {
    let folder = zeyrek_resources(py)?;
    py.detach(|| zeyrek_core::Resources::from_folder(&folder))
        .map_err(value_error)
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

static LATTICE_DEASCIIFIER: OnceLock<zeyrek_core::LatticeDeasciifier> = OnceLock::new();

/// Restores the Turkish letters of text word by word, with the analyses of each word
/// and the words around it. Python: `zeyrek.LatticeDeasciifier`. Its files are read
/// the first time it restores a text, and every instance shares them.
#[pyclass(frozen, module = "zeyrek_rs")]
struct LatticeDeasciifier;

impl LatticeDeasciifier {
    fn inner(py: Python<'_>) -> PyResult<&'static zeyrek_core::LatticeDeasciifier> {
        if let Some(deasciifier) = LATTICE_DEASCIIFIER.get() {
            return Ok(deasciifier);
        }
        let folder = zeyrek_resources(py)?;
        let deasciifier = py.detach(|| -> PyResult<_> {
            let lexicon_cache = std::fs::read(folder.join("tr/lexicon.cache"))?;
            let graph = std::fs::read_to_string(folder.join("tr/morphotactics.txt"))?;
            let informal_graph =
                std::fs::read_to_string(folder.join("tr/morphotactics-informal.txt"))?;
            let model = std::fs::read(folder.join("deasciifier/lattice_deasciifier.bin"))?;
            let analyzer = zeyrek_core::Analyzer::new(
                &lexicon_cache,
                &[
                    ("morphotactics.txt", &graph),
                    ("morphotactics-informal.txt", &informal_graph),
                ],
            )
            .map_err(value_error)?;
            zeyrek_core::LatticeDeasciifier::new(analyzer, &model).map_err(value_error)
        })?;
        Ok(LATTICE_DEASCIIFIER.get_or_init(|| deasciifier))
    }
}

#[pymethods]
impl LatticeDeasciifier {
    #[new]
    fn new() -> Self {
        LatticeDeasciifier
    }

    /// Returns the text with its Turkish letters restored. `circumflex` is the value
    /// of a `zeyrek.lattice_deasciifier.CircumflexMode`.
    #[pyo3(signature = (text, circumflex = "disambiguation_only"))]
    fn deasciify(&self, py: Python<'_>, text: &str, circumflex: &str) -> PyResult<String> {
        let mode = circumflex.parse().map_err(value_error)?;
        let inner = Self::inner(py)?;
        Ok(py.detach(|| inner.deasciify(text, mode)))
    }

    /// Returns the text with the Turkish letters of the words the dictionaries know
    /// restored, and the other words as they are.
    #[pyo3(signature = (text, circumflex = "disambiguation_only"))]
    fn deasciify_known_words(
        &self,
        py: Python<'_>,
        text: &str,
        circumflex: &str,
    ) -> PyResult<String> {
        let mode = circumflex.parse().map_err(value_error)?;
        let inner = Self::inner(py)?;
        Ok(py.detach(|| inner.deasciify_known_words(text, mode)))
    }
}

static SENTENCE_NORMALIZER: OnceLock<zeyrek_core::SentenceNormalizer> = OnceLock::new();

/// Rewrites noisy Turkish sentences in standard Turkish. Python:
/// `zeyrek.SentenceNormalizer`. Its files are read the first time it normalizes a
/// sentence, and every instance shares them.
#[pyclass(frozen, module = "zeyrek_rs")]
struct SentenceNormalizer;

impl SentenceNormalizer {
    fn inner(py: Python<'_>) -> PyResult<&'static zeyrek_core::SentenceNormalizer> {
        if let Some(normalizer) = SENTENCE_NORMALIZER.get() {
            return Ok(normalizer);
        }
        let folder = zeyrek_resources(py)?;
        let normalizer = py
            .detach(|| zeyrek_core::SentenceNormalizer::from_folder(&folder))
            .map_err(value_error)?;
        Ok(SENTENCE_NORMALIZER.get_or_init(|| normalizer))
    }
}

#[pymethods]
impl SentenceNormalizer {
    #[new]
    fn new() -> Self {
        SentenceNormalizer
    }

    /// Returns the sentence in standard Turkish.
    fn normalize(&self, py: Python<'_>, sentence: &str) -> PyResult<String> {
        let inner = Self::inner(py)?;
        Ok(py.detach(|| inner.normalize(sentence)))
    }
}

static UNIGRAM_MODEL: OnceLock<zeyrek_core::UnigramModel> = OnceLock::new();
static BIGRAM_MODEL: OnceLock<zeyrek_core::BigramModel> = OnceLock::new();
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
#[pyclass(module = "zeyrek_rs")]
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
                MorphAnalyzer::new(py, None, false, 10_000, false, false, None, false)?,
            )?,
        };
        let endings = read_once(py, &ENDINGS, "endings.gz", zeyrek_core::gunzip)?;
        let inner = {
            let borrowed = analyzer.borrow(py);
            let inner = &borrowed.inner;
            py.detach(|| zeyrek_core::SpellChecker::new(inner, endings))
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

    /// Words one edit away from a word, most likely first between `left` and `right`.
    /// `None` is the start or the end of a sentence.
    #[pyo3(signature = (word, left = None, right = None))]
    fn suggest_in_context(
        &self,
        py: Python<'_>,
        word: &str,
        left: Option<&str>,
        right: Option<&str>,
    ) -> PyResult<Vec<String>> {
        let model = read_once(
            py,
            &BIGRAM_MODEL,
            "lm-bigram.gz",
            zeyrek_core::BigramModel::from_gzip,
        )?;
        let analyzer = self.analyzer.borrow(py);
        let analyzer = &analyzer.inner;
        py.detach(|| {
            self.inner
                .suggest_in_context(analyzer, model, word, left, right)
        })
        .map_err(value_error)
    }
}

#[pymodule]
#[pyo3(name = "zeyrek_rs")]
fn zeyrek_rs_module(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<Tokenizer>()?;
    module.add_class::<WordAnalyzer>()?;
    module.add_class::<Formatter>()?;
    module.add_class::<MorphAnalyzer>()?;
    module.add_class::<SpellChecker>()?;
    module.add_class::<DependencyModel>()?;
    module.add_class::<LatticeDeasciifier>()?;
    module.add_class::<SentenceNormalizer>()?;
    module.add_function(wrap_pyfunction!(deasciify, module)?)?;
    let py = module.py();
    let code = CString::new(RESULT_TYPES).expect("no NUL");
    let types = PyModule::from_code(
        py,
        &code,
        &CString::new("zeyrek_rs/results.py").expect("no NUL"),
        &CString::new("zeyrek_rs.results").expect("no NUL"),
    )?;
    for name in ["Parse", "WordAnalysis", "SentenceAnalysis"] {
        let class = types.getattr(name)?;
        class.setattr("__module__", "zeyrek_rs")?;
        module.add(name, class)?;
    }
    Ok(())
}
