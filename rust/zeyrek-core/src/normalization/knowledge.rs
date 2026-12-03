//! What the normalizer knows from its corpora, `normalization/knowledge.bin.gz`: the
//! rewrites of noisy words seen in parallel text, the merges of split words, suffix
//! rules, how often each word is written in each case, a word trigram model and a
//! character model of Turkish words. Also the truecasing of candidates.
//! Zemberek: `NormalizationKnowledge`.

use std::collections::HashMap;
use std::io::Read;

use super::morph::MorphSupport;
use super::types::{
    contains_digit, detect_shape, has_upper_turkish_diacritics, index_of, is_digit,
    is_digits_or_punct_only, is_letter, is_personal_initial, is_upper, len, sub, tr_capitalize,
    tr_lower, tr_upper, CasingShape,
};
use crate::binary::{fnv1a64, mix64, Mphf, Reader};
use crate::data::{error, Error};

// The context of a token for truecasing, as bits.
pub(super) const CTX_SENT_TITLE_NOISY: u32 = 1;
pub(super) const CTX_ADJ_DATE_NUM: u32 = 1 << 1;
pub(super) const CTX_BEFORE_GAZETTEER_OR_HONORIFIC: u32 = 1 << 2;
pub(super) const CTX_AFTER_NUMBER: u32 = 1 << 3;
pub(super) const CTX_PROMOTE_PROPER_IN_CONTEXT: u32 = 1 << 4;

const MONTHS_AND_DAYS: &[&str] = &[
    "ocak",
    "şubat",
    "mart",
    "nisan",
    "mayıs",
    "haziran",
    "temmuz",
    "ağustos",
    "eylül",
    "ekim",
    "kasım",
    "aralık",
    "pazartesi",
    "salı",
    "çarşamba",
    "perşembe",
    "cuma",
    "cumartesi",
    "pazar",
];

const LOWERCASE_HEADLINE_BIAS_STOPWORDS: &[&str] = &[
    "pro",
    "max",
    "plus",
    "mini",
    "ultra",
    "air",
    "ban",
    "old",
    "new",
    "free",
    "full",
    "two",
    "top",
    "big",
    "good",
    "bad",
    "come",
    "get",
    "set",
    "run",
    "aka",
    "prof",
    "vs",
    "vb",
    "edp",
    "edt",
    "angel",
    "price",
    "grey",
    "express",
    "number",
    "super",
    "rootlu",
    "demokrat",
    "bankası",
    "üniversitesi",
    "müdürlüğü",
    "başkanı",
    "başkanlığı",
    "bakanlığı",
    "belediyesi",
    "paşa",
    "reis",
    "makbule",
    "menteşe",
    "çat",
    "ikra",
];

const LOWERCASE_APOSTROPHE_SLANG_STEMS: &[&str] = &[
    "entry",
    "pp",
    "dm",
    "pm",
    "sub",
    "nick",
    "post",
    "story",
    "tweet",
    "fav",
    "rt",
    "mod",
    "ban",
    "bug",
    "lag",
    "ping",
    "fps",
    "btc-e",
    "recession",
    "spree",
];

const CANONICAL_UPPER_ACRONYM_STEMS: &[&str] = &[
    "seo", "php", "mp3", "mp4", "llm", "html", "sql", "smm", "asp", "iddk",
];

const HOLIDAY_MODIFIERS: &[&str] = &[
    "sevgililer",
    "anneler",
    "babalar",
    "öğretmenler",
    "kadınlar",
];

const CANONICAL_DOTTED_ABBREVIATIONS: &[(&str, &str)] = &[
    ("vb.", "vb."),
    ("vs.", "vs."),
    ("dr.", "Dr."),
    ("prof.", "Prof."),
    ("doç.", "Doç."),
    ("av.", "Av."),
    ("org.", "Org."),
    ("alb.", "Alb."),
    ("yrd.", "Yrd."),
    ("arş.", "Arş."),
    ("gör.", "Gör."),
    ("uzm.", "Uzm."),
    ("ecz.", "Ecz."),
    ("müh.", "Müh."),
    ("mim.", "Mim."),
    ("vet.", "Vet."),
    ("hz.", "Hz."),
    ("ltd.", "Ltd."),
    ("tic.", "Tic."),
    ("şti.", "Şti."),
    ("san.", "San."),
    ("mah.", "Mah."),
    ("cad.", "Cad."),
    ("sok.", "Sok."),
    ("apt.", "Apt."),
    ("no.", "No."),
    ("tel.", "Tel."),
];

const CANONICAL_TECH_TOKENS: &[(&str, &str)] = &[
    ("2k", "2K"),
    ("4k", "4K"),
    ("8k", "8K"),
    ("i3", "i3"),
    ("i5", "i5"),
    ("i7", "i7"),
    ("i9", "i9"),
    ("ghz", "GHz"),
    ("mhz", "MHz"),
    ("mbps", "Mbps"),
    ("gbps", "Gbps"),
    ("mp3", "MP3"),
    ("mp4", "MP4"),
    ("seo", "SEO"),
    ("php", "PHP"),
    ("html", "HTML"),
    ("sql", "SQL"),
];

fn lookup<'a>(table: &[(&str, &'a str)], key: &str) -> Option<&'a str> {
    table.iter().find(|(k, _)| *k == key).map(|(_, v)| *v)
}

/// A normalized word and how often it was seen.
#[derive(Clone, Debug)]
pub(super) struct TargetCount {
    pub(super) norm_lower: String,
    pub(super) count: u32,
}

/// What a noisy word was normalized to in the parallel corpus.
pub(super) struct RewriteEntry {
    pub(super) total: u32,
    pub(super) keep: u32,
    pub(super) targets: Vec<TargetCount>,
}

impl RewriteEntry {
    pub(super) fn keep_prob(&self) -> f32 {
        (self.keep as f32 + 1.5) / (self.total as f32 + 3.0)
    }

    pub(super) fn prob_of(&self, norm_lower: &str) -> f32 {
        self.targets
            .iter()
            .find(|t| t.norm_lower == norm_lower)
            .map_or(0.0, |t| t.count as f32 / (self.total as f32 + 3.0))
    }
}

/// What two or three noisy words written together were merged into.
pub(super) struct MergeEntry {
    pub(super) cooccur: u32,
    pub(super) targets: Vec<TargetCount>,
}

impl MergeEntry {
    pub(super) fn merge_prob(&self, target: &TargetCount) -> f32 {
        let total: u32 = self.targets.iter().map(|t| t.count).sum();
        target.count as f32 / (self.cooccur.max(total) as f32 + 3.0)
    }
}

pub(super) struct SuffixRule {
    pub(super) raw_suffix: String,
    pub(super) norm_suffix: String,
    pub(super) support: u32,
    pub(super) precision: f32,
}

/// How often a word was written in each case in the clean corpus.
#[derive(Clone, Debug, Default)]
pub(super) struct CasingCounts {
    pub(super) lower: u32,
    pub(super) title: u32,
    pub(super) upper: u32,
    pub(super) mixed: u32,
    pub(super) apostrophe_stem: u32,
    pub(super) best_mixed_surface: Option<String>,
}

impl CasingCounts {
    pub(super) fn total(&self) -> u32 {
        self.lower + self.title + self.upper + self.mixed
    }
}

/// A table of counts by 64-bit key, with a minimal perfect hash, 8-, 12- or 16-bit
/// fingerprints and a codebook of 256 counts. Zemberek: `MphfCountMap`.
struct CountMap {
    mphf: Mphf,
    fingerprint_bits: u32,
    fingerprints: Vec<u16>,
    codes: Vec<u8>,
    codebook: Vec<u32>,
}

impl CountMap {
    fn read(reader: &mut Reader) -> Result<CountMap, Error> {
        let fingerprint_bits = u32::from(reader.byte()?);
        let count = reader.varint()?;
        if count == 0 {
            return Ok(CountMap {
                mphf: Mphf::empty(),
                fingerprint_bits,
                fingerprints: Vec::new(),
                codes: Vec::new(),
                codebook: vec![0; 256],
            });
        }
        let mphf = Mphf::read(reader)?;
        let fingerprints = match fingerprint_bits {
            16 => (0..count)
                .map(|_| reader.short())
                .collect::<Result<_, _>>()?,
            8 => reader.bytes(count)?.iter().map(|&b| u16::from(b)).collect(),
            12 => {
                let packed = reader.bytes((count * 3).div_ceil(2))?;
                (0..count)
                    .map(|i| {
                        let b = (i * 3) >> 1;
                        let (x, y) = (u16::from(packed[b]), u16::from(packed[b + 1]));
                        if i & 1 == 0 {
                            (x << 4) | (y >> 4)
                        } else {
                            ((x & 0x0F) << 8) | y
                        }
                    })
                    .collect()
            }
            _ => return error("A count table of the normalization knowledge has no fingerprints"),
        };
        let codes = reader.bytes(count)?.to_vec();
        let codebook = (0..256)
            .map(|_| reader.varint().map(|v| v as u32))
            .collect::<Result<_, _>>()?;
        Ok(CountMap {
            mphf,
            fingerprint_bits,
            fingerprints,
            codes,
            codebook,
        })
    }

    fn get(&self, key: u64) -> u32 {
        if self.codes.is_empty() {
            return 0;
        }
        let key = if key == 0 { 1 } else { key };
        let slot = self.mphf.slot(key);
        let bits = self.fingerprint_bits;
        let z = (key ^ (key >> 23) ^ (key >> 47)).wrapping_mul(0x9E37_79B9_7F4A_7C15);
        let wanted = ((z >> (64 - bits)) as u32) & ((1 << bits) - 1);
        if u32::from(self.fingerprints[slot]) == wanted {
            self.codebook[self.codes[slot] as usize]
        } else {
            0
        }
    }
}

const BOS_HASH: u64 = 0x517c_c1b7_2722_0a95;
const EOS_HASH: u64 = 0x9e37_79b9_7f4a_7c15;

fn word_hash(s: &str) -> u64 {
    let mut h = mix64(fnv1a64(s.encode_utf16()));
    if h == 0 || h == BOS_HASH || h == EOS_HASH {
        h ^= 0x27d4_eb2f_1656_67c5;
    }
    h
}

fn bigram_hash(h1: u64, h2: u64) -> u64 {
    let z = mix64(h1 ^ 0x9E37_79B9_7F4A_7C15) ^ mix64(h2.wrapping_mul(0xbf58_476d_1ce4_e5b9));
    if z == 0 {
        1
    } else {
        z
    }
}

fn trigram_hash(h0: u64, h1: u64, h2: u64) -> u64 {
    let mut z = mix64(h0.wrapping_mul(0x94d0_49bb_1331_11eb));
    z = mix64(z ^ h1);
    z = mix64(z ^ h2.wrapping_mul(0xbf58_476d_1ce4_e5b9));
    if z == 0 {
        1
    } else {
        z
    }
}

/// A word trigram model of the clean corpus, by hashes of the words, interpolated
/// with the bigram and unigram models. `None` is the start or the end of the
/// sentence. Zemberek: `CleanWordLm`.
pub(super) struct CleanWordLm {
    unigrams: CountMap,
    bigrams: CountMap,
    trigrams: CountMap,
    denominator: f64,
}

impl CleanWordLm {
    pub(super) fn unigram_count(&self, word: &str) -> u32 {
        if word.is_empty() {
            0
        } else {
            self.unigrams.get(word_hash(word))
        }
    }

    pub(super) fn bigram_count(&self, prev: Option<&str>, cur: Option<&str>) -> u32 {
        let h1 = prev.map_or(BOS_HASH, word_hash);
        let h2 = cur.map_or(EOS_HASH, word_hash);
        self.bigrams.get(bigram_hash(h1, h2))
    }

    pub(super) fn unigram_log_prob(&self, word: Option<&str>) -> f32 {
        self.unigram_prob(word.map_or(EOS_HASH, word_hash)).ln() as f32
    }

    pub(super) fn bigram_log_prob(&self, prev: Option<&str>, cur: Option<&str>) -> f32 {
        let h1 = prev.map_or(BOS_HASH, word_hash);
        let h2 = cur.map_or(EOS_HASH, word_hash);
        self.bigram_prob(h1, h2).ln() as f32
    }

    pub(super) fn trigram_log_prob(
        &self,
        prev2: Option<&str>,
        prev1: Option<&str>,
        cur: Option<&str>,
    ) -> f32 {
        let h2 = cur.map_or(EOS_HASH, word_hash);
        let Some(prev1) = prev1 else {
            return self.bigram_prob(BOS_HASH, h2).ln() as f32;
        };
        let h0 = prev2.map_or(BOS_HASH, word_hash);
        self.trigram_prob(h0, word_hash(prev1), h2).ln() as f32
    }

    fn unigram_prob(&self, h: u64) -> f64 {
        (f64::from(self.unigrams.get(h)) + 0.5) / self.denominator
    }

    fn bigram_prob(&self, prev: u64, cur: u64) -> f64 {
        let p1 = self.unigram_prob(cur);
        let c_prev = self.unigrams.get(prev);
        if c_prev == 0 {
            return p1;
        }
        let c_prev = f64::from(c_prev);
        let lambda = 0.82 * (c_prev / (c_prev + 8.0));
        let c_bi = self.bigrams.get(bigram_hash(prev, cur));
        if c_bi == 0 {
            return (1.0 - lambda) * p1;
        }
        lambda * (f64::from(c_bi) / c_prev).min(1.0) + (1.0 - lambda) * p1
    }

    fn trigram_prob(&self, prev2: u64, prev1: u64, cur: u64) -> f64 {
        let p2 = self.bigram_prob(prev1, cur);
        let c_hist = self.bigrams.get(bigram_hash(prev2, prev1));
        if c_hist == 0 {
            return p2;
        }
        let c_hist = f64::from(c_hist);
        let lambda = 0.72 * (c_hist / (c_hist + 6.0));
        let c_tri = self.trigrams.get(trigram_hash(prev2, prev1, cur));
        if c_tri == 0 {
            return (1.0 - lambda) * p2;
        }
        lambda * (f64::from(c_tri) / c_hist).min(1.0) + (1.0 - lambda) * p2
    }
}

const PHONOTACTIC_MASK: usize = (1 << 16) - 1;
const DEFAULT_LOG_PROB: f32 = -4.2;

/// How Turkish a word's letters look, by a hashed model of four-letter sequences.
/// Zemberek: `CharPhonotacticModel`.
pub(super) struct CharPhonotacticModel {
    four_grams: Vec<u32>,
    three_grams: Vec<u32>,
}

fn hash_chars(s: &[u16]) -> u32 {
    let mut h: u32 = 0x811c_9dc5;
    for &c in s {
        h ^= u32::from(c);
        h = h.wrapping_mul(0x0100_0193);
    }
    h ^ (h >> 16)
}

impl CharPhonotacticModel {
    pub(super) fn score_word(&self, word: &str) -> f32 {
        if word.is_empty() {
            return DEFAULT_LOG_PROB;
        }
        let mut penalty = 0.0f32;
        for c in word.chars() {
            if matches!(c, 'q' | 'w' | 'x') {
                penalty -= 1.35;
            }
        }
        let padded: Vec<u16> = format!("^{word}$").encode_utf16().collect();
        if padded.len() < 4 {
            return -2.4 + penalty;
        }
        let mut sum = 0.0f32;
        let mut count = 0;
        for i in 0..=padded.len() - 4 {
            let c4 = self.four_grams[hash_chars(&padded[i..i + 4]) as usize & PHONOTACTIC_MASK];
            let c3 =
                c4.max(self.three_grams[hash_chars(&padded[i..i + 3]) as usize & PHONOTACTIC_MASK]);
            sum += if c4 > 0 {
                ((f64::from(c4) + 0.5) / (f64::from(c3) + 29.0)).ln() as f32
            } else {
                DEFAULT_LOG_PROB
            };
            count += 1;
        }
        sum / count.max(1) as f32 + penalty
    }
}

/// The normalizer's corpus knowledge.
pub(super) struct Knowledge {
    pub(super) parallel_1_to_n: HashMap<String, RewriteEntry>,
    pub(super) parallel_2_to_1: HashMap<String, MergeEntry>,
    pub(super) parallel_3_to_1: HashMap<String, MergeEntry>,
    /// The suffix rules by the last letter of the raw suffix.
    pub(super) suffix_rules: HashMap<String, Vec<SuffixRule>>,
    casing: HashMap<String, CasingCounts>,
    /// The words that shorthands are matched against, in alphabetical order.
    pub(super) shorthand_words: Vec<String>,
    pub(super) clean_lm: CleanWordLm,
    pub(super) char_phonotactics: CharPhonotacticModel,
}

fn front_coded(reader: &mut Reader) -> Result<Vec<String>, Error> {
    let n = reader.varint()?;
    let mut out: Vec<String> = Vec::with_capacity(n);
    let mut prev: Vec<u16> = Vec::new();
    for _ in 0..n {
        let shared = reader.varint()?;
        let Some(head) = prev.get(..shared) else {
            return error("A word of the normalization knowledge shares too much");
        };
        let mut cur = head.to_vec();
        cur.extend(reader.utf16()?);
        // Front coding works on UTF-16 code units, so the suffix of a word can begin
        // with the second half of a surrogate pair.
        out.push(String::from_utf16_lossy(&cur));
        prev = cur;
    }
    Ok(out)
}

fn targets(reader: &mut Reader) -> Result<Vec<TargetCount>, Error> {
    (0..reader.varint()?)
        .map(|_| {
            Ok(TargetCount {
                norm_lower: reader.utf()?,
                count: reader.varint()? as u32,
            })
        })
        .collect()
}

fn merge_map(reader: &mut Reader) -> Result<HashMap<String, MergeEntry>, Error> {
    let mut out = HashMap::new();
    for key in front_coded(reader)? {
        let cooccur = reader.varint()? as u32;
        out.insert(
            key,
            MergeEntry {
                cooccur,
                targets: targets(reader)?,
            },
        );
    }
    Ok(out)
}

fn counts_with(cc: Option<&CasingCounts>, f: impl Fn(&CasingCounts) -> bool) -> bool {
    cc.is_some_and(f)
}

impl Knowledge {
    /// Reads the gzipped knowledge file, version 5.
    pub(super) fn read(gzipped: &[u8]) -> Result<Knowledge, Error> {
        let mut data = Vec::new();
        flate2::read::GzDecoder::new(gzipped)
            .read_to_end(&mut data)
            .or_else(|e| error(format!("Can't read the normalization knowledge: {e}")))?;
        let reader = &mut Reader::new(&data, "normalization knowledge");
        reader.expect(0x5A4E_5632, 5, "file")?;
        let mut parallel_1_to_n = HashMap::new();
        for key in front_coded(reader)? {
            let total = reader.varint()? as u32;
            let keep = reader.varint()? as u32;
            let targets = targets(reader)?;
            parallel_1_to_n.insert(
                key,
                RewriteEntry {
                    total,
                    keep,
                    targets,
                },
            );
        }
        let parallel_2_to_1 = merge_map(reader)?;
        let parallel_3_to_1 = merge_map(reader)?;
        let mut suffix_rules = HashMap::new();
        for _ in 0..reader.varint()? {
            let key = reader.utf()?;
            let rules = (0..reader.varint()?)
                .map(|_| {
                    Ok(SuffixRule {
                        raw_suffix: reader.utf()?,
                        norm_suffix: reader.utf()?,
                        support: reader.varint()? as u32,
                        precision: reader.float()?,
                    })
                })
                .collect::<Result<_, Error>>()?;
            suffix_rules.insert(key, rules);
        }
        let mut casing = HashMap::new();
        for word in front_coded(reader)? {
            let flags = reader.byte()?;
            let mut cc = CasingCounts::default();
            let mut field = |bit: u8, value: &mut u32| -> Result<(), Error> {
                if flags & bit != 0 {
                    *value = reader.varint()? as u32;
                }
                Ok(())
            };
            field(1, &mut cc.lower)?;
            field(2, &mut cc.title)?;
            field(4, &mut cc.upper)?;
            field(8, &mut cc.mixed)?;
            field(16, &mut cc.apostrophe_stem)?;
            if flags & 32 != 0 {
                cc.best_mixed_surface = Some(reader.utf()?);
            }
            casing.insert(word, cc);
        }
        let shorthand_words = front_coded(reader)?;
        let denominator = reader.double()?;
        let clean_lm = CleanWordLm {
            unigrams: CountMap::read(reader)?,
            bigrams: CountMap::read(reader)?,
            trigrams: CountMap::read(reader)?,
            denominator,
        };
        let size = reader.varint()?;
        let q4 = reader.bytes(size)?;
        let q3 = reader.bytes(size)?;
        let codebook: Vec<u32> = (0..256)
            .map(|_| reader.varint().map(|v| v as u32))
            .collect::<Result<_, _>>()?;
        let decode = |q: &[u8]| -> Vec<u32> {
            q.iter()
                .map(|&c| if c > 0 { codebook[c as usize - 1] } else { 0 })
                .collect()
        };
        let char_phonotactics = CharPhonotacticModel {
            four_grams: decode(q4),
            three_grams: decode(q3),
        };
        if char_phonotactics.four_grams.len() <= PHONOTACTIC_MASK {
            return error("The character model of the normalization knowledge is too small");
        }
        Ok(Knowledge {
            parallel_1_to_n,
            parallel_2_to_1,
            parallel_3_to_1,
            suffix_rules,
            casing,
            shorthand_words,
            clean_lm,
            char_phonotactics,
        })
    }

    /// The casing counts of a word. A word that the corpus only has in lowercase isn't
    /// in the table, and gets its unigram count as its lowercase count.
    pub(super) fn lookup_casing(&self, word: &str) -> Option<CasingCounts> {
        if let Some(cc) = self.casing.get(word) {
            return Some(cc.clone());
        }
        let u = self.clean_lm.unigram_count(word);
        (u > 0).then(|| CasingCounts {
            lower: u,
            ..CasingCounts::default()
        })
    }

    /// Whether a stem is mostly written capitalized or in uppercase, as a proper noun
    /// or an acronym.
    pub(super) fn is_known_proper_or_acronym_stem(&self, stem: &str) -> bool {
        let Some(cc) = self.lookup_casing(stem) else {
            return false;
        };
        if len(stem) < 2 {
            return false;
        }
        let votes = cc.title + cc.upper + cc.mixed;
        if cc.apostrophe_stem >= 2 && votes + cc.apostrophe_stem * 2 > cc.lower * 2 {
            return true;
        }
        votes >= 4 && votes > cc.lower * 4
    }

    pub(super) fn is_known_acronym_stem(&self, stem: &str) -> bool {
        let n = len(stem);
        counts_with(self.lookup_casing(stem).as_ref(), |cc| {
            (2..=6).contains(&n) && cc.upper >= 6 && cc.upper > (cc.lower + cc.title) * 2
        })
    }

    pub(super) fn is_known_brand_mixed_case(&self, word: &str) -> bool {
        counts_with(self.lookup_casing(word).as_ref(), |cc| {
            cc.best_mixed_surface.is_some() && cc.mixed >= 3 && cc.mixed > cc.lower + cc.title
        })
    }

    /// The spelling of a candidate in its context: its case by the corpus, the
    /// lexicon and how the raw token was written.
    #[allow(clippy::too_many_arguments)]
    pub(super) fn truecase(
        &self,
        norm_lower: &str,
        raw_shape: CasingShape,
        raw_surface: &str,
        capitalize_start: bool,
        sentence_all_caps: bool,
        morph: &MorphSupport,
        context: u32,
    ) -> String {
        if norm_lower.is_empty() {
            return String::new();
        }
        let casing = Casing {
            knowledge: self,
            morph,
            sentence_all_caps,
        };
        if norm_lower.find(' ').is_some_and(|i| i > 0) {
            return casing.multi_word_phrase(
                norm_lower,
                raw_shape,
                raw_surface,
                capitalize_start,
                context,
            );
        }
        casing.single_word(
            norm_lower,
            raw_shape,
            Some(raw_surface),
            capitalize_start,
            context,
        )
    }
}

/// The truecasing of one candidate.
struct Casing<'a> {
    knowledge: &'a Knowledge,
    morph: &'a MorphSupport,
    sentence_all_caps: bool,
}

/// What the strict analyses of a word say about its case.
#[derive(Default)]
struct LexiconRole {
    has_common: bool,
    only_bare_abbr: bool,
    has_proper_no_apostrophe: bool,
    has_any_proper: bool,
}

impl LexiconRole {
    fn has_any(&self) -> bool {
        self.has_common || self.has_any_proper
    }
}

impl Casing<'_> {
    fn multi_word_phrase(
        &self,
        norm_lower: &str,
        raw_shape: CasingShape,
        raw_surface: &str,
        capitalize_start: bool,
        context: u32,
    ) -> String {
        let parts: Vec<&str> = norm_lower.split(' ').collect();
        let noisy = context & CTX_SENT_TITLE_NOISY;
        let holiday = parts.len() == 2
            && HOLIDAY_MODIFIERS.contains(&parts[0])
            && parts[1].starts_with("günü");
        let mut out = String::new();
        for (i, part) in parts.iter().enumerate() {
            if i > 0 {
                out.push(' ');
            }
            let mut part_context = if i == 0 {
                context & (CTX_SENT_TITLE_NOISY | CTX_ADJ_DATE_NUM | CTX_AFTER_NUMBER)
            } else if i == parts.len() - 1 {
                noisy | (context & CTX_BEFORE_GAZETTEER_OR_HONORIFIC)
            } else {
                noisy
            };
            if holiday {
                part_context |= CTX_PROMOTE_PROPER_IN_CONTEXT;
            }
            out.push_str(&self.single_word(
                part,
                if i == 0 {
                    raw_shape
                } else {
                    CasingShape::Lower
                },
                Some(if i == 0 { raw_surface } else { part }),
                i == 0 && capitalize_start,
                part_context,
            ));
        }
        out
    }

    fn single_word(
        &self,
        word: &str,
        raw_shape: CasingShape,
        raw_surface: Option<&str>,
        capitalize_start: bool,
        context: u32,
    ) -> String {
        let noisy_title = context & CTX_SENT_TITLE_NOISY != 0;
        if let Some(cased) = self.dotted_or_initial(word, raw_shape, capitalize_start, context) {
            return cased;
        }
        if let Some(tech) = lookup(CANONICAL_TECH_TOKENS, word) {
            return tech.to_owned();
        }
        if word == "mah" {
            return self.mah(raw_shape, capitalize_start, noisy_title, context);
        }
        if contains_digit(word) {
            if let Some(cased) = self.alphanumeric(word, raw_surface) {
                return cased;
            }
        }
        if let Some(apostrophe) = index_of(word, '\'').filter(|&a| a > 0) {
            let stem = sub(word, 0, apostrophe);
            let tail = &word[stem.len()..];
            return self.apostrophized(
                stem,
                tail,
                raw_shape,
                raw_surface,
                capitalize_start,
                noisy_title,
            );
        }
        let word = self.foreign_upper_ascii_i(word, raw_shape, raw_surface);
        let word = word.as_str();
        if !self.sentence_all_caps && context & CTX_PROMOTE_PROPER_IN_CONTEXT != 0 {
            return tr_capitalize(word);
        }
        if MONTHS_AND_DAYS.contains(&word) {
            let date_context =
                context & (CTX_ADJ_DATE_NUM | CTX_BEFORE_GAZETTEER_OR_HONORIFIC) != 0;
            let author_title =
                !self.sentence_all_caps && !noisy_title && raw_shape == CasingShape::Title;
            return if capitalize_start || date_context || author_title {
                tr_capitalize(word)
            } else {
                word.to_owned()
            };
        }
        let cc = self.knowledge.lookup_casing(word);
        if let Some(cased) = from_corpus_counts(word, raw_shape, capitalize_start, cc.as_ref()) {
            return cased;
        }
        if let Some(cased) = self.casing_from_lexicon(word, cc.as_ref()) {
            return cased;
        }
        if let Some(cased) = self.author_casing(
            word,
            raw_shape,
            raw_surface,
            capitalize_start,
            noisy_title,
            context,
            cc.as_ref(),
        ) {
            return cased;
        }
        if capitalize_start {
            tr_capitalize(word)
        } else {
            word.to_owned()
        }
    }

    fn dotted_or_initial(
        &self,
        word: &str,
        raw_shape: CasingShape,
        capitalize_start: bool,
        context: u32,
    ) -> Option<String> {
        if let Some(dotted) = lookup(CANONICAL_DOTTED_ABBREVIATIONS, word) {
            let lower_first = dotted.chars().next().is_some_and(|c| c.is_lowercase());
            return Some(if capitalize_start && lower_first {
                tr_capitalize(dotted)
            } else {
                dotted.to_owned()
            });
        }
        if is_personal_initial(word) {
            let upper = context & CTX_PROMOTE_PROPER_IN_CONTEXT != 0
                || capitalize_start
                || (!self.sentence_all_caps && raw_shape == CasingShape::Title);
            return Some(if upper {
                tr_upper(word)
            } else {
                word.to_owned()
            });
        }
        None
    }

    fn mah(
        &self,
        raw_shape: CasingShape,
        capitalize_start: bool,
        noisy_title: bool,
        context: u32,
    ) -> String {
        if context & CTX_AFTER_NUMBER != 0 {
            return "mAh".to_owned();
        }
        if !self.sentence_all_caps
            && !noisy_title
            && (raw_shape == CasingShape::Title || context & CTX_BEFORE_GAZETTEER_OR_HONORIFIC != 0)
        {
            return "Mah".to_owned();
        }
        if capitalize_start { "Mah" } else { "mah" }.to_owned()
    }

    fn alphanumeric(&self, word: &str, raw_surface: Option<&str>) -> Option<String> {
        if let Some(spec) = numeric_tech_spec(word) {
            return Some(spec);
        }
        let raw = raw_surface.filter(|_| !self.sentence_all_caps)?;
        let raw = raw.replace('’', "'");
        if has_any_upper_letter(&raw) && tr_lower(&raw) == word {
            return Some(raw);
        }
        let apostrophe = index_of(word, '\'').filter(|&a| a > 0)?;
        if index_of(&raw, '\'') == Some(apostrophe) {
            let raw_stem = sub(&raw, 0, apostrophe);
            if has_any_upper_letter(raw_stem) && tr_lower(raw_stem) == sub(word, 0, apostrophe) {
                return Some(format!(
                    "{raw_stem}{}",
                    &word[sub(word, 0, apostrophe).len()..]
                ));
            }
        }
        None
    }

    fn apostrophized(
        &self,
        stem: &str,
        tail: &str,
        raw_shape: CasingShape,
        raw_surface: Option<&str>,
        capitalize_start: bool,
        noisy_title: bool,
    ) -> String {
        if is_digits_or_punct_only(stem) {
            return format!("{stem}{tail}");
        }
        if CANONICAL_UPPER_ACRONYM_STEMS.contains(&stem) {
            return format!("{}{tail}", tr_upper(stem));
        }
        let n = len(stem);
        if let Some(raw) = raw_surface.filter(|_| !self.sentence_all_caps) {
            let raw = raw.replace('’', "'");
            let raw_stem = match index_of(&raw, '\'').filter(|&a| a > 0) {
                Some(a) => sub(&raw, 0, a),
                None => &raw,
            };
            let shape = detect_shape(raw_stem);
            if shape == CasingShape::Upper && (2..=6).contains(&n) {
                return format!("{}{tail}", tr_upper(stem));
            }
            if shape == CasingShape::Mixed
                && !noisy_title
                && tr_lower(raw_stem) == stem
                && !self.lexicon_role(stem).has_common
            {
                return format!("{raw_stem}{tail}");
            }
        }
        let cc = self.knowledge.lookup_casing(stem);
        if let Some(cc) = &cc {
            if let Some(mixed) = &cc.best_mixed_surface {
                if cc.mixed >= 4 && cc.mixed > cc.lower + cc.title {
                    return format!("{mixed}{tail}");
                }
            }
            if cc.upper >= 5 && cc.upper > (cc.lower + cc.title) * 2 && (2..=6).contains(&n) {
                return format!("{}{tail}", tr_upper(stem));
            }
        }
        if !self.sentence_all_caps && raw_shape == CasingShape::Upper && (2..=6).contains(&n) {
            return format!("{}{tail}", tr_upper(stem));
        }
        if !capitalize_start && raw_shape == CasingShape::Lower {
            if let Some(cc) = &cc {
                if cc.lower >= 15 && cc.lower > (cc.title + cc.upper + cc.apostrophe_stem) * 4 {
                    return format!("{stem}{tail}");
                }
            }
            let raw_had_apostrophe =
                raw_surface.is_some_and(|r| r.contains('\'') || r.contains('’'));
            if raw_had_apostrophe && LOWERCASE_APOSTROPHE_SLANG_STEMS.contains(&stem) {
                return format!("{stem}{tail}");
            }
        }
        format!("{}{tail}", tr_capitalize(stem))
    }

    /// The word with its "ı" as "i" when it was written in uppercase with an "I" that
    /// can be a foreign "I", such as "DAVID", and the corpus has the "i" spelling.
    fn foreign_upper_ascii_i(
        &self,
        word: &str,
        raw_shape: CasingShape,
        raw_surface: Option<&str>,
    ) -> String {
        let Some(raw) = raw_surface else {
            return word.to_owned();
        };
        if self.sentence_all_caps
            || raw_shape != CasingShape::Upper
            || !raw.contains('I')
            || has_upper_turkish_diacritics(raw)
            || !word.contains('ı')
        {
            return word.to_owned();
        }
        let cc = self.knowledge.lookup_casing(word);
        if cc.as_ref().map_or(true, |cc| cc.total() < 3) && !self.lexicon_role(word).has_any() {
            let folded = word.replace('ı', "i");
            if self
                .knowledge
                .lookup_casing(&folded)
                .is_some_and(|alt| alt.total() >= 4)
            {
                return folded;
            }
        }
        word.to_owned()
    }

    fn casing_from_lexicon(&self, word: &str, cc: Option<&CasingCounts>) -> Option<String> {
        if cc.is_some_and(|cc| cc.total() >= 5 || cc.lower >= 2) || len(word) < 2 {
            return None;
        }
        let role = self.lexicon_role(word);
        if !role.has_common && role.only_bare_abbr && len(word) <= 5 {
            return Some(tr_upper(word));
        }
        if !role.has_common && role.has_proper_no_apostrophe {
            return Some(tr_capitalize(word));
        }
        None
    }

    #[allow(clippy::too_many_arguments)]
    fn author_casing(
        &self,
        word: &str,
        raw_shape: CasingShape,
        raw_surface: Option<&str>,
        capitalize_start: bool,
        noisy_title: bool,
        context: u32,
        cc: Option<&CasingCounts>,
    ) -> Option<String> {
        if self.sentence_all_caps {
            return None;
        }
        if !noisy_title && raw_shape == CasingShape::Mixed {
            if let Some(raw) = raw_surface {
                if let Some(mixed) = self.camel_or_hyphen_case(word, raw, cc) {
                    return Some(mixed);
                }
            }
        }
        if raw_shape == CasingShape::Title && !capitalize_start {
            if !noisy_title {
                if context & CTX_BEFORE_GAZETTEER_OR_HONORIFIC != 0
                    || cc.map_or(true, |cc| cc.lower < 25 || cc.title * 5 >= cc.lower)
                {
                    return Some(tr_capitalize(word));
                }
            } else if cc.map_or(true, |cc| cc.lower < 3) && !self.lexicon_role(word).has_common {
                return Some(tr_capitalize(word));
            }
        }
        let n = len(word);
        if raw_shape == CasingShape::Upper && n >= 2 {
            if n <= 5 && cc.map_or(true, |cc| cc.lower < 15) {
                return Some(tr_upper(word));
            }
            if n <= 8 && cc.is_some_and(|cc| cc.upper >= 4 && cc.upper > (cc.lower + cc.title) * 2)
            {
                return Some(tr_upper(word));
            }
        }
        None
    }

    fn camel_or_hyphen_case(
        &self,
        word: &str,
        raw: &str,
        cc: Option<&CasingCounts>,
    ) -> Option<String> {
        let raw = raw.replace('’', "'");
        if word.find('-').is_some_and(|i| i > 0) && tr_lower(&raw) == word {
            return Some(raw);
        }
        if cc.map_or(true, |cc| cc.lower < 5)
            && !is_shift_slip_prefix(&raw)
            && !self.lexicon_role(word).has_common
        {
            let raw_lower = tr_lower(&raw);
            if raw_lower == word {
                return Some(raw);
            }
            if len(&raw_lower) >= 4 && len(word) > len(&raw_lower) && word.starts_with(&raw_lower) {
                return Some(format!("{raw}{}", super::types::from(word, len(&raw))));
            }
        }
        None
    }

    fn lexicon_role(&self, word: &str) -> LexiconRole {
        let mut role = LexiconRole::default();
        if len(word) < 2 {
            return role;
        }
        for a in self.morph.strict_analyses(word).iter() {
            if !self.morph.is_known_lexical(a) {
                continue;
            }
            let has_ending = !a.suffix.is_empty();
            match a.item.secondary_pos.as_str() {
                "Abbrv" => {
                    role.has_any_proper = true;
                    if !has_ending {
                        role.only_bare_abbr = true;
                    }
                }
                "Prop" => {
                    role.has_any_proper = true;
                    if !has_ending
                        || (!self.morph.proper_noun_takes_apostrophe(a)
                            && !a.morphemes.iter().any(|m| m.id == "A3pl"))
                    {
                        role.has_proper_no_apostrophe = true;
                    }
                }
                _ => role.has_common = true,
            }
        }
        role
    }
}

fn from_corpus_counts(
    word: &str,
    raw_shape: CasingShape,
    capitalize_start: bool,
    cc: Option<&CasingCounts>,
) -> Option<String> {
    let cc = cc?;
    if let Some(mixed) = &cc.best_mixed_surface {
        if cc.mixed >= 4 && cc.mixed > cc.lower + cc.title + cc.upper {
            return Some(mixed.clone());
        }
    }
    let n = len(word);
    if cc.upper >= 8 && cc.upper > (cc.lower + cc.title) * 2 && (2..=6).contains(&n) {
        return Some(tr_upper(word));
    }
    if cc.total() >= 6
        && cc.title > cc.lower * 3
        && cc.title >= 5
        && (capitalize_start
            || raw_shape != CasingShape::Lower
            || !LOWERCASE_HEADLINE_BIAS_STOPWORDS.contains(&word))
    {
        return Some(tr_capitalize(word));
    }
    None
}

fn has_any_upper_letter(s: &str) -> bool {
    s.chars().any(|c| is_letter(c) && is_upper(c))
}

/// Whether a word starts with two capitals and has no others, as when the shift key
/// was held too long.
fn is_shift_slip_prefix(s: &str) -> bool {
    let chars: Vec<char> = s.chars().collect();
    chars.len() >= 3
        && is_upper(chars[0])
        && is_upper(chars[1])
        && !chars[2..].iter().any(|&c| is_letter(c) && is_upper(c))
}

/// A number followed by a unit of frequency, bandwidth or charge, with the unit's
/// usual case, such as "3GHz".
fn numeric_tech_spec(word: &str) -> Option<String> {
    let digits = word.chars().take_while(|&c| is_digit(c)).count();
    if digits == 0 || digits >= len(word) {
        return None;
    }
    let (number, unit) = word.split_at(sub(word, 0, digits).len());
    let unit = match unit {
        "ghz" => "GHz",
        "mhz" => "MHz",
        "khz" => "kHz",
        "hz" => "Hz",
        "mbps" => "Mbps",
        "gbps" => "Gbps",
        "kbps" => "Kbps",
        "mah" => "mAh",
        _ => return None,
    };
    Some(format!("{number}{unit}"))
}
