//! Python bindings of zeyrek-core, as the module `zeyrek_core`. zeyrek searches the
//! morphotactics graph with it when it's installed; `zeyrek/rust_search.py` turns
//! its paths into zeyrek's objects. `zeyrek/disambiguation.py` chooses the analyses
//! of a sentence with its `Weights`.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

/// The row of the path's stem in the lexicon cache, and each state it reaches, as
/// its index in `state_names`, with the letters it adds.
type Path = (u32, Vec<(u16, String)>);

/// A path of an analysis, with the parts of its disambiguation features.
type AnalysisPath = (u32, Vec<(u16, String)>, Word);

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

    /// The paths of the analyses of a word, each with the parts of the analysis that
    /// the disambiguator's features are made of.
    fn analyze(&self, py: Python<'_>, word: &str) -> PyResult<Vec<AnalysisPath>> {
        py.detach(|| {
            self.0.analyze(word).map(|analyses| {
                analyses
                    .iter()
                    .map(|analysis| {
                        let (row, steps) = path(analysis);
                        (row, steps, Word(analysis.word()))
                    })
                    .collect()
            })
        })
        .map_err(value_error)
    }
}

/// The parts of an analysis the disambiguation features are made of.
#[pyclass(frozen, module = "zeyrek_core")]
struct Word(zeyrek_core::Word);

#[pymethods]
impl Word {
    #[new]
    fn new(
        lemma: String,
        groups: Vec<String>,
        lemma_and_groups: String,
        is_verb: bool,
        ends_sentence: bool,
        upper_proper: bool,
        lower_proper: bool,
    ) -> Self {
        Word(zeyrek_core::Word {
            lemma,
            groups,
            lemma_and_groups,
            is_verb,
            ends_sentence,
            upper_proper,
            lower_proper,
        })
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
}

#[pymodule]
#[pyo3(name = "zeyrek_core")]
fn zeyrek_core_module(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<Analyzer>()?;
    module.add_class::<Word>()?;
    module.add_class::<Weights>()
}
