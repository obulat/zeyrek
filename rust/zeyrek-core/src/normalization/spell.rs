//! A spell checker that finds the words within one weighted edit of a word: a stem
//! from the lexicon followed by an ending from a list of endings. Stems and endings
//! are kept in two compact letter tries. A path through them is cut off when the
//! letters left can't fit the shortest or longest word below it, or when the first
//! letter of an ending doesn't suit the stem's last vowel and letter. Edits near on
//! the keyboard or in sound cost less than others, and a letter that differs only by
//! its marks costs no edit but is counted. Zemberek: `CompactStemEndingSpellChecker`.

use std::collections::HashMap;

use super::morph::{MorphSupport, is_front_vowel};
use crate::phonetics::{
    CANNOT_TERMINATE, EXPECTS_CONSONANT, EXPECTS_VOWEL, HAS_NO_VOWEL, LAST_LETTER_VOICELESS,
    LAST_LETTER_VOWEL, LAST_VOWEL_BACK, LAST_VOWEL_FRONTAL,
};
use crate::spelling::{Case, SurfaceFormatter, apostrophe_of, guess_case, normalize};
use crate::turkish::is_vowel;
use crate::words::WordAnalyzer;

const FLAG_CAN_TERMINATE: u8 = 1;
const FLAG_ALLOWS_VOWEL_ENDING: u8 = 1 << 1;
const FLAG_ALLOWS_CONSONANT_ENDING: u8 = 1 << 2;
const FLAG_HAS_STEM: u8 = 1 << 3;
const FLAG_FRONT_HARMONY: u8 = 1 << 4;
const FLAG_BACK_HARMONY: u8 = 1 << 5;
const FLAG_ALLOWS_VOICED_D: u8 = 1 << 6;

/// Endings starting with these follow a stem of either vowel harmony.
const INVARIANT_HARMONY_PREFIXES: &[&str] = &[
    "yor", "ken", "yken", "ki", "leyin", "gil", "mtırak", "daş", "taş",
];

/// Letters and the letters near them on the keyboard or in sound. The relation is
/// symmetric.
const NEAR_OR_PHONETIC: &[(char, &str)] = &[
    ('a', "s"),
    ('b', "vnp"),
    ('c', "vxçj"),
    ('ç', "öcş"),
    ('d', "sft"),
    ('e', "wri"),
    ('f', "gdv"),
    ('g', "fhğk"),
    ('ğ', "pügy"),
    ('h', "gj"),
    ('ı', "oui"),
    ('i', "şıe"),
    ('j', "hkşc"),
    ('k', "jlg"),
    ('l', "kşr"),
    ('m', "nö"),
    ('n', "bm"),
    ('o', "ıpöu"),
    ('ö', "mçoü"),
    ('p', "oğb"),
    ('r', "etl"),
    ('s', "adşz"),
    ('ş', "lisçj"),
    ('t', "ryd"),
    ('u', "yıüo"),
    ('ü', "ğuoö"),
    ('v', "cbfğ"),
    ('y', "tuğ"),
    ('z', "xs"),
];

/// A suggestion with its weighted edit cost and the number of letters that differ
/// from the word only by their marks.
#[derive(Clone, Debug, PartialEq)]
pub(super) struct ScoredCandidate {
    pub(super) surface: String,
    pub(super) edit_cost: f32,
    pub(super) diacritic_diffs: i32,
}

impl ScoredCandidate {
    fn raw_rank_score(&self) -> f32 {
        raw_rank_score(self.edit_cost, self.diacritic_diffs)
    }

    fn total_distance_cost(&self) -> f32 {
        self.edit_cost + 0.28 * self.diacritic_diffs as f32
    }
}

fn raw_rank_score(edit_cost: f32, diacritic_diffs: i32) -> f32 {
    edit_cost + 0.20 * diacritic_diffs as f32
}

/// A trie node while the trie is built. Children are sorted by letter.
#[derive(Default)]
struct TempNode {
    children: Vec<(char, u32)>,
    terminal_id: Option<u32>,
    flags: u8,
}

struct TrieBuilder {
    nodes: Vec<TempNode>,
    terminals: Vec<Box<str>>,
}

impl TrieBuilder {
    fn new() -> TrieBuilder {
        TrieBuilder {
            nodes: vec![TempNode::default()],
            terminals: Vec::new(),
        }
    }

    /// Adds a word and returns its last node, which gets the word as its terminal if
    /// it has none.
    fn insert(&mut self, word: &str) -> usize {
        let mut cur = 0;
        for c in word.chars() {
            let children = &self.nodes[cur].children;
            cur = match children.binary_search_by_key(&c, |&(ch, _)| ch) {
                Ok(i) => children[i].1 as usize,
                Err(i) => {
                    let created = self.nodes.len() as u32;
                    self.nodes[cur].children.insert(i, (c, created));
                    self.nodes.push(TempNode::default());
                    created as usize
                }
            };
        }
        if self.nodes[cur].terminal_id.is_none() {
            self.nodes[cur].terminal_id = Some(self.terminals.len() as u32);
            self.terminals.push(word.into());
        }
        cur
    }

    /// The trie with its nodes numbered in pre-order, so that each node's children
    /// come after it. A node with a stem can be followed by an ending of up to
    /// `max_ending_length` letters.
    fn freeze(self, max_ending_length: i32) -> FlatTrie {
        let mut order = Vec::with_capacity(self.nodes.len());
        let mut stack = vec![0u32];
        while let Some(node) = stack.pop() {
            order.push(node);
            stack.extend(
                self.nodes[node as usize]
                    .children
                    .iter()
                    .rev()
                    .map(|&(_, c)| c),
            );
        }
        let mut index = vec![0u32; self.nodes.len()];
        for (i, &node) in order.iter().enumerate() {
            index[node as usize] = i as u32;
        }
        let n = order.len();
        let mut trie = FlatTrie {
            edge_start: Vec::with_capacity(n),
            edge_count: Vec::with_capacity(n),
            edge_chars: Vec::new(),
            edge_targets: Vec::new(),
            terminal_id: Vec::with_capacity(n),
            flags: Vec::with_capacity(n),
            min_rem: vec![0; n],
            max_rem: vec![0; n],
            terminals: self.terminals,
        };
        for &node in &order {
            let tn = &self.nodes[node as usize];
            trie.edge_start.push(trie.edge_chars.len() as u32);
            trie.edge_count.push(tn.children.len() as u16);
            trie.terminal_id
                .push(tn.terminal_id.map_or(-1, |t| t as i32));
            trie.flags.push(tn.flags);
            for &(c, child) in &tn.children {
                trie.edge_chars.push(c);
                trie.edge_targets.push(index[child as usize]);
            }
        }
        trie.compute_remaining_bounds(max_ending_length);
        trie
    }
}

/// A trie in flat arrays: the edges of node `i` are the `edge_count[i]` entries of
/// `edge_chars` and `edge_targets` from `edge_start[i]`, sorted by letter. `min_rem` and `max_rem` are the
/// fewest and most letters a word can have after each node.
struct FlatTrie {
    edge_start: Vec<u32>,
    edge_count: Vec<u16>,
    edge_chars: Vec<char>,
    edge_targets: Vec<u32>,
    terminal_id: Vec<i32>,
    flags: Vec<u8>,
    min_rem: Vec<u8>,
    max_rem: Vec<u8>,
    terminals: Vec<Box<str>>,
}

impl FlatTrie {
    fn compute_remaining_bounds(&mut self, max_ending_length: i32) {
        let n = self.flags.len();
        for i in (0..n).rev() {
            let mut min_r = 127;
            let mut max_r = 0;
            let f = self.flags[i];
            if f & FLAG_CAN_TERMINATE != 0 {
                min_r = 0;
            }
            if f & FLAG_HAS_STEM != 0 && max_ending_length > 0 {
                min_r = min_r.min(1);
                max_r = max_r.max(max_ending_length);
            }
            for e in self.edges(i) {
                let child = self.edge_targets[e] as usize;
                min_r = min_r.min(1 + i32::from(self.min_rem[child]));
                max_r = max_r.max(1 + i32::from(self.max_rem[child]));
            }
            self.min_rem[i] = min_r.min(126) as u8;
            self.max_rem[i] = max_r.min(126) as u8;
        }
    }

    fn edges(&self, node: usize) -> std::ops::Range<usize> {
        let start = self.edge_start[node] as usize;
        start..start + self.edge_count[node] as usize
    }

    fn find_child(&self, node: usize, c: char) -> Option<usize> {
        let edges = self.edges(node);
        let start = edges.start;
        self.edge_chars[edges]
            .binary_search(&c)
            .ok()
            .map(|i| self.edge_targets[start + i] as usize)
    }

    fn terminal(&self, node: usize) -> Option<&str> {
        let id = self.terminal_id[node];
        (id >= 0).then(|| &*self.terminals[id as usize])
    }

    /// Whether `rem` letters left can't reach a word below `node` with the edits
    /// left in `budget`.
    fn out_of_bounds(&self, node: usize, rem: i32, budget: i32) -> bool {
        rem < i32::from(self.min_rem[node]) - budget || rem > i32::from(self.max_rem[node]) + budget
    }
}

pub(super) struct StemEndingSpellChecker {
    stems: FlatTrie,
    endings: FlatTrie,
    formatter: SurfaceFormatter,
}

impl StemEndingSpellChecker {
    /// Builds the checker from the stems of the analyzer's lexicon, without
    /// punctuation, and the endings, one per line (Zemberek's `endings` resource).
    pub(super) fn new(strict: &WordAnalyzer, endings: &str) -> StemEndingSpellChecker {
        let mut ending_trie = TrieBuilder::new();
        for line in endings.lines() {
            if line.trim_matches(|c| c <= ' ').is_empty() {
                continue;
            }
            let node = ending_trie.insert(line);
            ending_trie.nodes[node].flags |= FLAG_CAN_TERMINATE;
        }
        let endings = ending_trie.freeze(0);

        let lexicon = &strict.analyzer.lexicon;
        let mut stem_trie = TrieBuilder::new();
        for stem in &lexicon.stems {
            let item = &lexicon.items[stem.item as usize];
            if stem.surface.is_empty() || item.primary_pos == "Punc" {
                continue;
            }
            let node = stem_trie.insert(&stem.surface);
            stem_trie.nodes[node].flags |= stem_flags(stem.attributes);
        }
        let stems = stem_trie.freeze(i32::from(endings.max_rem[0]));

        StemEndingSpellChecker {
            stems,
            endings,
            formatter: SurfaceFormatter::new(&strict.analyzer),
        }
    }

    /// The words the strict analyzer accepts within one weighted edit of `word`,
    /// written in its case and with its apostrophe, best first.
    pub(super) fn suggest_scored(&self, morph: &MorphSupport, word: &str) -> Vec<ScoredCandidate> {
        let input = normalize(&strip_standard_apostrophes(word));
        if input.is_empty() {
            return Vec::new();
        }
        let mut search = Search {
            stems: &self.stems,
            endings: &self.endings,
            input: &input,
            len: input.len() as i32,
            found: HashMap::new(),
        };
        search.stem(0, 0, 0, 0.0, 0);
        self.format_and_filter(morph, word, search.sorted())
    }

    fn format_and_filter(
        &self,
        morph: &MorphSupport,
        word: &str,
        raw: Vec<ScoredCandidate>,
    ) -> Vec<ScoredCandidate> {
        let case = match guess_case(&word.chars().collect::<Vec<_>>()) {
            Case::Mixed | Case::Lower => Case::Default,
            case => case,
        };
        let apostrophe = apostrophe_of(word);
        let mut valid: Vec<ScoredCandidate> = Vec::new();
        let mut places: HashMap<String, usize> = HashMap::new();
        let mut best_valid_score = f32::INFINITY;
        for rc in raw.iter().take(120) {
            let rc_score = rc.raw_rank_score();
            if valid.len() >= 18 && rc_score > 0.85 && rc_score > best_valid_score + 0.50 {
                break;
            }
            for analysis in morph.strict.analyze(&rc.surface).iter() {
                if morph.is_vulgar_analysis(analysis) {
                    continue;
                }
                let formatted = self.formatter.surface_in_case(analysis, case, apostrophe);
                if formatted.is_empty() {
                    continue;
                }
                if rc_score < best_valid_score {
                    best_valid_score = rc_score;
                }
                let candidate = ScoredCandidate {
                    surface: formatted,
                    edit_cost: rc.edit_cost,
                    diacritic_diffs: rc.diacritic_diffs,
                };
                match places.get(&candidate.surface) {
                    Some(&i) => {
                        if rc.total_distance_cost() < valid[i].total_distance_cost() {
                            valid[i] = candidate;
                        }
                    }
                    None => {
                        places.insert(candidate.surface.clone(), valid.len());
                        valid.push(candidate);
                    }
                }
            }
        }
        valid
    }
}

/// The flags of a stem node from the phonetic attributes of its stem.
fn stem_flags(attrs: u64) -> u8 {
    let has = |a: u64| attrs & a != 0;
    let mut flags = FLAG_HAS_STEM;
    if !has(CANNOT_TERMINATE) {
        flags |= FLAG_CAN_TERMINATE;
    }
    if !has(EXPECTS_CONSONANT) && !has(LAST_LETTER_VOWEL) {
        flags |= FLAG_ALLOWS_VOWEL_ENDING;
    }
    if !has(EXPECTS_VOWEL) {
        flags |= FLAG_ALLOWS_CONSONANT_ENDING;
    }
    if has(LAST_VOWEL_FRONTAL) || has(HAS_NO_VOWEL) {
        flags |= FLAG_FRONT_HARMONY;
    }
    if has(LAST_VOWEL_BACK) || has(HAS_NO_VOWEL) {
        flags |= FLAG_BACK_HARMONY;
    }
    if !has(LAST_LETTER_VOICELESS) {
        flags |= FLAG_ALLOWS_VOICED_D;
    }
    flags
}

/// The bounded search of one input word through the stem and ending tries.
struct Search<'a> {
    stems: &'a FlatTrie,
    endings: &'a FlatTrie,
    input: &'a [char],
    len: i32,
    /// The best edit cost and diacritic count of each word found.
    found: HashMap<String, (f32, i32)>,
}

impl Search<'_> {
    fn record(&mut self, word: String, edit_cost: f32, diacritic_diffs: i32) {
        let better = self.found.get(&word).is_none_or(|&(c, d)| {
            raw_rank_score(edit_cost, diacritic_diffs) < raw_rank_score(c, d)
        });
        if better {
            self.found.insert(word, (edit_cost, diacritic_diffs));
        }
    }

    /// The words found, by rank score and then by word.
    fn sorted(self) -> Vec<ScoredCandidate> {
        let mut list: Vec<ScoredCandidate> = self
            .found
            .into_iter()
            .map(|(surface, (edit_cost, diacritic_diffs))| ScoredCandidate {
                surface,
                edit_cost,
                diacritic_diffs,
            })
            .collect();
        list.sort_by(|a, b| {
            a.raw_rank_score()
                .total_cmp(&b.raw_rank_score())
                .then_with(|| a.surface.cmp(&b.surface))
        });
        list
    }

    fn at(&self, pos: i32) -> char {
        self.input[pos as usize]
    }

    fn stem(&mut self, node: usize, pos: i32, edits: i32, cost: f32, diacritic_diffs: i32) {
        let stems = self.stems;
        if stems.out_of_bounds(node, self.len - pos, 1 - edits) {
            return;
        }
        let f = stems.flags[node];
        let term = stems.terminal_id[node];
        if pos == self.len && f & FLAG_CAN_TERMINATE != 0 {
            if let Some(stem) = stems.terminal(node) {
                self.record(stem.to_owned(), cost, diacritic_diffs);
            }
        }
        if f & FLAG_HAS_STEM != 0 && term >= 0 {
            self.ending(f, term, 0, pos, edits, cost, diacritic_diffs);
        }

        if edits >= 1 {
            if pos < self.len {
                let ch = self.at(pos);
                let (matches, n) = match_or_self(ch);
                for &mc in &matches[..n] {
                    if let Some(child) = stems.find_child(node, mc) {
                        let d = diacritic_diffs + i32::from(mc != ch);
                        self.stem(child, pos + 1, 1, cost, d);
                    }
                }
            }
            return;
        }

        let edges = stems.edges(node);
        if pos < self.len {
            let ch = self.at(pos);
            for e in edges.clone() {
                let ec = stems.edge_chars[e];
                let child = stems.edge_targets[e] as usize;
                if ec == ch {
                    self.stem(child, pos + 1, 0, cost, diacritic_diffs);
                } else if is_diacritic_match(ch, ec) {
                    self.stem(child, pos + 1, 0, cost, diacritic_diffs + 1);
                } else {
                    self.stem(
                        child,
                        pos + 1,
                        1,
                        cost + substitution_cost(ch, ec),
                        diacritic_diffs,
                    );
                }
            }
            let deletion = deletion_from_input_cost(self.input, pos as usize);
            self.stem(node, pos + 1, 1, cost + deletion, diacritic_diffs);
            if self.len > 2 && pos + 1 < self.len && ch != self.at(pos + 1) {
                self.transposition_in_stem(node, ch, self.at(pos + 1), pos, cost, diacritic_diffs);
            }
        }

        for e in edges {
            let omitted = omitted_char_cost(stems.edge_chars[e]);
            self.stem(
                stems.edge_targets[e] as usize,
                pos,
                1,
                cost + omitted,
                diacritic_diffs,
            );
        }
    }

    fn transposition_in_stem(
        &mut self,
        node: usize,
        c0: char,
        c1: char,
        pos: i32,
        cost: f32,
        diacritic_diffs: i32,
    ) {
        let stems = self.stems;
        let (a1, n1) = match_or_self(c1);
        let (a0, n0) = match_or_self(c0);
        for &x1 in &a1[..n1] {
            let d1 = i32::from(x1 != c1);
            let Some(mid) = stems.find_child(node, x1) else {
                continue;
            };
            for &x0 in &a0[..n0] {
                let d0 = i32::from(x0 != c0);
                if let Some(dst) = stems.find_child(mid, x0) {
                    self.stem(dst, pos + 2, 1, cost + 0.70, diacritic_diffs + d1 + d0);
                }
                let mf = stems.flags[mid];
                let mid_term = stems.terminal_id[mid];
                if mf & FLAG_HAS_STEM != 0 && mid_term >= 0 {
                    self.step_ending_exact(
                        mf,
                        mid_term,
                        0,
                        x0,
                        d1 + d0,
                        pos + 2,
                        1,
                        cost + 0.70,
                        diacritic_diffs,
                    );
                }
            }
        }
    }

    /// Reads `ec` in the ending trie from `ending_node`, if the stem allows it there.
    #[allow(clippy::too_many_arguments)]
    fn step_ending_exact(
        &mut self,
        stem_flags: u8,
        stem_term: i32,
        ending_node: usize,
        ec: char,
        extra_diacritic: i32,
        next_pos: i32,
        edits: i32,
        cost: f32,
        diacritic_diffs: i32,
    ) {
        if ending_node == 0 && !is_first_ending_char_compatible(ec, stem_flags) {
            return;
        }
        if let Some(child) = self.endings.find_child(ending_node, ec) {
            self.ending(
                stem_flags,
                stem_term,
                child,
                next_pos,
                edits,
                cost,
                diacritic_diffs + extra_diacritic,
            );
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn ending(
        &mut self,
        stem_flags: u8,
        stem_term: i32,
        node: usize,
        pos: i32,
        edits: i32,
        cost: f32,
        diacritic_diffs: i32,
    ) {
        if node == 0 && stem_flags & (FLAG_ALLOWS_VOWEL_ENDING | FLAG_ALLOWS_CONSONANT_ENDING) == 0
        {
            return;
        }
        let endings = self.endings;
        if endings.out_of_bounds(node, self.len - pos, 1 - edits) {
            return;
        }
        if pos == self.len {
            if let Some(ending) = endings.terminal(node) {
                if is_ending_harmonious_with_stem(stem_flags, ending) {
                    let word = format!("{}{ending}", self.stems.terminals[stem_term as usize]);
                    self.record(word, cost, diacritic_diffs);
                }
            }
        }

        if edits >= 1 {
            if pos < self.len {
                let ch = self.at(pos);
                let (matches, n) = match_or_self(ch);
                for &mc in &matches[..n] {
                    self.step_ending_exact(
                        stem_flags,
                        stem_term,
                        node,
                        mc,
                        i32::from(mc != ch),
                        pos + 1,
                        1,
                        cost,
                        diacritic_diffs,
                    );
                }
            }
            return;
        }

        let edges = endings.edges(node);
        if pos < self.len {
            let ch = self.at(pos);
            for e in edges.clone() {
                let ec = endings.edge_chars[e];
                if node == 0 && !is_first_ending_char_compatible(ec, stem_flags) {
                    continue;
                }
                let child = endings.edge_targets[e] as usize;
                if ec == ch {
                    self.ending(
                        stem_flags,
                        stem_term,
                        child,
                        pos + 1,
                        0,
                        cost,
                        diacritic_diffs,
                    );
                } else if is_diacritic_match(ch, ec) {
                    self.ending(
                        stem_flags,
                        stem_term,
                        child,
                        pos + 1,
                        0,
                        cost,
                        diacritic_diffs + 1,
                    );
                } else {
                    let c = cost + substitution_cost(ch, ec);
                    self.ending(stem_flags, stem_term, child, pos + 1, 1, c, diacritic_diffs);
                }
            }
            if node != 0 {
                let c = cost + deletion_from_input_cost(self.input, pos as usize);
                self.ending(stem_flags, stem_term, node, pos + 1, 1, c, diacritic_diffs);
            }
            if self.len > 2 && pos + 1 < self.len && ch != self.at(pos + 1) {
                self.transposition_in_ending(
                    node,
                    stem_flags,
                    stem_term,
                    ch,
                    self.at(pos + 1),
                    pos,
                    cost,
                    diacritic_diffs,
                );
            }
        }

        for e in edges {
            let ec = endings.edge_chars[e];
            if node == 0 && !is_first_ending_char_compatible(ec, stem_flags) {
                continue;
            }
            let child = endings.edge_targets[e] as usize;
            let c = cost + omitted_char_cost(ec);
            self.ending(stem_flags, stem_term, child, pos, 1, c, diacritic_diffs);
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn transposition_in_ending(
        &mut self,
        node: usize,
        stem_flags: u8,
        stem_term: i32,
        c0: char,
        c1: char,
        pos: i32,
        cost: f32,
        diacritic_diffs: i32,
    ) {
        let endings = self.endings;
        let (a1, n1) = match_or_self(c1);
        let (a0, n0) = match_or_self(c0);
        for &x1 in &a1[..n1] {
            if node == 0 && !is_first_ending_char_compatible(x1, stem_flags) {
                continue;
            }
            let d1 = i32::from(x1 != c1);
            let Some(mid) = endings.find_child(node, x1) else {
                continue;
            };
            for &x0 in &a0[..n0] {
                let d0 = i32::from(x0 != c0);
                if let Some(dst) = endings.find_child(mid, x0) {
                    let d = diacritic_diffs + d1 + d0;
                    self.ending(stem_flags, stem_term, dst, pos + 2, 1, cost + 0.70, d);
                }
            }
        }
    }
}

/// Whether an ending can start with `ec` after a stem with these flags.
fn is_first_ending_char_compatible(ec: char, stem_flags: u8) -> bool {
    if is_vowel(ec) {
        if stem_flags & FLAG_ALLOWS_VOWEL_ENDING == 0 {
            return false;
        }
        if is_front_vowel(ec) {
            return stem_flags & FLAG_FRONT_HARMONY != 0;
        }
        if is_back_vowel(ec) {
            return stem_flags & FLAG_BACK_HARMONY != 0;
        }
        return true;
    }
    stem_flags & FLAG_ALLOWS_CONSONANT_ENDING != 0
        && (ec != 'd' || stem_flags & FLAG_ALLOWS_VOICED_D != 0)
}

/// Whether the first vowel of an ending suits the stem's last vowel.
fn is_ending_harmonious_with_stem(stem_flags: u8, ending: &str) -> bool {
    if INVARIANT_HARMONY_PREFIXES
        .iter()
        .any(|p| ending.starts_with(p))
    {
        return true;
    }
    match ending.chars().find(|&c| is_vowel(c)) {
        Some(c) if is_front_vowel(c) => stem_flags & FLAG_FRONT_HARMONY != 0,
        Some(c) if is_back_vowel(c) => stem_flags & FLAG_BACK_HARMONY != 0,
        _ => true,
    }
}

fn is_back_vowel(c: char) -> bool {
    matches!(c, 'a' | 'ı' | 'o' | 'u' | 'â' | 'û')
}

/// The letters an input letter matches without an edit: itself, and the letters
/// that differ from it only by their marks.
fn diacritic_matches(c: char) -> Option<&'static [char]> {
    Some(match c {
        'a' => &['a', 'â'],
        'c' => &['c', 'ç'],
        'g' => &['g', 'ğ'],
        'ı' => &['ı', 'i'],
        'i' => &['i', 'ı', 'î'],
        'o' => &['o', 'ö'],
        's' => &['s', 'ş'],
        'u' => &['u', 'ü', 'û'],
        'A' => &['A', 'Â'],
        'C' => &['C', 'Ç'],
        'G' => &['G', 'Ğ'],
        'I' => &['I', 'İ'],
        'İ' => &['İ', 'I', 'Î'],
        'O' => &['O', 'Ö'],
        'S' => &['S', 'Ş'],
        'U' => &['U', 'Ü', 'Û'],
        _ => return None,
    })
}

fn match_or_self(c: char) -> ([char; 3], usize) {
    let mut out = [c; 3];
    match diacritic_matches(c) {
        Some(m) => {
            out[..m.len()].copy_from_slice(m);
            (out, m.len())
        }
        None => (out, 1),
    }
}

fn is_diacritic_match(input: char, edge: char) -> bool {
    diacritic_matches(input).is_some_and(|m| m.contains(&edge))
}

fn substitution_cost(input: char, target: char) -> f32 {
    let near = NEAR_OR_PHONETIC.iter().any(|&(c, neighbors)| {
        (c == input && neighbors.contains(target)) || (c == target && neighbors.contains(input))
    });
    if near { 0.55 } else { 1.0 }
}

fn omitted_char_cost(omitted: char) -> f32 {
    if is_vowel(omitted) || matches!(omitted, 'ğ' | 'y' | 'h') {
        0.75
    } else {
        1.0
    }
}

/// Dropping a doubled input letter costs less.
fn deletion_from_input_cost(input: &[char], pos: usize) -> f32 {
    let c = input[pos];
    if (pos > 0 && input[pos - 1] == c) || input.get(pos + 1) == Some(&c) {
        0.65
    } else {
        1.0
    }
}

fn strip_standard_apostrophes(s: &str) -> String {
    s.chars().filter(|&c| c != '\'' && c != '’').collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn near_letters_cost_less_both_ways() {
        assert_eq!(substitution_cost('a', 's'), 0.55);
        assert_eq!(substitution_cost('s', 'a'), 0.55);
        assert_eq!(substitution_cost('a', 'k'), 1.0);
    }

    #[test]
    fn harmony_of_ending_follows_its_first_vowel() {
        let front = FLAG_FRONT_HARMONY;
        assert!(is_ending_harmonious_with_stem(front, "de"));
        assert!(!is_ending_harmonious_with_stem(front, "da"));
        assert!(is_ending_harmonious_with_stem(front, "yor"));
        assert!(is_ending_harmonious_with_stem(front, "n"));
    }

    #[test]
    fn normalize_lowercases_and_marks_other_characters() {
        assert_eq!(
            normalize("İSTANBUL1").iter().collect::<String>(),
            "istanbul?"
        );
        assert_eq!(
            normalize(&strip_standard_apostrophes("Ali’ye"))
                .iter()
                .collect::<String>(),
            "aliye"
        );
    }
}
