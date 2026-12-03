//! The data files of the zeyrek package, built into the crate with the `bundled`
//! feature. They're read from `src/zeyrek/resources` when the crate is compiled.

macro_rules! resource {
    ($path:literal) => {
        concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../src/zeyrek/resources/",
            $path
        )
    };
}

pub(crate) const LEXICON_CACHE: &[u8] = include_bytes!(resource!("tr/lexicon.cache"));
pub(crate) const GRAPH: &str = include_str!(resource!("tr/morphotactics.txt"));
pub(crate) const INFORMAL_GRAPH: &str = include_str!(resource!("tr/morphotactics-informal.txt"));
pub(crate) const ORDINALS: &str = include_str!(resource!("tr/turkish-ordinal-numbers.txt"));
#[cfg(test)]
pub(crate) const DISAMBIGUATION_MODEL: &[u8] =
    include_bytes!(resource!("tr/ambiguity/model_15k_v25.bin"));
// The dependency parser's model is in its own Python package, which zeyrek installs
// with the `dependency` extra.
#[cfg(test)]
pub(crate) const DEPENDENCY_MODEL: &[u8] = include_bytes!(concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/../../data-packages/zeyrek-dependency-model/src/zeyrek_dependency_model/",
    "dep_boun_medium_int8.bin.gz"
));
pub(crate) const ABBREVIATIONS: &str = include_str!(resource!("tokenization/abbreviations.txt"));
pub(crate) const SENTENCE_BOUNDARY_MODEL: &[u8] =
    include_bytes!(resource!("tokenization/sentence-boundary-model.bin"));
pub(crate) const DEASCIIFIER_PATTERNS: &str = include_str!(resource!("deasciifier/patterns.tsv"));
pub(crate) const LATTICE_DEASCIIFIER_MODEL: &[u8] =
    include_bytes!(resource!("deasciifier/lattice_deasciifier.bin"));
