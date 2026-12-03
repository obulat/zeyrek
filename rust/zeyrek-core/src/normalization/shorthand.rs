//! Candidates for chat shorthands: curated ones ("slm" for "selam", "tsk" for
//! "teşekkür"), shorthand stems with suffixes ("arkdşlr" for "arkadaşlar") and words
//! written without their vowels, found by their consonant skeleton.
//! Zemberek: `ShorthandExpander`.

use std::collections::HashMap;

use super::generator::{Generator, SlotDraftBuilder, count_diacritic_diffs, weighted_edit_cost};
use super::knowledge::Knowledge;
use super::morph::{MorphSupport, strips_explicit_stem_diacritic};
use super::rewrite::{squeeze_runs, squeeze_trailing_run};
use super::types::{
    SRC_CLITIC_SPLIT, SRC_ELONGATION, SRC_FORMAL_MORPH, SRC_SHORTHAND, char_at, is_upper, len, sub,
    to_ascii, tr_capitalize, tr_lower, tr_upper,
};
use crate::turkish::is_vowel;

/// Curated chat shorthands and their expansions, lowercase keys.
const CURATED_CHAT_SHORTHANDS: &[(&str, &str)] = &[
    // Greetings and farewells
    ("slm", "selam"),
    ("slmlar", "selamlar"),
    ("slmlr", "selamlar"),
    ("mrb", "merhaba"),
    ("mrhb", "merhaba"),
    ("mrblar", "merhabalar"),
    ("mrblr", "merhabalar"),
    ("mrhblr", "merhabalar"),
    ("nbr", "ne haber"),
    ("hg", "hoş geldin"),
    ("hb", "hoş bulduk"),
    ("kib", "kendine iyi bak"),
    ("aeo", "Allah'a emanet ol"),
    ("grsrz", "görüşürüz"),
    ("grşrz", "görüşürüz"),
    ("grşz", "görüşürüz"),
    ("grsz", "görüşürüz"),
    ("görşrz", "görüşürüz"),
    // Thanks, politeness and wishes
    ("tsk", "teşekkür"),
    ("tşk", "teşekkür"),
    ("tskr", "teşekkür"),
    ("tşkr", "teşekkür"),
    ("tskler", "teşekkürler"),
    ("tşkler", "teşekkürler"),
    ("tsklr", "teşekkürler"),
    ("tşklr", "teşekkürler"),
    ("tskrler", "teşekkürler"),
    ("tşkrler", "teşekkürler"),
    ("tskrlr", "teşekkürler"),
    ("tşkrlr", "teşekkürler"),
    ("ltfn", "lütfen"),
    ("ltn", "lütfen"),
    ("lütfn", "lütfen"),
    ("lutfn", "lütfen"),
    ("saol", "sağ ol"),
    ("sagol", "sağ ol"),
    ("saolun", "sağ olun"),
    ("sagolun", "sağ olun"),
    ("saolasın", "sağ olasın"),
    ("sagolasin", "sağ olasın"),
    ("eyw", "eyvallah"),
    ("eyv", "eyvallah"),
    ("eyvlh", "eyvallah"),
    ("eywllh", "eyvallah"),
    ("inş", "inşallah"),
    ("ins", "inşallah"),
    ("inşllh", "inşallah"),
    ("insllh", "inşallah"),
    ("mşllh", "maşallah"),
    ("msllh", "maşallah"),
    ("tbrk", "tebrik"),
    ("tbrkler", "tebrikler"),
    ("tbrklr", "tebrikler"),
    ("syglr", "saygılar"),
    ("svglr", "sevgiler"),
    ("svgler", "sevgiler"),
    // Conversational questions and answers
    ("nsl", "nasıl"),
    ("nslsn", "nasılsın"),
    ("nslsın", "nasılsın"),
    ("naslsn", "nasılsın"),
    ("nslsnz", "nasılsınız"),
    ("naslsnz", "nasılsınız"),
    ("tmm", "tamam"),
    ("tmmdır", "tamamdır"),
    ("tmmdir", "tamamdır"),
    ("tmmdr", "tamamdır"),
    ("evt", "evet"),
    ("hyr", "hayır"),
    ("hyrls", "hayırlısı"),
    // Address terms and nouns
    ("cnm", "canım"),
    ("cnmsın", "canımsın"),
    ("cnmsin", "canımsın"),
    ("knk", "kanka"),
    ("knka", "kanka"),
    ("knkm", "kankam"),
    ("krdş", "kardeş"),
    ("krds", "kardeş"),
    ("krdşm", "kardeşim"),
    ("krdsm", "kardeşim"),
    ("krdşler", "kardeşler"),
    ("krdslr", "kardeşler"),
    ("arkdş", "arkadaş"),
    ("arkds", "arkadaş"),
    ("arkdşm", "arkadaşım"),
    ("arkdsm", "arkadaşım"),
    ("arkdslr", "arkadaşlar"),
    ("arkdşlr", "arkadaşlar"),
    ("arkadaslr", "arkadaşlar"),
    ("arkadaşlr", "arkadaşlar"),
    ("msj", "mesaj"),
    ("msjlar", "mesajlar"),
    ("msjlr", "mesajlar"),
    ("cvp", "cevap"),
    ("cvplar", "cevaplar"),
    ("cvplr", "cevaplar"),
    ("tlf", "telefon"),
    ("tlfn", "telefon"),
    ("yrdm", "yardım"),
    // Frequent verbs, adverbs and pronouns
    ("blmyrm", "bilmiyorum"),
    ("bilmyrm", "bilmiyorum"),
    ("blmyrsn", "bilmiyorsun"),
    ("svyrm", "seviyorum"),
    ("sevyrm", "seviyorum"),
    ("svmyrm", "sevmiyorum"),
    ("istyrm", "istiyorum"),
    ("istym", "istiyorum"),
    ("istmyrm", "istemiyorum"),
    ("glyrm", "geliyorum"),
    ("gdyrm", "gidiyorum"),
    ("bklm", "bakalım"),
    ("bakalm", "bakalım"),
    ("glcm", "geleceğim"),
    ("glcem", "geleceğim"),
    ("glmycm", "gelmeyeceğim"),
    ("knşlm", "konuşalım"),
    ("knslm", "konuşalım"),
    ("ozldm", "özledim"),
    ("özldm", "özledim"),
    ("anlmdm", "anlamadım"),
    ("anlmyrm", "anlamıyorum"),
    ("unttm", "unuttum"),
    ("dşnyrm", "düşünüyorum"),
    ("dsnyrm", "düşünüyorum"),
    ("yrn", "yarın"),
    ("zmn", "zaman"),
    ("gzl", "güzel"),
    ("kdr", "kadar"),
    ("ztn", "zaten"),
    ("glb", "galiba"),
    ("hrlde", "herhalde"),
    ("heralde", "herhalde"),
    ("fln", "falan"),
    ("felan", "falan"),
    ("deil", "değil"),
    ("deıl", "değil"),
    ("dgl", "değil"),
    ("dğl", "değil"),
    ("dglm", "değilim"),
    ("dğlm", "değilim"),
    ("deilim", "değilim"),
    ("ii", "iyi"),
    ("çk", "çok"),
    ("bi", "bir"),
    ("bı", "bir"),
    ("bn", "ben"),
    ("bnm", "benim"),
    ("snn", "senin"),
    ("bna", "bana"),
    ("sna", "sana"),
    ("bni", "beni"),
    ("sni", "seni"),
    ("bnde", "ben de"),
    ("snde", "sen de"),
];

/// Shorthand stems that take suffixes, and the words they stand for. Tried in this
/// order, so a longer stem ("tskr") comes before its prefix ("tsk").
const COMPOSITIONAL_SHORTHAND_STEMS: &[(&str, &[&str])] = &[
    ("tskr", &["teşekkür"]),
    ("tşkr", &["teşekkür"]),
    ("tsk", &["teşekkür"]),
    ("tşk", &["teşekkür"]),
    ("slm", &["selam"]),
    ("mrhb", &["merhaba"]),
    ("mrb", &["merhaba"]),
    ("msj", &["mesaj"]),
    ("cvp", &["cevap", "cevab"]),
    ("tmm", &["tamam"]),
    ("knka", &["kanka"]),
    ("knk", &["kanka"]),
    ("cnm", &["canım"]),
    ("krdş", &["kardeş"]),
    ("krds", &["kardeş"]),
    ("arkdş", &["arkadaş"]),
    ("arkds", &["arkadaş"]),
    ("tlfn", &["telefon"]),
    ("tlf", &["telefon"]),
    ("tbrk", &["tebrik"]),
    ("prblm", &["problem"]),
    ("prgrm", &["program"]),
    ("kmpny", &["kampanya"]),
    ("blm", &["bölüm"]),
    ("fyt", &["fiyat"]),
    ("rsm", &["resim", "resm"]),
    ("yrdm", &["yardım"]),
    ("zmn", &["zaman"]),
    ("insn", &["insan"]),
];

/// Suffixes written without vowels, and the suffixes they may stand for, in the
/// order they are tried.
const VOWELLESS_SUFFIX_EXPANSIONS: &[(&str, &[&str])] = &[
    ("lr", &["ler", "lar"]),
    ("lrd", &["lerde", "larda"]),
    ("lrdn", &["lerden", "lardan"]),
    ("lrm", &["lerim", "larım"]),
    ("lrmz", &["lerimiz", "larımız"]),
    ("lrn", &["lerin", "ların", "lerini", "larını"]),
    ("m", &["im", "ım", "um", "üm", "m"]),
    ("mz", &["imiz", "ımız", "umuz", "ümüz", "miz", "mız"]),
    ("n", &["in", "ın", "un", "ün", "n"]),
    ("nz", &["iniz", "ınız", "unuz", "ünüz", "niz", "nız"]),
    (
        "dr",
        &["dir", "dır", "dur", "dür", "tir", "tır", "tur", "tür"],
    ),
    ("dn", &["den", "dan", "ten", "tan"]),
    ("d", &["de", "da", "te", "ta"]),
    ("sn", &["sin", "sın", "sun", "sün"]),
];

/// Suffixes with vowels that a shorthand stem takes as written.
const VOWELED_SHORTHAND_SUFFIXES: &[&str] = &[
    "ler",
    "lar",
    "lerde",
    "larda",
    "lerden",
    "lardan",
    "leri",
    "ları",
    "lerin",
    "ların",
    "lerim",
    "larım",
    "lerimiz",
    "larımız",
    "im",
    "ım",
    "um",
    "üm",
    "imiz",
    "ımız",
    "umuz",
    "ümüz",
    "in",
    "ın",
    "un",
    "ün",
    "iniz",
    "ınız",
    "unuz",
    "ünüz",
    "dir",
    "dır",
    "dur",
    "dür",
    "tir",
    "tır",
    "tur",
    "tür",
    "da",
    "de",
    "ta",
    "te",
    "dan",
    "den",
    "tan",
    "ten",
    "a",
    "e",
    "ya",
    "ye",
    "ı",
    "i",
    "u",
    "ü",
    "yı",
    "yi",
    "yu",
    "yü",
    "la",
    "le",
    "yla",
    "yle",
    "sın",
    "sin",
    "sun",
    "sün",
];

/// The most words a consonant skeleton keeps.
const SKELETON_BUCKET_SIZE: usize = 4;

pub(super) struct ShorthandExpander {
    /// The shorthand words by their consonant skeletons, in the order of
    /// `Knowledge::shorthand_words`.
    consonant_skeleton_index: HashMap<String, Vec<String>>,
}

impl ShorthandExpander {
    pub(super) fn new(knowledge: &Knowledge, morph: &MorphSupport) -> ShorthandExpander {
        ShorthandExpander {
            consonant_skeleton_index: build_consonant_skeleton_index(knowledge, morph),
        }
    }

    pub(super) fn add_candidates(&self, g: &Generator, slot: &mut SlotDraftBuilder) {
        let low = slot.tok.lower.clone();
        let n = len(&low);
        if !(2..=16).contains(&n) || low.contains('\'') {
            return;
        }
        let sq_trail = squeeze_trailing_run(&low);
        let sq_all = squeeze_runs(&low, 1);
        let lookup_keys = distinct_lookup_keys(&low, &sq_trail, &sq_all);
        let base_query = if len(&sq_trail) >= 3 {
            sq_trail.as_str()
        } else {
            low.as_str()
        };

        add_exact_shorthands(slot, &low, &lookup_keys);
        add_compositional_shorthands(g, slot, base_query);
        self.add_consonant_skeleton_matches(g, slot, &low, base_query);
    }

    /// Adds the words of the index that a vowelless word may stand for, at most three.
    fn add_consonant_skeleton_matches(
        &self,
        g: &Generator,
        slot: &mut SlotDraftBuilder,
        low: &str,
        base_query: &str,
    ) {
        let n = len(base_query);
        if self.consonant_skeleton_index.is_empty()
            || !is_pure_turkish_alpha(base_query)
            || !(5..=14).contains(&n)
            || g.knowledge.is_known_acronym_stem(low)
            || g.morph.is_known_strict_abbreviation(low)
            || !is_eligible_for_skeleton_lookup(base_query)
        {
            return;
        }
        let q_skel = ascii_consonant_skeleton(base_query, false);
        if len(&q_skel) < 4 {
            return;
        }
        let q_skel_collapsed = squeeze_runs(&q_skel, 1);
        let skel_keys: Vec<&str> = if q_skel_collapsed == q_skel || len(&q_skel_collapsed) < 4 {
            vec![&q_skel]
        } else {
            vec![&q_skel, &q_skel_collapsed]
        };
        let q_ascii = to_ascii(base_query);
        let q_first_ascii = char_at(&q_ascii, 0);
        let mut emitted = 0;
        for sk in skel_keys {
            let Some(cands) = self.consonant_skeleton_index.get(sk) else {
                continue;
            };
            for cand in cands {
                if is_valid_skeleton_candidate(low, base_query, &q_ascii, q_first_ascii, cand) {
                    emit_shorthand(slot, cand, SRC_SHORTHAND | SRC_FORMAL_MORPH, 0.80);
                    emitted += 1;
                    if emitted >= 3 {
                        return;
                    }
                }
            }
        }
    }
}

/// Whether a lowercase word is a curated chat shorthand.
pub(super) fn is_curated_shorthand(lower: &str) -> bool {
    curated_expansion(lower).is_some()
}

fn curated_expansion(key: &str) -> Option<&'static str> {
    CURATED_CHAT_SHORTHANDS
        .iter()
        .find(|(k, _)| *k == key)
        .map(|(_, v)| *v)
}

fn distinct_lookup_keys<'a>(low: &'a str, sq_trail: &'a str, sq_all: &'a str) -> Vec<&'a str> {
    if sq_trail == low {
        vec![low]
    } else if sq_all == sq_trail {
        vec![low, sq_trail]
    } else {
        vec![low, sq_trail, sq_all]
    }
}

/// The curated expansions of the token, as written and with its repeated letters
/// squeezed.
fn add_exact_shorthands(slot: &mut SlotDraftBuilder, low: &str, lookup_keys: &[&str]) {
    for &key in lookup_keys {
        let Some(target) = curated_expansion(key) else {
            continue;
        };
        if target == low {
            continue;
        }
        let morph_or_split = if target.contains(' ') {
            SRC_CLITIC_SPLIT
        } else {
            SRC_FORMAL_MORPH
        };
        let elongation = if key != low { SRC_ELONGATION } else { 0 };
        emit_shorthand(
            slot,
            target,
            SRC_SHORTHAND | morph_or_split | elongation,
            0.94,
        );
    }
}

/// A shorthand stem followed by a suffix, written with or without its vowels.
fn add_compositional_shorthands(g: &Generator, slot: &mut SlotDraftBuilder, base_query: &str) {
    for &(short_stem, expanded_stems) in COMPOSITIONAL_SHORTHAND_STEMS {
        if len(base_query) <= len(short_stem) || !base_query.starts_with(short_stem) {
            continue;
        }
        let raw_tail = &base_query[short_stem.len()..];
        let Some(cand_tails) = resolve_suffix_expansions(raw_tail) else {
            continue;
        };
        for &expanded_stem in expanded_stems {
            emit_expanded_stem_with_tails(g, slot, short_stem, expanded_stem, &cand_tails);
        }
    }
}

/// The suffixes a raw tail may stand for: itself if it has vowels, else its
/// vowelless expansions.
fn resolve_suffix_expansions(raw_tail: &str) -> Option<Vec<&str>> {
    let n = len(raw_tail);
    if n > 10 {
        return None;
    }
    let productive_voweled_chain = n >= 2
        && is_pure_turkish_alpha(raw_tail)
        && len(&ascii_consonant_skeleton(raw_tail, false)) < n;
    if VOWELED_SHORTHAND_SUFFIXES.contains(&raw_tail) || productive_voweled_chain {
        return Some(vec![raw_tail]);
    }
    VOWELLESS_SUFFIX_EXPANSIONS
        .iter()
        .find(|(k, _)| *k == raw_tail)
        .map(|(_, v)| v.to_vec())
}

fn emit_expanded_stem_with_tails(
    g: &Generator,
    slot: &mut SlotDraftBuilder,
    short_stem: &str,
    expanded_stem: &str,
    cand_tails: &[&str],
) {
    let stem_len = len(expanded_stem);
    let stem_prefix = if stem_len > 2 {
        sub(expanded_stem, 0, stem_len - 1)
    } else {
        expanded_stem
    };
    for &v_tail in cand_tails {
        let realized = if expanded_stem == "merhaba" && (v_tail == "lar" || v_tail == "ler") {
            Some("merhabalar".to_owned())
        } else {
            g.morph
                .realize_valid_word(&format!("{expanded_stem}{v_tail}"))
        };
        let Some(realized) = realized else {
            continue;
        };
        if realized.starts_with(stem_prefix)
            && (realized == "merhabalar" || g.morph.has_regular_strict_analysis(&realized))
            && !strips_explicit_stem_diacritic(short_stem, &realized)
        {
            emit_shorthand(slot, &realized, SRC_SHORTHAND | SRC_FORMAL_MORPH, 0.90);
        }
    }
}

/// Whether a word looks like one written without its vowels.
fn is_eligible_for_skeleton_lookup(word: &str) -> bool {
    let mut vowels = 0;
    let mut consonants = 0;
    let mut max_cons_cluster = 0;
    let mut cur_cons_cluster = 0;
    for c in word.chars() {
        if is_vowel(c) {
            vowels += 1;
            cur_cons_cluster = 0;
        } else {
            consonants += 1;
            cur_cons_cluster += 1;
            max_cons_cluster = max_cons_cluster.max(cur_cons_cluster);
        }
    }
    let starts_with_vowel = is_vowel(char_at(word, 0));
    (vowels == 0 && consonants >= 5)
        || (starts_with_vowel && vowels == 1 && consonants >= 4)
        || (vowels <= 2 && consonants >= 5 && max_cons_cluster >= 4)
        || (!starts_with_vowel && vowels == 1 && consonants >= 5 && max_cons_cluster >= 3)
}

fn is_valid_skeleton_candidate(
    raw_low: &str,
    base_query: &str,
    q_ascii: &str,
    q_first_ascii: char,
    cand: &str,
) -> bool {
    let (n, q) = (len(cand), len(base_query));
    if cand == raw_low || n < q + 1 || n > q + 6 {
        return false;
    }
    let c_ascii = to_ascii(cand);
    char_at(&c_ascii, 0) == q_first_ascii
        && is_ordered_subsequence(q_ascii, &c_ascii)
        && !contradicts_explicit_consonant_diacritic(base_query, cand)
}

/// Adds a lowercase or cased target, truecased for the token unless it has several
/// words.
fn emit_shorthand(slot: &mut SlotDraftBuilder, target: &str, sources: u32, precision: f32) {
    let norm_low = tr_lower(target);
    let surface = if target.contains(' ') {
        format_multi_word_shorthand(slot, target)
    } else {
        slot.truecase(&norm_low)
    };
    let raw_low = &slot.tok.lower;
    let edit_cost = weighted_edit_cost(raw_low, &norm_low);
    let diacritic_diffs = count_diacritic_diffs(raw_low, &norm_low);
    slot.add_rule(
        &surface,
        &norm_low,
        sources,
        precision,
        edit_cost,
        diacritic_diffs,
    );
}

fn format_multi_word_shorthand(slot: &SlotDraftBuilder, target: &str) -> String {
    if slot.sentence_all_caps {
        tr_upper(target)
    } else if is_upper(char_at(target, 0)) || !slot.cap_here {
        target.to_owned()
    } else {
        tr_capitalize(target)
    }
}

fn build_consonant_skeleton_index(
    knowledge: &Knowledge,
    morph: &MorphSupport,
) -> HashMap<String, Vec<String>> {
    let mut index: HashMap<String, Vec<String>> = HashMap::with_capacity(16_384);
    for w in &knowledge.shorthand_words {
        if morph.is_vulgar_only(w) {
            continue;
        }
        let sk_exact = ascii_consonant_skeleton(w, false);
        let sk_no_soft_g = ascii_consonant_skeleton(w, true);
        let sk_collapsed = squeeze_runs(&sk_exact, 1);
        for key in [sk_exact, sk_no_soft_g, sk_collapsed] {
            if len(&key) >= 4 {
                let bucket = index.entry(key).or_default();
                if bucket.len() < SKELETON_BUCKET_SIZE && !bucket.contains(w) {
                    bucket.push(w.clone());
                }
            }
        }
    }
    index
}

/// Whether a word is nonempty and has only lowercase Turkish letters.
fn is_pure_turkish_alpha(s: &str) -> bool {
    !s.is_empty()
        && s.chars().all(|c| {
            (c.is_ascii_lowercase() && !matches!(c, 'q' | 'w' | 'x')) || "çğıöşü".contains(c)
        })
}

/// The consonants of a lowercase word in ASCII, leaving out "ğ" if asked to.
fn ascii_consonant_skeleton(lower: &str, drop_soft_g: bool) -> String {
    lower
        .chars()
        .filter(|&c| !is_vowel(c) && !(drop_soft_g && c == 'ğ'))
        .map(crate::spelling::to_ascii)
        .filter(char::is_ascii_lowercase)
        .collect()
}

/// Whether the letters of `sub` appear in `full` in the same order.
fn is_ordered_subsequence(sub: &str, full: &str) -> bool {
    let mut it = full.chars();
    sub.chars().all(|c| it.any(|f| f == c))
}

/// Whether the raw word has a "ç", "ğ" or "ş" that the candidate lacks.
fn contradicts_explicit_consonant_diacritic(raw_low: &str, cand_low: &str) -> bool {
    raw_low
        .chars()
        .any(|c| matches!(c, 'ç' | 'ğ' | 'ş') && !cand_low.contains(c))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn consonant_skeletons() {
        assert_eq!(ascii_consonant_skeleton("arkadaşlar", false), "rkdslr");
        assert_eq!(ascii_consonant_skeleton("değil", false), "dgl");
        assert_eq!(ascii_consonant_skeleton("değil", true), "dl");
        assert_eq!(ascii_consonant_skeleton("çöğüş", false), "cgs");
    }

    #[test]
    fn pure_turkish_alpha() {
        assert!(is_pure_turkish_alpha("görüşürüz"));
        assert!(!is_pure_turkish_alpha(""));
        assert!(!is_pure_turkish_alpha("wifi"));
        assert!(!is_pure_turkish_alpha("Selam"));
        assert!(!is_pure_turkish_alpha("â"));
    }

    #[test]
    fn ordered_subsequence() {
        assert!(is_ordered_subsequence("blmyrm", "bilmiyorum"));
        assert!(is_ordered_subsequence("", "abc"));
        assert!(!is_ordered_subsequence("mlb", "bilmiyorum"));
        assert!(!is_ordered_subsequence("abcd", "abc"));
    }

    #[test]
    fn skeleton_lookup_eligibility() {
        assert!(is_eligible_for_skeleton_lookup("blmyrm"));
        assert!(is_eligible_for_skeleton_lookup("istmyrm"));
        assert!(!is_eligible_for_skeleton_lookup("selam"));
        assert!(!is_eligible_for_skeleton_lookup("tsk"));
    }

    #[test]
    fn suffix_expansions() {
        assert_eq!(resolve_suffix_expansions("lr"), Some(vec!["ler", "lar"]));
        assert_eq!(resolve_suffix_expansions("lerimiz"), Some(vec!["lerimiz"]));
        assert_eq!(resolve_suffix_expansions("larla"), Some(vec!["larla"]));
        assert_eq!(resolve_suffix_expansions("xyz"), None);
        assert_eq!(resolve_suffix_expansions("q"), None);
    }

    #[test]
    fn explicit_consonant_diacritics() {
        assert!(contradicts_explicit_consonant_diacritic(
            "krdşlr",
            "kardesler"
        ));
        assert!(!contradicts_explicit_consonant_diacritic(
            "krdşlr",
            "kardeşler"
        ));
        assert!(!contradicts_explicit_consonant_diacritic(
            "krdslr",
            "kardeşler"
        ));
    }

    #[test]
    fn curated_keys_are_distinct() {
        for (i, (k, _)) in CURATED_CHAT_SHORTHANDS.iter().enumerate() {
            assert!(
                CURATED_CHAT_SHORTHANDS[..i].iter().all(|(p, _)| p != k),
                "{k}"
            );
        }
        assert!(is_curated_shorthand("slm"));
        assert!(!is_curated_shorthand("selam"));
    }
}
