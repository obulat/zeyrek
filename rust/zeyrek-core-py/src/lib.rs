//! Python bindings of zeyrek-core, as the module `zeyrek_core`. zeyrek searches the
//! morphotactics graph with it when it's installed; `zeyrek/rust_search.py` turns
//! its paths into zeyrek's objects.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

/// The row of the path's stem in the lexicon cache, and each state it reaches, as
/// its index in `state_names`, with the letters it adds.
type Path = (u32, Vec<(u16, String)>);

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

    fn analyze(&self, py: Python<'_>, word: &str) -> PyResult<Vec<Path>> {
        py.detach(|| {
            self.0
                .analyze(word)
                .map(|analyses| analyses.iter().map(path).collect())
        })
        .map_err(value_error)
    }
}

#[pymodule]
#[pyo3(name = "zeyrek_core")]
fn zeyrek_core_module(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<Analyzer>()
}
