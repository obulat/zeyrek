# zeyrek-core

zeyrek's rule-based analysis of Turkish words in Rust, to make the Python package
faster and to run zeyrek in the browser through WebAssembly.

It reads the same files as the Python analyzer, from `src/zeyrek/resources/tr`:

- `morphotactics.txt` and `morphotactics-informal.txt`: the morphotactics graph, its
  states and the suffixes between them. `zeyrek/graph_source.py` describes the format,
  and `src/source.rs` reads it too.
- `lexicon.cache`: the dictionary items and their stems (`zeyrek/lexicon_cache.py`).

`Analyzer::analyze` returns the same analyses, in the same order, as
`RuleBasedAnalyzer.analyze`: it finds every path through the graph, gives each
`Dummy` item's analyses to the item it refers to, and drops the analyses that differ
only in their dictionary item. `Analyzer::paths` returns the paths before that.
`.ignoring_diacritics()` analyzes words as `MorphAnalyzer(ignore_diacritics=True)`
does.

`WordAnalyzer::analyze` analyzes any word or token. It normalizes the word, reads a
suffix after an apostrophe, as in "Hastanesi'ne", and analyzes Ottoman compounds with an
izafet after a hyphen, such as "bakiye-i". It also analyzes tokens the lexicon doesn't
have: proper nouns and abbreviations with a suffix after an apostrophe, numbers, dates,
clock times, Roman numerals, URLs, emails, hashtags, mentions and emoticons. Each such
token gets a dictionary item that isn't in the lexicon, and
`Analyzer::analyze_with_stem` searches the graph from its stem. The analyzer also reads
`turkish-ordinal-numbers.txt` from `src/zeyrek/resources/tr`. Python:
`MorphAnalyzer._analyze` and `UnknownTokenAnalyzer`.

`Formatter` writes an analysis as a string, with the options of the formatters of
`zeyrek/formatters.py`. It writes Zemberek's default format, the morphemes, Oflazer's
format, the morphemes in sequence, the stem and ending, or the Universal Dependencies
features. `Formatter::Readable` writes the analysis in the terms of the Leipzig Glossing
Rules, Turkish school grammar or Russian Turkology, from `src/terms.rs`.
`Formatter::named` returns the formatter of a name in `MorphAnalyzer.formatters`.

`MorphAnalyzer` has the options and methods of `zeyrek.MorphAnalyzer`: `analyze_word`,
`analyze`, `disambiguate`, `analyze_sentences`, `lemmatize` and `derived_lemmas`, which
return the same results. `Resources::from_folder` reads its files from a folder laid out
as `src/zeyrek/resources`. The binding's `zeyrek_core.MorphAnalyzer` returns named
tuples with the fields of zeyrek's `Parse`, `WordAnalysis` and `SentenceAnalysis`.

`MorphAnalyzer::add_dictionary` adds the words of a dictionary in Zemberek's text format
that the lexicon doesn't have. `src/dictionary.rs` reads each line into a dictionary
item, with the attributes its pronunciation implies, and generates the item's stems.
From zeyrek's default dictionaries, it makes the same items and stems as
`lexicon.cache`, in the same order. Python: `TextLexiconProcessor` in
`zeyrek/lexicon.py` and `StemTransitionsMapBased` in `zeyrek/morphotactics.py`.

`Deasciifier` restores the Turkish letters of text typed with ASCII letters only, from
the patterns in `src/zeyrek/resources/deasciifier/patterns.tsv`. The binding has it as
`zeyrek_core.deasciify`. Python: `zeyrek/deasciifier.py`.

`MorphAnalyzer` analyzes the sentences of a text in parallel, with rayon, in
`disambiguate`, `analyze_sentences` and `lemmatize`. It analyzes the words of a text in
parallel in `analyze`, and in `lemmatize` with `return_all_lemmas`. `RAYON_NUM_THREADS`
sets the number of threads. Each search of the disambiguator takes a weight cache of its
own from a pool, so that searches on other threads don't wait for it.

`SpellChecker` checks the spelling of words and suggests corrections. It builds a letter
graph of an analyzer's stems and the endings in `endings.gz`, finds the words one edit
away, and ranks them by the unigram model in `lm-unigram.gz`, which `UnigramModel`
reads. It suggests the same words as Python. Python's `str.isalpha`, `str.isupper` and
`str.islower` tell the case of a word there, and they're true for other characters than
Rust's `char` methods. So `src/python_chars.rs` lists the characters they're true for in
Python 3.13. The binding has it as `zeyrek_core.SpellChecker`. Python:
`zeyrek/spelling.py`.

`Tokenizer::tokenize` splits a text into tokens, and `Tokenizer::sentence_spans` finds
its sentences. Both give the same tokens, token types and sentences as Python, but their
offsets are in bytes, not characters. The tokenizer reads `abbreviations.txt` and
Zemberek's `sentence-boundary-model.bin` from `src/zeyrek/resources/tokenization`.
Python's `str.isspace` and `str.isdigit` are true for other characters than Rust's
`char` methods, so the tokenizer has tables of the characters they're true for in Python
3.13. Python: `zeyrek/tokenization.py`.

`Weights` reads Zemberek's disambiguation model,
`src/zeyrek/resources/tr/ambiguity/model_15k_v25.bin`, and `Weights::best_path` is the
Viterbi search of `Disambiguator._search`: it chooses the same analyses of a sentence,
from the same features. It adds the weights in the order Python does, so that ties break
the same way. `Weights::best_analyses` applies zeyrek's two rules around the search.
Before it, a lowercase word loses its proper-noun analyses if it has others and the
sentence has capital letters. After it, the agreement rules can correct a choice with a
second search. Python: `Disambiguator.best_analyses`. `Analysis::word` makes the parts
of an analysis that the features and the rules use, from its path, like `_word` in
Python. `Analysis::morpheme_steps` gives its morphemes and inflectional groups, as
`analysis_of` makes them.

`Analyzer::bundled(true)` is the analyzer of `MorphAnalyzer(informal=True)`, with the
files built into the crate. It's in the default `bundled` feature, which
`zeyrek-analyze` needs too. `Analyzer::new` reads the files it's given instead.

## In Python

`rust/zeyrek-core-py` builds the `zeyrek-core` package, whose `zeyrek_core` module
`RuleBasedAnalyzer` searches with when it's installed (`pip install zeyrek[fast]`).
`zeyrek/rust_search.py` passes it the lexicon cache and graph files of the analyzer,
without the `bundled` feature, and makes a `SingleAnalysis` from the parts of each
analysis it finds. It
leaves the search to Python when items have been added to zeyrek's analyzer with
`add_dictionary`, because the lexicon cache it passes doesn't have them. The analyses
it finds have the `Word` that `Analysis::word` made for them. `zeyrek/disambiguation.py` passes the
model to `Weights` and the `Word` of each analysis to `best_path`, and makes the
`Word` in Python only for the analyses that zeyrek-core didn't find.

## Build and test

```shell
cd rust
cargo test
cargo build --release
echo evlerimizden | target/release/zeyrek-analyze
echo geliyom | target/release/zeyrek-analyze --informal
echo cocuklari | target/release/zeyrek-analyze --ignore-diacritics
```

`uv sync --extra fast` builds `zeyrek-core` into the virtual environment, and then
every test of zeyrek runs with the searches in Rust. `tests/test_rust_core.py` compares
the paths and analyses of the two searches, on 30,000 words with the formal graph,
10,000 with the informal one, and 20,000 written without some of their diacritics. It
also compares the analyses the two disambiguators choose, in 3,000 sentences of random
frequent words:

```shell
uv sync --extra fast
uv run pytest tests/test_rust_core.py
```

After changing the Rust code, run `uv sync --extra fast --reinstall-package zeyrek-core`
to build it again. A change to the graph files or the dictionaries needs no rebuild of
the Python package, which reads them from zeyrek; `zeyrek-analyze` has them built in.
After changing a dictionary, rebuild the cache first with
`uv run scripts/build_lexicon_cache.py`.

## Release

`zeyrek-core` is released to PyPI on its own, by pushing a tag such as
`zeyrek-core-v0.1.0` (`.github/workflows/publish_zeyrek_core.yml`). zeyrek's `fast`
extra asks for `zeyrek-core>=0.1,<0.2`, so a release that changes what the search
returns gets a new minor version, and zeyrek a release that asks for it.
