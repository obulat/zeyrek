//! Builds the graph from the graph files, as `TurkishMorphotactics.make_states` and
//! `make_graph` in `zeyrek/morphotactics.py` do.

use std::collections::HashMap;

use crate::data::{
    Condition, Error, Graph, ItemRow, Lexicon, Morpheme, MorphemeId, State, StateId, Token,
    Transition,
};
use crate::phonetics;
use crate::source::{self, Argument, Expression, Statement};

/// Splits a suffix template as `SuffixTemplateTokenizer` in `zeyrek/morphotactics.py` does.
pub fn tokenize(template: &str) -> Result<Vec<Token>, String> {
    let mut chars = template.chars();
    let mut tokens = Vec::new();
    while let Some(c) = chars.next() {
        let mut next = || {
            chars
                .next()
                .ok_or_else(|| format!("template {template:?} ends with {c}"))
        };
        tokens.push(match c {
            '+' => match next()? {
                'I' => Token::IVowel,
                'A' => Token::AVowel,
                letter => Token::Append(letter),
            },
            '>' => Token::DevoiceFirst(next()?),
            '~' => Token::LastVoiced(next()?),
            '!' => Token::LastNotVoiced(next()?),
            'I' => Token::IVowel,
            'A' => Token::AVowel,
            letter => Token::Letter(letter),
        });
    }
    Ok(tokens)
}

/// Lowercases a letter as `tr.lower` does, with Turkish dotted and dotless i.
fn turkish_lower(c: char) -> char {
    match c {
        'I' => 'ı',
        'İ' => 'i',
        c => c.to_lowercase().next().unwrap_or(c),
    }
}

/// The condition that a template adds to its transition, as
/// `SuffixTransition.parse_conditions_from_template` does: a suffix that starts with a
/// vowel can't follow a root that expects a consonant, and the other way around.
fn template_condition(template: &str) -> Option<Condition> {
    let lower: Vec<char> = template.chars().map(turkish_lower).collect();
    let first = *lower.first()?;
    let not = |bit| Condition::Not(Box::new(Condition::HasPhoneticAttribute(bit)));
    let starts_with_vowel = phonetics::is_vowel(first);
    let mut condition = None;
    if first == '>' || !starts_with_vowel {
        condition = Some(not(phonetics::EXPECTS_VOWEL));
    }
    if (first == '+' && lower.len() > 2 && phonetics::is_vowel(lower[2])) || starts_with_vowel {
        condition = Some(not(phonetics::EXPECTS_CONSONANT));
    }
    condition
}

struct Builder<'a> {
    lexicon: &'a Lexicon,
    states: Vec<State>,
    state_names: HashMap<String, StateId>,
    morphemes: Vec<Morpheme>,
    morpheme_ids: HashMap<String, MorphemeId>,
    root_attributes: HashMap<&'a str, u32>,
}

impl Builder<'_> {
    fn morpheme(&mut self, id: &str) -> MorphemeId {
        if let Some(&morpheme) = self.morpheme_ids.get(id) {
            return morpheme;
        }
        let morpheme = self.morphemes.len() as MorphemeId;
        self.morphemes.push(Morpheme { id: id.to_owned() });
        self.morpheme_ids.insert(id.to_owned(), morpheme);
        morpheme
    }

    fn state(&self, name: &str) -> Result<StateId, String> {
        self.state_names
            .get(name)
            .copied()
            .ok_or_else(|| format!("unknown state {name:?}"))
    }

    fn item(&self, id: &str) -> Option<ItemRow> {
        self.lexicon.rows_by_id.get(id).copied()
    }

    fn root_attribute(&self, name: &str) -> Option<u64> {
        self.root_attributes.get(name).map(|&bit| 1 << bit)
    }

    fn build(
        &mut self,
        expression: &Expression,
        named: &HashMap<String, Condition>,
    ) -> Result<Condition, String> {
        Ok(match expression {
            Expression::And(left, right) => {
                Condition::And(vec![self.build(left, named)?, self.build(right, named)?])
            }
            Expression::Or(left, right) => {
                Condition::Or(vec![self.build(left, named)?, self.build(right, named)?])
            }
            Expression::Not(operand) => Condition::Not(Box::new(self.build(operand, named)?)),
            Expression::Name(name) => self.name(name, named)?,
            Expression::Call(name, arguments) => self.call(name, arguments)?,
        })
    }

    /// A named condition, an attribute, or a condition class without fields, in the
    /// order `ConditionBuilder.name` in `zeyrek/graph_source.py` tries them.
    fn name(&self, name: &str, named: &HashMap<String, Condition>) -> Result<Condition, String> {
        if let Some(condition) = named.get(name) {
            return Ok(condition.clone());
        }
        if let Some(bit) = phonetics::NAMES.iter().position(|n| *n == name) {
            return Ok(Condition::HasPhoneticAttribute(1 << bit));
        }
        if let Some(mask) = self.root_attribute(name) {
            return Ok(Condition::HasAnyRootAttribute(mask));
        }
        Ok(match name {
            "HasTail" => Condition::HasTail,
            "HasAnySuffixSurface" => Condition::HasAnySuffixSurface,
            "HasDerivation" => Condition::HasDerivation,
            "NoSurfaceAfterDerivation" => Condition::NoSurfaceAfterDerivation,
            _ => return Err(format!("unknown condition {name:?}")),
        })
    }

    fn call(&mut self, name: &str, arguments: &[Argument]) -> Result<Condition, String> {
        let names = || -> Result<Vec<&str>, String> {
            arguments
                .iter()
                .map(|argument| match argument {
                    Argument::Name(name) => Ok(name.as_str()),
                    Argument::String(s) => Err(format!("{s:?} should be a name")),
                })
                .collect()
        };
        let strings = || -> Result<Vec<String>, String> {
            arguments
                .iter()
                .map(|argument| match argument {
                    Argument::String(s) => Ok(s.clone()),
                    Argument::Name(n) => Err(format!("{n:?} should be a string")),
                })
                .collect()
        };
        let one = |values: Vec<&str>| -> Result<String, String> {
            match values.as_slice() {
                [value] => Ok((*value).to_owned()),
                _ => Err(format!("{name} takes one argument")),
            }
        };
        let states = |values: Vec<&str>| -> Result<Vec<StateId>, String> {
            values.iter().map(|value| self.state(value)).collect()
        };
        let condition = match name {
            "PreviousStateIs" => Condition::PreviousStateIs(states(vec![&one(names()?)?])?[0]),
            "PreviousStateIsNot" => {
                Condition::PreviousStateIsNot(states(vec![&one(names()?)?])?[0])
            }
            "LastDerivationIs" => Condition::LastDerivationIsAny(states(vec![&one(names()?)?])?),
            "PreviousStateIsAny" => Condition::PreviousStateIsAny(states(names()?)?),
            "LastDerivationIsAny" => Condition::LastDerivationIsAny(states(names()?)?),
            "CurrentGroupContainsAny" => Condition::CurrentGroupContainsAny(states(names()?)?),
            "PreviousGroupContains" => Condition::PreviousGroupContains(states(names()?)?),
            "RootSurfaceIs" => {
                let mut surfaces = strings()?;
                if surfaces.len() != 1 {
                    return Err(format!("{name} takes one argument"));
                }
                Condition::RootSurfaceIsAny(vec![surfaces.remove(0)])
            }
            "RootSurfaceIsAny" => Condition::RootSurfaceIsAny(strings()?),
            "DictionaryItemIs" => Condition::DictionaryItemIs(self.item(&one(names()?)?)),
            // As `DictionaryItemIsAny` does, it leaves out items the lexicon doesn't have.
            "DictionaryItemIsAny" => Condition::DictionaryItemIsAny(
                names()?.iter().filter_map(|id| self.item(id)).collect(),
            ),
            "HasRootAttribute" | "HasAnyRootAttribute" => {
                let mut mask = 0;
                for attribute in names()? {
                    mask |= self
                        .root_attribute(attribute)
                        .ok_or_else(|| format!("unknown root attribute {attribute:?}"))?;
                }
                Condition::HasAnyRootAttribute(mask)
            }
            "HasPhoneticAttribute" => {
                let attribute = one(names()?)?;
                match phonetics::NAMES.iter().position(|n| *n == attribute) {
                    Some(bit) => Condition::HasPhoneticAttribute(1 << bit),
                    None => return Err(format!("unknown phonetic attribute {attribute:?}")),
                }
            }
            "SecondaryPosIs" => {
                let pos = one(names()?)?;
                match self.lexicon.secondary_pos.get(&pos) {
                    Some(value) => Condition::SecondaryPosIs(value.clone()),
                    None => return Err(format!("unknown secondary part of speech {pos:?}")),
                }
            }
            "PreviousMorphemeIs" => {
                let id = one(names()?)?;
                Condition::PreviousMorphemeIs(self.morpheme(&id))
            }
            "HasTailSequence"
            | "ContainsMorphemeSequence"
            | "ContainsMorpheme"
            | "PreviousMorphemeIsAny"
            | "PreviousGroupContainsMorpheme" => {
                let morphemes = names()?.iter().map(|id| self.morpheme(id)).collect();
                match name {
                    "HasTailSequence" => Condition::HasTailSequence(morphemes),
                    "ContainsMorphemeSequence" => Condition::ContainsMorphemeSequence(morphemes),
                    "ContainsMorpheme" => Condition::ContainsMorpheme(morphemes),
                    "PreviousMorphemeIsAny" => Condition::PreviousMorphemeIsAny(morphemes),
                    _ => Condition::PreviousGroupContainsMorpheme(morphemes),
                }
            }
            "HasTail" | "HasAnySuffixSurface" | "HasDerivation" | "NoSurfaceAfterDerivation" => {
                return Err(format!("{name} takes none"))
            }
            _ => return Err(format!("unknown condition class {name:?}")),
        };
        Ok(condition)
    }
}

impl Graph {
    /// Builds the graph from the files, each a name and its text, and points the
    /// lexicon's stems at its states. The informal graph is the formal file and then
    /// the informal one.
    pub fn build(
        files: &[(&str, &str)],
        lexicon: &mut Lexicon,
        stem_states: &[String],
    ) -> Result<Graph, Error> {
        let parsed: Vec<(&str, Vec<Statement>)> = files
            .iter()
            .map(|(name, text)| {
                source::parse(text)
                    .map(|statements| (*name, statements))
                    .map_err(|e| Error(format!("{name}, {e}")))
            })
            .collect::<Result<_, _>>()?;
        let mut builder = Builder {
            lexicon,
            states: Vec::new(),
            state_names: HashMap::new(),
            morphemes: Vec::new(),
            morpheme_ids: HashMap::new(),
            root_attributes: lexicon
                .root_attributes
                .iter()
                .enumerate()
                .map(|(i, a)| (a.as_str(), i as u32))
                .collect(),
        };

        for (file, statements) in &parsed {
            for statement in statements {
                if let Statement::State {
                    name,
                    morpheme,
                    terminal,
                    derivative,
                    pos_root,
                    id,
                    line,
                } = statement
                {
                    if builder.state_names.contains_key(name) {
                        return Err(Error(format!(
                            "{file}, line {line}: state {name:?} is defined twice"
                        )));
                    }
                    let morpheme = builder.morpheme(morpheme);
                    builder
                        .state_names
                        .insert(name.clone(), builder.states.len() as StateId);
                    builder.states.push(State {
                        id: id.clone(),
                        morpheme,
                        terminal: *terminal,
                        derivative: *derivative,
                        pos_root: *pos_root,
                        outgoing: Vec::new(),
                    });
                }
            }
        }

        for (file, statements) in &parsed {
            let mut named: HashMap<String, Condition> = HashMap::new();
            for statement in statements {
                let located =
                    |line: usize| move |e: String| Error(format!("{file}, line {line}: {e}"));
                match statement {
                    Statement::State { .. } => {}
                    Statement::Condition {
                        name,
                        expression,
                        line,
                    } => {
                        let condition =
                            builder.build(expression, &named).map_err(located(*line))?;
                        named.insert(name.clone(), condition);
                    }
                    Statement::Transitions {
                        sources,
                        transitions,
                    } => {
                        for source in sources {
                            for transition in transitions {
                                let built = (|| -> Result<(StateId, Transition), String> {
                                    let from = builder.state(source)?;
                                    let to = builder.state(&transition.target)?;
                                    let user = match &transition.condition {
                                        Some(expression) => {
                                            Some(builder.build(expression, &named)?)
                                        }
                                        None => None,
                                    };
                                    let condition =
                                        match (template_condition(&transition.template), user) {
                                            (Some(t), Some(u)) => Some(Condition::And(vec![t, u])),
                                            (t, u) => t.or(u),
                                        };
                                    let tokens = tokenize(&transition.template)?;
                                    Ok((
                                        from,
                                        Transition {
                                            to,
                                            tokens,
                                            condition,
                                        },
                                    ))
                                })()
                                .map_err(located(transition.line))?;
                                builder.states[built.0 as usize].outgoing.push(built.1);
                            }
                        }
                    }
                    Statement::Copy {
                        source,
                        target,
                        line,
                    } => {
                        let source = builder.state(source).map_err(located(*line))?;
                        let target = builder.state(target).map_err(located(*line))?;
                        let copies = builder.states[source as usize].outgoing.clone();
                        builder.states[target as usize].outgoing.extend(copies);
                    }
                    Statement::Remove {
                        morpheme,
                        source,
                        line,
                    } => {
                        let source = builder.state(source).map_err(located(*line))?;
                        let morpheme = builder.morpheme(morpheme);
                        let states = &builder.states;
                        let kept: Vec<Transition> = states[source as usize]
                            .outgoing
                            .iter()
                            .filter(|t| states[t.to as usize].morpheme != morpheme)
                            .cloned()
                            .collect();
                        builder.states[source as usize].outgoing = kept;
                    }
                }
            }
        }

        let ids: HashMap<&str, StateId> = builder
            .states
            .iter()
            .enumerate()
            .map(|(i, state)| (state.id.as_str(), i as StateId))
            .collect();
        let stem_states: Vec<StateId> = stem_states
            .iter()
            .map(|id| {
                ids.get(id.as_str()).copied().ok_or_else(|| {
                    Error(format!(
                        "a stem refers to state {id:?}, which isn't in the graph"
                    ))
                })
            })
            .collect::<Result<_, _>>()?;
        let skipped_morphemes = ["Nom", "Pnon"]
            .iter()
            .map(|id| {
                builder
                    .morpheme_ids
                    .get(*id)
                    .copied()
                    .ok_or_else(|| Error(format!("the graph has no morpheme {id}")))
            })
            .collect::<Result<_, _>>()?;
        let Builder {
            states, morphemes, ..
        } = builder;
        for (stem, state) in lexicon.stems.iter_mut().zip(stem_states) {
            stem.state = state;
        }
        Ok(Graph {
            morphemes,
            states,
            skipped_morphemes,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn templates_split_into_tokens() {
        assert_eq!(
            tokenize("+yIm").unwrap(),
            vec![Token::Append('y'), Token::IVowel, Token::Letter('m')]
        );
        assert_eq!(
            tokenize(">dA~k").unwrap(),
            vec![
                Token::DevoiceFirst('d'),
                Token::AVowel,
                Token::LastVoiced('k')
            ]
        );
        assert!(tokenize("ye!").is_err());
    }

    #[test]
    fn templates_add_conditions_on_the_letter_they_start_with() {
        let expects = |template| match template_condition(template) {
            Some(Condition::Not(inner)) => match *inner {
                Condition::HasPhoneticAttribute(bit) => Some(bit),
                _ => None,
            },
            _ => None,
        };
        assert_eq!(expects("lAr"), Some(phonetics::EXPECTS_VOWEL));
        assert_eq!(expects("Im"), Some(phonetics::EXPECTS_CONSONANT));
        assert_eq!(expects("+yIm"), Some(phonetics::EXPECTS_CONSONANT));
        assert_eq!(expects("+Im"), Some(phonetics::EXPECTS_VOWEL));
        assert_eq!(expects("+yAcA"), Some(phonetics::EXPECTS_CONSONANT));
        assert_eq!(expects(">cI"), Some(phonetics::EXPECTS_VOWEL));
        assert!(template_condition("").is_none());
    }
}
