//! Builds the graph from the graph files, as `TurkishMorphotactics.make_states` and
//! `make_graph` in `zeyrek/morphotactics.py` do.

use std::collections::HashMap;

use crate::data::{
    Condition, Error, Graph, ItemRow, Lexicon, Morpheme, MorphemeId, State, StateId, Token,
    Transition,
};
use crate::phonetics;
use crate::source::{self, Argument, Expression, Statement, TransitionDefinition};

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

/// The formal morpheme id that the informal morpheme `id` stands for, such as `Prog1`
/// for `Prog1_Informal`, or `None` for a formal morpheme. Python: `Morpheme.formal`.
pub(crate) fn formal_morpheme(id: &str) -> Option<&'static str> {
    INFORMAL
        .iter()
        .find(|(informal, _)| *informal == id)
        .map(|&(_, formal)| formal)
}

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
    let optional_then_vowel = first == '+'
        && lower
            .iter()
            .skip(1)
            .take(2)
            .any(|&c| phonetics::is_vowel(c));
    if optional_then_vowel || starts_with_vowel {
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

/// The bit of a phonetic attribute, by its name.
fn phonetic_attribute(name: &str) -> Option<u64> {
    phonetics::NAMES
        .iter()
        .position(|n| *n == name)
        .map(|bit| 1 << bit)
}

fn argument_names(arguments: &[Argument]) -> Result<Vec<&str>, String> {
    arguments
        .iter()
        .map(|argument| match argument {
            Argument::Name(name) => Ok(name.as_str()),
            Argument::String(s) => Err(format!("{s:?} should be a name")),
        })
        .collect()
}

fn argument_strings(arguments: &[Argument]) -> Result<Vec<String>, String> {
    arguments
        .iter()
        .map(|argument| match argument {
            Argument::String(s) => Ok(s.clone()),
            Argument::Name(n) => Err(format!("{n:?} should be a string")),
        })
        .collect()
}

/// The only value of a condition class that takes one argument.
fn single<T>(class: &str, values: Vec<T>) -> Result<T, String> {
    match <[T; 1]>::try_from(values) {
        Ok([value]) => Ok(value),
        Err(_) => Err(format!("{class} takes one argument")),
    }
}

impl Builder<'_> {
    /// The morpheme of a state, added the first time a state names it.
    fn add_morpheme(&mut self, id: &str) -> MorphemeId {
        if let Some(&morpheme) = self.morpheme_ids.get(id) {
            return morpheme;
        }
        let morpheme = self.morphemes.len() as MorphemeId;
        self.morphemes.push(Morpheme { id: id.to_owned() });
        self.morpheme_ids.insert(id.to_owned(), morpheme);
        morpheme
    }

    /// A morpheme that a state names, as `TurkishMorphotactics.morpheme` finds it.
    fn morpheme(&self, id: &str) -> Result<MorphemeId, String> {
        self.morpheme_ids
            .get(id)
            .copied()
            .ok_or_else(|| format!("unknown morpheme {id:?}"))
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
        &self,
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
        if let Some(bit) = phonetic_attribute(name) {
            return Ok(Condition::HasPhoneticAttribute(bit));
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

    fn call(&self, name: &str, arguments: &[Argument]) -> Result<Condition, String> {
        use Condition as C;
        let one_name = || single(name, argument_names(arguments)?);
        let states = || -> Result<Vec<StateId>, String> {
            argument_names(arguments)?
                .into_iter()
                .map(|state| self.state(state))
                .collect()
        };
        let morphemes = || -> Result<Vec<MorphemeId>, String> {
            argument_names(arguments)?
                .into_iter()
                .map(|id| self.morpheme(id))
                .collect()
        };
        Ok(match name {
            "PreviousStateIs" => C::PreviousStateIs(self.state(one_name()?)?),
            "PreviousStateIsNot" => C::PreviousStateIsNot(self.state(one_name()?)?),
            "LastDerivationIs" => C::LastDerivationIsAny(vec![self.state(one_name()?)?]),
            "PreviousStateIsAny" => C::PreviousStateIsAny(states()?),
            "LastDerivationIsAny" => C::LastDerivationIsAny(states()?),
            "CurrentGroupContainsAny" => C::CurrentGroupContainsAny(states()?),
            "PreviousGroupContains" => C::PreviousGroupContains(states()?),
            "RootSurfaceIs" => {
                C::RootSurfaceIsAny(vec![single(name, argument_strings(arguments)?)?])
            }
            "RootSurfaceIsAny" => C::RootSurfaceIsAny(argument_strings(arguments)?),
            "DictionaryItemIs" => C::DictionaryItemIs(self.item(one_name()?)),
            // As `DictionaryItemIsAny` does, it leaves out items the lexicon doesn't have.
            "DictionaryItemIsAny" => C::DictionaryItemIsAny(
                argument_names(arguments)?
                    .into_iter()
                    .filter_map(|id| self.item(id))
                    .collect(),
            ),
            "HasRootAttribute" | "HasAnyRootAttribute" => {
                let mut mask = 0;
                for attribute in argument_names(arguments)? {
                    mask |= self
                        .root_attribute(attribute)
                        .ok_or_else(|| format!("unknown root attribute {attribute:?}"))?;
                }
                C::HasAnyRootAttribute(mask)
            }
            "HasPhoneticAttribute" => {
                let attribute = one_name()?;
                let bit = phonetic_attribute(attribute)
                    .ok_or_else(|| format!("unknown phonetic attribute {attribute:?}"))?;
                C::HasPhoneticAttribute(bit)
            }
            "SecondaryPosIs" => {
                let pos = one_name()?;
                let value = self
                    .lexicon
                    .secondary_pos
                    .get(pos)
                    .ok_or_else(|| format!("unknown secondary part of speech {pos:?}"))?;
                C::SecondaryPosIs(value.clone())
            }
            "PreviousMorphemeIs" => C::PreviousMorphemeIs(self.morpheme(one_name()?)?),
            "HasTailSequence" => C::HasTailSequence(morphemes()?),
            "ContainsMorphemeSequence" => C::ContainsMorphemeSequence(morphemes()?),
            "ContainsMorpheme" => C::ContainsMorpheme(morphemes()?),
            "PreviousMorphemeIsAny" => C::PreviousMorphemeIsAny(morphemes()?),
            "PreviousGroupContainsMorpheme" => C::PreviousGroupContainsMorpheme(morphemes()?),
            "HasTail" | "HasAnySuffixSurface" | "HasDerivation" | "NoSurfaceAfterDerivation" => {
                return Err(format!("{name} takes none"));
            }
            _ => return Err(format!("unknown condition class {name:?}")),
        })
    }

    /// A transition of a `from` statement: its source state, and the transition with
    /// the template's condition and the one the file gives it.
    fn transition(
        &self,
        source: &str,
        definition: &TransitionDefinition,
        named: &HashMap<String, Condition>,
    ) -> Result<(StateId, Transition), String> {
        let from = self.state(source)?;
        let to = self.state(&definition.target)?;
        let given = definition
            .condition
            .as_ref()
            .map(|expression| self.build(expression, named))
            .transpose()?;
        let condition = match (template_condition(&definition.template), given) {
            (Some(template), Some(given)) => Some(Condition::And(vec![template, given])),
            (template, given) => template.or(given),
        };
        let tokens = tokenize(&definition.template)?;
        Ok((
            from,
            Transition {
                to,
                tokens,
                condition,
            },
        ))
    }
}

impl Graph {
    /// The morpheme with this id, if a state of the graph has it.
    pub fn morpheme(&self, id: &str) -> Option<MorphemeId> {
        self.morpheme_ids.get(id).copied()
    }

    /// Builds the graph from the files, each a name and its text, and finds the state
    /// of each stem, from the state ids of the lexicon cache. The informal graph is
    /// the formal file and then the informal one.
    pub fn build(
        files: &[(&str, &str)],
        lexicon: &Lexicon,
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
                    let morpheme = builder.add_morpheme(morpheme);
                    builder
                        .state_names
                        .insert(name.clone(), builder.states.len() as StateId);
                    builder.states.push(State {
                        name: name.clone(),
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
                            for definition in transitions {
                                let (from, transition) = builder
                                    .transition(source, definition, &named)
                                    .map_err(located(definition.line))?;
                                builder.states[from as usize].outgoing.push(transition);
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
                        let morpheme = builder.morpheme(morpheme).map_err(located(*line))?;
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
        let stem_states = stem_states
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
            .map(|id| builder.morpheme(id).map_err(Error))
            .collect::<Result<_, _>>()?;
        let Builder {
            states,
            morphemes,
            morpheme_ids,
            ..
        } = builder;
        Ok(Graph {
            morphemes,
            morpheme_ids,
            states,
            stem_states,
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
        assert_eq!(expects("+Im"), Some(phonetics::EXPECTS_CONSONANT));
        assert_eq!(expects("+yAcA"), Some(phonetics::EXPECTS_CONSONANT));
        assert_eq!(expects(">cI"), Some(phonetics::EXPECTS_VOWEL));
        assert!(template_condition("").is_none());
    }
}
