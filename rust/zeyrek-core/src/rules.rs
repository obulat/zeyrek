//! zeyrek's rules around the disambiguation model, as `drop_lowercase_proper_nouns`
//! and `agreement_rules` in `zeyrek/disambiguation.py` apply them. Zemberek doesn't
//! have them.
//!
//! The analyses of each word are a list of indexes into its analyses, so that a rule
//! that keeps only some of them keeps their order.

use crate::disambiguation::Word;

const NOMINALIZERS: [&str; 5] = ["PastPart", "FutPart", "Inf2", "Inf3", "NotState"];
const THIRD_PERSON_POSSESSIVES: [&str; 2] = ["P3sg", "P3pl"];
const FIRST_AND_SECOND_PERSONS: [&str; 4] = ["A1sg", "A2sg", "A1pl", "A2pl"];
const CLAUSE_PUNCTUATION: [&str; 9] = [".", ",", ";", ":", "!", "?", "(", ")", "\""];

/// The indexes of the analyses of each word, without the proper-noun analyses of a
/// word written in lowercase when it has others. The rule is only used when the
/// sentence has capital letters, as in all-lowercase text the case of a word says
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

/// A third-person genitive, such as "memurumuzun" or "Hareketinin", or an unknown
/// word with a genitive after an apostrophe, such as "H.T.'nin".
fn is_genitive(token: &str, analysis: Option<&Word>) -> bool {
    match analysis {
        Some(word) => last(word) == "Gen" && !has(word, &FIRST_AND_SECOND_PERSONS),
        None => has_unknown_genitive(token),
    }
}

/// Whether a word ends as the pattern `['’]n?[ıiuü]n$` matches.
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

/// A verb made a noun, with a possessive, such as "durdurduğu" or "olması".
fn is_possessed_clause(analysis: Option<&Word>) -> bool {
    analysis.is_some_and(|word| has(word, &NOMINALIZERS) && has(word, &THIRD_PERSON_POSSESSIVES))
}

fn is_possessive(analysis: Option<&Word>) -> bool {
    analysis.is_some_and(|word| has(word, &THIRD_PERSON_POSSESSIVES))
}

/// Punctuation or a finite verb.
fn ends_clause(token: &str, analysis: Option<&Word>) -> bool {
    CLAUSE_PUNCTUATION.contains(&token) || analysis.is_some_and(|word| word.pos == "Verb")
}

/// Whether the analyses differ only in a last -I being Acc or P3sg.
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

/// Whether the clause before the word at `i` has a third-person genitive that no
/// word has taken. The word right after a genitive takes it when it's possessive, as
/// "yardımı" in "vatandaşların yardımı", and so does a verb made a noun with a
/// possessive, such as "durdurduğu" or "olduğu".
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

/// Whether a verb comes after the word at `i`: a verb, a participle or a converb,
/// not a noun made from a verb, or a noun with "etmek", as in "iddia edilen".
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
/// possessive: "yap|tık→Noun+A3sg+ları:P3pl" for "yap|tık→Adj+ları:P3pl".
fn same_participle_noun(adjective: &Word, other: &Word) -> bool {
    let a = adjective.morphemes.iter().filter(|id| *id != "Adj");
    let b = other
        .morphemes
        .iter()
        .filter(|id| *id != "Noun" && *id != "A3sg");
    other.item == adjective.item && other.pos == "Noun" && last(adjective) == last(other) && a.eq(b)
}

/// Corrects choices that depend on words further away than the model sees, as
/// `agreement_rules` does. `candidates` are the indexes of the analyses of each word
/// that the search chose from, and `best` its choices. Returns the candidates with
/// the corrected words limited to their right readings, for a second search, or
/// `None` if nothing changes.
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
        // A verb made a noun, as in "yapılmadığı için", has its own subject.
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
