//! zeyrek's rule-based analysis of Turkish words, in Rust.
//!
//! It reads the same files as the Python analyzer: `lexicon.cache`, which has the
//! dictionary items and their stems, and the graph files `morphotactics.txt` and
//! `morphotactics-informal.txt`, which define the states and the suffixes between
//! them. [`Analyzer`] returns the analyses of a normalized word from the lexicon and
//! the graph. [`WordAnalyzer`] returns the [`WordAnalysis`] values of any word or
//! token. It normalizes the word first, and makes items for tokens the lexicon doesn't
//! have, such as proper nouns and numbers. [`Tokenizer`] splits text into tokens and
//! sentences. [`MorphAnalyzer`] uses all of these and returns [`Parse`] values.
//! [`Deasciifier`] restores Turkish letters in ASCII text, [`SpellChecker`] checks
//! words and suggests corrections, and [`Formatter`] writes an analysis as text.
//! [`DependencyModel`] finds the head and relation of each word of a sentence, with
//! Zemberek's dependency parser model.
//!
//! [`Weights`] reads Zemberek's disambiguation model, and its
//! [`best_path`](Weights::best_path) chooses the analyses of a sentence as
//! `Disambiguator._search` does.

mod binary;
#[cfg(feature = "bundled")]
mod bundled;
mod cache;
mod data;
mod deasciifier;
mod dependency;
mod dictionary;
mod disambiguation;
mod formatters;
mod graph;
mod lattice;
mod morphology;
mod normalization;
mod phonetics;
mod python_chars;
mod rules;
mod search;
mod source;
mod spelling;
mod terms;
mod tokenizer;
mod turkish;
mod words;

use std::collections::{HashMap, HashSet};
use std::sync::{Arc, OnceLock};

pub use data::Error;
pub use data::Item;
use data::{Graph, ItemRow, Lexicon, MorphemeId, StateId};
pub use deasciifier::Deasciifier;
pub use dependency::{Confidence, DependencyModel, UdWord};
pub use disambiguation::{Weights, Word};
pub use formatters::{Dialect, Formatter, OflazerDialect, Style};
pub use lattice::{CircumflexMode, LatticeDeasciifier};
pub use morphology::{Lemmas, MorphAnalyzer, Options, Parse, Resources, Sentence, WordInSentence};
pub use normalization::SentenceNormalizer;
use search::Path;
pub use search::Temporary;
pub use spelling::{BigramModel, SpellChecker, UnigramModel, gunzip};
use std::collections::hash_map::Entry;
pub use tokenizer::{Token, TokenType, Tokenizer};
pub use words::{Morpheme, WordAnalysis, WordAnalyzer};

pub struct Analyzer {
    graph: Graph,
    lexicon: Lexicon,
    ignore_diacritics: bool,
    ascii_index: OnceLock<HashMap<String, Vec<Arc<str>>>>,
    /// The rows of each item's stems, by the item's row, made when generation first
    /// needs it.
    stems_by_item: OnceLock<HashMap<ItemRow, Vec<u32>>>,
    /// The rows of the items with each lemma, made when generation first needs them.
    items_by_lemma: OnceLock<HashMap<String, Vec<ItemRow>>>,
    /// The rows of the `Dummy` items that refer to each compound, such as "zeytinyağ"
    /// for "zeytinyağı", made when generation first needs them.
    compound_roots: OnceLock<HashMap<ItemRow, Vec<ItemRow>>>,
}

/// One way a word goes through the graph.
pub struct Analysis<'a> {
    analyzer: &'a Analyzer,
    path: Path,
    /// The stem the path starts with, when it isn't in the lexicon.
    temporary: Option<Arc<Temporary>>,
}

/// What `_deduplicate` in `zeyrek/rulebasedanalyzer.py` compares: the item's lemma
/// and parts of speech, and each morpheme with its letters.
type Key<'a> = (&'a str, &'a str, &'a str, Vec<(MorphemeId, Arc<str>)>);

impl Analyzer {
    /// Loads a lexicon cache and graph files. Each graph file is its name, which
    /// errors mention, and its text. The informal graph is `morphotactics.txt`
    /// followed by `morphotactics-informal.txt`.
    pub fn new(lexicon_cache: &[u8], graph_files: &[(&str, &str)]) -> Result<Analyzer, Error> {
        let (lexicon, stem_states) = Lexicon::load(lexicon_cache)?;
        let graph = Graph::build(graph_files, &lexicon, &stem_states)?;
        Ok(Analyzer {
            graph,
            lexicon,
            ignore_diacritics: false,
            ascii_index: OnceLock::new(),
            stems_by_item: OnceLock::new(),
            items_by_lemma: OnceLock::new(),
            compound_roots: OnceLock::new(),
        })
    }

    /// The analyzer of `MorphAnalyzer()`, or of `MorphAnalyzer(informal=True)`, with
    /// the files of the zeyrek package, which are built into the crate with the
    /// `bundled` feature.
    #[cfg(feature = "bundled")]
    pub fn bundled(informal: bool) -> Result<Analyzer, Error> {
        let graph = ("morphotactics.txt", bundled::GRAPH);
        let informal_graph = ("morphotactics-informal.txt", bundled::INFORMAL_GRAPH);
        if informal {
            Analyzer::new(bundled::LEXICON_CACHE, &[graph, informal_graph])
        } else {
            Analyzer::new(bundled::LEXICON_CACHE, &[graph])
        }
    }

    /// Analyzes words as if they had the diacritics they're missing, as
    /// `MorphAnalyzer(ignore_diacritics=True)` does: "siraci" as "sıracı" and "şıracı".
    pub fn ignoring_diacritics(mut self) -> Analyzer {
        self.ignore_diacritics = true;
        self
    }

    /// The name of each state of the graph, by the index that [`Analysis::steps`]
    /// gives.
    pub fn state_names(&self) -> impl Iterator<Item = &str> {
        self.graph.states.iter().map(|state| state.name.as_str())
    }

    /// Every path through the graph that a normalized, lowercase word takes, in the
    /// order `RuleBasedAnalyzer.search` finds them.
    ///
    /// A word with a circumflex, such as "hâlâ", is searched without it, and keeps
    /// only the paths whose stem has each of its circumflexes: "hâlâ" is the adverb,
    /// not "hal" or "hala". Unlike Zemberek, which keeps no path then, it keeps them
    /// all when none has the circumflexes: the dictionaries write many words without
    /// them, such as "usul" for "usûl". Ignoring diacritics, every path is kept.
    pub fn paths(&self, word: &str) -> Result<Vec<Analysis<'_>>, Error> {
        self.paths_with(word, self.ignore_diacritics)
    }

    fn paths_with(&self, word: &str, ignore_diacritics: bool) -> Result<Vec<Analysis<'_>>, Error> {
        if word.is_empty() {
            return Ok(Vec::new());
        }
        let search_input = turkish::normalize_circumflex(word);
        let check_circumflex = search_input != word && !ignore_diacritics;
        let ascii_index = ignore_diacritics.then(|| {
            self.ascii_index
                .get_or_init(|| search::ascii_index(&self.lexicon))
        });
        let search = search::Search {
            graph: &self.graph,
            lexicon: &self.lexicon,
            word: &search_input,
            ascii_index,
            temporary: None,
        };
        let mut initial = search.initial_paths();
        if check_circumflex {
            // Stems of compounds such as "rüzgârgül" keep their circumflex. A path
            // from one goes on in the word without circumflexes, after as many
            // letters as the stem has.
            let raw = search::Search {
                graph: &self.graph,
                lexicon: &self.lexicon,
                word,
                ascii_index: None,
                temporary: None,
            };
            for mut path in raw.initial_paths() {
                let letters = word[..path.tail].chars().count();
                path.tail = search_input
                    .char_indices()
                    .nth(letters)
                    .map_or(search_input.len(), |(i, _)| i);
                initial.push(path);
            }
        }
        let paths = search.run(initial)?;
        let analyses: Vec<Analysis> = paths
            .into_iter()
            .map(|path| Analysis {
                analyzer: self,
                path,
                temporary: None,
            })
            .collect();
        if !check_circumflex {
            return Ok(analyses);
        }
        let matching: Vec<bool> = analyses
            .iter()
            .map(|analysis| analysis.matches_circumflex(word))
            .collect();
        if !matching.contains(&true) {
            return Ok(analyses);
        }
        Ok(analyses
            .into_iter()
            .zip(matching)
            .filter_map(|(analysis, matches)| matches.then_some(analysis))
            .collect())
    }

    /// Makes a stem for an item that isn't in the lexicon. The stem is written
    /// `surface` and starts at the graph state named `state`. Its phonetic attributes
    /// come from the item's pronunciation.
    ///
    /// Returns an error if the graph has no state with that name.
    pub fn temporary_stem(
        &self,
        item: Item,
        surface: &str,
        state: &str,
    ) -> Result<Temporary, Error> {
        let Some(state) = self.graph.states.iter().position(|s| s.name == state) else {
            return data::error(format!("The graph has no state {state}"));
        };
        Ok(Temporary {
            attributes: phonetics::calculate(&item.pronunciation, 0),
            item,
            surface: Arc::from(surface),
            state: state as StateId,
        })
    }

    /// Adds the items of a dictionary text that the lexicon doesn't have, with their
    /// stems. Each line of the text is one word in Zemberek's dictionary format, such
    /// as `biyomedikal [P:Adj]`.
    ///
    /// Returns the number of items added. On an error, nothing is added.
    pub fn add_dictionary(&mut self, text: &str) -> Result<usize, Error> {
        let additions = dictionary::additions(text, &self.lexicon, &self.graph)?;
        let added = additions.items.len();
        let lexicon = &mut self.lexicon;
        let size_before = lexicon.items.len();
        for item in additions.items {
            if let Some(index) = self.items_by_lemma.get_mut() {
                let row = lexicon.items.len() as ItemRow;
                index.entry(item.lemma.clone()).or_default().push(row);
            }
            if let (Some(index), Some(compound)) = (self.compound_roots.get_mut(), item.ref_item) {
                if item.attributes & lexicon.dummy != 0 {
                    let row = lexicon.items.len() as ItemRow;
                    index.entry(compound).or_default().push(row);
                }
            }
            lexicon
                .rows_by_id
                .insert(item.id.clone(), lexicon.items.len() as ItemRow);
            lexicon.items.push(item);
        }
        if let Some(index) = self.ascii_index.get_mut() {
            if search::stem_table_size(size_before) != search::stem_table_size(lexicon.items.len())
            {
                search::reorder_ascii_index(index, lexicon.items.len());
            }
        }
        for (stem, item) in additions.stems {
            let surface: Arc<str> = Arc::from(stem.surface);
            if let Some(index) = self.ascii_index.get_mut() {
                search::add_ascii_key(index, &surface, lexicon.items.len());
            }
            let row = lexicon.stems.len() as u32;
            lexicon
                .stems_by_surface
                .entry(surface.clone())
                .or_default()
                .push(row);
            if let Some(index) = self.stems_by_item.get_mut() {
                index.entry(item).or_default().push(row);
            }
            lexicon.stems.push(data::Stem {
                surface,
                item,
                attributes: stem.attributes,
            });
            self.graph.stem_states.push(stem.state);
        }
        Ok(added)
    }

    /// Whether the lexicon has an item with this id.
    pub fn has_item(&self, id: &str) -> bool {
        self.lexicon.rows_by_id.contains_key(id)
    }

    /// The name of a secondary part of speech by its value, such as `ProperNoun` for
    /// `Prop`, or `None` for an item without one.
    pub fn secondary_pos_name(&self, value: &str) -> Option<&str> {
        self.lexicon
            .secondary_pos_names
            .get(value)
            .map(String::as_str)
    }

    /// The bit of a root attribute, such as `CompoundP3sg`, in [`Item::attributes`],
    /// or 0 if the lexicon has no such attribute.
    pub fn root_attribute(&self, name: &str) -> u64 {
        self.lexicon
            .root_attributes
            .iter()
            .position(|attribute| attribute == name)
            .map_or(0, |i| 1 << i)
    }

    /// The analyses of a word that starts with `temporary`, a stem that isn't in the
    /// lexicon. There are none when the word doesn't start with it.
    pub fn analyze_with_stem(
        &self,
        temporary: Arc<Temporary>,
        word: &str,
    ) -> Result<Vec<Analysis<'_>>, Error> {
        let ascii_index = self.ignore_diacritics.then(|| {
            self.ascii_index
                .get_or_init(|| search::ascii_index(&self.lexicon))
        });
        let search = search::Search {
            graph: &self.graph,
            lexicon: &self.lexicon,
            word,
            ascii_index,
            temporary: Some(&temporary),
        };
        let paths = search.run(search.temporary_path().into_iter().collect())?;
        Ok(paths
            .into_iter()
            .map(|path| Analysis {
                analyzer: self,
                path,
                temporary: Some(temporary.clone()),
            })
            .collect())
    }

    /// The analyses of a normalized, lowercase word, as `RuleBasedAnalyzer.analyze`
    /// returns them.
    ///
    /// Of the paths that differ only in their dictionary item, such as `yok` with and
    /// without voicing, it keeps the one whose item has the lowest index, in the
    /// place of the first of them.
    pub fn analyze(&self, word: &str) -> Result<Vec<Analysis<'_>>, Error> {
        self.analyze_paths(word, self.ignore_diacritics)
    }

    /// The analyses of a word, as [`Analyzer::analyze`] returns them, ignoring
    /// diacritics when `ignore_diacritics` is set.
    fn analyze_paths(
        &self,
        word: &str,
        ignore_diacritics: bool,
    ) -> Result<Vec<Analysis<'_>>, Error> {
        let mut kept: Vec<Analysis> = Vec::new();
        let mut places: HashMap<Key, usize> = HashMap::new();
        for analysis in self.paths_with(word, ignore_diacritics)? {
            match places.entry(analysis.key()) {
                Entry::Occupied(place) => {
                    let place = *place.get();
                    if analysis.lexicon_item().index < kept[place].lexicon_item().index {
                        kept[place] = analysis;
                    }
                }
                Entry::Vacant(place) => {
                    place.insert(kept.len());
                    kept.push(analysis);
                }
            }
        }
        Ok(kept)
    }

    /// The paths of the words that the morphemes make with the dictionary items that
    /// `stem` names, as `WordGenerator.generate` finds them. Suffixes without letters
    /// are passed through whether `morphemes` has them or not, and `morphemes` can
    /// start with the part of speech of the stem. Empty ids are skipped.
    ///
    /// Returns an error for a morpheme that no state of the graph has.
    pub fn generate(&self, stem: &str, morphemes: &[&str]) -> Result<Vec<Analysis<'_>>, Error> {
        let morphemes = self.morpheme_ids(morphemes)?;
        self.generate_from_stems(&self.stems_named(stem), &morphemes)
    }

    /// The rows of the stems of the items that `stem` names. `stem` can leave out the
    /// circumflexes of the lemma, as "hala" does for "hâlâ". A compound such as
    /// "zeytinyağı" comes with the `Dummy` item "zeytinyağ", which makes its plural.
    ///
    /// If no item has the lemma `stem` as it is typed, the stems written as `stem` are
    /// included, such as "kitab", or the name "Erkan" for "erkan".
    /// Python: `WordGenerator._stems_named`.
    fn stems_named(&self, stem: &str) -> Vec<u32> {
        let mut items = self.items_with_lemma(stem);
        let has_lemma = !items.is_empty();
        items.extend(self.items_without_circumflexes(stem));
        let compound_roots = self.compound_roots.get_or_init(|| {
            let mut index: HashMap<ItemRow, Vec<ItemRow>> = HashMap::new();
            for (row, item) in self.lexicon.items.iter().enumerate() {
                if let Some(compound) = item.ref_item {
                    if item.attributes & self.lexicon.dummy != 0 {
                        index.entry(compound).or_default().push(row as ItemRow);
                    }
                }
            }
            index
        });
        let roots: Vec<ItemRow> = items
            .iter()
            .filter_map(|row| compound_roots.get(row))
            .flatten()
            .copied()
            .collect();
        items.extend(roots);
        let mut stems: Vec<u32> = items
            .into_iter()
            .flat_map(|item| self.stems_without_turkish_spellings(item))
            .collect();
        if !has_lemma {
            stems.extend(self.stems_written(stem));
        }
        let mut seen = HashSet::new();
        stems.retain(|&stem| seen.insert(stem));
        stems
    }

    /// The rows of the items with the lemma `stem`, and of the verbs with the lemma
    /// `stem` and "-mak" or "-mek". Python: `WordGenerator._items_with_lemma`.
    fn items_with_lemma(&self, stem: &str) -> Vec<ItemRow> {
        let by_lemma = self.items_by_lemma.get_or_init(|| {
            let mut index: HashMap<String, Vec<ItemRow>> = HashMap::new();
            for (row, item) in self.lexicon.items.iter().enumerate() {
                index
                    .entry(item.lemma.clone())
                    .or_default()
                    .push(row as ItemRow);
            }
            index
        });
        let with_lemma = |lemma: &str| by_lemma.get(lemma).cloned().unwrap_or_default();
        let is_verb = |row: &ItemRow| self.lexicon.items[*row as usize].primary_pos == "Verb";
        let mut named = with_lemma(stem);
        for ending in ["mak", "mek"] {
            let verbs = with_lemma(&format!("{stem}{ending}"));
            named.extend(verbs.into_iter().filter(is_verb));
        }
        named
    }

    /// The rows of the items whose lemma without circumflexes is `stem`, with or
    /// without the "-mak" or "-mek" of a verb. Stems are written without circumflexes.
    /// Python: `WordGenerator._items_without_circumflexes`.
    fn items_without_circumflexes(&self, stem: &str) -> Vec<ItemRow> {
        let written = turkish::lower(stem);
        let root = written
            .strip_suffix("mak")
            .or_else(|| written.strip_suffix("mek"));
        self.stems_written(&written)
            .iter()
            .chain(root.map_or(&[][..], |root| self.stems_written(root)))
            .map(|&row| self.lexicon.stems[row as usize].item)
            .filter(|&row| {
                let item = &self.lexicon.items[row as usize];
                turkish::normalize_circumflex(&item.lemma) == stem
                    || turkish::normalize_circumflex(item.normalized_lemma()) == stem
            })
            .collect()
    }

    /// The rows of the stems written as `surface`.
    fn stems_written(&self, surface: &str) -> &[u32] {
        self.lexicon
            .stems_by_surface
            .get(surface)
            .map_or(&[], Vec::as_slice)
    }

    /// The rows of an item's stems without those made to read an English word written
    /// with "ı", such as "bıtcoın" for "bitcoin". Python: `_without_turkish_spellings`.
    fn stems_without_turkish_spellings(&self, item: ItemRow) -> Vec<u32> {
        let mut stems = self.stems_of(item).to_vec();
        if self.lexicon.items[item as usize].attributes & self.lexicon.locale_en != 0 {
            let surface = |stem: u32| &*self.lexicon.stems[stem as usize].surface;
            let surfaces: HashSet<&str> = stems.iter().map(|&stem| surface(stem)).collect();
            stems.retain(|&stem| {
                let written = surface(stem);
                !written.contains('ı') || !surfaces.contains(written.replace('ı', "i").as_str())
            });
        }
        stems
    }

    /// The rows of an item's stems.
    fn stems_of(&self, item: ItemRow) -> &[u32] {
        self.stems_by_item
            .get_or_init(|| {
                let mut index: HashMap<ItemRow, Vec<u32>> = HashMap::new();
                for (row, stem) in self.lexicon.stems.iter().enumerate() {
                    index.entry(stem.item).or_default().push(row as u32);
                }
                index
            })
            .get(&item)
            .map_or(&[], Vec::as_slice)
    }

    /// The paths of the words that the stems of the item with the id `item_id` make
    /// with the morphemes, like [`Analyzer::generate`]. Python:
    /// `WordGenerator.generate_from_item`.
    ///
    /// Returns an error when the lexicon has no item with that id, or for a morpheme
    /// that no state of the graph has.
    pub fn generate_from_item(
        &self,
        item_id: &str,
        morphemes: &[&str],
    ) -> Result<Vec<Analysis<'_>>, Error> {
        let Some(&item) = self.lexicon.rows_by_id.get(item_id) else {
            return data::error(format!("Unknown dictionary item {item_id:?}"));
        };
        let morphemes = self.morpheme_ids(morphemes)?;
        self.generate_from_stems(self.stems_of(item), &morphemes)
    }

    /// The morphemes with these ids, without empty ids, or an error for an id that no
    /// state of the graph has.
    fn morpheme_ids(&self, ids: &[&str]) -> Result<Vec<MorphemeId>, Error> {
        ids.iter()
            .filter(|id| !id.is_empty())
            .map(|&id| match self.graph.morpheme(id) {
                Some(morpheme) => Ok(morpheme),
                None => data::error(format!("Unknown morpheme {id:?}")),
            })
            .collect()
    }

    /// The paths that start at the stems in these rows and add the morphemes. When
    /// the first morpheme is the stem's own, such as `Noun` for a noun, it counts as
    /// added.
    fn generate_from_stems(
        &self,
        stems: &[u32],
        morphemes: &[MorphemeId],
    ) -> Result<Vec<Analysis<'_>>, Error> {
        let search = search::Search {
            graph: &self.graph,
            lexicon: &self.lexicon,
            word: " ",
            ascii_index: None,
            temporary: None,
        };
        let paths = stems
            .iter()
            .map(|&row| {
                let path = search.stem_path(row, 0);
                let morpheme = self.graph.states[path.nodes[0].state as usize].morpheme;
                (path, usize::from(morphemes.first() == Some(&morpheme)))
            })
            .collect();
        Ok(search
            .generate(paths, morphemes)?
            .into_iter()
            .map(|path| Analysis {
                analyzer: self,
                path,
                temporary: None,
            })
            .collect())
    }
}

/// The ids of the morphemes that give an inflectional group its part of speech. Each
/// id is also the name of that part of speech. Python: the morphemes in
/// `morphotactics.py` that have a `pos`.
pub(crate) const POS_MORPHEMES: [&str; 13] = [
    "Noun", "Adj", "Verb", "Pron", "Adv", "Conj", "Punc", "Ques", "Postp", "Det", "Num", "Dup",
    "Interj",
];

impl<'a> Analysis<'a> {
    /// The row of the analysis's dictionary item in the lexicon cache.
    ///
    /// A `Dummy` item, such as "zeytinyağ" for "zeytinyağı", is replaced by the item
    /// it refers to, as in `parse_analysis`.
    ///
    /// For a stem that isn't in the lexicon, it's the first row after the lexicon's
    /// items.
    pub fn item_row(&self) -> ItemRow {
        let lexicon = &self.analyzer.lexicon;
        let stem_item = self.stem_item_row();
        let Some(item) = lexicon.items.get(stem_item as usize) else {
            return stem_item;
        };
        match item.ref_item {
            Some(ref_item) if item.attributes & lexicon.dummy != 0 => ref_item,
            _ => stem_item,
        }
    }

    /// The row of the item whose stem the word starts with, before a `Dummy` item is
    /// replaced by the one it refers to.
    fn stem_item_row(&self) -> ItemRow {
        let lexicon = &self.analyzer.lexicon;
        match lexicon.stems.get(self.path.stem as usize) {
            Some(stem) => stem.item,
            None => lexicon.items.len() as ItemRow,
        }
    }

    /// Each state the path reaches, starting with the root, as its index in
    /// [`Analyzer::state_names`], and the letters it adds.
    pub fn steps(&self) -> impl Iterator<Item = (u16, &str)> + '_ {
        self.path
            .nodes
            .iter()
            .map(|node| (node.state, &*node.surface))
    }

    /// Whether each circumflex of `word` is in the path's stem, at a letter where the
    /// lemma has the same circumflex. Suffixes have no circumflexes. Python:
    /// `_matches_circumflex`.
    fn matches_circumflex(&self, word: &str) -> bool {
        let stem_length = self.path.nodes[0].surface.chars().count();
        let mut lemma: Option<Vec<char>> = None;
        for (i, letter) in word.chars().enumerate() {
            if !matches!(letter, 'â' | 'î' | 'û' | 'Â' | 'Î' | 'Û') {
                continue;
            }
            if i >= stem_length {
                return false;
            }
            let lemma = lemma.get_or_insert_with(|| self.lemma_with_circumflex());
            if lemma.get(i) != Some(&letter) {
                return false;
            }
        }
        true
    }

    /// The item's lemma as a stem is written: lowercase, without the infinitive
    /// suffix of a verb, and without dots, hyphens and apostrophes, but with its
    /// circumflexes. Python: `_lemma_with_circumflex`.
    fn lemma_with_circumflex(&self) -> Vec<char> {
        let item = self.item();
        if item.primary_pos == "Punc" {
            return item.lemma.chars().collect();
        }
        let mut lemma: Vec<char> = item.lemma.chars().collect();
        if item.primary_pos == "Verb" {
            lemma.truncate(lemma.len().saturating_sub(3));
        }
        let lemma: String = lemma.into_iter().collect();
        let english = item.attributes & self.analyzer.root_attribute("LocaleEn") != 0;
        let lemma = if english {
            lemma.to_lowercase()
        } else {
            turkish::lower(&lemma)
        };
        words::normalize_apostrophes(&lemma)
            .chars()
            .filter(|c| !matches!(c, '.' | '-' | '\''))
            .collect()
    }

    /// The dictionary item, or the item of a stem that isn't in the lexicon.
    pub fn item(&self) -> &Item {
        match (
            self.analyzer.lexicon.items.get(self.item_row() as usize),
            &self.temporary,
        ) {
            (Some(item), _) => item,
            (None, Some(temporary)) => &temporary.item,
            (None, None) => panic!("an analysis without its item"),
        }
    }

    /// The lexicon item of an analysis whose stem is in the lexicon.
    /// [`Analyzer::analyze`] compares these items to drop duplicate analyses.
    fn lexicon_item(&self) -> &'a Item {
        &self.analyzer.lexicon.items[self.item_row() as usize]
    }

    /// The id of the dictionary item, such as `kitap_Noun`.
    pub fn item_id(&self) -> &str {
        &self.item().id
    }

    pub fn lemma(&self) -> &str {
        &self.item().lemma
    }

    /// The id of the stem's item, such as `zeytinyağ_Noun` for "zeytinyağları".
    pub fn stem_item_id(&self) -> &str {
        match self
            .analyzer
            .lexicon
            .items
            .get(self.stem_item_row() as usize)
        {
            Some(item) => &item.id,
            None => self.item_id(),
        }
    }

    /// The stem as the word has it, such as `kitab` for "kitabımdan".
    pub fn stem(&self) -> &str {
        &self.path.nodes[0].surface
    }

    /// Each state the path reaches, starting with the root, and the letters it adds.
    pub fn states(&self) -> impl Iterator<Item = (&'a str, &str)> + '_ {
        let analyzer = self.analyzer;
        self.path.nodes.iter().map(move |node| {
            let state = &analyzer.graph.states[node.state as usize];
            (state.id.as_str(), &*node.surface)
        })
    }

    /// Each morpheme id, such as `Noun`, `A3pl` and `Abl`, and the letters it adds,
    /// without `Nom` and `Pnon`, as `SingleAnalysis.morphemes` has them.
    pub fn morphemes(&self) -> impl Iterator<Item = (&'a str, &str)> + '_ {
        let analyzer = self.analyzer;
        self.morpheme_ids().map(move |(id, surface)| {
            (
                analyzer.graph.morphemes[id as usize].id.as_str(),
                &**surface,
            )
        })
    }

    fn morpheme_ids(&self) -> impl Iterator<Item = (MorphemeId, &Arc<str>)> + '_ {
        let analyzer = self.analyzer;
        self.path.nodes.iter().filter_map(move |node| {
            let morpheme = analyzer.graph.states[node.state as usize].morpheme;
            let skipped = analyzer.graph.skipped_morphemes.contains(&morpheme);
            (!skipped).then_some((morpheme, &node.surface))
        })
    }

    /// Each morpheme id, with the letters it adds and whether it starts a new
    /// inflectional group, which it does when its state is derivative. `Nom` and
    /// `Pnon` are left out.
    pub fn morpheme_parts(&self) -> Vec<(&'a str, &str, bool)> {
        let graph = &self.analyzer.graph;
        self.morpheme_steps()
            .0
            .into_iter()
            .map(|(state, surface)| {
                let state = &graph.states[state as usize];
                (
                    graph.morphemes[state.morpheme as usize].id.as_str(),
                    surface,
                    state.derivative,
                )
            })
            .collect()
    }

    /// Each morpheme of the analysis as the state that adds it, an index in
    /// [`Analyzer::state_names`], with the letters it adds, without `Nom` and `Pnon`;
    /// and the index of the morpheme each inflectional group starts with. These are
    /// `SingleAnalysis.morphemes` and `group_boundaries`, as `parse_analysis` makes
    /// them, where a derivative state starts a group.
    pub fn morpheme_steps(&self) -> (Vec<(u16, &str)>, Vec<u16>) {
        let graph = &self.analyzer.graph;
        let mut steps = Vec::with_capacity(self.path.nodes.len());
        let mut boundaries = vec![0];
        for node in &self.path.nodes {
            let state = &graph.states[node.state as usize];
            if graph.skipped_morphemes.contains(&state.morpheme) {
                continue;
            }
            if state.derivative {
                boundaries.push(steps.len() as u16);
            }
            steps.push((node.state, &*node.surface));
        }
        (steps, boundaries)
    }

    /// The parts of the analysis that the disambiguator's features are made of, as
    /// `_word` in `zeyrek/disambiguation.py` makes them from a `SingleAnalysis`.
    ///
    /// A derivative state starts a new inflectional group, as a derivational
    /// morpheme does in `parse_analysis`: the graphs' states are derivative exactly when
    /// their morphemes are derivational.
    pub fn word(&self) -> Word {
        let analyzer = self.analyzer;
        let lexicon = &analyzer.lexicon;
        let item = self.item();
        let mut groups = vec![String::new()];
        let mut surface = String::new();
        let mut morphemes = Vec::new();
        let mut last_group = 0;
        for node in &self.path.nodes {
            let state = &analyzer.graph.states[node.state as usize];
            if analyzer.graph.skipped_morphemes.contains(&state.morpheme) {
                continue;
            }
            if state.derivative {
                groups.push(String::new());
                last_group = morphemes.len();
            }
            let id = &analyzer.graph.morphemes[state.morpheme as usize].id;
            groups.last_mut().expect("a group").push_str(id);
            morphemes.push(id.clone());
            surface.push_str(&node.surface);
        }
        // The part of speech of the last inflectional group is its first morpheme in
        // `POS_MORPHEMES`, or `Unknown`.
        let pos = morphemes[last_group..]
            .iter()
            .find(|id| POS_MORPHEMES.contains(&id.as_str()))
            .map_or("Unknown", String::as_str)
            .to_owned();
        if let Some(name) = lexicon.secondary_pos_names.get(&item.secondary_pos) {
            groups[0].insert_str(0, name);
        }
        Word {
            lemma_and_groups: format!("{}+{}", item.lemma, groups.join("+")),
            lemma: item.lemma.clone(),
            groups,
            is_verb: item.primary_pos == "Verb",
            ends_sentence: surface == ".",
            item: item.id.clone(),
            proper_noun: lexicon.secondary_pos.get("ProperNoun") == Some(&item.secondary_pos),
            pos,
            morphemes,
        }
    }

    fn key(&self) -> Key<'a> {
        let item = self.lexicon_item();
        (
            &item.lemma,
            &item.primary_pos,
            &item.secondary_pos,
            self.morpheme_ids()
                .map(|(id, surface)| (id, surface.clone()))
                .collect(),
        )
    }
}

#[cfg(all(test, feature = "bundled"))]
mod tests {
    use super::*;
    use crate::bundled::LEXICON_CACHE;

    const GRAPH: (&str, &str) = ("morphotactics.txt", crate::bundled::GRAPH);

    fn items(analyses: &[Analysis]) -> Vec<String> {
        analyses.iter().map(|a| a.item_id().to_owned()).collect()
    }

    #[test]
    fn duplicates_keep_the_item_with_the_lowest_index() {
        let analyzer = Analyzer::bundled(false).unwrap();
        let paths = analyzer.paths("yok").unwrap();
        assert_eq!(items(&paths)[..2], ["yok_Adj_1", "yok_Adj"]);
        let analyses = analyzer.analyze("yok").unwrap();
        assert_eq!(
            items(&analyses),
            ["yok_Adj", "yok_Conj", "yok_Adv", "yok_Noun"]
        );
    }

    #[test]
    fn dummy_items_give_way_to_the_items_they_refer_to() {
        let analyzer = Analyzer::bundled(false).unwrap();
        let analyses = analyzer.analyze("zeytinyağları").unwrap();
        assert_eq!(analyses[0].stem_item_id(), "zeytinyağ_Noun");
        assert_eq!(analyses[0].item_id(), "zeytinyağı_Noun");
        let morphemes: Vec<_> = analyses[0].morphemes().collect();
        assert_eq!(
            morphemes,
            [("Noun", "zeytinyağ"), ("A3sg", ""), ("P3pl", "ları")]
        );
    }

    #[test]
    fn the_informal_graph_has_the_suffixes_of_spoken_turkish() {
        let formal = Analyzer::bundled(false).unwrap();
        assert!(formal.analyze("geliyom").unwrap().is_empty());
        let informal = Analyzer::bundled(true).unwrap();
        let analyses = informal.analyze("geliyom").unwrap();
        let morphemes: Vec<_> = analyses[0].morphemes().collect();
        assert_eq!(
            morphemes,
            [("Verb", "gel"), ("Prog1_Informal", "iyo"), ("A1sg", "m")]
        );
    }

    #[test]
    fn letters_without_diacritics_match_letters_with_them() {
        let analyzer = Analyzer::bundled(false).unwrap();
        assert!(analyzer.analyze("cocuklari").unwrap().is_empty());
        let analyzer = analyzer.ignoring_diacritics();
        let analyses = analyzer.analyze("cocuklari").unwrap();
        // Zemberek's order of the stems with the same letters without diacritics.
        let mut items: Vec<_> = analyses.iter().map(Analysis::item_id).collect();
        items.dedup();
        assert_eq!(items, ["çocuk_Noun", "Çocuk_Noun_Prop", "çocuk_Adj"]);
    }

    /// The words of the analyses, as their morphemes' letters joined.
    fn generated(analyses: Result<Vec<Analysis>, Error>) -> Vec<String> {
        let analyses = analyses.unwrap();
        analyses
            .iter()
            .map(|analysis| analysis.morphemes().map(|(_, letters)| letters).collect())
            .collect()
    }

    #[test]
    fn generation_adds_the_morphemes_to_the_stem() {
        let analyzer = Analyzer::bundled(false).unwrap();
        // With or without the part of speech of the stem first.
        for morphemes in [&["A3pl", "P1pl"][..], &["Noun", "A3pl", "P1pl"]] {
            assert_eq!(
                generated(analyzer.generate("elma", morphemes)),
                ["elmalarımız"]
            );
        }
        for stem in ["git", "gitmek", "gid"] {
            assert_eq!(generated(analyzer.generate(stem, &["Prog1"])), ["gidiyor"]);
        }
        let from_item = |id, morphemes| generated(analyzer.generate_from_item(id, morphemes));
        assert_eq!(
            from_item("yapmak_Verb", &["Verb", "Opt", "A1pl"]),
            ["yapalım"]
        );
        // Morphemes without letters are passed through, and empty ids skipped.
        assert_eq!(from_item("elma_Noun", &["", "Dat"]), ["elmaya"]);
        assert_eq!(from_item("kitap_Noun", &["P1sg", "Acc"]), ["kitabımı"]);
        assert!(from_item("ev_Noun", &["Rel"]).is_empty());
    }

    #[test]
    fn generation_needs_known_morphemes_and_items() {
        let analyzer = Analyzer::bundled(false).unwrap();
        let error = analyzer.generate("elma", &["Xyz"]).err().unwrap();
        assert_eq!(error.to_string(), "Unknown morpheme \"Xyz\"");
        let error = analyzer.generate_from_item("elma_Verb", &["Dat"]).err();
        assert_eq!(
            error.unwrap().to_string(),
            "Unknown dictionary item \"elma_Verb\""
        );
    }

    #[test]
    fn errors_name_the_file_and_line() {
        let error = Analyzer::new(
            LEXICON_CACHE,
            &[GRAPH, ("extra.txt", "\nfrom noun_S\n  -> missing_S")],
        )
        .err()
        .unwrap();
        assert_eq!(
            error.to_string(),
            "extra.txt, line 3: unknown state \"missing_S\""
        );
    }

    /// The parts of each analysis's features, as `_word` in Python makes them.
    fn words(word: &str) -> Vec<(String, Vec<String>, String, [bool; 3])> {
        let analyzer = Analyzer::bundled(false).unwrap();
        let analyses = analyzer.analyze(word).unwrap();
        analyses
            .iter()
            .map(|analysis| {
                let w = analysis.word();
                let flags = [w.is_verb, w.ends_sentence, w.proper_noun];
                (w.lemma, w.groups, w.lemma_and_groups, flags)
            })
            .collect()
    }

    fn word(
        lemma: &str,
        groups: &[&str],
        flags: [bool; 3],
    ) -> (String, Vec<String>, String, [bool; 3]) {
        let groups: Vec<String> = groups.iter().map(|&g| g.to_owned()).collect();
        let lemma_and_groups = format!("{lemma}+{}", groups.join("+"));
        (lemma.to_owned(), groups, lemma_and_groups, flags)
    }

    /// The state name and letters of each morpheme of an analysis, and where each
    /// of its inflectional groups starts.
    type MorphemeSteps = (Vec<(String, String)>, Vec<u16>);

    #[test]
    fn morphemes_and_groups_are_the_ones_parse_analysis_makes() {
        let analyzer = Analyzer::bundled(false).unwrap();
        let names: Vec<&str> = analyzer.state_names().collect();
        let steps = |word: &str| -> Vec<MorphemeSteps> {
            let analyses = analyzer.analyze(word).unwrap();
            analyses
                .iter()
                .map(|analysis| {
                    let (steps, boundaries) = analysis.morpheme_steps();
                    let steps = steps
                        .iter()
                        .map(|&(state, surface)| {
                            (names[state as usize].to_owned(), surface.to_owned())
                        })
                        .collect();
                    (steps, boundaries)
                })
                .collect()
        };
        // `Nom` and `Pnon` are left out, and a derivation starts a new group.
        let okuyucu = &steps("okuyucu")[0];
        assert_eq!(okuyucu.1, [0, 1]);
        assert_eq!(okuyucu.0[0].1, "oku");
        assert_eq!(okuyucu.0[1].1, "yucu");
        let kitaplardan = &steps("kitaplardan")[0];
        assert_eq!(kitaplardan.1, [0]);
        let surfaces: Vec<&str> = kitaplardan.0.iter().map(|(_, s)| s.as_str()).collect();
        assert_eq!(surfaces, ["kitap", "lar", "dan"]);
    }

    #[test]
    fn words_have_the_features_python_makes() {
        const VERB: [bool; 3] = [true, false, false];
        const NONE: [bool; 3] = [false; 3];
        // A derivational morpheme starts a new group.
        assert_eq!(
            words("okuyucu")[..2],
            [
                word("okumak", &["Verb", "AgtAdj"], VERB),
                word("okumak", &["Verb", "AgtNounA3sg"], VERB),
            ]
        );
        // The first group starts with the secondary part of speech's name, and a
        // proper noun is marked.
        assert_eq!(
            words("ankaradan"),
            [word(
                "Ankara",
                &["ProperNounNounA3sgAbl"],
                [false, false, true]
            )]
        );
        assert_eq!(words("yarın")[0], word("yarın", &["Adv"], NONE));
        assert_eq!(words(".")[0], word(".", &["Punc"], [false, true, false]));
    }

    #[test]
    fn morphemes_that_no_state_has_are_errors() {
        for (text, message) in [
            (
                "remove Nuon from noun_S",
                "line 1: unknown morpheme \"Nuon\"",
            ),
            (
                "\ncondition c = PreviousMorphemeIs(A3sgg)",
                "line 2: unknown morpheme \"A3sgg\"",
            ),
        ] {
            let error = Analyzer::new(LEXICON_CACHE, &[GRAPH, ("extra.txt", text)])
                .err()
                .unwrap();
            assert_eq!(error.to_string(), format!("extra.txt, {message}"));
        }
    }
}
