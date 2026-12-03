//! The normalization of noisy Turkish text: Zemberek's `TurkishSentenceNormalizer`.

mod decoder;
mod generator;
mod knowledge;
mod morph;
mod rewrite;
mod shorthand;
mod spell;
mod split_merge;
mod types;

use std::path::Path;
use std::sync::Arc;

use crate::data::{Error, error};
use crate::spelling::{BigramModel, gunzip};
use crate::{Analyzer, LatticeDeasciifier, Resources, Tokenizer, WordAnalyzer};

use decoder::Perceptron;
use generator::Generator;
use knowledge::Knowledge;
use morph::MorphSupport;
use spell::StemEndingSpellChecker;
use types::reconstruct_text;

/// Rewrites noisy Turkish sentences in standard Turkish: it restores missing Turkish
/// letters, corrects misspellings, turns informal and shorthand words into formal
/// ones, splits and joins words, and fixes casing and apostrophes. It picks the most
/// likely sentence among the candidates of its words with a model trained on noisy
/// and clean sentences. Python: `zeyrek.SentenceNormalizer`.
pub struct SentenceNormalizer {
    generator: Generator,
    perceptron: Perceptron,
}

impl SentenceNormalizer {
    /// Builds the normalizer from the files of a folder with the layout of zeyrek's
    /// `resources` folder.
    pub fn from_folder(folder: &Path) -> Result<SentenceNormalizer, Error> {
        let bytes = |path: &str| {
            std::fs::read(folder.join(path))
                .or_else(|e| error(format!("Can't read {path} in {}: {e}", folder.display())))
        };
        let resources = Resources::from_folder(folder)?;
        let lm = BigramModel::from_gzip(&bytes("tr/lm-bigram.gz")?)?;
        let endings = gunzip(&bytes("tr/endings.gz")?)?;
        let knowledge = Arc::new(Knowledge::read(&bytes("normalization/knowledge.bin.gz")?)?);
        let perceptron = Perceptron::read(&bytes("normalization/perceptron.bin.gz")?)?;
        let deasciifier_model = bytes("deasciifier/lattice_deasciifier.bin")?;

        let formal = [("morphotactics.txt", resources.graph.as_str())];
        let informal = [
            ("morphotactics.txt", resources.graph.as_str()),
            (
                "morphotactics-informal.txt",
                resources.informal_graph.as_str(),
            ),
        ];
        let tokenizer =
            || Tokenizer::new(&resources.abbreviations, &resources.sentence_boundary_model);
        let words =
            |analyzer: Analyzer| WordAnalyzer::new(analyzer, tokenizer()?, &resources.ordinals);
        let strict = words(Analyzer::new(&resources.lexicon_cache, &formal)?)?;
        let exact_informal = words(Analyzer::new(&resources.lexicon_cache, &informal)?)?;
        let informal_ascii =
            words(Analyzer::new(&resources.lexicon_cache, &informal)?.ignoring_diacritics())?;
        let deasciifier = LatticeDeasciifier::new(
            Analyzer::new(&resources.lexicon_cache, &informal)?,
            &deasciifier_model,
        )?;
        let spell_checker = StemEndingSpellChecker::new(&strict, &endings);
        let morph = MorphSupport::new(strict, exact_informal, informal_ascii, knowledge.clone());
        let generator = Generator::new(
            knowledge,
            morph,
            tokenizer()?,
            deasciifier,
            spell_checker,
            lm,
        );
        Ok(SentenceNormalizer {
            generator,
            perceptron,
        })
    }

    /// The sentence in standard Turkish. An empty sentence stays empty.
    pub fn normalize(&self, sentence: &str) -> String {
        if sentence.is_empty() {
            return String::new();
        }
        let lattice = self.generator.build_lattice(sentence);
        if lattice.tokens.is_empty() {
            return sentence.to_owned();
        }
        let path = self.perceptron.decode(&self.generator, &lattice);
        reconstruct_text(&lattice.tokens, &path)
    }
}
