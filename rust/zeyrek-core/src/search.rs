//! The search through the graph, as `RuleBasedAnalyzer` in `zeyrek/rulebasedanalyzer.py`
//! does it, with the conditions of `zeyrek/conditions.py`.

use std::collections::{HashMap, HashSet};
use std::sync::Arc;

use crate::data::{
    Condition, Error, Graph, Item, ItemRow, Lexicon, MorphemeId, StateId, Token, Transition,
};
use crate::phonetics::{
    self, CANNOT_TERMINATE, EXPECTS_CONSONANT, EXPECTS_VOWEL, LAST_LETTER_VOICELESS,
    LAST_LETTER_VOWEL, LAST_VOWEL_BACK, LAST_VOWEL_FRONTAL, LAST_VOWEL_UNROUNDED,
    ascii_counterpart, devoice, is_vowel, to_ascii,
};

/// A morpheme of a path: the state it reaches and the letters it adds. Ignoring
/// diacritics, the letters are the suffix's, which can differ from the word's.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Node {
    pub state: StateId,
    pub surface: Arc<str>,
}

/// A path through the graph. `nodes[0]` is the root, whose state is the stem's.
#[derive(Clone, Debug)]
pub struct Path {
    pub stem: u32,
    pub nodes: Vec<Node>,
    /// The byte offset in the word of the letters that are left.
    pub(crate) tail: usize,
    attributes: u64,
    terminal: bool,
    has_suffix_surface: bool,
}

impl Path {
    fn state(&self) -> StateId {
        self.nodes[self.nodes.len() - 1].state
    }

    fn previous_state(&self) -> Option<StateId> {
        let n = self.nodes.len();
        (n >= 2).then(|| self.nodes[n - 2].state)
    }

    fn extend(
        &self,
        graph: &Graph,
        to: StateId,
        surface: &str,
        tail: usize,
        attributes: u64,
    ) -> Path {
        let mut nodes = Vec::with_capacity(self.nodes.len() + 1);
        nodes.extend_from_slice(&self.nodes);
        nodes.push(Node {
            state: to,
            surface: Arc::from(surface),
        });
        Path {
            stem: self.stem,
            nodes,
            tail,
            attributes,
            terminal: graph.states[to as usize].terminal,
            has_suffix_surface: self.has_suffix_surface || !surface.is_empty(),
        }
    }
}

/// Stem surfaces by their spelling without diacritics, in Zemberek's order, as
/// `StemTransitionsMapBased.generate_ascii_keys` builds them: "cocuk" gives "çocuk"
/// and "çoçuk".
pub fn ascii_index(lexicon: &Lexicon) -> HashMap<String, Vec<Arc<str>>> {
    let mut index: HashMap<String, Vec<Arc<str>>> = HashMap::new();
    for surface in lexicon.stems_by_surface.keys() {
        if surface.chars().any(|c| ascii_counterpart(c).is_some()) {
            index
                .entry(to_ascii(surface))
                .or_default()
                .push(surface.clone());
        }
    }
    reorder_ascii_index(&mut index, lexicon.items.len());
    index
}

/// Sorts each entry of the index again for a lexicon of `lexicon_size` items. Once
/// the lexicon grows into a bigger table of Zemberek's stem map, the entries already
/// in the index give the order of an analyzer made with all the items only after
/// they're sorted again.
pub fn reorder_ascii_index(index: &mut HashMap<String, Vec<Arc<str>>>, lexicon_size: usize) {
    for similar in index.values_mut() {
        java_hash_set_order(similar, lexicon_size);
    }
}

/// The table size of Zemberek's map of all stems, made with capacity twice the
/// lexicon's items (at least 64).
pub fn stem_table_size(lexicon_size: usize) -> u32 {
    java_table_size(0, (lexicon_size * 2).max(64))
}

/// Adds a stem surface to the index under its ASCII form. A surface without letters
/// that have an ASCII counterpart, or one the index already has, isn't added.
pub fn add_ascii_key(
    index: &mut HashMap<String, Vec<Arc<str>>>,
    surface: &Arc<str>,
    lexicon_size: usize,
) {
    if surface.chars().any(|c| ascii_counterpart(c).is_some()) {
        let similar = index.entry(to_ascii(surface)).or_default();
        if !similar.contains(surface) {
            similar.push(surface.clone());
            java_hash_set_order(similar, lexicon_size);
        }
    }
}

/// Java's `String.hashCode` of a word, spread as `HashMap.hash` spreads it.
fn java_spread_hash(word: &str) -> u32 {
    let h = word.encode_utf16().fold(0u32, |h, unit| {
        h.wrapping_mul(31).wrapping_add(u32::from(unit))
    });
    h ^ (h >> 16)
}

/// The table size of a Java `HashMap` made with an initial capacity and then given
/// a number of entries.
fn java_table_size(entries: usize, initial: usize) -> u32 {
    let mut size = initial.max(1).next_power_of_two();
    while entries > size * 3 / 4 {
        size *= 2;
    }
    size as u32
}

/// Sorts stem surfaces in the order Zemberek's `StemTransitionsMapBased` gives the
/// stems with the same ASCII spelling: the order of a `HashSet` made with capacity 2
/// that they were added to, in the order of the map of all stems, made with capacity
/// twice the lexicon's items (at least 64). Python: `java_hash_set_order`.
fn java_hash_set_order(surfaces: &mut [Arc<str>], lexicon_size: usize) {
    let small = java_table_size(surfaces.len(), 2) - 1;
    let big = stem_table_size(lexicon_size) - 1;
    surfaces.sort_by_cached_key(|surface| {
        let h = java_spread_hash(surface);
        (h & small, h & big, surface.clone())
    });
}

/// A stem of an item that isn't in the lexicon, such as the proper noun "Ali" in
/// "Ali'nin". A search gives its stem and its item the first rows after the lexicon's.
#[derive(Clone, Debug)]
pub struct Temporary {
    pub item: Item,
    pub surface: Arc<str>,
    pub attributes: u64,
    pub state: StateId,
}

pub struct Search<'a> {
    pub graph: &'a Graph,
    pub lexicon: &'a Lexicon,
    pub word: &'a str,
    /// With an index, letters match with or without their diacritics, as
    /// `RuleBasedAnalyzer(ignore_diacritics=True)` matches them.
    pub ascii_index: Option<&'a HashMap<String, Vec<Arc<str>>>>,
    pub temporary: Option<&'a Temporary>,
}

impl Search<'_> {
    /// The path that starts with the temporary stem, or `None` when the search has no
    /// temporary stem or the word doesn't start with it.
    pub fn temporary_path(&self) -> Option<Path> {
        let temporary = self.temporary?;
        self.word.starts_with(&*temporary.surface).then(|| Path {
            stem: self.lexicon.stems.len() as u32,
            nodes: vec![Node {
                state: temporary.state,
                surface: temporary.surface.clone(),
            }],
            tail: temporary.surface.len(),
            attributes: temporary.attributes,
            terminal: self.graph.states[temporary.state as usize].terminal,
            has_suffix_surface: false,
        })
    }

    /// The row of the item of a path's stem.
    fn item_row(&self, path: &Path) -> ItemRow {
        match self.lexicon.stems.get(path.stem as usize) {
            Some(stem) => stem.item,
            None => self.lexicon.items.len() as ItemRow,
        }
    }

    fn item(&self, row: ItemRow) -> &Item {
        match (self.lexicon.items.get(row as usize), self.temporary) {
            (Some(item), _) => item,
            (None, Some(temporary)) => &temporary.item,
            (None, None) => panic!("item {row} isn't in the lexicon"),
        }
    }

    fn stem_surface<'p>(&'p self, path: &'p Path) -> &'p str {
        match self.lexicon.stems.get(path.stem as usize) {
            Some(stem) => &stem.surface,
            None => &path.nodes[0].surface,
        }
    }

    pub(crate) fn stem_path(&self, row: u32, tail: usize) -> Path {
        let stem = &self.lexicon.stems[row as usize];
        let state = self.graph.stem_states[row as usize];
        Path {
            stem: row,
            nodes: vec![Node {
                state,
                surface: stem.surface.clone(),
            }],
            tail,
            attributes: stem.attributes,
            terminal: self.graph.states[state as usize].terminal,
            has_suffix_surface: false,
        }
    }

    fn rows(&self, surface: &str) -> &[u32] {
        self.lexicon
            .stems_by_surface
            .get(surface)
            .map_or(&[], Vec::as_slice)
    }

    /// The paths that start at the stems the word begins with, shortest stem first.
    ///
    /// Ignoring diacritics, a prefix gives its own stems, then the stems spelled the
    /// same without diacritics, each once, as `prefix_matches` does.
    pub fn initial_paths(&self) -> Vec<Path> {
        let mut paths = Vec::new();
        let ends = self
            .word
            .char_indices()
            .map(|(i, _)| i)
            .skip(1)
            .chain([self.word.len()]);
        for end in ends {
            let prefix = &self.word[..end];
            let similar = self
                .ascii_index
                .and_then(|index| index.get(&to_ascii(prefix)));
            let Some(similar) = similar else {
                paths.extend(
                    self.rows(prefix)
                        .iter()
                        .map(|&row| self.stem_path(row, end)),
                );
                continue;
            };
            // `StemTransition` equality: the surface, the item and the attributes.
            let mut seen = HashSet::new();
            let candidates =
                std::iter::once(prefix).chain(similar.iter().map(|surface| &**surface));
            for surface in candidates {
                for &row in self.rows(surface) {
                    let stem = &self.lexicon.stems[row as usize];
                    if seen.insert((stem.surface.clone(), stem.item, stem.attributes)) {
                        paths.push(self.stem_path(row, end));
                    }
                }
            }
        }
        paths
    }

    /// Advances every path, one suffix at a time, and returns the ones that end.
    ///
    /// zeyrek prunes cyclic paths before searching more than 30, but a starting path
    /// has one node, so it never prunes any, and neither does this.
    pub fn run(&self, mut paths: Vec<Path>) -> Result<Vec<Path>, Error> {
        let mut result = Vec::new();
        while !paths.is_empty() {
            let mut next = Vec::new();
            for path in paths {
                if path.tail == self.word.len()
                    && path.terminal
                    && path.attributes & CANNOT_TERMINATE == 0
                {
                    result.push(path);
                } else {
                    self.advance(&path, &mut next)?;
                }
            }
            paths = next;
        }
        Ok(result)
    }

    /// The byte length of the start of `tail` that `surface` matches, if it does.
    fn matches(&self, tail: &str, surface: &str) -> Option<usize> {
        if self.ascii_index.is_none() {
            return tail.starts_with(surface).then_some(surface.len());
        }
        let mut length = 0;
        let mut letters = tail.chars();
        for expected in surface.chars() {
            let letter = letters.next()?;
            if letter != expected && ascii_counterpart(letter) != Some(expected) {
                return None;
            }
            length += letter.len_utf8();
        }
        Some(length)
    }

    fn advance(&self, path: &Path, next: &mut Vec<Path>) -> Result<(), Error> {
        let tail = &self.word[path.tail..];
        // Most suffixes don't match the word, so their letters go into one buffer
        // that only a matching suffix copies.
        let mut surface = String::new();
        for transition in &self.graph.states[path.state() as usize].outgoing {
            let has_surface_form = !transition.tokens.is_empty();
            if tail.is_empty() && has_surface_form {
                continue;
            }
            generate_surface(transition, path.attributes, &mut surface)?;
            let Some(length) = self.matches(tail, &surface) else {
                continue;
            };
            if let Some(condition) = &transition.condition {
                if !self.accepts(condition, path, self.item_row(path)) {
                    continue;
                }
            }
            if !has_surface_form {
                next.push(path.extend(self.graph, transition.to, "", path.tail, path.attributes));
                continue;
            }
            let attributes = if length == tail.len() {
                path.attributes
            } else {
                phonetics::calculate(&surface, path.attributes)
            };
            let attributes = mark_suffix_end(transition, attributes);
            let tail = path.tail + length;
            next.push(path.extend(self.graph, transition.to, &surface, tail, attributes));
        }
        Ok(())
    }

    /// The paths that add every morpheme of `morphemes` and can end there. Each
    /// starting path comes with the number of morphemes it has added. Python:
    /// `WordGenerator._search`.
    ///
    /// The paths never consume the search's word, so with a word of one letter,
    /// conditions that need letters after the suffix, such as `HasTail`, pass.
    pub fn generate(
        &self,
        mut paths: Vec<(Path, usize)>,
        morphemes: &[MorphemeId],
    ) -> Result<Vec<Path>, Error> {
        let mut result = Vec::new();
        while !paths.is_empty() {
            let mut next = Vec::new();
            for (path, done) in paths {
                if done == morphemes.len()
                    && path.terminal
                    && path.attributes & CANNOT_TERMINATE == 0
                {
                    result.push(path);
                } else {
                    self.advance_generating(&path, done, morphemes, &mut next)?;
                }
            }
            paths = next;
        }
        Ok(result)
    }

    /// Adds the paths after each suffix that can follow `path`, which has added
    /// `morphemes[..done]`. A suffix with letters has to add the next morpheme. A
    /// suffix without letters can be taken even when the list doesn't name it; when
    /// it adds the next morpheme, that one is done. Python: `WordGenerator._advance`.
    fn advance_generating(
        &self,
        path: &Path,
        done: usize,
        morphemes: &[MorphemeId],
        next: &mut Vec<(Path, usize)>,
    ) -> Result<(), Error> {
        let mut surface = String::new();
        for transition in &self.graph.states[path.state() as usize].outgoing {
            let adds_next = morphemes.get(done) == Some(&self.morpheme(transition.to));
            let has_surface_form = !transition.tokens.is_empty();
            if has_surface_form && !adds_next {
                continue;
            }
            if let Some(condition) = &transition.condition {
                if !self.accepts(condition, path, self.item_row(path)) {
                    continue;
                }
            }
            let done = done + usize::from(adds_next);
            if !has_surface_form {
                let path = path.extend(self.graph, transition.to, "", path.tail, path.attributes);
                next.push((path, done));
                continue;
            }
            generate_surface(transition, path.attributes, &mut surface)?;
            let attributes =
                mark_suffix_end(transition, phonetics::calculate(&surface, path.attributes));
            let path = path.extend(self.graph, transition.to, &surface, path.tail, attributes);
            next.push((path, done));
        }
        Ok(())
    }

    fn derivative(&self, state: StateId) -> bool {
        self.graph.states[state as usize].derivative
    }

    fn morpheme(&self, state: StateId) -> MorphemeId {
        self.graph.states[state as usize].morpheme
    }

    /// The index of the node that starts the path's last inflectional group.
    fn last_derivation(&self, path: &Path) -> Option<usize> {
        path.nodes
            .iter()
            .rposition(|node| self.derivative(node.state))
    }

    /// Whether a path whose stem is of the item in `item_row` meets the condition.
    fn accepts(&self, condition: &Condition, path: &Path, item_row: ItemRow) -> bool {
        use Condition as C;
        let item = self.item(item_row);
        match condition {
            C::And(conditions) => conditions.iter().all(|c| self.accepts(c, path, item_row)),
            C::Or(conditions) => {
                conditions.is_empty() || conditions.iter().any(|c| self.accepts(c, path, item_row))
            }
            C::Not(condition) => !self.accepts(condition, path, item_row),
            C::HasAnyRootAttribute(mask) => item.attributes & mask != 0,
            C::HasPhoneticAttribute(bit) => path.attributes & bit != 0,
            C::DictionaryItemIs(row) => *row == Some(item_row),
            C::DictionaryItemIsAny(rows) => rows.contains(&item_row),
            C::SecondaryPosIs(pos) => item.secondary_pos == *pos,
            C::HasAnySuffixSurface => path.has_suffix_surface,
            C::HasTail => path.tail != self.word.len(),
            C::HasTailSequence(morphemes) => {
                let n = morphemes.len();
                path.nodes.len() >= n
                    && path.nodes[path.nodes.len() - n..]
                        .iter()
                        .zip(morphemes)
                        .all(|(node, &m)| self.morpheme(node.state) == m)
            }
            C::ContainsMorphemeSequence(morphemes) => {
                if path.nodes.len() < morphemes.len() {
                    return false;
                }
                // As in zeyrek, a mismatch starts over without checking the node again.
                let mut matched = 0;
                for node in &path.nodes {
                    if self.morpheme(node.state) == morphemes[matched] {
                        matched += 1;
                        if matched == morphemes.len() {
                            return true;
                        }
                    } else {
                        matched = 0;
                    }
                }
                false
            }
            C::ContainsMorpheme(morphemes) => path
                .nodes
                .iter()
                .any(|node| morphemes.contains(&self.morpheme(node.state))),
            C::PreviousMorphemeIs(m) => path
                .previous_state()
                .is_some_and(|s| self.morpheme(s) == *m),
            C::PreviousMorphemeIsAny(ms) => path
                .previous_state()
                .is_some_and(|s| ms.contains(&self.morpheme(s))),
            C::PreviousStateIs(state) => path.previous_state() == Some(*state),
            C::PreviousStateIsNot(state) => path.previous_state() != Some(*state),
            C::PreviousStateIsAny(states) => {
                path.previous_state().is_some_and(|s| states.contains(&s))
            }
            C::RootSurfaceIsAny(surfaces) => {
                let surface = self.stem_surface(path);
                surfaces.iter().any(|s| s.as_str() == surface)
            }
            C::LastDerivationIsAny(states) => self
                .last_derivation(path)
                .is_some_and(|i| states.contains(&path.nodes[i].state)),
            C::HasDerivation => path.nodes.iter().any(|node| self.derivative(node.state)),
            C::CurrentGroupContainsAny(states) => {
                for node in path.nodes.iter().rev() {
                    if states.contains(&node.state) {
                        return true;
                    }
                    if self.derivative(node.state) {
                        return false;
                    }
                }
                false
            }
            C::PreviousGroupContains(states) => {
                self.previous_group_contains(path, |state| states.contains(&state))
            }
            C::PreviousGroupContainsMorpheme(morphemes) => self
                .previous_group_contains(path, |state| morphemes.contains(&self.morpheme(state))),
            C::NoSurfaceAfterDerivation => {
                for node in path.nodes.iter().rev() {
                    let state = &self.graph.states[node.state as usize];
                    if state.derivative || state.pos_root {
                        return true;
                    }
                    if !node.surface.is_empty() {
                        return false;
                    }
                }
                true
            }
        }
    }

    /// Whether a state before the last derivation, and after the one before it, matches.
    fn previous_group_contains(&self, path: &Path, matches: impl Fn(StateId) -> bool) -> bool {
        let Some(last) = self.last_derivation(path) else {
            return false;
        };
        for node in path.nodes[..last].iter().rev() {
            if matches(node.state) {
                return true;
            }
            if self.derivative(node.state) {
                return false;
            }
        }
        false
    }
}

/// The attributes of a path after a suffix with letters, from `attributes`, those
/// of its letters. A suffix such as "cik", whose last consonant is voiced before a
/// vowel, has to be followed by a consonant when it keeps it, and by a vowel when it
/// voices it, as "ciğ" does. Python: `mark_suffix_end`.
fn mark_suffix_end(transition: &Transition, attributes: u64) -> u64 {
    let attributes = attributes & !CANNOT_TERMINATE;
    match transition.tokens.last() {
        Some(Token::LastVoiced(_)) => attributes | EXPECTS_CONSONANT,
        Some(Token::LastNotVoiced(_)) => attributes | EXPECTS_VOWEL | CANNOT_TERMINATE,
        _ => attributes,
    }
}

/// Writes the surface of a suffix after a stem or suffix with `attributes` into
/// `result`, replacing what it had, as `generate_surface` in
/// `zeyrek/morphotactics.py` writes it.
pub fn generate_surface(
    transition: &Transition,
    root_attributes: u64,
    result: &mut String,
) -> Result<(), Error> {
    result.clear();
    let mut attributes = root_attributes;
    let mut suffix_has_vowel = false;
    for (index, token) in transition.tokens.iter().enumerate() {
        if suffix_has_vowel && matches!(token, Token::AVowel | Token::IVowel) {
            attributes = phonetics::calculate(result, root_attributes);
        }
        match *token {
            Token::Letter(c) | Token::LastVoiced(c) | Token::LastNotVoiced(c) => result.push(c),
            Token::AVowel => {
                if index == 0 && attributes & LAST_LETTER_VOWEL != 0 {
                    continue;
                }
                if attributes & LAST_VOWEL_BACK != 0 {
                    result.push('a');
                } else if attributes & LAST_VOWEL_FRONTAL != 0 {
                    result.push('e');
                } else {
                    return Err(Error(format!(
                        "Cannot generate A form from {attributes:#x}"
                    )));
                }
            }
            Token::IVowel => {
                if index == 0 && attributes & LAST_LETTER_VOWEL != 0 {
                    continue;
                }
                let unrounded = attributes & LAST_VOWEL_UNROUNDED != 0;
                if attributes & LAST_VOWEL_FRONTAL != 0 {
                    result.push(if unrounded { 'i' } else { 'ü' });
                } else if attributes & LAST_VOWEL_BACK != 0 {
                    result.push(if unrounded { 'ı' } else { 'u' });
                } else {
                    return Err(Error(format!(
                        "Cannot generate I form from {attributes:#x}"
                    )));
                }
            }
            Token::Append(c) => {
                if attributes & LAST_LETTER_VOWEL != 0 {
                    result.push(c);
                }
            }
            Token::DevoiceFirst(c) => {
                result.push(if attributes & LAST_LETTER_VOICELESS != 0 {
                    devoice(c)
                } else {
                    c
                });
            }
        }
        suffix_has_vowel = suffix_has_vowel || result.chars().next_back().is_some_and(is_vowel);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::graph::tokenize;

    fn surface(stem: &str, template: &str) -> String {
        let transition = Transition {
            to: 0,
            tokens: tokenize(template).unwrap(),
            condition: None,
        };
        let mut result = String::new();
        generate_surface(&transition, phonetics::calculate(stem, 0), &mut result).unwrap();
        result
    }

    #[test]
    fn only_the_first_vowel_of_a_suffix_is_dropped_after_a_vowel() {
        assert_eq!(surface("araba", "AI"), "ı");
        assert_eq!(surface("kitap", "AI"), "aı");
    }
}
