//! Rules that narrow the analyses the disambiguation model chooses from, and correct
//! its choices.
//!
//! [`drop_lowercase_proper_nouns`] runs before the model's search. It returns the
//! indexes of the analyses of each word to search. [`agreement_rules`] runs after the
//! search. It returns the candidates narrowed by grammatical agreement, for a second
//! search, or `None` if no choice changes.
//!
//! These rules are zeyrek's own and aren't in Zemberek. Python:
//! `drop_lowercase_proper_nouns` and `agreement_rules` in `zeyrek/disambiguation.py`.
//!
//! The rules work on indexes into each word's analyses, so a rule that keeps only some
//! analyses keeps them in their order.

use crate::disambiguation::Word;

const NOMINALIZERS: [&str; 5] = ["PastPart", "FutPart", "Inf2", "Inf3", "NotState"];
const THIRD_PERSON_POSSESSIVES: [&str; 2] = ["P3sg", "P3pl"];
const FIRST_AND_SECOND_PERSONS: [&str; 4] = ["A1sg", "A2sg", "A1pl", "A2pl"];
const CLAUSE_PUNCTUATION: [&str; 9] = [".", ",", ";", ":", "!", "?", "(", ")", "\""];

/// Returns the indexes of the analyses of each word. A word that starts with a
/// lowercase letter loses its proper-noun analyses if it has others. If no token has a
/// capital letter, every analysis is kept, because the case of a word then says
/// nothing.
pub fn drop_lowercase_proper_nouns(tokens: &[&str], analyses: &[Vec<&Word>]) -> Vec<Vec<usize>> {
    let every = |word: &Vec<&Word>| (0..word.len()).collect::<Vec<usize>>();
    if !tokens
        .iter()
        .any(|token| token.chars().any(char::is_uppercase))
    {
        return analyses.iter().map(every).collect();
    }
    tokens
        .iter()
        .zip(analyses)
        .map(|(token, word)| {
            if token.chars().next().is_some_and(char::is_lowercase) {
                let common: Vec<usize> =
                    (0..word.len()).filter(|&k| !word[k].proper_noun).collect();
                if !common.is_empty() {
                    return common;
                }
            }
            every(word)
        })
        .collect()
}

fn has(word: &Word, ids: &[&str]) -> bool {
    word.morphemes.iter().any(|id| ids.contains(&id.as_str()))
}

fn last(word: &Word) -> &str {
    word.morphemes.last().map_or("", String::as_str)
}

/// Whether a word is a third-person genitive, such as "memurumuzun" or "Hareketinin".
/// A word without an analysis is one if it ends in an apostrophe and a genitive suffix,
/// such as "H.T.'nin".
fn is_genitive(token: &str, analysis: Option<&Word>) -> bool {
    match analysis {
        Some(word) => last(word) == "Gen" && !has(word, &FIRST_AND_SECOND_PERSONS),
        None => has_unknown_genitive(token),
    }
}

/// Whether a word ends in an apostrophe and a genitive suffix, such as "ABD'nin" or
/// "X'in". Python matches these with `['’]n?[ıiuü]n$`.
fn has_unknown_genitive(token: &str) -> bool {
    let mut chars = token.chars().rev();
    if chars.next() != Some('n') || !matches!(chars.next(), Some('ı' | 'i' | 'u' | 'ü')) {
        return false;
    }
    match chars.next() {
        Some('\'' | '’') => true,
        Some('n') => matches!(chars.next(), Some('\'' | '’')),
        _ => false,
    }
}

/// Whether a word is a verb made into a noun with a third-person possessive, such as
/// "durdurduğu" or "olması".
fn is_possessed_clause(analysis: Option<&Word>) -> bool {
    analysis.is_some_and(|word| has(word, &NOMINALIZERS) && has(word, &THIRD_PERSON_POSSESSIVES))
}

fn is_possessive(analysis: Option<&Word>) -> bool {
    analysis.is_some_and(|word| has(word, &THIRD_PERSON_POSSESSIVES))
}

/// Whether a word ends a clause. A mark in `CLAUSE_PUNCTUATION` does, and so does a
/// word whose analysis is a verb.
fn ends_clause(token: &str, analysis: Option<&Word>) -> bool {
    CLAUSE_PUNCTUATION.contains(&token) || analysis.is_some_and(|word| word.pos == "Verb")
}

/// Whether two analyses of the same item differ only in their last morpheme, which is
/// Acc in one and P3sg in the other.
fn acc_or_p3sg(analysis: &Word, other: &Word) -> bool {
    let (Some((a, a_rest)), Some((b, b_rest))) = (
        analysis.morphemes.split_last(),
        other.morphemes.split_last(),
    ) else {
        return false;
    };
    analysis.item == other.item
        && a_rest == b_rest
        && matches!((a.as_str(), b.as_str()), ("Acc", "P3sg") | ("P3sg", "Acc"))
}

/// Whether the clause before the word at `i` has a third-person genitive that no word
/// has taken. A possessive word right after a genitive takes it, as "yardımı" in
/// "vatandaşların yardımı". A verb made into a noun with a possessive, such as
/// "durdurduğu" or "olduğu", takes one too.
fn has_free_genitive(tokens: &[&str], best: &[Option<&Word>], i: usize) -> bool {
    let mut start = i;
    while start > 0 && !ends_clause(tokens[start - 1], best[start - 1]) {
        start -= 1;
    }
    let mut free = 0;
    for j in start..i {
        if is_genitive(tokens[j], best[j]) {
            free += 1;
        } else if free > 0
            && (is_possessed_clause(best[j])
                || (is_genitive(tokens[j - 1], best[j - 1]) && is_possessive(best[j])))
        {
            free -= 1;
        }
    }
    free > 0
}

/// Whether a verb comes right after the word at `i`. The next word counts if its
/// analysis is verbal and not a noun, such as a verb, a participle or a converb. A
/// noun followed by a form of "etmek" counts too, as in "iddia edilen".
fn verb_follows(best: &[Option<&Word>], i: usize) -> bool {
    let is_verb =
        |analysis: Option<&Word>| analysis.is_some_and(|word| word.is_verb && word.pos != "Noun");
    let following = &best[(i + 1).min(best.len())..(i + 3).min(best.len())];
    if following.first().is_some_and(|&first| is_verb(first)) {
        return true;
    }
    following.len() == 2
        && following[0].is_some_and(|word| word.pos == "Noun")
        && is_verb(following[1])
        && following[1].is_some_and(|word| word.lemma == "etmek")
}

/// Whether `other` is the noun reading of the participle `adjective`, with the same
/// possessive. For example, "yap|tık→Noun+A3sg+ları:P3pl" is the noun reading of
/// "yap|tık→Adj+ları:P3pl".
fn same_participle_noun(adjective: &Word, other: &Word) -> bool {
    let a = adjective.morphemes.iter().filter(|id| *id != "Adj");
    let b = other
        .morphemes
        .iter()
        .filter(|id| *id != "Noun" && *id != "A3sg");
    other.item == adjective.item && other.pos == "Noun" && last(adjective) == last(other) && a.eq(b)
}

/// Corrects choices that depend on words further away than the model's features reach.
/// An accusative is read as a third-person possessive instead when the clause before
/// it has a genitive that no word has taken. A participle used as an adjective is read
/// as a noun instead when a verb follows it.
///
/// `candidates` has, for each word, the indexes of the analyses the search chose from,
/// and `best` has the index it chose. Returns the candidates with each corrected word
/// limited to its right readings, for a second search, or `None` if no choice changes.
pub fn agreement_rules(
    tokens: &[&str],
    analyses: &[Vec<&Word>],
    candidates: &[Vec<usize>],
    best: &[Option<usize>],
) -> Option<Vec<Vec<usize>>> {
    let chosen: Vec<Option<&Word>> = best
        .iter()
        .enumerate()
        .map(|(i, choice)| choice.map(|k| analyses[i][k]))
        .collect();
    let mut result = candidates.to_vec();
    let mut changed = false;
    for (i, choice) in chosen.iter().enumerate() {
        let Some(choice) = *choice else {
            continue;
        };
        let keep = |result: &mut Vec<usize>, rule: &dyn Fn(&Word) -> bool| {
            let kept: Vec<usize> = candidates[i]
                .iter()
                .copied()
                .filter(|&k| rule(analyses[i][k]))
                .collect();
            if !kept.is_empty() {
                *result = kept;
            }
        };
        // A verb made into a noun, as in "yapılmadığı için", has its own subject, so
        // its accusative stays.
        if last(choice) == "Acc"
            && !is_possessed_clause(Some(choice))
            && has_free_genitive(tokens, &chosen, i)
        {
            keep(&mut result[i], &|other| acc_or_p3sg(choice, other));
        }
        if has(choice, &["PastPart", "FutPart"]) && choice.pos == "Adj" && verb_follows(&chosen, i)
        {
            keep(&mut result[i], &|other| same_participle_noun(choice, other));
        }
        changed |= result[i].len() != candidates[i].len();
    }
    changed.then_some(result)
}

#[cfg(test)]
mod tests {
    use super::has_unknown_genitive;

    #[test]
    fn unknown_genitives_are_the_ones_the_python_pattern_finds() {
        for genitive in ["H.T.'nin", "ABD'nin", "X'in", "Y’nün", "Z'un", "'nın"] {
            assert!(has_unknown_genitive(genitive), "{genitive}");
        }
        for other in ["H.T.'den", "kitabın", "'nnin", "nin", "'n", "'nı", ""] {
            assert!(!has_unknown_genitive(other), "{other}");
        }
    }
}
