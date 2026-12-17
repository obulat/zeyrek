//! The lexicon and the graph, and the reader of the lexicon cache that zeyrek writes.
//!
//! The cache format is described in `zeyrek/lexicon_cache.py`.

use std::collections::HashMap;
use std::sync::Arc;

use serde::Deserialize;

use crate::phonetics;

pub type StateId = u16;
pub type MorphemeId = u16;
pub type ItemRow = u32;

#[derive(Clone, Debug)]
pub struct Item {
    pub id: String,
    pub lemma: String,
    /// The form of the lemma that the stems are made from, such as `oku` for the
    /// verb `okumak`.
    pub root: String,
    pub pronunciation: String,
    pub primary_pos: String,
    pub secondary_pos: String,
    pub attributes: u64,
    pub index: i32,
    /// The row of the item this one refers to, such as the item of "atkuyruğu" for
    /// the `Dummy` item "atkuyruk".
    pub ref_item: Option<ItemRow>,
}

impl Item {
    /// The lemma, without the "-mak" or "-mek" of a verb. Python: `normalized_lemma`.
    pub fn normalized_lemma(&self) -> &str {
        if self.primary_pos == "Verb" {
            let end = self.lemma.char_indices().rev().nth(2).map_or(0, |(i, _)| i);
            &self.lemma[..end]
        } else {
            &self.lemma
        }
    }
}

#[derive(Clone, Debug)]
pub struct Stem {
    pub surface: Arc<str>,
    pub item: ItemRow,
    pub attributes: u64,
}

pub struct Lexicon {
    pub items: Vec<Item>,
    pub rows_by_id: HashMap<String, ItemRow>,
    pub stems: Vec<Stem>,
    pub stems_by_surface: HashMap<Arc<str>, Vec<u32>>,
    pub root_attributes: Vec<String>,
    /// The value of each secondary part of speech by its name, such as `Abbrv` for
    /// `Abbreviation`. Items store the values, and the graph files use the names.
    pub secondary_pos: HashMap<String, String>,
    /// The name of each secondary part of speech by its value, without the value of
    /// `NONE`, which items without one have.
    pub secondary_pos_names: HashMap<String, String>,
    /// The bit of the `Dummy` root attribute.
    pub dummy: u64,
    /// The bit of the `LocaleEn` root attribute.
    pub locale_en: u64,
}

pub struct Morpheme {
    pub id: String,
}

pub struct State {
    /// The name of the state in the graph files, such as `nounNomNoSuffix_ST`.
    pub name: String,
    /// The id of the state, which is its name unless the files give it another.
    pub id: String,
    pub morpheme: MorphemeId,
    pub terminal: bool,
    pub derivative: bool,
    pub pos_root: bool,
    pub outgoing: Vec<Transition>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Token {
    Letter(char),
    AVowel,
    IVowel,
    Append(char),
    DevoiceFirst(char),
    LastVoiced(char),
    LastNotVoiced(char),
}

#[derive(Clone)]
pub struct Transition {
    pub to: StateId,
    pub tokens: Vec<Token>,
    pub condition: Option<Condition>,
}

/// A condition of `zeyrek.conditions`, with ids resolved to indices.
#[derive(Clone)]
pub enum Condition {
    And(Vec<Condition>),
    Or(Vec<Condition>),
    Not(Box<Condition>),
    /// The item has any of the root attributes in the mask.
    HasAnyRootAttribute(u64),
    HasPhoneticAttribute(u64),
    DictionaryItemIs(Option<ItemRow>),
    DictionaryItemIsAny(Vec<ItemRow>),
    SecondaryPosIs(String),
    HasAnySuffixSurface,
    HasTail,
    HasTailSequence(Vec<MorphemeId>),
    ContainsMorphemeSequence(Vec<MorphemeId>),
    ContainsMorpheme(Vec<MorphemeId>),
    PreviousMorphemeIs(MorphemeId),
    PreviousMorphemeIsAny(Vec<MorphemeId>),
    PreviousStateIs(StateId),
    PreviousStateIsNot(StateId),
    PreviousStateIsAny(Vec<StateId>),
    RootSurfaceIsAny(Vec<String>),
    LastDerivationIsAny(Vec<StateId>),
    HasDerivation,
    CurrentGroupContainsAny(Vec<StateId>),
    PreviousGroupContains(Vec<StateId>),
    PreviousGroupContainsMorpheme(Vec<MorphemeId>),
    NoSurfaceAfterDerivation,
}

pub struct Graph {
    pub morphemes: Vec<Morpheme>,
    /// The index of each morpheme in `morphemes` by its id.
    pub morpheme_ids: HashMap<String, MorphemeId>,
    pub states: Vec<State>,
    /// The state of each stem, by its row in the lexicon.
    pub stem_states: Vec<StateId>,
    /// `Nom` and `Pnon`, which analyses leave out, as `parse_analysis` in
    /// `zeyrek/rulebasedanalyzer.py` does.
    pub skipped_morphemes: Vec<MorphemeId>,
}

#[derive(Debug)]
pub struct Error(pub(crate) String);

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for Error {}

pub(crate) fn error<T>(message: impl Into<String>) -> Result<T, Error> {
    Err(Error(message.into()))
}

// ---------------------------------------------------------------- lexicon cache

const CACHE_MAGIC: &[u8] = b"ZYLX";
const CACHE_VERSION: u32 = 2;

#[derive(Deserialize)]
struct CacheHeader {
    root_attributes: Vec<String>,
    phonetic_attributes: Vec<String>,
    secondary_pos: HashMap<String, String>,
    columns: Vec<CacheColumn>,
}

#[derive(Deserialize)]
struct CacheColumn {
    name: String,
    r#type: String,
    count: usize,
    offset: usize,
    length: usize,
}

struct Columns<'a> {
    data: &'a [u8],
    columns: HashMap<String, CacheColumn>,
}

impl<'a> Columns<'a> {
    fn raw(&self, name: &str, type_: &str) -> Result<(&'a [u8], usize), Error> {
        let Some(column) = self.columns.get(name) else {
            return error(format!("The lexicon cache has no column {name}"));
        };
        if column.r#type != type_ {
            return error(format!("Column {name} is {}, not {type_}", column.r#type));
        }
        let raw = column
            .offset
            .checked_add(column.length)
            .and_then(|end| self.data.get(column.offset..end));
        match raw {
            Some(raw) => Ok((raw, column.count)),
            None => error(format!("Column {name} is outside the file")),
        }
    }

    fn strings(&self, name: &str) -> Result<Vec<String>, Error> {
        let (raw, count) = self.raw(name, "str")?;
        let Ok(text) = std::str::from_utf8(raw) else {
            return error(format!("Column {name} isn't UTF-8"));
        };
        let values: Vec<String> = if count == 0 {
            Vec::new()
        } else {
            text.split('\0').map(str::to_owned).collect()
        };
        check_count(name, values.len(), count)?;
        Ok(values)
    }

    fn u64s(&self, name: &str) -> Result<Vec<u64>, Error> {
        let (raw, count) = self.raw(name, "u64")?;
        let values: Vec<u64> = raw
            .chunks_exact(8)
            .map(|b| u64::from_le_bytes(b.try_into().unwrap()))
            .collect();
        check_count(name, values.len(), count)?;
        Ok(values)
    }

    fn i32s(&self, name: &str) -> Result<Vec<i32>, Error> {
        let (raw, count) = self.raw(name, "i32")?;
        let values: Vec<i32> = raw
            .chunks_exact(4)
            .map(|b| i32::from_le_bytes(b.try_into().unwrap()))
            .collect();
        check_count(name, values.len(), count)?;
        Ok(values)
    }
}

fn check_count(name: &str, actual: usize, expected: usize) -> Result<(), Error> {
    if actual == expected {
        Ok(())
    } else {
        error(format!("Column {name} has {actual} values, not {expected}"))
    }
}

fn check_phonetic_attributes(names: &[String]) -> Result<(), Error> {
    if names.iter().map(String::as_str).ne(phonetics::NAMES) {
        return error("The phonetic attributes differ from the ones zeyrek-core knows");
    }
    Ok(())
}

impl Lexicon {
    /// Reads a lexicon cache, and the state id of each stem, which `Graph::build`
    /// finds in the graph.
    pub fn load(data: &[u8]) -> Result<(Lexicon, Vec<String>), Error> {
        if data.len() < 12 || &data[..4] != CACHE_MAGIC {
            return error("Not a zeyrek lexicon cache");
        }
        let version = u32::from_le_bytes(data[4..8].try_into().unwrap());
        if version != CACHE_VERSION {
            return error(format!("Unsupported lexicon cache version {version}"));
        }
        let header_length = u32::from_le_bytes(data[8..12].try_into().unwrap()) as usize;
        let header_end = 12usize.saturating_add(header_length);
        let Some(header) = data.get(12..header_end) else {
            return error("The lexicon cache is cut short");
        };
        let header: CacheHeader =
            serde_json::from_slice(header).map_err(|e| Error(format!("Cache header: {e}")))?;
        check_phonetic_attributes(&header.phonetic_attributes)?;
        let columns = Columns {
            data: &data[header_end..],
            columns: header
                .columns
                .into_iter()
                .map(|c| (c.name.clone(), c))
                .collect(),
        };

        let ids = columns.strings("item_id")?;
        let lemmas = columns.strings("item_lemma")?;
        let roots = columns.strings("item_root")?;
        let pronunciations = columns.strings("item_pronunciation")?;
        let primary_pos = columns.strings("item_primary_pos")?;
        let secondary_pos = columns.strings("item_secondary_pos")?;
        let attributes = columns.u64s("item_attributes")?;
        let indices = columns.i32s("item_index")?;
        let refs = columns.i32s("item_ref")?;
        let count = ids.len();
        let lengths = [
            lemmas.len(),
            roots.len(),
            pronunciations.len(),
            primary_pos.len(),
            secondary_pos.len(),
            attributes.len(),
            indices.len(),
            refs.len(),
        ];
        if lengths.iter().any(|&length| length != count) {
            return error("The item columns have different lengths");
        }
        let mut items = Vec::with_capacity(count);
        let mut roots = roots.into_iter();
        let mut pronunciations = pronunciations.into_iter();
        for (row, (((id, lemma), primary_pos), secondary_pos)) in ids
            .into_iter()
            .zip(lemmas)
            .zip(primary_pos)
            .zip(secondary_pos)
            .enumerate()
        {
            let ref_item = match refs[row] {
                -1 => None,
                r if r >= 0 && (r as usize) < count => Some(r as ItemRow),
                r => {
                    return error(format!(
                        "Item {row} refers to item {r}, which doesn't exist"
                    ));
                }
            };
            items.push(Item {
                id,
                lemma,
                root: roots.next().expect("as many roots"),
                pronunciation: pronunciations.next().expect("as many pronunciations"),
                primary_pos,
                secondary_pos,
                attributes: attributes[row],
                index: indices[row],
                ref_item,
            });
        }
        let rows_by_id = items
            .iter()
            .enumerate()
            .map(|(row, item)| (item.id.clone(), row as ItemRow))
            .collect();

        let surfaces = columns.strings("stem_surface")?;
        let state_names = columns.strings("stem_state")?;
        let stem_items = columns.i32s("stem_item")?;
        let stem_attributes = columns.u64s("stem_attributes")?;
        let stem_lengths = [state_names.len(), stem_items.len(), stem_attributes.len()];
        if stem_lengths.iter().any(|&length| length != surfaces.len()) {
            return error("The stem columns have different lengths");
        }
        let mut stems = Vec::with_capacity(surfaces.len());
        let mut stems_by_surface: HashMap<Arc<str>, Vec<u32>> = HashMap::new();
        for (row, surface) in surfaces.into_iter().enumerate() {
            let item = stem_items[row];
            if item < 0 || item as usize >= items.len() {
                return error(format!(
                    "Stem {row} refers to item {item}, which doesn't exist"
                ));
            }
            let surface: Arc<str> = Arc::from(surface);
            stems_by_surface
                .entry(surface.clone())
                .or_default()
                .push(row as u32);
            stems.push(Stem {
                surface,
                item: item as ItemRow,
                attributes: stem_attributes[row],
            });
        }
        let bit = |name: &str| match header.root_attributes.iter().position(|a| a == name) {
            Some(position) => Ok(1 << position),
            None => error(format!("The lexicon cache has no {name} root attribute")),
        };
        let (dummy, locale_en) = (bit("Dummy")?, bit("LocaleEn")?);
        let secondary_pos_names = header
            .secondary_pos
            .iter()
            .filter(|(_, value)| !value.is_empty())
            .map(|(name, value)| (value.clone(), name.clone()))
            .collect();
        let lexicon = Lexicon {
            items,
            secondary_pos_names,
            rows_by_id,
            stems,
            stems_by_surface,
            root_attributes: header.root_attributes,
            secondary_pos: header.secondary_pos,
            dummy,
            locale_en,
        };
        Ok((lexicon, state_names))
    }
}
