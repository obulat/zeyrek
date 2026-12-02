//! Formats that write a word analysis as a string.
//!
//! [`Formatter`] is a format with its options, and [`Formatter::format`] returns the
//! string it writes for a [`WordAnalysis`]. [`Formatter::named`] returns the formatter
//! for a name such as `UD` or `oflazer`. [`Style`] is the grammar tradition of the
//! readable format.
//!
//! Each format writes the same strings as its formatter in `zeyrek/formatters.py`,
//! which the formatter parity tests check.

use std::collections::HashSet;

use crate::terms::{
    self, Term, COPULA, COPULA_AFTER_NOUN, COPULA_AFTER_TENSE, NUMBER_TERMS, PROPER_NOUN, TERMS,
};
use crate::words::{Morpheme, WordAnalysis};
use crate::POS_MORPHEMES;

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
/// Each informal morpheme id and the formal morpheme id it stands for. Both morphemes
/// of a pair have the same `derivational` flag. Python: `Morpheme.mapped_morpheme`.
const INFORMAL: [(&str, &str); 9] = [
    ("A1pl_Informal", "A1pl"),
    ("A1sg_Informal", "A1sg"),
    ("Prog1_Informal", "Prog1"),
    ("Fut_Informal", "Fut"),
    ("QuesSuffix_Informal", "Ques"),
    ("Neg_Informal", "Neg"),
    ("Unable_Informal", "Unable"),
    ("Opt_Informal", "Opt"),
    ("FutPart_Informal", "FutPart"),
];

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
        }
    }
}

/// The morphemes with the formal morpheme in place of each informal one.
fn formal(morphemes: &[Morpheme]) -> Vec<Morpheme> {
    morphemes
        .iter()
        .map(
            |morpheme| match INFORMAL.iter().find(|(id, _)| *id == morpheme.id) {
                Some(&(_, formal)) => Morpheme {
                    id: formal.to_owned(),
                    ..morpheme.clone()
                },
                None => morpheme.clone(),
            },
        )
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
    // An informal morpheme, such as the one in "geliyom", gets the features of the
    // formal morpheme it stands for.
    let analysis = WordAnalysis {
        morphemes: formal(&analysis.morphemes),
        ..analysis.clone()
    };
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
