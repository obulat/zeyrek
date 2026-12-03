//! Zemberek's lattice deasciifier model, `lattice_deasciifier.bin`: corpus priors, the
//! weights of the letter model and the weights of the sentence features.
//! Python: `_Model`, `_LexiconPriors` and `_WeightTable` in `zeyrek/lattice_deasciifier.py`.

use std::collections::{HashMap, HashSet};

use super::candidates::Candidate;
use super::text::{Casing, JString, is, j};
use crate::binary::{Reader, WeightTable};
use crate::data::Error;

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
            foreign_keep.insert(j(&reader.utf()?));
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
        let key = j(&reader.utf()?);
        reader.short()?;
        let size = reader.byte()?;
        let mut surfaces = Vec::with_capacity(size as usize);
        let mut log_probs = Vec::with_capacity(size as usize);
        for _ in 0..size {
            surfaces.push(j(&reader.utf()?));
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
        let mut reader = Reader::new(data, "lattice deasciifier model");
        reader.expect(0x5A4C_444D, 1, "model")?;
        Ok(Model {
            priors: LexiconPriors::read(&mut reader)?,
            letters: WeightTable::read(&mut reader)?,
            sentences: WeightTable::read(&mut reader)?,
        })
    }
}
