//! Zemberek's lattice deasciifier model, `lattice_deasciifier.bin`: corpus priors, the
//! weights of the letter model and the weights of the sentence features.
//! Python: `_Model`, `_LexiconPriors` and `_WeightTable` in `zeyrek/lattice_deasciifier.py`.

use std::collections::{HashMap, HashSet};

use super::candidates::Candidate;
use super::text::{Casing, JString, is};
use crate::data::{Error, error};

/// Reads the values Java's `DataOutputStream` writes.
struct Reader<'a> {
    data: &'a [u8],
    offset: usize,
}

impl<'a> Reader<'a> {
    fn bytes(&mut self, size: usize) -> Result<&'a [u8], Error> {
        let Some(bytes) = self.data.get(self.offset..self.offset + size) else {
            return error("The lattice deasciifier model ends too early");
        };
        self.offset += size;
        Ok(bytes)
    }

    fn int(&mut self) -> Result<i32, Error> {
        let bytes = self.bytes(4)?;
        Ok(i32::from_be_bytes([bytes[0], bytes[1], bytes[2], bytes[3]]))
    }

    fn count(&mut self) -> Result<usize, Error> {
        let value = self.int()?;
        usize::try_from(value)
            .or_else(|_| error("A negative count in the lattice deasciifier model"))
    }

    fn short(&mut self) -> Result<u16, Error> {
        let bytes = self.bytes(2)?;
        Ok(u16::from_be_bytes([bytes[0], bytes[1]]))
    }

    fn byte(&mut self) -> Result<u8, Error> {
        Ok(self.bytes(1)?[0])
    }

    fn utf(&mut self) -> Result<JString, Error> {
        let size = self.short()? as usize;
        match std::str::from_utf8(self.bytes(size)?) {
            Ok(text) => Ok(text.encode_utf16().collect()),
            Err(_) => error("A string of the lattice deasciifier model isn't UTF-8"),
        }
    }

    fn expect(&mut self, magic: i32, version: i32, name: &str) -> Result<(), Error> {
        if self.int()? != magic || self.int()? != version {
            return error(format!("Not a {name} of the lattice deasciifier model"));
        }
        Ok(())
    }
}

struct Level {
    key_count: u32,
    seeds: Vec<u8>,
    failed: Vec<u32>,
}

/// The weights of hashed features, found with Zemberek's `MultiLevelMphf`, a minimal
/// perfect hash, and checked with a 16-bit fingerprint of the feature. A feature that
/// isn't in the table weighs 0.
pub(super) struct WeightTable {
    levels: Vec<Level>,
    fingerprints: Vec<u16>,
    codes: Vec<u8>,
    codebook: Vec<f32>,
}

fn mphf_hash(k0: u32, k1: u32, seed: u32) -> u32 {
    let mut d = if seed > 0 { seed } else { 0x811C_9DC5 };
    d = (d ^ k0).wrapping_mul(16_777_619);
    d = (d ^ k1).wrapping_mul(16_777_619);
    d & 0x7FFF_FFFF
}

impl WeightTable {
    fn read(reader: &mut Reader) -> Result<WeightTable, Error> {
        reader.expect(0x5A4C_5754, 1, "weight table")?;
        let count = reader.count()?;
        let mut table = WeightTable {
            levels: Vec::new(),
            fingerprints: Vec::new(),
            codes: Vec::new(),
            codebook: Vec::new(),
        };
        if count == 0 {
            return Ok(table);
        }
        for _ in 0..reader.count()? {
            let key_count = reader.int()? as u32;
            let bucket_count = reader.count()?;
            let seeds = reader.bytes(bucket_count)?.to_vec();
            let failed = (0..reader.count()?)
                .map(|_| reader.int().map(|index| index as u32))
                .collect::<Result<_, _>>()?;
            table.levels.push(Level {
                key_count,
                seeds,
                failed,
            });
        }
        table.fingerprints = (0..count)
            .map(|_| reader.short())
            .collect::<Result<_, _>>()?;
        table.codes = reader.bytes(count)?.to_vec();
        table.codebook = (0..256)
            .map(|_| reader.int().map(|bits| f32::from_bits(bits as u32)))
            .collect::<Result<_, _>>()?;
        Ok(table)
    }

    pub(super) fn size(&self) -> usize {
        self.codes.len()
    }

    pub(super) fn get(&self, key: u64) -> f32 {
        if self.levels.is_empty() {
            return 0.0;
        }
        let k0 = key as u32;
        let k1 = (key >> 32) as u32;
        let initial = mphf_hash(k0, k1, 0);
        let mut slot = 0;
        for (i, level) in self.levels.iter().enumerate() {
            let seed = level.seeds[initial as usize % level.seeds.len()];
            if seed != 0 {
                slot = (mphf_hash(k0, k1, u32::from(seed)) % level.key_count) as usize;
                if i > 0 {
                    slot = self.levels[i - 1].failed[slot] as usize;
                }
                break;
            }
        }
        let fingerprint = ((key >> 48) ^ (key >> 32) ^ (key >> 16)) as u16;
        let fingerprint = if fingerprint == 0 { 1 } else { fingerprint };
        if self.fingerprints[slot] != fingerprint {
            return 0.0;
        }
        self.codebook[self.codes[slot] as usize]
    }

    pub(super) fn sum(&self, keys: &[u64]) -> f32 {
        keys.iter()
            .map(|&key| self.get(key))
            .fold(0.0, |a, b| a + b)
    }
}

/// The spellings of an ASCII word seen in the corpus, most frequent first, with their
/// log probabilities.
pub(super) struct ConfusionSet {
    pub(super) surfaces: Vec<JString>,
    log_probs: Vec<f32>,
}

impl ConfusionSet {
    pub(super) fn log_prob(&self, surface: &[u16], unseen: f32) -> f32 {
        self.surfaces
            .iter()
            .zip(&self.log_probs)
            .find(|(seen, _)| seen.as_slice() == surface)
            .map_or(unseen, |(_, &log_prob)| log_prob)
    }
}

const SEED_FOREIGN_KEEP: &str = "bios ram rom iso cpu gpu usb hdmi wifi pdf html http https \
    url uri api sdk sql xml json css php linux windows macos android ios iphone ipad apple \
    google microsoft youtube facebook twitter instagram whatsapp linkedin github docker \
    kubernetes online superonline offline link email server client browser router \
    bluetooth ssd hdd lcd oled uhd raid rfid midi ibm intel nvidia amd cisco oracle sap \
    cia fbi nsa nato uefa fifa fiba nba ceo cfo cto coo vip dns vpn tcp udp ssh ftp smtp \
    imap gui cli iot erp crm seo gif jpeg jpg png mp3 mp4 mkv rar exe dll apk ikea bim \
    migros carrefour starbucks netflix spotify amazon tesla spacex boeing airbus ford fiat \
    audi mini nikon canon sony samsung xiaomi huawei asus acer dell lenovo philips bosch \
    siemens lg sdn";
const SEED_ALLCAPS_FOREIGN: &str = "it ai ui ux id ip os pc tv cd dvd hd sd sim pin bit ram \
    rom iso bios cia fbi ibm avi zip bbc cnn ntv usb cpu gpu ssd";
const ALLCAPS_TURKISH_ACRONYMS: &str = "tuik:tüik tubitak:tübitak osym:ösym iett:iett \
    iski:iski aihm:aihm dhmi:dhmi disk:disk tisk:tisk igdas:iğdaş tedas:tedaş botas:botaş \
    tusas:tusaş rtuk:rtük tusiad:tüsiad musiad:müsiad turk:türk turksat:türksat \
    turkcell:turkcell ibb:ibb ito:ito itu:itü odtu:odtü ytu:ytü ktu:ktü ab:ab abd:abd \
    tbmm:tbmm kktc:kktc tcdd:tcdd thy:thy tsk:tsk sgk:sgk kdv:kdv trt:trt ptt:ptt kyk:kyk \
    meb:meb egm:egm hgs:hgs ogs:ogs pkk:pkk chp:chp akp:akp mhp:mhp tobb:tobb bddk:bddk \
    spk:spk epdk:epdk kvkk:kvkk kobi:kobi toki:toki afad:afad umke:umke iskur:işkur \
    kosgeb:kosgeb otv:ötv mit:mit ais:ais ales:ales kpss:kpss yks:yks lgs:lgs tff:tff \
    tcmb:tcmb tmsf:tmsf";
const SEED_UNLISTED_TURKISH: &str = "superpozisyon:süperpozisyon \
    superpozisyonu:süperpozisyonu tensor:tensör tensorler:tensörler tensorlere:tensörlere \
    kubit:kübit kubitler:kübitler kubitlerin:kübitlerin kubitlerinin:kübitlerinin \
    sarj:şarj sarji:şarjı sarzim:şarzım sarzi:şarzı yanliz:yanlız yanlizca:yanlızca \
    birsey:birşey birseyler:birşeyler bisey:bişey biseyler:bişeyler bisi:bişi bise:bişe \
    bikac:bikaç hicbi:hiçbi hicbirsey:hiçbirşey hersey:herşey insallah:inşallah \
    masallah:maşallah napalim:napalım naptin:naptın sagol:sağol sagolun:sağolun \
    yazikki:yazıkki hosbulduk:hoşbulduk hosgeldin:hoşgeldin hosgeldiniz:hoşgeldiniz \
    arkdaslar:arkdaşlar ogretmnler:öğretmnler orjinal:orjinal";
const TABOO_SURFACES: &str = "sik siki sikin sikti göt götü göte amcık";

fn words(list: &str) -> HashSet<JString> {
    list.split_whitespace()
        .map(|word| word.encode_utf16().collect())
        .collect()
}

fn pairs(list: &str) -> HashMap<JString, JString> {
    list.split_whitespace()
        .filter_map(|pair| pair.split_once(':'))
        .map(|(key, value)| (key.encode_utf16().collect(), value.encode_utf16().collect()))
        .collect()
}

/// How often each spelling of an ASCII word is seen in a corpus, for common words and,
/// in the middle of a sentence, for proper nouns; words to keep in ASCII, such as
/// "windows"; Turkish acronyms; and how often each lemma is seen.
pub(super) struct LexiconPriors {
    foreign_keep: HashSet<JString>,
    allcaps_foreign: HashSet<JString>,
    acronyms: HashMap<JString, JString>,
    taboo: HashSet<JString>,
    confusions: HashMap<JString, ConfusionSet>,
    proper_confusions: HashMap<JString, ConfusionSet>,
    pub(super) lemma_counts: WeightTable,
}

impl LexiconPriors {
    fn read(reader: &mut Reader) -> Result<LexiconPriors, Error> {
        reader.expect(0x5A4C_5052, 2, "lexicon prior table")?;
        let mut foreign_keep = words(SEED_FOREIGN_KEEP);
        for _ in 0..reader.count()? {
            foreign_keep.insert(reader.utf()?);
        }
        let mut confusions = read_confusions(reader)?;
        for (ascii, surface) in pairs(SEED_UNLISTED_TURKISH) {
            confusions.entry(ascii).or_insert_with(|| ConfusionSet {
                surfaces: vec![surface],
                log_probs: vec![0.0],
            });
        }
        let proper_confusions = read_confusions(reader)?;
        Ok(LexiconPriors {
            foreign_keep,
            allcaps_foreign: words(SEED_ALLCAPS_FOREIGN),
            acronyms: pairs(ALLCAPS_TURKISH_ACRONYMS),
            taboo: words(TABOO_SURFACES),
            confusions,
            proper_confusions,
            lemma_counts: WeightTable::read(reader)?,
        })
    }

    pub(super) fn is_foreign_ascii_keep(&self, ascii_lower: &[u16], casing: Casing) -> bool {
        if is(ascii_lower, "yok") {
            return false;
        }
        if casing == Casing::Upper {
            if self.acronyms.contains_key(ascii_lower) {
                return false;
            }
            if self.allcaps_foreign.contains(ascii_lower) {
                return true;
            }
        }
        self.foreign_keep.contains(ascii_lower)
    }

    pub(super) fn acronym(&self, ascii_lower: &[u16]) -> Option<&JString> {
        self.acronyms.get(ascii_lower)
    }

    pub(super) fn is_taboo(&self, surface: &[u16]) -> bool {
        self.taboo.contains(surface)
    }

    /// The spellings of a word: of a proper noun first for a capitalized word in the
    /// middle of a sentence, and of a common word first otherwise.
    pub(super) fn confusion(
        &self,
        ascii_lower: &[u16],
        casing: Casing,
        sentence_start: bool,
    ) -> Option<&ConfusionSet> {
        if !sentence_start && casing == Casing::Title {
            self.proper_confusions
                .get(ascii_lower)
                .or_else(|| self.confusions.get(ascii_lower))
        } else {
            self.confusions
                .get(ascii_lower)
                .or_else(|| self.proper_confusions.get(ascii_lower))
        }
    }

    pub(super) fn lemma_log_count(&self, candidate: &Candidate) -> f32 {
        let count = self.lemma_counts.get(candidate.lemma_hash);
        if count == 0.0 && candidate.base_lemma_hash != candidate.lemma_hash {
            return self.lemma_counts.get(candidate.base_lemma_hash);
        }
        count
    }
}

fn read_confusions(reader: &mut Reader) -> Result<HashMap<JString, ConfusionSet>, Error> {
    let count = reader.count()?;
    let mut confusions = HashMap::with_capacity(count);
    for _ in 0..count {
        let key = reader.utf()?;
        reader.short()?;
        let size = reader.byte()?;
        let mut surfaces = Vec::with_capacity(size as usize);
        let mut log_probs = Vec::with_capacity(size as usize);
        for _ in 0..size {
            surfaces.push(reader.utf()?);
            log_probs.push(f32::from(reader.byte()? as i8) / 16.0);
        }
        confusions.insert(
            key,
            ConfusionSet {
                surfaces,
                log_probs,
            },
        );
    }
    Ok(confusions)
}

pub(super) struct Model {
    pub(super) priors: LexiconPriors,
    pub(super) letters: WeightTable,
    pub(super) sentences: WeightTable,
}

impl Model {
    pub(super) fn read(data: &[u8]) -> Result<Model, Error> {
        let mut reader = Reader { data, offset: 0 };
        reader.expect(0x5A4C_444D, 1, "model")?;
        Ok(Model {
            priors: LexiconPriors::read(&mut reader)?,
            letters: WeightTable::read(&mut reader)?,
            sentences: WeightTable::read(&mut reader)?,
        })
    }
}
