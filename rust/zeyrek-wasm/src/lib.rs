//! zeyrek's morphological analyzer for JavaScript, through WebAssembly. It runs in
//! browsers, browser extensions and Node.
//!
//! The analyzer reads zeyrek's data files, which JavaScript loads and passes to
//! `new MorphAnalyzer(files)` as `Uint8Array`s. `resourceFiles()` names them and
//! gives their paths in zeyrek's `resources` folder:
//!
//! ```js
//! const files = {};
//! for (const [name, path] of Object.entries(resourceFiles())) {
//!   files[name] = new Uint8Array(await (await fetch(base + path)).arrayBuffer());
//! }
//! const analyzer = new MorphAnalyzer(files);
//! analyzer.lemmatize("Kitaplarımızı okuyamadılar."); // ["kitap", "okumak", "."]
//! ```
//!
//! Offsets in the text are in UTF-16 code units, the indices of JavaScript strings.

use serde::{Deserialize, Serialize};
use wasm_bindgen::prelude::*;
use zeyrek_core::{Error, Lemmas, Options, Parse, Resources};

/// The data files of the analyzer: the name JavaScript passes each one under, and
/// its path in zeyrek's `resources` folder.
pub const RESOURCE_FILES: [(&str, &str); 7] = [
    ("lexiconCache", "tr/lexicon.cache"),
    ("graph", "tr/morphotactics.txt"),
    ("informalGraph", "tr/morphotactics-informal.txt"),
    ("abbreviations", "tokenization/abbreviations.txt"),
    (
        "sentenceBoundaryModel",
        "tokenization/sentence-boundary-model.bin",
    ),
    ("ordinals", "tr/turkish-ordinal-numbers.txt"),
    ("disambiguationModel", "tr/ambiguity/model_15k_v25.bin"),
];

/// The resources from the contents of the files of [`RESOURCE_FILES`], in its order.
pub fn resources(mut files: Vec<Vec<u8>>) -> Result<Resources, String> {
    if files.len() != RESOURCE_FILES.len() {
        return Err(format!(
            "Expected {} files, got {}",
            RESOURCE_FILES.len(),
            files.len()
        ));
    }
    let mut text = |index: usize| {
        String::from_utf8(std::mem::take(&mut files[index]))
            .map_err(|_| format!("{} isn't UTF-8", RESOURCE_FILES[index].1))
    };
    Ok(Resources {
        graph: text(1)?,
        informal_graph: text(2)?,
        abbreviations: text(3)?,
        ordinals: text(5)?,
        lexicon_cache: std::mem::take(&mut files[0]),
        sentence_boundary_model: std::mem::take(&mut files[4]),
        disambiguation_model: std::mem::take(&mut files[6]),
    })
}

/// The options of `new MorphAnalyzer(files, options)`. Each one is optional.
#[derive(Clone, Copy, Debug, Default, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct JsOptions {
    /// Whether to analyze informal, spoken Turkish too, such as "geliyom".
    pub informal: bool,
    /// Whether to analyze words as if they had the diacritics they're missing.
    pub ignore_diacritics: bool,
    /// How many words' analyses to keep. zeyrek's default when it's missing.
    pub cache_size: Option<usize>,
    /// Whether to analyze a word that the dictionaries list, but that a shorter
    /// root and a suffix also make, from that root.
    pub inner_roots: bool,
}

impl From<JsOptions> for Options {
    fn from(options: JsOptions) -> Options {
        let defaults = Options::default();
        Options {
            informal: options.informal,
            ignore_diacritics: options.ignore_diacritics,
            inner_roots: options.inner_roots,
            cache_size: options.cache_size.unwrap_or(defaults.cache_size),
            ..defaults
        }
    }
}

/// One analysis of a word.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct JsParse {
    pub lemma: String,
    pub pos: String,
    pub morphemes: Vec<String>,
    pub formatted: String,
}

impl From<Parse> for JsParse {
    fn from(parse: Parse) -> JsParse {
        JsParse {
            lemma: parse.lemma,
            pos: parse.pos,
            morphemes: parse.morphemes,
            formatted: parse.formatted,
        }
    }
}

/// A word of a sentence, `text.slice(start, end)`, with its most likely analysis in
/// the sentence and all its analyses.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct JsWord {
    pub word: String,
    pub start: usize,
    pub end: usize,
    pub best: JsParse,
    pub analyses: Vec<JsParse>,
}

/// A sentence of a text, `text.slice(start, end)`, and its words.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct JsSentence {
    pub text: String,
    pub start: usize,
    pub end: usize,
    pub words: Vec<JsWord>,
}

/// Turns byte offsets of a text, in increasing order, into UTF-16 offsets.
struct Utf16Offsets<'a> {
    text: &'a str,
    byte: usize,
    utf16: usize,
}

impl Utf16Offsets<'_> {
    fn of(&mut self, byte: usize) -> usize {
        self.utf16 += self.text[self.byte..byte].encode_utf16().count();
        self.byte = byte;
        self.utf16
    }
}

/// The sentences of a text and the analyses of their words, with UTF-16 offsets.
pub fn analyze_sentences(
    analyzer: &zeyrek_core::MorphAnalyzer,
    text: &str,
) -> Result<Vec<JsSentence>, Error> {
    let mut offsets = Utf16Offsets {
        text,
        byte: 0,
        utf16: 0,
    };
    Ok(analyzer
        .analyze_sentences(text)?
        .into_iter()
        .map(|sentence| {
            let start = offsets.of(sentence.start);
            let words = sentence
                .words
                .into_iter()
                .map(|word| JsWord {
                    start: offsets.of(word.start),
                    end: offsets.of(word.end),
                    word: word.word,
                    best: word.best.into(),
                    analyses: word.analyses.into_iter().map(JsParse::from).collect(),
                })
                .collect();
            JsSentence {
                start,
                end: offsets.of(sentence.end),
                text: sentence.text,
                words,
            }
        })
        .collect())
}

#[wasm_bindgen(typescript_custom_section)]
const TYPES: &str = r#"
/** The contents of the files `resourceFiles()` names, under the same names. */
export interface ResourceFiles {
    lexiconCache: Uint8Array;
    graph: Uint8Array;
    informalGraph: Uint8Array;
    abbreviations: Uint8Array;
    sentenceBoundaryModel: Uint8Array;
    ordinals: Uint8Array;
    disambiguationModel: Uint8Array;
}

export interface Options {
    /** Whether to analyze informal, spoken Turkish too, such as "geliyom". */
    informal?: boolean;
    /** Whether to analyze words as if they had the diacritics they're missing. */
    ignoreDiacritics?: boolean;
    /** How many words' analyses to keep. */
    cacheSize?: number;
    /** Whether to analyze a word that a shorter root and a suffix also make from that root. */
    innerRoots?: boolean;
}

/** One analysis of a word. */
export interface Parse {
    lemma: string;
    pos: string;
    morphemes: string[];
    formatted: string;
}

/** A word of a sentence, `text.slice(start, end)`. */
export interface Word {
    word: string;
    start: number;
    end: number;
    best: Parse;
    analyses: Parse[];
}

/** A sentence of a text, `text.slice(start, end)`. */
export interface Sentence {
    text: string;
    start: number;
    end: number;
    words: Word[];
}
"#;

fn js_error(error: impl std::fmt::Display) -> JsError {
    JsError::new(&error.to_string())
}

fn to_js<T: Serialize>(value: &T) -> Result<JsValue, JsError> {
    value
        .serialize(&serde_wasm_bindgen::Serializer::json_compatible())
        .map_err(js_error)
}

/// The names of the data files `new MorphAnalyzer` needs, each with its path in
/// zeyrek's `resources` folder.
#[wasm_bindgen(js_name = resourceFiles, unchecked_return_type = "Record<keyof ResourceFiles, string>")]
pub fn resource_files() -> Result<JsValue, JsError> {
    to_js(
        &RESOURCE_FILES
            .into_iter()
            .collect::<std::collections::BTreeMap<_, _>>(),
    )
}

/// The bytes of a typed array, or `None` if `value` isn't one. `dyn_into` checks
/// `instanceof`, which is false for an array made in another realm, such as the
/// page of a browser extension's content script, so this reads the array through
/// `ArrayBuffer.isView` and its properties instead.
fn view_bytes(value: &JsValue) -> Option<Vec<u8>> {
    if !js_sys::ArrayBuffer::is_view(value) {
        return None;
    }
    let get = |key: &str| js_sys::Reflect::get(value, &JsValue::from_str(key)).ok();
    let buffer = get("buffer")?;
    let offset = get("byteOffset")?.as_f64()? as u32;
    let length = get("byteLength")?.as_f64()? as u32;
    Some(js_sys::Uint8Array::new_with_byte_offset_and_length(&buffer, offset, length).to_vec())
}

/// zeyrek's morphological analyzer of Turkish.
#[wasm_bindgen]
pub struct MorphAnalyzer(zeyrek_core::MorphAnalyzer);

#[wasm_bindgen]
impl MorphAnalyzer {
    /// The analyzer of the data files in `files`, an object with a `Uint8Array` for
    /// each name of `resourceFiles()`. `options` may set `informal`,
    /// `ignoreDiacritics` and `cacheSize`.
    #[wasm_bindgen(constructor)]
    pub fn new(
        #[wasm_bindgen(unchecked_param_type = "ResourceFiles")] files: &JsValue,
        #[wasm_bindgen(unchecked_optional_param_type = "Options")] options: JsValue,
    ) -> Result<MorphAnalyzer, JsError> {
        let contents = RESOURCE_FILES
            .iter()
            .map(|(name, path)| {
                js_sys::Reflect::get(files, &JsValue::from_str(name))
                    .ok()
                    .and_then(|value| view_bytes(&value))
                    .ok_or_else(|| js_error(format!("files.{name} isn't a Uint8Array of {path}")))
            })
            .collect::<Result<Vec<_>, _>>()?;
        let options: JsOptions = if options.is_undefined() || options.is_null() {
            JsOptions::default()
        } else if !options.is_object() {
            return Err(js_error("options must be an object"));
        } else {
            // serde-wasm-bindgen reads only the fields it knows, so it can't reject
            // the others.
            let known = ["informal", "ignoreDiacritics", "cacheSize"];
            for key in js_sys::Object::keys(options.unchecked_ref::<js_sys::Object>()) {
                let key = key.as_string().unwrap_or_default();
                if !known.contains(&key.as_str()) {
                    return Err(js_error(format!(
                        "Unknown option {key}, expected one of {}",
                        known.join(", ")
                    )));
                }
            }
            serde_wasm_bindgen::from_value(options).map_err(js_error)?
        };
        let resources = resources(contents).map_err(js_error)?;
        zeyrek_core::MorphAnalyzer::new(&resources, options.into())
            .map(MorphAnalyzer)
            .map_err(js_error)
    }

    /// The lemma of each word of a text, from its most likely analysis in its
    /// sentence. A word without analyses is its own lemma.
    pub fn lemmatize(&self, text: &str) -> Result<Vec<String>, JsError> {
        match self.0.lemmatize(text).map_err(js_error)? {
            Lemmas::Best(lemmas) => Ok(lemmas),
            Lemmas::All(_) => unreachable!("the analyzer is made without return_all_lemmas"),
        }
    }

    /// Every analysis of a word.
    #[wasm_bindgen(js_name = analyzeWord, unchecked_return_type = "Parse[]")]
    pub fn analyze_word(&self, word: &str) -> Result<JsValue, JsError> {
        let parses: Vec<JsParse> = self
            .0
            .analyze_word(word)
            .map_err(js_error)?
            .into_iter()
            .map(JsParse::from)
            .collect();
        to_js(&parses)
    }

    /// The sentences of a text, each with its words, their most likely analyses and
    /// all their analyses, and where each sentence and word is in the text.
    #[wasm_bindgen(js_name = analyzeSentences, unchecked_return_type = "Sentence[]")]
    pub fn analyze_sentences(&self, text: &str) -> Result<JsValue, JsError> {
        to_js(&analyze_sentences(&self.0, text).map_err(js_error)?)
    }
}

#[cfg(test)]
mod tests {
    use std::path::Path;
    use std::sync::OnceLock;

    use super::*;

    fn analyzer() -> &'static zeyrek_core::MorphAnalyzer {
        static ANALYZER: OnceLock<zeyrek_core::MorphAnalyzer> = OnceLock::new();
        ANALYZER.get_or_init(|| {
            let folder = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../src/zeyrek/resources");
            let files = RESOURCE_FILES
                .iter()
                .map(|(_, path)| std::fs::read(folder.join(path)).unwrap())
                .collect();
            zeyrek_core::MorphAnalyzer::new(&resources(files).unwrap(), Options::default()).unwrap()
        })
    }

    /// `text.slice(start, end)` in JavaScript.
    fn slice(text: &str, start: usize, end: usize) -> String {
        let units: Vec<u16> = text.encode_utf16().collect();
        String::from_utf16(&units[start..end]).unwrap()
    }

    #[test]
    fn offsets_are_javascript_string_indices() {
        // "😀" is two UTF-16 code units and four bytes, "ı" one unit and two bytes.
        let text = "😀 Kitaplarımızı okuduk. Çocuklar 🍎 yediler.";
        let sentences = analyze_sentences(analyzer(), text).unwrap();
        assert_eq!(sentences.len(), 2);
        for sentence in &sentences {
            assert_eq!(slice(text, sentence.start, sentence.end), sentence.text);
            for word in &sentence.words {
                assert_eq!(slice(text, word.start, word.end), word.word);
            }
        }
        let words: Vec<(&str, &str)> = sentences
            .iter()
            .flat_map(|s| &s.words)
            .map(|w| (w.word.as_str(), w.best.lemma.as_str()))
            .collect();
        assert!(words.contains(&("Kitaplarımızı", "kitap")));
        assert!(words.contains(&("yediler", "yemek")));
    }

    #[test]
    fn resources_need_every_file() {
        let error = resources(vec![Vec::new(); 6]).err().unwrap();
        assert_eq!(error, "Expected 7 files, got 6");
    }

    #[test]
    fn text_files_must_be_utf8() {
        let mut files = vec![Vec::new(); 7];
        files[1] = vec![0xff];
        let error = resources(files).err().unwrap();
        assert_eq!(error, "tr/morphotactics.txt isn't UTF-8");
    }
}
