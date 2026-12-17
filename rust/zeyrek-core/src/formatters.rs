//! Formats that write a word analysis as a string.
//!
//! [`Formatter`] is a format with its options, and [`Formatter::format`] returns the
//! string it writes for a [`WordAnalysis`]. [`Formatter::named`] returns the formatter
//! for a name such as `UD` or `oflazer`. [`Style`] is the grammar tradition of the
//! readable format.
//!
//! Each format writes the same strings as its formatter in `zeyrek/formatters.py`,
//! which the formatter parity tests check.

use std::collections::{BTreeSet, HashMap, HashSet};

use crate::graph::formal_morpheme;
use crate::phonetics::{is_back, is_vowel};
use crate::terms::{
    self, COPULA, COPULA_AFTER_NOUN, COPULA_AFTER_TENSE, NUMBER_TERMS, PROPER_NOUN, TERMS, Term,
};
use crate::turkish::lower;
use crate::words::{Morpheme, WordAnalysis};
use crate::{Item, POS_MORPHEMES};

const CASES: [&str; 8] = ["Nom", "Dat", "Acc", "Abl", "Loc", "Ins", "Gen", "Equ"];
const AGREEMENT: [&str; 6] = ["A1sg", "A2sg", "A3sg", "A1pl", "A2pl", "A3pl"];
const NOMINAL_POS: [&str; 5] = ["Noun", "Pron", "Adj", "Num", "Det"];
const TENSES: [&str; 12] = [
    "Pres", "Past", "Narr", "Cond", "Prog1", "Prog2", "Aor", "Fut", "Imp", "Opt", "Desr", "Neces",
];
const COPULA_MARKERS: [&str; 4] = ["Past", "Narr", "Cond", "Cop"];
/// The morphemes after which Russian Turkology calls the person suffix a personal
/// affix. After other tenses and after nouns, it calls it a predicative affix.
const PERSONAL_AFFIX_AFTER: [&str; 5] = ["Past", "Cond", "Desr", "Imp", "Opt"];

/// The grammar tradition of the readable formatter.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Style {
    Leipzig,
    Turkish,
    Russian,
}

/// A format for analyses, with its options.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Formatter {
    /// The dictionary item, then the morphemes, as in
    /// `[kitap:Noun] kitap:Noun+lar:A3pl+ım:P1sg+dan:Abl`. Python: `DefaultFormatter`.
    Default { add_surface: bool },
    /// The morphemes as `Default` writes them, without the dictionary item. Python:
    /// `MorphemesFormatter`.
    Morphemes { add_surface: bool },
    /// Oflazer's notation, as in `kitap+Noun+A3sg^DB+Adj+Without`. Python:
    /// `OflazerFormatter`.
    Oflazer { use_root: bool },
    /// The morphemes with ` + ` between them, as in `kitab:Noun + A3sg + a:Dat`.
    /// Python: `SequenceFormatter`.
    Sequence {
        add_surface: bool,
        add_morphemes: bool,
    },
    /// The stem and the letters after it, as in `kitab-ımdaki`. Python:
    /// `StemEndingFormatter`.
    StemEnding,
    /// The Universal Dependencies features. Python: `UDFormatter`.
    Ud { add_surface: bool },
    /// The suffixes named in the terms of a grammar tradition. Python:
    /// `ReadableFormatter`.
    Readable(Style),
    /// The LEMMA, UPOS, XPOS and FEATS columns of CoNLL-U, as in
    /// `kitap\tNOUN\t_\tCase=Abl|Number=Plur|Number[psor]=Plur|Person=3|Person[psor]=1`.
    /// Python: `ConlluFormatter`.
    Conllu(Dialect),
    /// The tags of Apertium's Turkic analyzers, as in `kitap<n><pl><px1pl><abl>`.
    /// Python: `ApertiumFormatter`.
    Apertium,
    /// The UniMorph features, as in `N;ABL;PL;PSS1P`, after the lemma and the word
    /// with `add_lemma_and_surface`. Python: `UniMorphFormatter`.
    UniMorph { add_lemma_and_surface: bool },
    /// Oflazer's notation as his analyzer and the treebanks write it, as in
    /// `kitap+Noun+A3pl+P1pl+Abl`. Python: `StrictOflazerFormatter`.
    StrictOflazer(OflazerDialect),
    /// The lemma and the letters of each suffix, as in `kitap ımız dan`, with ` + `
    /// between them with `plus`. Python: `SegmentedFormatter`.
    Segmented { plus: bool },
}

/// The tagset that the strict Oflazer formatter writes.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum OflazerDialect {
    /// The METU-Sabancı treebank.
    MetuSabanci,
    /// Oflazer's analyzer of 1994.
    Oflazer94,
    /// Haşim Sak's analyzer.
    Sak2008,
    /// Starlang and KeNet, with the tags in capital letters.
    Starlang,
}

/// The Turkish UD treebank whose annotation the CoNLL-U formatter follows.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Dialect {
    /// UD Turkish BOUN and the UD Turkic harmonization.
    Boun,
    /// UD Turkish IMST.
    Imst,
}

impl Formatter {
    /// Returns the formatter with this name, such as `UD` or `oflazer`, or `None` for
    /// an unknown name. The names are the keys of Python's `MorphAnalyzer.formatters`
    /// and `default`.
    pub fn named(name: &str) -> Option<Formatter> {
        Some(match name {
            "default" => Formatter::Default { add_surface: true },
            "UD" => Formatter::Ud { add_surface: true },
            "lexical" => Formatter::Default { add_surface: false },
            "morphemes" => Formatter::Morphemes { add_surface: false },
            "oflazer" => Formatter::Oflazer { use_root: false },
            "sequence" => Formatter::Sequence {
                add_surface: true,
                add_morphemes: true,
            },
            "lexical_sequence" => Formatter::Sequence {
                add_surface: false,
                add_morphemes: true,
            },
            "surface_sequence" => Formatter::Sequence {
                add_surface: true,
                add_morphemes: false,
            },
            "stem_ending" => Formatter::StemEnding,
            "leipzig" => Formatter::Readable(Style::Leipzig),
            "turkish" => Formatter::Readable(Style::Turkish),
            "russian" => Formatter::Readable(Style::Russian),
            "conllu" => Formatter::Conllu(Dialect::Boun),
            "apertium" => Formatter::Apertium,
            "unimorph" => Formatter::UniMorph {
                add_lemma_and_surface: true,
            },
            "oflazer_strict" => Formatter::StrictOflazer(OflazerDialect::MetuSabanci),
            "canonical_surface_sequence" => Formatter::Segmented { plus: false },
            _ => return None,
        })
    }

    /// Writes an analysis as a string.
    pub fn format(&self, analysis: &WordAnalysis) -> String {
        match *self {
            Formatter::Default { add_surface } => default(analysis, add_surface),
            Formatter::Morphemes { add_surface } => {
                morphemes(&analysis.stem, &analysis.morphemes, add_surface)
            }
            Formatter::Oflazer { use_root } => oflazer(analysis, use_root),
            Formatter::Sequence {
                add_surface,
                add_morphemes,
            } => sequence(analysis, add_surface, add_morphemes),
            Formatter::StemEnding => format!("{}-{}", analysis.stem, analysis.suffix),
            Formatter::Ud { add_surface } => ud(analysis, add_surface),
            Formatter::Readable(style) => readable(analysis, style),
            Formatter::Conllu(dialect) => conllu(&formal_analysis(analysis), dialect),
            Formatter::Apertium => apertium(&formal_analysis(analysis)),
            Formatter::UniMorph {
                add_lemma_and_surface,
            } => unimorph(&formal_analysis(analysis), add_lemma_and_surface),
            Formatter::StrictOflazer(dialect) => {
                StrictOflazer(dialect).format(&formal_analysis(analysis))
            }
            Formatter::Segmented { plus } => segmented(analysis, plus),
        }
    }
}

/// The analysis with each informal morpheme, as in "geliyom", replaced by the formal
/// morpheme it stands for, so that it gets that morpheme's features. Python: `formal`.
fn formal_analysis(analysis: &WordAnalysis) -> WordAnalysis {
    WordAnalysis {
        morphemes: formal(&analysis.morphemes),
        ..analysis.clone()
    }
}

/// The morphemes with the formal morpheme in place of each informal one.
fn formal(morphemes: &[Morpheme]) -> Vec<Morpheme> {
    morphemes
        .iter()
        .map(|morpheme| match formal_morpheme(&morpheme.id) {
            Some(formal) => Morpheme {
                id: formal.to_owned(),
                ..morpheme.clone()
            },
            None => morpheme.clone(),
        })
        .collect()
}

/// The secondary part of speech, or "None" when the item has none.
fn value(secondary_pos: &str) -> &str {
    if secondary_pos.is_empty() {
        "None"
    } else {
        secondary_pos
    }
}

fn default(analysis: &WordAnalysis, add_surface: bool) -> String {
    let item = &analysis.item;
    let secondary = if item.secondary_pos.is_empty() {
        String::new()
    } else {
        format!(",{}", item.secondary_pos)
    };
    format!(
        "[{}:{}{secondary}] {}",
        item.lemma,
        item.primary_pos,
        morphemes(&analysis.stem, &analysis.morphemes, add_surface)
    )
}

/// Writes the morpheme ids with `+` between inflectional morphemes, `|` before a
/// derivational one and `→` after it. With `add_surface`, the stem and the letters of
/// each morpheme come before its id, with a colon. Python:
/// `MorphemesFormatter.format_morphemes`.
fn morphemes(stem: &str, morphemes: &[Morpheme], add_surface: bool) -> String {
    let mut result = String::new();
    if add_surface {
        result.push_str(stem);
        result.push(':');
    }
    result.push_str(&morphemes[0].id);
    if morphemes.len() > 1 && !morphemes[1].derivational {
        result.push('+');
    }
    for (i, morpheme) in morphemes.iter().enumerate().skip(1) {
        if morpheme.derivational {
            result.push('|');
        }
        if add_surface && !morpheme.surface.is_empty() {
            result.push_str(&morpheme.surface);
            result.push(':');
        }
        result.push_str(&morpheme.id);
        if morpheme.derivational {
            result.push('→');
        } else if i + 1 < morphemes.len() && !morphemes[i + 1].derivational {
            result.push('+');
        }
    }
    result
}

fn oflazer(analysis: &WordAnalysis, use_root: bool) -> String {
    let item = &analysis.item;
    let morphemes = &analysis.morphemes;
    let stem = if use_root { &item.root } else { &analysis.stem };
    let pos = if item.primary_pos == "Adv" {
        "Adverb"
    } else {
        &item.primary_pos
    };
    let mut result = format!("{stem}+{pos}");
    if !matches!(item.secondary_pos.as_str(), "" | "Unk") {
        result.push('+');
        result.push_str(&item.secondary_pos);
    }
    if morphemes.len() > 1 && !morphemes[1].derivational {
        result.push('+');
    }
    let mut i = 1;
    while i < morphemes.len() {
        let morpheme = &morphemes[i];
        if morpheme.derivational {
            result.push_str("^DB+");
            if i + 1 < morphemes.len() {
                result.push_str(&morphemes[i + 1].id);
                result.push('+');
                i += 1;
            }
        }
        result.push_str(&morpheme.id);
        if i + 1 < morphemes.len() && !morphemes[i + 1].derivational {
            result.push('+');
        }
        i += 1;
    }
    result
}

fn sequence(analysis: &WordAnalysis, add_surface: bool, add_morphemes: bool) -> String {
    let morphemes = &analysis.morphemes;
    if !add_morphemes {
        return morphemes
            .iter()
            .filter(|m| !m.surface.is_empty())
            .map(|m| m.surface.as_str())
            .collect::<Vec<_>>()
            .join(" ");
    }
    if !add_surface {
        return morphemes
            .iter()
            .map(|m| m.id.as_str())
            .collect::<Vec<_>>()
            .join(" + ");
    }
    morphemes
        .iter()
        .map(|m| {
            if m.surface.is_empty() {
                m.id.clone()
            } else {
                format!("{}:{}", m.surface, m.id)
            }
        })
        .collect::<Vec<_>>()
        .join(" + ")
}

// ------------------------------------------------------------------ UD features

fn possessive(id: &str) -> Option<(&'static str, &'static str)> {
    Some(match id {
        "P1sg" => ("|Number[psor]=Sing", "|Person[psor]=1"),
        "P1pl" => ("|Number[psor]=Plur", "|Person[psor]=1"),
        "P2sg" => ("|Number[psor]=Sing", "|Person[psor]=2"),
        "P2pl" => ("|Number[psor]=Plur", "|Person[psor]=2"),
        "P3sg" => ("|Number[psor]=Sing", "|Person[psor]=3"),
        "P3pl" => ("|Number[psor]=Plur", "|Person[psor]=3"),
        _ => return None,
    })
}

fn agreement(id: &str) -> Option<(&'static str, &'static str)> {
    Some(match id {
        "A1sg" => ("Sing", "1"),
        "A1pl" => ("Plur", "1"),
        "A2sg" => ("Sing", "2"),
        "A2pl" => ("Plur", "2"),
        "A3sg" => ("Sing", "3"),
        "A3pl" => ("Plur", "3"),
        _ => return None,
    })
}

/// Whether a morpheme starts a new word. Every derivational morpheme does, except the
/// zero derivation `Zero`.
fn is_new_word(morpheme: &Morpheme) -> bool {
    morpheme.derivational && morpheme.id != "Zero"
}

fn ud(analysis: &WordAnalysis, add_surface: bool) -> String {
    let analysis = formal_analysis(analysis);
    match analysis.item.primary_pos.as_str() {
        "Noun" | "Adj" => match analysis.pos.as_str() {
            "Verb" => ud_verb(&analysis),
            "Noun" => ud_noun(&analysis),
            _ => "_".to_owned(),
        },
        "Verb" => ud_verb(&analysis),
        "Pron" => ud_pron(&analysis),
        "Num" => format!("NumType={}", value(&analysis.item.secondary_pos)),
        _ => default(&analysis, add_surface),
    }
}

fn ud_noun(analysis: &WordAnalysis) -> String {
    let (mut case, mut number, mut person) = ("", "", "");
    let (mut number_psor, mut person_psor) = ("", "");
    for morpheme in &analysis.morphemes {
        let id = morpheme.id.as_str();
        if is_new_word(morpheme) {
            (case, number, person, number_psor, person_psor) = ("", "", "", "", "");
        }
        if CASES.contains(&id) {
            case = id;
        }
        if let Some(value) = possessive(id) {
            (number_psor, person_psor) = value;
        }
        if let Some(value) = agreement(id) {
            (number, person) = value;
        }
    }
    if case.is_empty() {
        case = "Nom";
    }
    let abbreviation = if analysis.item.secondary_pos == "Abbrv" {
        "Abbr=Yes|"
    } else {
        ""
    };
    format!("{abbreviation}Case={case}|Number={number}{number_psor}|Person={person}{person_psor}")
}

fn ud_pron(analysis: &WordAnalysis) -> String {
    let pron_type = value(&analysis.item.secondary_pos);
    let pron_type_feature = match pron_type {
        "Demons" => "|PronType=Dem".to_owned(),
        "Pers" => "|PronType=Prs".to_owned(),
        "Ques" => String::new(),
        "Reflex" => "|Reflex=Yes".to_owned(),
        _ => format!("|PronType={pron_type}"),
    };
    let (mut person, mut number, mut case) = ("", "", "");
    let (mut number_psor, mut person_psor) = ("", "");
    for morpheme in &analysis.morphemes {
        let id = morpheme.id.as_str();
        if let Some(value) = agreement(id) {
            (number, person) = value;
        }
        if matches!(pron_type, "Reflex" | "Quant") {
            if let Some(value) = possessive(id) {
                (number_psor, person_psor) = value;
            }
        }
        if CASES.contains(&id) {
            case = id;
        }
    }
    if case.is_empty() {
        case = "Nom";
    }
    format!(
        "Case={case}|Number={number}{number_psor}|Person={person}{person_psor}{pron_type_feature}"
    )
}

fn ud_verb(analysis: &WordAnalysis) -> String {
    let (mut aspect, mut mood, mut number, mut person) = ("", "", "", "");
    let (mut polarity, mut tense, mut verb_form) = ("", String::new(), "");
    let mut case = String::new();
    let (mut number_psor, mut person_psor) = ("", "");
    let (mut evident, mut voice, mut register) = ("", "", "");
    let mut last_part = String::new();
    let ids: Vec<&str> = analysis.morphemes.iter().map(|m| m.id.as_str()).collect();
    let count = analysis.morphemes.len();
    for (k, morpheme) in analysis.morphemes.iter().enumerate() {
        let id = morpheme.id.as_str();
        if is_new_word(morpheme) {
            case.clear();
        }
        if CASES.contains(&id) {
            case = format!("|Case={id}");
        }
        if let Some(value) = agreement(id) {
            if k == count - 1 {
                (number, person) = value;
            }
        }
        if let Some(value) = possessive(id) {
            (number_psor, person_psor) = value;
        }
        if id == "Prog1" {
            register = "|Polite=Infm";
        } else if id == "Prog2" {
            register = "|Polite=Form";
        }
        if matches!(id, "Past" | "Pres" | "Fut") {
            if tense == "Past" && id == "Past" {
                tense = "Pqp".to_owned();
            } else if tense.is_empty() {
                tense = id.to_owned();
            }
        }
        if id == "PastPart" {
            tense = "Past".to_owned();
        } else if id == "FutPart" {
            tense = "Fut".to_owned();
            verb_form = "Part";
        }
        if id == "Aor" {
            aspect = "Hab";
        } else if id == "AorPart" {
            aspect = "Hab";
            verb_form = "Part";
        } else if id == "NarrPart" {
            tense = "Past".to_owned();
            verb_form = "Part";
            evident = "|Evident=Nfh";
        }
        if id == "Caus" {
            voice = "|Voice=Cau";
        } else if id == "Narr" {
            if !ids.contains(&"Past") {
                evident = "|Evident=Nfh";
            }
            // After a tense, as in "okuyacakmış", Narr keeps that tense.
            if tense.is_empty() {
                tense = "Past".to_owned();
            }
        } else if id == "Pass" {
            voice = "|Voice=Pass";
        }
        if matches!(id, "PresPart" | "PastPart") {
            verb_form = "Part";
        }
        if id == "Noun" && verb_form.is_empty() && k > 0 {
            verb_form = "Vnoun";
        }
        if id == "Opt" {
            mood = "Opt";
        } else if matches!(id, "Desr" | "Cond") {
            mood = "Cnd";
        } else if matches!(id, "Unable" | "Able") {
            mood = "Pot";
        } else if id == "Imp" {
            mood = "Imp";
        }
        if matches!(id, "Neg" | "Unable") {
            polarity = "Neg";
        }
        if matches!(id, "Prog1" | "Prog2") {
            aspect = "Prog";
        }
        if id == "Adv" {
            verb_form = "Conv";
        }
    }
    if polarity.is_empty() {
        polarity = "Pos";
    }
    if tense.is_empty() {
        tense = "Pres".to_owned();
    }
    if mood.is_empty() {
        mood = "Ind";
    }
    if aspect.is_empty() {
        aspect = "Perf";
    }
    if !verb_form.is_empty() {
        last_part = format!("|VerbForm={verb_form}");
        if verb_form == "Vnoun" && case.is_empty() {
            case = "|Case=Nom".to_owned();
        }
    }
    let number = if number.is_empty() {
        String::new()
    } else if verb_form.is_empty() {
        format!("|Number={number}")
    } else {
        String::new()
    };
    let person = if person.is_empty() {
        String::new()
    } else if verb_form.is_empty() {
        format!("|Person={person}")
    } else {
        String::new()
    };
    // A verbal noun takes its case from the morphemes after its `Noun` morpheme. The
    // root is skipped, since a noun root that becomes a verb, as in "evdeyim", is not
    // a verbal noun.
    if let Some(noun) = ids.iter().skip(1).position(|&id| id == "Noun") {
        for &id in &ids[noun + 1..] {
            if CASES.contains(&id) {
                case = format!("|Case={id}");
            }
            if case.is_empty() {
                case = "|Case=Nom".to_owned();
            }
        }
    }
    if ids.contains(&"Fut") && ids.contains(&"Past") {
        tense = "Fut,Past".to_owned();
    }
    format!(
        "Aspect={aspect}{evident}{case}|Mood={mood}{number_psor}{number}{person_psor}{person}\
         |Polarity={polarity}{register}|Tense={tense}{last_part}{voice}"
    )
}

// ------------------------------------------------------------------ readable

/// The kind of a [`Step`]. It's a suffix, a change to a new part of speech, or the
/// copula of a noun that becomes a verb. Python: `_Step.kind`.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Kind {
    Suffix,
    Pos,
    Copula,
}

/// A [`Term`] whose Russian name a step can change.
struct StepTerm {
    leipzig: &'static str,
    turkish: &'static str,
    russian: String,
}

impl From<Term> for StepTerm {
    fn from(term: Term) -> StepTerm {
        StepTerm {
            leipzig: term.leipzig,
            turkish: term.turkish,
            russian: term.russian.to_owned(),
        }
    }
}

impl StepTerm {
    fn of(&self, style: Style) -> &str {
        match style {
            Style::Leipzig => self.leipzig,
            Style::Turkish => self.turkish,
            Style::Russian => &self.russian,
        }
    }
}

struct Step {
    kind: Kind,
    id: String,
    surface: String,
    term: StepTerm,
    group: usize,
}

/// The term of a morpheme id, or "?" in each tradition for an id without one. Every
/// formal morpheme of the graphs has a term. Informal morphemes are replaced with
/// their formal ones before they get here.
fn term(id: &str) -> Term {
    terms::find(&TERMS, id).unwrap_or(Term {
        leipzig: "?",
        turkish: "?",
        russian: "?",
    })
}

/// The steps of the readable format for the morphemes after the first. A derivation
/// adds a suffix step, a part of speech step or a copula step. An agreement morpheme
/// or `Pres` without letters adds no step. Python: `ReadableFormatter._steps`.
fn steps(morphemes: &[Morpheme]) -> Vec<Step> {
    let mut steps = Vec::new();
    let mut pos = morphemes[0].id.clone();
    let mut group = 0;
    let mut noun_as_verb = false;
    let mut tense: Option<String> = None;
    let mut i = 1;
    while i < morphemes.len() {
        let morpheme = &morphemes[i];
        let id = morpheme.id.as_str();
        let step = |kind, id: &str, surface: &str, term: StepTerm, group| Step {
            kind,
            id: id.to_owned(),
            surface: surface.to_owned(),
            term,
            group,
        };
        if morpheme.derivational {
            let mut new_pos = pos.clone();
            if i + 1 < morphemes.len() && POS_MORPHEMES.contains(&morphemes[i + 1].id.as_str()) {
                new_pos = morphemes[i + 1].id.clone();
                i += 1;
            }
            group += 1;
            if id == "Zero" && new_pos == "Verb" && pos != "Verb" {
                steps.push(step(Kind::Copula, id, "", COPULA.into(), group));
                noun_as_verb = true;
            } else {
                if id != "Zero" {
                    steps.push(step(
                        Kind::Suffix,
                        id,
                        &morpheme.surface,
                        term(id).into(),
                        group,
                    ));
                }
                if new_pos != pos {
                    steps.push(step(Kind::Pos, &new_pos, "", term(&new_pos).into(), group));
                }
                noun_as_verb = false;
            }
            pos = new_pos;
            tense = None;
        } else if morpheme.surface.is_empty() && (AGREEMENT.contains(&id) || id == "Pres") {
        } else {
            let mut step_term: StepTerm = term(id).into();
            if AGREEMENT.contains(&id) {
                if NOMINAL_POS.contains(&pos.as_str()) {
                    step_term = NUMBER_TERMS.into();
                } else if tense
                    .as_deref()
                    .is_some_and(|tense| PERSONAL_AFFIX_AFTER.contains(&tense))
                {
                    step_term.russian = step_term
                        .russian
                        .replace("аффикс сказуемости", "личный аффикс");
                }
            } else if let Some(after_tense) = terms::find(&COPULA_AFTER_TENSE, id) {
                if tense.is_some() {
                    step_term = after_tense.into();
                } else if noun_as_verb {
                    step_term = terms::find(&COPULA_AFTER_NOUN, id)
                        .expect("the same ids")
                        .into();
                }
            }
            steps.push(step(Kind::Suffix, id, &morpheme.surface, step_term, group));
        }
        if TENSES.contains(&id) {
            tense = Some(id.to_owned());
        }
        i += 1;
    }
    steps
}

fn readable(analysis: &WordAnalysis, style: Style) -> String {
    // An informal morpheme, such as the one in "geliyom", gets the term of the formal
    // morpheme it stands for.
    let morphemes = formal(&analysis.morphemes);
    let steps = steps(&morphemes);
    let item = &analysis.item;
    if style == Style::Leipzig {
        let gloss = match item.primary_pos.as_str() {
            "Ques" => term("Ques").leipzig,
            "Verb" => &item.root,
            _ => &item.lemma,
        };
        let mut segments = vec![morphemes[0].surface.clone()];
        let mut glosses = vec![gloss.to_owned()];
        for step in steps.iter().filter(|step| step.kind == Kind::Suffix) {
            if step.surface.is_empty() {
                // A morpheme without letters joins the gloss before it: "gel.IMP".
                let last = glosses.last_mut().expect("a gloss");
                last.push('.');
                last.push_str(step.term.leipzig);
            } else {
                segments.push(step.surface.clone());
                glosses.push(step.term.leipzig.to_owned());
            }
        }
        return format!("{}\n{}", segments.join("-"), glosses.join("-"));
    }
    let stem = &morphemes[0].surface;
    let mut pos_term: StepTerm = term(&morphemes[0].id).into();
    if item.secondary_pos == "Prop" {
        pos_term = PROPER_NOUN.into();
    }
    let pos = pos_term.of(style);
    let head = if &item.lemma == stem {
        format!("{stem} ({pos})")
    } else {
        format!("{stem} ({}, {pos})", item.lemma)
    };
    let overt_copula: HashSet<usize> = steps
        .iter()
        .filter(|step| COPULA_MARKERS.contains(&step.id.as_str()) && !step.surface.is_empty())
        .map(|step| step.group)
        .collect();
    let mut parts = vec![head];
    for step in &steps {
        let term = step.term.of(style);
        match step.kind {
            Kind::Pos => {
                let last = parts.last_mut().expect("a part");
                last.push_str(" → ");
                last.push_str(term);
            }
            Kind::Copula => {
                // The Turkish style names the copula, ek-fiil, unless the group has
                // a `COPULA_MARKERS` suffix with letters. The Russian style leaves it
                // out and names only the predicative affix.
                if style == Style::Turkish && !overt_copula.contains(&step.group) {
                    parts.push(term.to_owned());
                }
            }
            Kind::Suffix if !step.surface.is_empty() => {
                parts.push(format!("-{} {term}", step.surface));
            }
            Kind::Suffix => parts.push(term.strip_suffix(" eki").unwrap_or(term).to_owned()),
        }
    }
    parts.join(" + ")
}

// ------------------------------------------------------------------ CoNLL-U, Apertium, UniMorph

/// Derivations that make a new word with its own lemma, such as "-lik" in "güzellik".
/// Other derivations, such as participles, make another form of the same word.
const LEXICAL_DERIVATIONS: [&str; 10] = [
    "Dim", "Ness", "With", "Without", "Related", "JustLike", "Agt", "Become", "Acquire", "Ly",
];
const PARTICIPLES: [&str; 6] = [
    "PresPart", "PastPart", "NarrPart", "FutPart", "AorPart", "FeelLike",
];
const VERBAL_NOUNS: [&str; 5] = ["Inf1", "Inf2", "Inf3", "ActOf", "NotState"];
const CONVERBS: [&str; 10] = [
    "ByDoingSo",
    "While",
    "When",
    "SinceDoingSo",
    "AsLongAs",
    "AfterDoingSo",
    "Adamantly",
    "AsIf",
    "WithoutHavingDoneSo",
    "WithoutBeingAbleToHaveDoneSo",
];
const SUBORDINATING_CONJUNCTIONS: [&str; 9] = [
    "ki", "eğer", "çünkü", "şayet", "madem", "mademki", "diye", "halbuki", "oysaki",
];

fn is_abbreviation(secondary_pos: &str) -> bool {
    matches!(secondary_pos, "Abbrv" | "RegAbbrv")
}

fn groups(analysis: &WordAnalysis) -> Vec<&[Morpheme]> {
    let mut boundaries = analysis.group_boundaries.clone();
    boundaries.push(analysis.morphemes.len());
    boundaries
        .windows(2)
        .map(|pair| &analysis.morphemes[pair[0]..pair[1]])
        .collect()
}

/// The part of speech that a morpheme gives its group, if it gives one.
fn pos_of(morpheme: &Morpheme) -> Option<&str> {
    POS_MORPHEMES
        .contains(&morpheme.id.as_str())
        .then_some(morpheme.id.as_str())
}

/// The part of speech of an inflectional group, or `None` if no morpheme in it has
/// one.
fn group_pos(group: &[Morpheme]) -> Option<&str> {
    group.iter().find_map(pos_of)
}

fn surface(morphemes: &[Morpheme]) -> String {
    morphemes.iter().map(|m| m.surface.as_str()).collect()
}

fn ids(morphemes: &[Morpheme]) -> Vec<&str> {
    morphemes.iter().map(|m| m.id.as_str()).collect()
}

/// The lemma that the CoNLL-U and Apertium formats write: a verb without its
/// infinitive suffix, and a number written in digits as the word has it, such as
/// `1990` in "1990'da". Python: `_root_lemma`.
fn root_lemma(analysis: &WordAnalysis) -> String {
    let item = &analysis.item;
    if item.primary_pos == "Verb" {
        return item.root.clone();
    }
    if item.secondary_pos == "Prop" || is_abbreviation(&item.secondary_pos) {
        return item.lemma.clone();
    }
    if item.primary_pos == "Num" && analysis.stem.chars().any(|c| c.is_numeric()) {
        return analysis.stem.clone();
    }
    item.normalized_lemma().to_owned()
}

/// The lemma that a lexical derivation makes. Only "-lik" and "-cik" end in "k" when
/// the word has "ğ" there: "çocukluğu" is "çocukluk". Python: `_derived_lemma`.
fn derived_lemma(stem: String, derivation: &str) -> String {
    match stem.strip_suffix('ğ') {
        Some(rest) if matches!(derivation, "Ness" | "Dim") => format!("{rest}k"),
        _ => stem,
    }
}

/// The number and person of an agreement or possessive morpheme, such as
/// `("Sing", "1")` for `A1sg` or `P1sg`. Python: `_number_and_person`.
fn number_and_person(id: &str) -> Option<(&'static str, &'static str)> {
    match id.strip_prefix('P') {
        Some(rest) if possessive(id).is_some() => agreement(&format!("A{rest}")),
        _ => agreement(id),
    }
}

fn conllu(analysis: &WordAnalysis, dialect: Dialect) -> String {
    let (lemma, upos, xpos, feats) = conllu_token(analysis, dialect == Dialect::Imst);
    format!("{lemma}\t{upos}\t{xpos}\t{feats}")
}

type Features = HashMap<&'static str, String>;

fn set(feats: &mut Features, name: &'static str, value: &str) {
    feats.insert(name, value.to_owned());
}

fn set_default(feats: &mut Features, name: &'static str, value: &str) {
    feats.entry(name).or_insert_with(|| value.to_owned());
}

fn is(feats: &Features, name: &str, value: &str) -> bool {
    feats.get(name).is_some_and(|v| v == value)
}

/// The features in CoNLL-U order: alphabetical, ignoring case, with `Number[psor]`
/// right after `Number`. Python: `_conllu_features`.
fn conllu_features(feats: &Features) -> String {
    let key = |name: &str| {
        (
            name.replace(['[', ']'], "").to_lowercase(),
            name.to_lowercase(),
        )
    };
    let mut names: Vec<&str> = feats.keys().copied().collect();
    names.sort_by_key(|name| key(name));
    if names.is_empty() {
        return "_".to_owned();
    }
    names
        .iter()
        .map(|name| format!("{name}={}", feats[name]))
        .collect::<Vec<_>>()
        .join("|")
}

/// The UD features of the morphemes, without `Voice` and `Mood`, then the voices and
/// the moods. A word can have more than one of each: `Voice=CauPass`. Python:
/// `_inflectional_features`.
fn inflectional_features(
    ids: &[&str],
    imst: bool,
) -> (Features, Vec<&'static str>, BTreeSet<&'static str>) {
    let mut feats = Features::new();
    let mut voices = Vec::new();
    let mut moods = BTreeSet::new();
    let (mut seen_past, mut seen_narr) = (false, false);
    let future_aspect = if imst { "Perf" } else { "Imp" };
    let clear_agreement = |feats: &mut Features| {
        feats.remove("Number");
        feats.remove("Person");
    };
    for &id in ids {
        if LEXICAL_DERIVATIONS.contains(&id) || id == "Rel" {
            for name in ["Case", "Number", "Person", "Number[psor]", "Person[psor]"] {
                feats.remove(name);
            }
            voices.clear();
            moods.clear();
            continue;
        }
        if let Some((number, person)) = agreement(id) {
            set(&mut feats, "Number", number);
            set(&mut feats, "Person", person);
            continue;
        }
        if possessive(id).is_some() {
            let (number, person) = number_and_person(id).expect("a possessive");
            set(&mut feats, "Number[psor]", number);
            set(&mut feats, "Person[psor]", person);
            continue;
        }
        if CASES.contains(&id) {
            set(&mut feats, "Case", id);
            continue;
        }
        match id {
            "Caus" => voices.push("Cau"),
            "Pass" => voices.push("Pass"),
            "Reflex" => voices.push("Rfl"),
            "Recip" => voices.push("Rcp"),
            "Neg" => set(&mut feats, "Polarity", "Neg"),
            "Able" => {
                moods.insert("Pot");
            }
            "Unable" => {
                moods.insert("Pot");
                set(&mut feats, "Polarity", "Neg");
            }
            "Hastily" => set(&mut feats, "Aspect", "Rapid"),
            "Stay" | "EverSince" | "Repeat" => set(&mut feats, "Aspect", "Dur"),
            "Almost" => set(&mut feats, "Aspect", "Prosp"),
            "Past" => {
                set_default(&mut feats, "Aspect", "Perf");
                if seen_narr {
                    set(&mut feats, "Tense", "Pqp");
                    feats.remove("Evident");
                } else {
                    if !imst {
                        set(&mut feats, "Evident", "Fh");
                    }
                    set(&mut feats, "Tense", "Past");
                }
                seen_past = true;
            }
            "Narr" => {
                if seen_past {
                    set(&mut feats, "Tense", "Pqp");
                    set_default(&mut feats, "Aspect", "Perf");
                } else {
                    if imst {
                        set_default(&mut feats, "Aspect", "Perf");
                    }
                    set(&mut feats, "Evident", "Nfh");
                    set(&mut feats, "Tense", "Past");
                }
                seen_narr = true;
            }
            "Prog1" | "Prog2" => {
                set(&mut feats, "Aspect", "Prog");
                set(&mut feats, "Tense", "Pres");
            }
            "Aor" => {
                set(&mut feats, "Aspect", "Hab");
                set(&mut feats, "Tense", "Pres");
            }
            "Fut" => {
                set(&mut feats, "Aspect", future_aspect);
                set(&mut feats, "Tense", "Fut");
            }
            "Pres" => set_default(&mut feats, "Tense", "Pres"),
            "Imp" => {
                moods.insert("Imp");
                if imst {
                    set_default(&mut feats, "Aspect", "Perf");
                    set_default(&mut feats, "Tense", "Pres");
                }
            }
            "Opt" => {
                moods.insert("Opt");
            }
            "Desr" => {
                moods.insert("Des");
            }
            "Cond" => {
                moods.insert("Cnd");
            }
            "Cop" => {
                moods.insert("Gen");
            }
            "Neces" => {
                moods.insert("Nec");
                set_default(&mut feats, "Tense", "Pres");
            }
            "PresPart" => {
                set(&mut feats, "VerbForm", "Part");
                if imst {
                    set_default(&mut feats, "Aspect", "Perf");
                }
                set(&mut feats, "Tense", "Pres");
                clear_agreement(&mut feats);
            }
            "PastPart" | "NarrPart" => {
                set(&mut feats, "VerbForm", "Part");
                set(&mut feats, "Aspect", "Perf");
                set(&mut feats, "Tense", "Past");
                if id == "NarrPart" {
                    set(&mut feats, "Evident", "Nfh");
                }
                clear_agreement(&mut feats);
            }
            "FutPart" => {
                set(&mut feats, "VerbForm", "Part");
                set(&mut feats, "Aspect", future_aspect);
                set(&mut feats, "Tense", "Fut");
                clear_agreement(&mut feats);
            }
            "AorPart" => {
                set(&mut feats, "VerbForm", "Part");
                set(&mut feats, "Aspect", "Hab");
                set(&mut feats, "Tense", "Pres");
            }
            "FeelLike" => {
                set(&mut feats, "VerbForm", "Part");
                moods.insert("Des");
            }
            _ if VERBAL_NOUNS.contains(&id) => {
                set(&mut feats, "VerbForm", "Vnoun");
                if id == "NotState" {
                    set(&mut feats, "Polarity", "Neg");
                }
                if imst {
                    set_default(&mut feats, "Aspect", "Perf");
                    set_default(&mut feats, "Tense", "Pres");
                }
                clear_agreement(&mut feats);
            }
            _ if CONVERBS.contains(&id) => {
                set(&mut feats, "VerbForm", "Conv");
                if imst {
                    set_default(&mut feats, "Aspect", "Perf");
                    set_default(&mut feats, "Tense", "Pres");
                } else if id == "ByDoingSo" {
                    set_default(&mut feats, "Aspect", "Imp");
                } else if id == "When" {
                    set_default(&mut feats, "Aspect", "Perf");
                }
                if id == "WithoutHavingDoneSo" {
                    set(&mut feats, "Polarity", "Neg");
                } else if id == "WithoutBeingAbleToHaveDoneSo" {
                    moods.insert("Pot");
                    set(&mut feats, "Polarity", "Neg");
                }
                // A verb before "-ken" keeps its subject's person: "otururlarken".
                if id != "While" {
                    clear_agreement(&mut feats);
                }
            }
            _ => {}
        }
    }
    (feats, voices, moods)
}

fn set_mood(feats: &mut Features, moods: &BTreeSet<&str>) {
    let mood: String = moods.iter().copied().collect();
    set(feats, "Mood", if mood.is_empty() { "Ind" } else { &mood });
}

/// The lemma, UPOS, XPOS and features of an analysis. Python: `_conllu_token`.
fn conllu_token(analysis: &WordAnalysis, imst: bool) -> (String, &'static str, String, String) {
    let item = &analysis.item;
    let ids = ids(&analysis.morphemes);
    let word = format!("{}{}", analysis.stem, analysis.suffix);
    let groups = groups(analysis);

    if item.primary_pos == "Punc" {
        let xpos = match word.as_str() {
            _ if imst => "Punc",
            "." => "Stop",
            "," => "Comma",
            "..." => "TDots",
            "?" => "Ques",
            "!" => "Excl",
            _ => "Punc",
        };
        return (word, "PUNCT", xpos.to_owned(), "_".to_owned());
    }

    if item.primary_pos == "Ques" {
        let (mut feats, _, moods) = inflectional_features(&ids, imst);
        set_default(&mut feats, "Number", "Sing");
        set_default(&mut feats, "Person", "3");
        set_default(&mut feats, "Tense", "Pres");
        if is(&feats, "Tense", "Pres") {
            set_default(&mut feats, "Aspect", if imst { "Perf" } else { "Imp" });
        }
        if !moods.is_empty() || imst {
            set_mood(&mut feats, &moods);
        }
        let feats = conllu_features(&feats);
        return ("mi".to_owned(), "AUX", "Ques".to_owned(), feats);
    }

    // The copula and "değil" are auxiliaries, in the third person singular present
    // unless their morphemes say otherwise.
    let negative = item.primary_pos == "Verb" && item.root == "değil";
    if item.lemma == "imek" || negative {
        let (mut feats, _, moods) = inflectional_features(&ids, imst);
        let finite = !feats.contains_key("VerbForm");
        if !moods.is_empty() || (imst && finite) {
            set_mood(&mut feats, &moods);
        }
        if finite {
            set_default(&mut feats, "Number", "Sing");
            set_default(&mut feats, "Person", "3");
            set_default(&mut feats, "Tense", "Pres");
            if negative && imst && is(&feats, "Tense", "Pres") {
                set_default(&mut feats, "Aspect", "Perf");
            }
        }
        set(&mut feats, "Polarity", if negative { "Neg" } else { "Pos" });
        let xpos = if negative && imst { "Neg" } else { "Overt" };
        let lemma = if negative { "değil" } else { "i" };
        return (
            lemma.to_owned(),
            "AUX",
            xpos.to_owned(),
            conllu_features(&feats),
        );
    }

    // BOUN tags the existentials "var" and "yok" as nouns with `XPOS=Exist`, and IMST
    // as adjectives.
    if matches!(item.primary_pos.as_str(), "Adj" | "Noun")
        && matches!(item.root.as_str(), "var" | "yok")
        && groups.len() == 1
    {
        if imst {
            return (item.root.clone(), "ADJ", "Adj".to_owned(), "_".to_owned());
        }
        let (mut feats, _, _) = inflectional_features(&ids, imst);
        set_default(&mut feats, "Number", "Sing");
        set_default(&mut feats, "Person", "3");
        let polarity = if item.root == "yok" { "Neg" } else { "Pos" };
        set(&mut feats, "Polarity", polarity);
        return (
            item.root.clone(),
            "NOUN",
            "Exist".to_owned(),
            conllu_features(&feats),
        );
    }

    let mut lemma = root_lemma(analysis);
    let mut derived = false;
    let mut pos = item.primary_pos.as_str();
    let mut stem = surface(groups[0]);
    let (mut participle, mut verbal_noun, mut infinitive, mut converb) =
        (false, false, false, false);
    let (mut adjective_as_noun, mut number_as_noun) = (false, false);
    let mut participle_as_noun = false;
    for group in &groups[1..] {
        let derivation = &group[0];
        let id = derivation.id.as_str();
        let new_pos = group_pos(group);
        if LEXICAL_DERIVATIONS.contains(&id) {
            lemma = if derivation.surface.is_empty() {
                stem.clone()
            } else {
                derived_lemma(format!("{stem}{}", derivation.surface), id)
            };
            derived = true;
            if let Some(new_pos) = new_pos {
                pos = new_pos;
            }
            (participle, verbal_noun, infinitive, converb) = (false, false, false, false);
            (adjective_as_noun, number_as_noun, participle_as_noun) = (false, false, false);
        } else if PARTICIPLES.contains(&id) {
            participle = true;
            participle_as_noun = new_pos == Some("Noun");
        } else if VERBAL_NOUNS.contains(&id) {
            verbal_noun = true;
            infinitive |= id == "Inf1";
        } else if CONVERBS.contains(&id) {
            converb = true;
        } else if let Some(new_pos) = new_pos.filter(|_| id != "Zero") {
            pos = new_pos;
        } else if id == "Zero" && new_pos == Some("Noun") && !verbal_noun {
            // A number with suffixes, as in "1990'da", stays a number. IMST keeps an
            // adjective used as a noun an adjective.
            if participle {
                participle_as_noun = true;
            } else if pos == "Num" {
                number_as_noun = true;
            } else if pos == "Adj" && imst {
                adjective_as_noun = true;
            } else {
                pos = "Noun";
            }
        }
        stem.push_str(&surface(group));
    }
    // A participle, verbal noun or converb anywhere in the word makes it a verb, even
    // one before a lexical derivation.
    participle |= ids.iter().any(|id| PARTICIPLES.contains(id));
    verbal_noun |= ids.iter().any(|id| VERBAL_NOUNS.contains(id));
    infinitive |= ids.contains(&"Inf1");
    converb |= ids.iter().any(|id| CONVERBS.contains(id));

    let upos = upos(
        item,
        pos,
        participle || verbal_noun || converb,
        &word,
        derived,
        imst,
    );
    let xpos = xpos(
        item,
        upos,
        (participle, verbal_noun, converb),
        adjective_as_noun,
        number_as_noun,
        imst,
    );
    let (inflected, voices, moods) = inflectional_features(&ids, imst);
    let mut feats = if derived {
        Features::new()
    } else {
        root_features(item, upos, imst)
    };
    feats.extend(inflected);
    if !voices.is_empty() {
        set(&mut feats, "Voice", &voices.concat());
    }
    if !moods.is_empty() || (imst && upos == "VERB") {
        set_mood(&mut feats, &moods);
    }

    if matches!(upos, "NOUN" | "PROPN" | "PRON") || adjective_as_noun || number_as_noun {
        set_default(&mut feats, "Case", "Nom");
        set_default(&mut feats, "Number", "Sing");
        set_default(&mut feats, "Person", "3");
    } else if upos == "VERB" {
        set_default(&mut feats, "Polarity", "Pos");
        let plural = is(&feats, "Number", "Plur");
        // Whether the verb has a person, or `None` to keep what its morphemes give.
        let has_person = if verbal_noun {
            set_default(&mut feats, "Case", "Nom");
            Some(if imst { plural } else { !infinitive })
        } else if participle {
            // In IMST, only a case or a plural shows that a participle is a noun.
            if feats.contains_key("Case") || plural || (participle_as_noun && !imst) {
                set_default(&mut feats, "Case", "Nom");
                Some(plural || !imst)
            } else {
                Some(false)
            }
        } else if converb {
            None
        } else {
            Some(true)
        };
        match has_person {
            Some(true) => {
                set_default(&mut feats, "Number", "Sing");
                set_default(&mut feats, "Person", "3");
            }
            Some(false) => {
                feats.remove("Number");
                feats.remove("Person");
            }
            None => {}
        }
    }
    (lemma, upos, xpos, conllu_features(&feats))
}

/// Python: `_upos`.
fn upos(
    item: &Item,
    pos: &str,
    verbal: bool,
    word: &str,
    derived: bool,
    imst: bool,
) -> &'static str {
    if verbal {
        return "VERB";
    }
    let capitalized = word.chars().next().is_some_and(char::is_uppercase);
    if !derived
        && item.primary_pos == "Noun"
        && (item.secondary_pos == "Prop" || (item.secondary_pos == "Abbrv" && capitalized))
    {
        return "PROPN";
    }
    match pos {
        "Conj" => {
            let word = lower(word);
            if !imst && matches!(word.as_str(), "da" | "de") {
                "PART"
            } else if !imst && SUBORDINATING_CONJUNCTIONS.contains(&word.as_str()) {
                "SCONJ"
            } else {
                "CCONJ"
            }
        }
        "Noun" => "NOUN",
        "Verb" => "VERB",
        "Adj" => "ADJ",
        "Adv" | "Dup" => "ADV",
        "Pron" => "PRON",
        "Det" => "DET",
        "Num" => "NUM",
        "Postp" => "ADP",
        "Interj" => "INTJ",
        "Ques" => "AUX",
        "Punc" => "PUNCT",
        _ => "X",
    }
}

/// Python: `_xpos`. `verbal` is whether the word has a participle, whether it has a
/// verbal noun and whether it has a converb.
fn xpos(
    item: &Item,
    upos: &str,
    verbal: (bool, bool, bool),
    adjective_as_noun: bool,
    number_as_noun: bool,
    imst: bool,
) -> String {
    let (participle, verbal_noun, converb) = verbal;
    let xpos = match upos {
        "PART" if item.primary_pos == "Conj" => "Emph",
        "NUM" if number_as_noun => "NNum",
        "NUM" => "ANum",
        "ADJ" if adjective_as_noun => "NAdj",
        "VERB" if imst => "Verb",
        "VERB" if participle => "Ptcp",
        "VERB" if verbal_noun => "Vnoun",
        "VERB" if converb => "Conv",
        "VERB" => "_",
        _ if !matches!(item.secondary_pos.as_str(), "" | "Unk")
            && matches!(item.primary_pos.as_str(), "Postp" | "Pron") =>
        {
            if item.root == "birbiri" {
                "Recip"
            } else {
                item.secondary_pos.as_str()
            }
        }
        _ if item.secondary_pos == "Prop" && imst => "Prop",
        "NOUN" if imst => "Noun",
        "ADJ" => "Adj",
        "ADV" if imst => "Adverb",
        "DET" if item.root == "bir" && !imst => "Indef",
        "DET" => "Det",
        "CCONJ" => "Conj",
        "SCONJ" if imst => "Conj",
        _ => "_",
    };
    xpos.to_owned()
}

/// The features that the dictionary item gives a word that isn't derived. Python:
/// `_root_features`.
fn root_features(item: &Item, upos: &str, imst: bool) -> Features {
    let mut feats = Features::new();
    if is_abbreviation(&item.secondary_pos) {
        set(&mut feats, "Abbr", "Yes");
    }
    if item.primary_pos == "Dup" {
        set(&mut feats, "Echo", "Rdp");
    }
    let root = item.root.as_str();
    let pron_type = match upos {
        "NUM" => {
            let num_type = match item.secondary_pos.as_str() {
                "Ord" => "Ord",
                "Dist" => "Dist",
                _ => "Card",
            };
            set(&mut feats, "NumType", num_type);
            None
        }
        "DET" => Some(match root {
            "bu" | "şu" | "o" | "her" | "tüm" | "bütün" => "Dem",
            "hiçbir" => "Neg",
            "hangi" | "kaç" => "Int",
            _ => "Ind",
        }),
        "PRON" => match (root, item.secondary_pos.as_str()) {
            ("birbiri", _) => Some("Rcp"),
            ("hiçbiri" | "kimse", _) => Some("Neg"),
            ("bura" | "şura" | "ora", _) => Some("Loc"),
            (_, "Reflex") => {
                if imst {
                    set(&mut feats, "Reflex", "Yes");
                }
                Some("Prs")
            }
            (_, "Pers") => Some("Prs"),
            (_, "Demons") => Some("Dem"),
            (_, "Ques") => Some("Int"),
            (_, "Quant") => Some("Ind"),
            _ => None,
        },
        _ => None,
    };
    if let Some(pron_type) = pron_type {
        set(&mut feats, "PronType", pron_type);
    }
    feats
}

fn apertium_punctuation(word: &str) -> &'static str {
    match word {
        "." | "!" | "?" | "..." | ":" | ";" => "<sent>",
        "," => "<cm>",
        "-" | "–" | "—" => "<guio>",
        "(" | "[" | "{" => "<lpar>",
        ")" | "]" | "}" => "<rpar>",
        "\"" | "'" | "«" | "»" => "<quot>",
        _ => "<sym>",
    }
}

/// Python: `ApertiumFormatter.format`.
fn apertium(analysis: &WordAnalysis) -> String {
    let item = &analysis.item;
    if item.primary_pos == "Punc" {
        let word = format!("{}{}", analysis.stem, analysis.suffix);
        let tag = apertium_punctuation(&word);
        return word + tag;
    }
    if item.primary_pos == "Ques" {
        if analysis.suffix.is_empty() {
            return "mi<qst>".to_owned();
        }
        return format!(
            "mi<qst><cop>{}",
            apertium_verb(&ids(&analysis.morphemes[1..]), true)
        );
    }
    let mut result = if item.lemma == "imek" {
        "i".to_owned()
    } else {
        root_lemma(analysis)
    };
    result.push_str(&apertium_root(item));
    for (g, group) in groups(analysis).into_iter().enumerate() {
        let mut pos = item.primary_pos.as_str();
        let mut start = 1;
        let mut copula = false;
        if g > 0 {
            let derivation = group[0].id.as_str();
            let target = group.get(1).and_then(pos_of);
            if let Some(target) = target {
                start = 2;
                pos = target;
            }
            copula = derivation == "Zero" && pos == "Verb";
            result.push_str(&apertium_derivation(derivation, target));
        }
        let ids = ids(&group[start..]);
        result.push_str(&match pos {
            "Verb" => apertium_verb(&ids, copula),
            _ => apertium_nominal(&ids, pos == "Pron"),
        });
    }
    result
}

/// Python: `_apertium_root`.
fn apertium_root(item: &Item) -> String {
    if item.lemma == "imek" {
        return "<cop>".to_owned();
    }
    let secondary = item.secondary_pos.as_str();
    let tags = match item.primary_pos.as_str() {
        "Verb" if item.root == "değil" => "<vaux><neg>",
        "Verb" => "<v>",
        "Noun" if secondary == "Prop" => "<np><al>",
        "Noun" if is_abbreviation(secondary) => "<n><abbr>",
        "Noun" => "<n>",
        "Pron" if item.root == "birbiri" => "<prn><recip>",
        "Pron" => match secondary {
            "Pers" => "<prn><pers>",
            "Demons" => "<prn><dem>",
            "Ques" => "<prn><itg>",
            "Reflex" => "<prn><ref>",
            "Quant" => "<prn><qnt>",
            _ => "<prn>",
        },
        "Det" if matches!(item.root.as_str(), "bu" | "şu" | "o") => "<det><dem>",
        "Det" => "<det><ind>",
        "Num" => match secondary {
            "Ord" => "<num><ord>",
            "Dist" => "<num><dist>",
            "Percent" => "<num><percent>",
            _ => "<num>",
        },
        "Conj" if SUBORDINATING_CONJUNCTIONS.contains(&lower(&item.lemma).as_str()) => "<cnjsub>",
        "Conj" => "<cnjcoo>",
        "Adj" => "<adj>",
        "Adv" | "Dup" => "<adv>",
        "Postp" => "<post>",
        "Interj" => "<ij>",
        _ => "",
    };
    tags.to_owned()
}

/// The tags of a derivation, some of which depend on the part of speech it makes.
/// Python: `_apertium_derivation`.
fn apertium_derivation(id: &str, target: Option<&str>) -> String {
    let noun = target == Some("Noun");
    let tags = match id {
        "Zero" => match target {
            Some("Noun") => "<subst>",
            Some("Verb") => "<cop>",
            _ => "",
        },
        "Agt" if target == Some("Adj") => "<agt><adj>",
        "Agt" => "<agt><n>",
        "Rel" if target == Some("Pron") => "<rel><prn>",
        "Rel" | "Related" => "<rel><adj>",
        "PresPart" if noun => "<gpr_rsub><subst>",
        "PresPart" => "<gpr_rsub>",
        "PastPart" | "NarrPart" if noun => "<ger_past>",
        "PastPart" | "NarrPart" => "<gpr_past>",
        "FutPart" if noun => "<ger_fut>",
        "FutPart" => "<gpr_fut>",
        "Ness" => "<abstr><n>",
        "With" => "<with><adj>",
        "Without" => "<without><adj>",
        "Dim" => "<dim><n>",
        "JustLike" => "<sim><adj>",
        "Ly" => "<advl>",
        "Become" => "<der_become><v>",
        "Acquire" => "<der_acquire><v>",
        "Caus" => "<caus>",
        "Pass" => "<pass>",
        "Reflex" => "<ref>",
        "Recip" => "<coop>",
        "Able" => "<abil>",
        "Hastily" => "<iver>",
        "Almost" => "<eyaz>",
        "Inf1" => "<inf>",
        "Inf2" | "ActOf" => "<ger>",
        "Inf3" => "<ger_abst>",
        "NotState" => "<neg><ger_abst>",
        "AorPart" => "<gpr_aor>",
        "FeelLike" => "<gpr_pot>",
        "AfterDoingSo" => "<gna_perf>",
        "ByDoingSo" => "<gna_impf>",
        "When" => "<gna_when>",
        "While" => "<gna_ken>",
        "AsLongAs" => "<gna_cond>",
        "WithoutHavingDoneSo" => "<gna_neg>",
        "WithoutBeingAbleToHaveDoneSo" => "<abil><gna_neg>",
        _ => return format!("<{}>", id.to_lowercase()),
    };
    tags.to_owned()
}

fn apertium_person(id: &str) -> String {
    let (number, person) = agreement(id).expect("an agreement morpheme");
    let number = if number == "Sing" { "sg" } else { "pl" };
    format!("<p{person}><{number}>")
}

/// Python: `_apertium_nominal`.
fn apertium_nominal(ids: &[&str], pronoun: bool) -> String {
    let mut tags = String::new();
    let (mut has_case, mut has_agreement) = (false, false);
    for &id in ids {
        if agreement(id).is_some() {
            has_agreement = true;
            // A noun's third person is left out, and its plural is just `<pl>`.
            if pronoun || !id.starts_with("A3") {
                tags.push_str(&apertium_person(id));
            } else if id == "A3pl" {
                tags.push_str("<pl>");
            }
        } else if possessive(id).is_some() {
            if id == "P3sg" {
                tags.push_str("<px3sp>");
            } else {
                tags.push_str(&format!("<px{}>", &id[1..]));
            }
        } else if CASES.contains(&id) {
            has_case = true;
            if id == "Equ" {
                tags.push_str("<sim>");
            } else {
                tags.push_str(&format!("<{}>", id.to_lowercase()));
            }
        }
    }
    if has_agreement && !has_case {
        tags.push_str("<nom>");
    }
    tags
}

/// Python: `_apertium_verb`.
fn apertium_verb(ids: &[&str], copula: bool) -> String {
    let mut tags = String::new();
    let mut has_tense = false;
    for &id in ids {
        let tense = match id {
            "Past" => "<ifi>",
            "Prog1" | "Prog2" => "<prog>",
            "Aor" => "<aor>",
            "Fut" => "<fut>",
            "Neces" => "<nec>",
            "Opt" => "<opt>",
            // The desiderative "-sa" of "gelse" is the conditional suffix.
            "Cond" | "Desr" => "<cond>",
            "Imp" => "<imp>",
            // "-miş" after a tense, or after a noun, is the evidential copula.
            "Narr" if has_tense || copula => "<evid>",
            "Narr" => "<past>",
            _ => "",
        };
        if !tense.is_empty() {
            tags.push_str(tense);
            has_tense = true;
        } else if id == "Neg" && !copula {
            tags.push_str("<neg>");
        } else if id == "Unable" {
            tags.push_str("<abil><neg>");
        } else if id == "Cop" {
            tags.push_str("<gm>");
        } else if agreement(id).is_some() {
            tags.push_str(&apertium_person(id));
        }
    }
    tags
}

/// Python: `UniMorphFormatter.format`.
fn unimorph(analysis: &WordAnalysis, add_lemma_and_surface: bool) -> String {
    let features = unimorph_features(analysis);
    if !add_lemma_and_surface {
        return features;
    }
    format!(
        "{}\t{}{}\t{features}",
        unimorph_lemma(analysis),
        analysis.stem,
        analysis.suffix
    )
}

/// The group where the last lexical derivation of the word starts, the part of speech
/// it makes, and the lemma it makes; or the first group, the root's part of speech and
/// `None` if the word has no lexical derivation. Python: `_last_lexical_derivation`.
fn last_lexical_derivation(analysis: &WordAnalysis) -> (usize, &str, Option<String>) {
    let groups = groups(analysis);
    let mut stem = surface(groups[0]);
    let (mut last, mut pos, mut lemma) = (0, analysis.item.primary_pos.as_str(), None);
    for (g, group) in groups.iter().enumerate().skip(1) {
        let derivation = &group[0];
        if LEXICAL_DERIVATIONS.contains(&derivation.id.as_str()) {
            last = g;
            lemma = Some(derived_lemma(
                format!("{stem}{}", derivation.surface),
                &derivation.id,
            ));
            pos = group_pos(group).unwrap_or(pos);
        }
        stem.push_str(&surface(group));
    }
    (last, pos, lemma)
}

/// The dictionary item's lemma, or the lemma that the last lexical derivation makes,
/// with the infinitive suffix if it makes a verb. Python: `_unimorph_lemma`.
fn unimorph_lemma(analysis: &WordAnalysis) -> String {
    let (_, pos, lemma) = last_lexical_derivation(analysis);
    let Some(lemma) = lemma else {
        return analysis.item.lemma.clone();
    };
    if pos != "Verb" {
        return lemma;
    }
    let back = lemma
        .chars()
        .rev()
        .find(|&c| is_vowel(c))
        .is_none_or(is_back);
    lemma + if back { "mak" } else { "mek" }
}

/// Python: `_unimorph_features`.
fn unimorph_features(analysis: &WordAnalysis) -> String {
    let item = &analysis.item;
    if item.primary_pos == "Punc" {
        return "PUNCT".to_owned();
    }
    let groups = groups(analysis);
    // The features are those of the word that the last lexical derivation makes.
    let (last_lexical, pos, _) = last_lexical_derivation(analysis);
    let mut morphemes: Vec<&str> = Vec::new();
    // The morphemes of a noun or adjective made a verb, as in "evdeyim".
    let mut copula: Option<Vec<&str>> = None;
    for (g, group) in groups.iter().enumerate().skip(last_lexical) {
        let group_ids = ids(group);
        let start = if g > 0 && group.get(1).and_then(pos_of).is_some() {
            2
        } else {
            1
        };
        let derived = g > last_lexical;
        if derived && group_ids[0] == "Zero" && group_pos(group) == Some("Verb") {
            copula = Some(group_ids[start..].to_vec());
            continue;
        }
        if derived && !LEXICAL_DERIVATIONS.contains(&group_ids[0]) {
            morphemes.push(group_ids[0]);
        }
        morphemes.extend_from_slice(&group_ids[start..]);
    }
    match pos {
        "Verb" => {
            morphemes.extend(copula.iter().flatten());
            let nominal = matches!(analysis.pos.as_str(), "Noun" | "Pron");
            unimorph_verb(item, &morphemes, nominal)
        }
        "Noun" | "Pron" => {
            let pos = if pos == "Pron" { "PRO" } else { "N" };
            unimorph_nominal(pos, &morphemes, copula.as_deref())
        }
        "Adj" if copula.is_some() => {
            let (mut tense, mut person, mut number) = ("PRS", "3", "SG");
            for &id in copula.iter().flatten() {
                if agreement(id).is_some() {
                    (person, number) = unimorph_person(id);
                } else if matches!(id, "Past" | "Narr") {
                    tense = unimorph_copula_tense(id).expect("a tense");
                }
            }
            format!("ADJ;LGSPEC1;{tense};{person};{number};POS;DECL")
        }
        _ => match pos {
            "Adj" => "ADJ",
            "Adv" | "Dup" => "ADV",
            "Num" => "NUM",
            "Det" => "DET",
            "Postp" => "ADP",
            "Conj" => "CONJ",
            "Interj" => "INTJ",
            "Ques" => "PART;INTR",
            _ => "X",
        }
        .to_owned(),
    }
}

/// UniMorph leaves the `LGSPEC` tags to each language. An adjective used as a
/// predicate is `LGSPEC1`, and the "-miş" of a noun or adjective used as a
/// predicate, as in "güzelmiş", is `LGSPEC2`.
fn unimorph_copula_tense(id: &str) -> Option<&'static str> {
    match id {
        "Past" => Some("PST"),
        "Narr" => Some("LGSPEC2"),
        "Cond" => Some("COND"),
        _ => None,
    }
}

/// The person and number of an agreement or possessive morpheme, such as `("1",
/// "SG")` for `A1sg`. Python: `_unimorph_person`.
fn unimorph_person(id: &str) -> (&'static str, &'static str) {
    let (number, person) = number_and_person(id).expect("an agreement or possessive");
    (person, if number == "Sing" { "SG" } else { "PL" })
}

fn unimorph_possessive(id: &str) -> String {
    let (person, number) = unimorph_person(id);
    format!("PSS{person}{}", &number[..1])
}

/// Python: `_unimorph_nominal`.
fn unimorph_nominal(pos: &str, ids: &[&str], copula: Option<&[&str]>) -> String {
    let (mut case, mut number) = ("NOM".to_owned(), "SG");
    let mut possessive_tag = None;
    for &id in ids {
        if matches!(id, "A1pl" | "A2pl" | "A3pl") {
            number = "PL";
        } else if possessive(id).is_some() {
            possessive_tag = Some(unimorph_possessive(id));
        } else if CASES.contains(&id) && id != "Nom" {
            case = if id == "Equ" {
                "EQTV".to_owned()
            } else {
                id.to_uppercase()
            };
        }
    }
    if let Some(copula) = copula {
        // The subject is the noun's third person unless the copula has another.
        let mut argument = format!("ARGNO3{}", &number[..1]);
        let mut tense = "PRS";
        for &id in copula {
            if agreement(id).is_some() && id != "A3sg" {
                let (person, subject_number) = unimorph_person(id);
                argument = format!("ARGNO{person}{}", &subject_number[..1]);
            } else if let Some(copula_tense) = unimorph_copula_tense(id) {
                tense = copula_tense;
            }
        }
        return format!("{pos};{argument};{number};{tense}");
    }
    match possessive_tag {
        Some(possessive_tag) => format!("{pos};{case};{number};{possessive_tag}"),
        None => format!("{pos};{case};{number}"),
    }
}

/// Python: `_unimorph_verb`.
fn unimorph_verb(item: &Item, ids: &[&str], nominal: bool) -> String {
    let mut voices: Vec<&str> = Vec::new();
    let mut potential = false;
    let mut polarity = if item.root == "değil" { "NEG" } else { "POS" };
    let (mut non_finite, mut evidential, mut tense, mut aspect) = (None, None, None, None);
    let mut case: Option<String> = None;
    let mut possessive_tag: Option<String> = None;
    let mut mood = "IND";
    let (mut person, mut number) = ("3", "SG");
    let mut has_tense = false;
    for &id in ids {
        match id {
            "Caus" => voices.push("CAUS"),
            "Pass" => voices.push("PASS"),
            "Reflex" => voices.push("REFL"),
            "Recip" => voices.push("RECP"),
            "Able" => potential = true,
            "Unable" => {
                potential = true;
                polarity = "NEG";
            }
            "Neg" => polarity = "NEG",
            "PresPart" | "PastPart" | "NarrPart" | "FutPart" => {
                non_finite = Some("V.PTCP");
                tense = Some(match id {
                    "PresPart" => "PRS",
                    "FutPart" => "FUT",
                    _ => "PST",
                });
            }
            "AorPart" => {
                non_finite = Some("V.PTCP");
                aspect = Some("HAB");
            }
            _ if VERBAL_NOUNS.contains(&id) => {
                non_finite = Some("V.MSDR");
                if id == "NotState" {
                    polarity = "NEG";
                }
            }
            _ if CONVERBS.contains(&id) => {
                non_finite = Some("V.CVB");
                if id == "WithoutBeingAbleToHaveDoneSo" {
                    potential = true;
                }
                if id.starts_with("Without") {
                    polarity = "NEG";
                }
            }
            "Prog1" | "Prog2" | "Aor" => {
                tense = Some("PRS");
                aspect = Some(if id == "Aor" { "HAB" } else { "PROG" });
                has_tense = true;
            }
            "Fut" => {
                tense = Some("FUT");
                has_tense = true;
            }
            "Past" => {
                if has_tense {
                    match tense {
                        Some("FUT") => aspect = Some("PROSP"),
                        Some("PST") => aspect = Some("PFV"),
                        _ => {}
                    }
                }
                tense = Some("PST");
                has_tense = true;
            }
            "Narr" => {
                evidential = Some("INFR");
                if !has_tense {
                    tense = Some("PST");
                }
                has_tense = true;
            }
            "Neces" => {
                mood = "OBLIG";
                tense = tense.or(Some("PRS"));
                has_tense = true;
            }
            "Imp" => mood = "IMP",
            "Opt" => mood = "OPT",
            "Desr" | "Cond" => mood = "COND",
            _ if agreement(id).is_some() => (person, number) = unimorph_person(id),
            _ if possessive(id).is_some() => possessive_tag = Some(unimorph_possessive(id)),
            "Acc" | "Dat" | "Loc" | "Abl" | "Gen" | "Ins" => case = Some(id.to_uppercase()),
            _ => {}
        }
    }

    let mut tags: Vec<String> = vec![non_finite.unwrap_or("V").to_owned()];
    tags.extend(voices.iter().map(|&voice| voice.to_owned()));
    if potential {
        tags.push("POT".to_owned());
    }
    let mut push = |tag: Option<&str>| tags.extend(tag.map(str::to_owned));
    if non_finite.is_some() {
        if nominal && case.is_none() {
            case = Some("NOM".to_owned());
        }
        push(tense);
        push(aspect);
        push(Some(polarity));
        push(case.as_deref());
        push((number == "PL").then_some("PL"));
        push(possessive_tag.as_deref());
        return tags.join(";");
    }
    if mood == "IMP" {
        for tag in ["IMP", person, number, polarity, "DECL"] {
            push(Some(tag));
        }
        return tags.join(";");
    }
    // The evidential comes before the mood, except after the necessitative.
    if mood == "OBLIG" || evidential.is_none() {
        push(Some(mood));
        if mood == "OBLIG" {
            push(evidential);
        }
    } else {
        push(evidential);
        if mood != "IND" {
            push(Some(mood));
        }
    }
    for tag in [
        tense,
        aspect,
        Some(person),
        Some(number),
        Some(polarity),
        Some("DECL"),
    ] {
        push(tag);
    }
    tags.join(";")
}

// ------------------------------------------------------------- Strict Oflazer

const POSSESSIVES: [&str; 7] = ["Pnon", "P1sg", "P2sg", "P3sg", "P1pl", "P2pl", "P3pl"];
/// Derivations that keep building the verb stem, so the verb before them has no
/// polarity of its own: "yaptırmadı" is negative once, after the causative.
const VERB_STEM_DERIVATIONS: [&str; 11] = [
    "Pass",
    "Caus",
    "Reflex",
    "Recip",
    "Able",
    "EverSince",
    "Repeat",
    "Almost",
    "Hastily",
    "Stay",
    "Start",
];
const SECOND_TENSES: [&str; 3] = ["Past", "Narr", "Cond"];

/// Python: `StrictOflazerFormatter`.
struct StrictOflazer(OflazerDialect);

impl StrictOflazer {
    fn format(&self, analysis: &WordAnalysis) -> String {
        let item = &analysis.item;
        if item.primary_pos == "Punc" {
            return format!(
                "{}{}{}",
                analysis.stem,
                analysis.suffix,
                self.tags(&["Punc"])
            );
        }
        let mut result = if self.0 == OflazerDialect::Sak2008 {
            item.root.clone()
        } else {
            root_lemma(analysis)
        };
        let groups = groups(analysis);
        for (g, group) in groups.iter().enumerate() {
            let next_derivation = groups.get(g + 1).map(|next| next[0].id.as_str());
            self.add_group(&mut result, item, g, group, next_derivation);
        }
        result
    }

    fn tags(&self, tags: &[&str]) -> String {
        let mut result = String::new();
        for tag in tags {
            result.push('+');
            if self.0 == OflazerDialect::Starlang {
                result.push_str(&tag.to_uppercase());
            } else {
                result.push_str(tag);
            }
        }
        result
    }

    fn pos_name<'a>(&self, pos: &'a str) -> &'a str {
        if pos == "Adv" && self.0 == OflazerDialect::Oflazer94 {
            "Adverb"
        } else {
            pos
        }
    }

    /// Whether the dialect is one of the two that split inflectional groups as the
    /// METU-Sabancı treebank does.
    fn treebank(&self) -> bool {
        matches!(
            self.0,
            OflazerDialect::Oflazer94 | OflazerDialect::MetuSabanci
        )
    }

    fn secondary_pos<'a>(&self, item: &'a Item) -> Option<&'a str> {
        let starlang = self.0 == OflazerDialect::Starlang;
        Some(match item.secondary_pos.as_str() {
            "" | "Unk" => return None,
            "Pers" if starlang => "Pers",
            "Demons" => "DemonsP",
            "Pers" => "PersP",
            "Ques" => "QuesP",
            "Reflex" => "ReflexP",
            "Quant" => "QuantP",
            "Dist" => "Distrib",
            "RomanNumeral" => "Card",
            "Abbrv" | "RegAbbrv" if item.primary_pos == "Noun" => "Prop",
            "Abbrv" | "RegAbbrv" => return None,
            "Time" if self.0 != OflazerDialect::Oflazer94 => return None,
            "Email" | "Url" | "Mention" | "HashTag" | "Emoticon" | "Clock" | "Date"
                if !starlang =>
            {
                return None;
            }
            secondary => secondary,
        })
    }

    fn derivation<'a>(&self, id: &'a str) -> &'a str {
        match (self.0, id) {
            (OflazerDialect::Oflazer94, "NarrPart") => "PastPart",
            (OflazerDialect::Oflazer94, "AorPart") => "PresPart",
            (OflazerDialect::Starlang, "NotState") => "NotAbleState",
            _ => id,
        }
    }

    fn add_group(
        &self,
        result: &mut String,
        item: &Item,
        index: usize,
        group: &[Morpheme],
        next_derivation: Option<&str>,
    ) {
        let mut derivation = None;
        let pos;
        let ids;
        if index == 0 {
            pos = Some(item.primary_pos.as_str());
            ids = self::ids(&group[1..]);
            result.push_str(&self.tags(&[self.pos_name(&item.primary_pos)]));
            if let Some(secondary) = self.secondary_pos(item) {
                result.push_str(&self.tags(&[secondary]));
            }
        } else {
            let id = group[0].id.as_str();
            derivation = Some(id);
            let target = group.get(1).and_then(pos_of);
            ids = self::ids(&group[if target.is_some() { 2 } else { 1 }..]);
            if id == "WithoutBeingAbleToHaveDoneSo" && self.0 != OflazerDialect::Starlang {
                result.push_str("^DB");
                result.push_str(&self.tags(&["Verb", "Able", "Neg"]));
                result.push_str("^DB");
                result.push_str(&self.tags(&[self.pos_name("Adv"), "WithoutHavingDoneSo"]));
                return;
            }
            pos = self.add_derivation(result, id, target);
        }
        match pos {
            Some("Noun" | "Pron") => self.add_nominal(result, &ids),
            Some("Verb") => self.add_verbal(result, item, index, derivation, &ids, next_derivation),
            _ => result.push_str(&self.tags(&ids)),
        }
    }

    /// Writes the start of a derived group, and returns the part of speech whose
    /// suffixes the rest of the group has.
    fn add_derivation<'a>(
        &self,
        result: &mut String,
        derivation: &str,
        pos: Option<&'a str>,
    ) -> Option<&'a str> {
        let name = self.derivation(derivation);
        result.push_str("^DB");
        if self.treebank() {
            // A participle used as a noun, as in "gelenler", is an adjective first.
            if pos == Some("Noun") && matches!(derivation, "PresPart" | "NarrPart") {
                result.push_str(&self.tags(&["Adj", name]));
                result.push_str("^DB");
                result.push_str(&self.tags(&["Noun", "Zero"]));
                return pos;
            }
            // "-ki" makes a noun, as in "evdekiler", not a pronoun.
            if pos == Some("Pron") && derivation == "Rel" {
                result.push_str(&self.tags(&["Noun", "Rel"]));
                return Some("Noun");
            }
        }
        match pos {
            Some(pos) => result.push_str(&self.tags(&[self.pos_name(pos), name])),
            None => result.push_str(&self.tags(&[name])),
        }
        pos
    }

    /// Writes the agreement, possessive and case of a noun, with `Pnon` and `Nom` for
    /// the ones the word has no suffix for.
    fn add_nominal(&self, result: &mut String, ids: &[&str]) {
        let Some(agreement) = ids.iter().position(|id| AGREEMENT.contains(id)) else {
            result.push_str(&self.tags(ids));
            return;
        };
        let mut i = agreement + 1;
        let mut tags = ids[..i].to_vec();
        for (slot, missing) in [(&POSSESSIVES[..], "Pnon"), (&CASES[..], "Nom")] {
            match ids.get(i) {
                Some(id) if slot.contains(id) => {
                    tags.push(id);
                    i += 1;
                }
                _ => tags.push(missing),
            }
        }
        tags.extend_from_slice(&ids[i..]);
        result.push_str(&self.tags(&tags));
    }

    /// Writes the polarity, tenses and person of a verb.
    fn add_verbal(
        &self,
        result: &mut String,
        item: &Item,
        index: usize,
        derivation: Option<&str>,
        ids: &[&str],
        next_derivation: Option<&str>,
    ) {
        let starlang = self.0 == OflazerDialect::Starlang;
        let negative_verb = index == 0 && item.root == "değil";
        let copula = index == 0 && item.lemma == "imek";
        let mut ids = ids;
        match ids.first() {
            Some(&"Unable") => {
                result.push_str("^DB");
                result.push_str(&self.tags(&["Verb", "Able", "Neg"]));
                ids = &ids[1..];
            }
            Some(&"Neg") => {
                // "değil" is negative without a suffix, which only Starlang writes.
                if !negative_verb || starlang {
                    result.push_str(&self.tags(&["Neg"]));
                }
                ids = &ids[1..];
            }
            _ if !(negative_verb || copula || derivation == Some("Zero")) => {
                let continues_stem = next_derivation.is_some_and(|next| {
                    VERB_STEM_DERIVATIONS.contains(&next)
                        || (next == "WithoutBeingAbleToHaveDoneSo" && !starlang)
                });
                if !continues_stem {
                    result.push_str(&self.tags(&["Pos"]));
                }
            }
            _ => {}
        }

        let split = if self.treebank() {
            second_tense(ids)
        } else {
            None
        };
        if let Some(split) = split {
            let mut second = ids[split..].to_vec();
            if !second.iter().any(|id| AGREEMENT.contains(id)) {
                second.push("A3sg");
            }
            result.push_str(&self.verb_tags(&ids[..split]));
            result.push_str("^DB");
            result.push_str(&self.tags(&["Verb", "Zero"]));
            result.push_str(&self.verb_tags(&second));
            return;
        }
        result.push_str(&self.verb_tags(ids));
    }

    /// The tags of a verb's suffixes, with "-dir" before the third person it follows:
    /// `Cop+A3sg`.
    fn verb_tags(&self, ids: &[&str]) -> String {
        let mut tags = Vec::with_capacity(ids.len());
        let mut i = 0;
        while i < ids.len() {
            if ids[i] == "A3sg" && ids.get(i + 1) == Some(&"Cop") {
                tags.extend(["Cop", "A3sg"]);
                i += 2;
            } else {
                tags.push(ids[i]);
                i += 1;
            }
        }
        self.tags(&tags)
    }
}

/// The index of the tense that follows another one, such as the past in "geliyordu".
fn second_tense(ids: &[&str]) -> Option<usize> {
    let first = ids.iter().position(|id| TENSES.contains(id))?;
    ids[first + 1..]
        .iter()
        .position(|id| SECOND_TENSES.contains(id))
        .map(|i| first + 1 + i)
}

/// Python: `SegmentedFormatter.format`.
fn segmented(analysis: &WordAnalysis, plus: bool) -> String {
    let lemma = if analysis.item.primary_pos == "Punc" {
        format!("{}{}", analysis.stem, analysis.suffix)
    } else {
        root_lemma(analysis)
    };
    let mut parts = vec![lemma.as_str()];
    parts.extend(
        analysis.morphemes[1..]
            .iter()
            .filter(|m| !m.surface.is_empty())
            .map(|m| m.surface.as_str()),
    );
    parts.join(if plus { " + " } else { " " })
}
