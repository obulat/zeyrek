# Changelog

## 1.0.0

Zeyrek 1.0.0 ports most of Zemberek's Turkish natural language processing features to Python. The [documentation](https://obulat.github.io/zeyrek/) describes each of them.

- Disambiguation ([#60](https://github.com/obulat/zeyrek/pull/60), [#63](https://github.com/obulat/zeyrek/pull/63)). `disambiguate` chooses the analysis of each word that fits its sentence, with Zemberek's model and a few rules on top. `lemmatize` returns the lemma of that analysis, so `onun` in "Mektup onun tarafından yazıldı" is `o`, not `onmak` as in 0.2.0. On the TrMor2016 test set the chosen analysis is correct for 83.7% of the words, up from 62.4%. The [benchmarks](https://obulat.github.io/zeyrek/latest/benchmarks.html) compare zeyrek with Zemberek on four corpora ([#88](https://github.com/obulat/zeyrek/pull/88)).
- Analysis in Rust ([#80](https://github.com/obulat/zeyrek/pull/80), [#105](https://github.com/obulat/zeyrek/pull/105)). On CPython on Linux and macOS (x86-64 and ARM) and on Windows (x86-64), `pip install zeyrek` also installs zeyrek-rs, and the analyzer runs in Rust. It gives the same results as in Python, about a hundred times faster on a whole text. Elsewhere, or with `MorphAnalyzer(pure_python=True)`, it runs in Python. zeyrek-rs also has a wheel for Pyodide, the Python of notebooks that run in the browser, where `%pip install zeyrek zeyrek-rs` installs it ([#139](https://github.com/obulat/zeyrek/pull/139)).
- The same analyses as Zemberek. The morphotactics ([#68](https://github.com/obulat/zeyrek/pull/68)), the dictionaries of Zemberek 0.21.0 ([#89](https://github.com/obulat/zeyrek/pull/89)) and the handling of unknown words, numbers, dates, abbreviations and apostrophes ([#69](https://github.com/obulat/zeyrek/pull/69)) now follow Zemberek. The analyzer starts in about a tenth of a second instead of half a second ([#77](https://github.com/obulat/zeyrek/pull/77)).
- Tokenization without NLTK ([#66](https://github.com/obulat/zeyrek/pull/66)). `zeyrek.tokenization` splits a text into sentences and tokens, and joins tokens back into text ([#109](https://github.com/obulat/zeyrek/pull/109)). `analyze_sentences` analyzes a text sentence by sentence and says where each sentence and word is in the text ([#85](https://github.com/obulat/zeyrek/pull/85)).
- Spell checking ([#87](https://github.com/obulat/zeyrek/pull/87), [#114](https://github.com/obulat/zeyrek/pull/114)). `SpellChecker` checks words and suggests corrections, ranked by the words around them.
- Text without Turkish letters. `LatticeDeasciifier` puts the letters back ([#86](https://github.com/obulat/zeyrek/pull/86), [#116](https://github.com/obulat/zeyrek/pull/116)), and `MorphAnalyzer(ignore_diacritics=True)` analyzes the text as it is ([#75](https://github.com/obulat/zeyrek/pull/75)).
- Informal and noisy text. `MorphAnalyzer(informal=True)` analyzes informal words such as `geliyo` ([#74](https://github.com/obulat/zeyrek/pull/74)), and `to_formal` turns them into formal ones. `SentenceNormalizer` corrects a noisy sentence ([#117](https://github.com/obulat/zeyrek/pull/117)).
- Dependency parsing ([#112](https://github.com/obulat/zeyrek/pull/112)). `DependencyParser`, with the `dependency` extra, parses a sentence and writes CoNLL-U.
- Language identification ([#110](https://github.com/obulat/zeyrek/pull/110)). `LanguageIdentifier`, with the `langid` extra, says which language a text is in.
- More output formats ([#62](https://github.com/obulat/zeyrek/pull/62), [#115](https://github.com/obulat/zeyrek/pull/115), [#132](https://github.com/obulat/zeyrek/pull/132)). Besides the default format and UD features, an analysis can be written in Oflazer's tags, as Zemberek or as the treebanks write them, as CoNLL-U, Apertium or UniMorph, as a stem and ending, as segmented surface forms, as Leipzig glosses, and in Turkish or Russian grammar terms. `formatter=` takes the name of a format, such as `formatter="UD"`.
- Word generation ([#113](https://github.com/obulat/zeyrek/pull/113)). `generate` makes a word from a stem and morphemes.
- Syllables and numbers. `zeyrek.hyphenation` splits words into syllables ([#108](https://github.com/obulat/zeyrek/pull/108)), and `zeyrek.numbers` writes numbers in Turkish words and reads them back ([#111](https://github.com/obulat/zeyrek/pull/111)).

### Upgrading from 0.2.0

Code written for 0.2.0 runs without changes: every method and argument of `MorphAnalyzer` is still there, and `Parse` has the same fields. The results differ in these ways:

- Python 3.11 or later is required.
- NLTK and its `punkt_tab` data are no longer installed or used.
- A text is split into other tokens. `%50`, `12:30'da`, `IV.`, a URL, a hashtag, a mention and an emoji are one token each, and `Dr.` is the abbreviation `Dr`. So the lists that `analyze` and `lemmatize` return for a text can have another length than in 0.2.0: of 40 news sentences, 11 are split differently.
- `lemmatize` chooses the lemma by disambiguation. In the sentences that are split the same, 8% of the words get another lemma, most of them corrected: `tören` instead of `töre`, `vermek` instead of `verecek`. A word in capital letters has a lowercase lemma, `kitap` for `KİTAP`.
- Some words have fewer analyses, where 0.2.0 listed one twice or listed one that Zemberek doesn't have, and `return_all_lemmas=True` can list the lemmas in another order.

## 0.2.0

- `lemmatize` returns a list of lemmas by default ([#28](https://github.com/obulat/zeyrek/pull/28)).
- `derived_lemmas` returns the lemmas at each derivation step of a word ([#54](https://github.com/obulat/zeyrek/pull/54)).
- Numbers and unknown proper nouns written with an apostrophe are analyzed ([#53](https://github.com/obulat/zeyrek/pull/53)), and so are Ottoman compounds joined with a hyphen ([#55](https://github.com/obulat/zeyrek/pull/55)).
- The UD formatter writes the features of adjectives ([#52](https://github.com/obulat/zeyrek/pull/52)).
- Fixed: analyses that changed with the order of the calls, results that depended on hash order, suffix vowel harmony and the +y suffixes ([#43](https://github.com/obulat/zeyrek/pull/43)).
- The code has type hints ([#27](https://github.com/obulat/zeyrek/pull/27)).

## 0.1.3

- The modules log with a logger of their own ([#13](https://github.com/obulat/zeyrek/pull/13)).
- `içişleri` is a compound noun ([#21](https://github.com/obulat/zeyrek/pull/21)).
- Fixed an error with frozen sets ([#25](https://github.com/obulat/zeyrek/pull/25)).
- Python 3.8 or later is required ([#20](https://github.com/obulat/zeyrek/pull/20)).

## 0.1.2

- Fixed: words with compound roots weren't added to the lexicon, so they got no analysis.

The earlier releases are in the [GitHub releases](https://github.com/obulat/zeyrek/releases).
