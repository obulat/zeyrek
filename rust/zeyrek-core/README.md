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

`WordAnalyzer::analyze` analyzes any word or token as `MorphAnalyzer._analyze` does.
It normalizes the word, reads a suffix after an apostrophe, as in "Hastanesi'ne",
and analyzes Ottoman words such as "bakiye-i". It analyzes the tokens the lexicon
doesn't have as `UnknownTokenAnalyzer` does: proper nouns and abbreviations with a
suffix after an apostrophe, numbers, dates, clock times, Roman numerals, URLs, emails,
hashtags, mentions and emoticons. Such a token gets an item of its own, which isn't
in the lexicon, and `Analyzer::analyze_with_stem` searches the graph from its stem.
It reads `turkish-ordinal-numbers.txt` from `src/zeyrek/resources/tr` too.

`Formatter` writes an analysis as the formatters of `zeyrek/formatters.py` do, with
their options: Zemberek's default format, the morphemes, Oflazer's format, the
morphemes in sequence, the stem and ending, the Universal Dependencies features, and
the terms of the Leipzig Glossing Rules, Turkish school grammar or Russian Turkology,
which `src/terms.rs` has, as `zeyrek/terms.py` does. `Formatter::named` gives the
formatters of `MorphAnalyzer.formatters` by their names.

`MorphAnalyzer` is `zeyrek.MorphAnalyzer` in Rust, with its options and methods:
`analyze_word`, `analyze`, `disambiguate`, `analyze_sentences`, `lemmatize` and
`derived_lemmas` give the same results. `Resources::from_folder` reads its files from
a folder laid out as `src/zeyrek/resources`. The binding's `zeyrek_core.MorphAnalyzer`
returns the same named tuples as zeyrek: `Parse`, `WordAnalysis` and
`SentenceAnalysis`.

`MorphAnalyzer::add_dictionary` adds the words of a dictionary in Zemberek's text
format, as `zeyrek.MorphAnalyzer.add_dictionary` does. `src/dictionary.rs` reads its
items as `TextLexiconProcessor` in `zeyrek/lexicon.py` does, with the attributes their
pronunciation implies, and generates their stems as `StemTransitionsMapBased` in
`zeyrek/morphotactics.py` does. From zeyrek's default dictionaries, it makes the items
and stems of `lexicon.cache`, in the same order.

`Deasciifier` restores the Turkish letters of text typed without them, as
`zeyrek/deasciifier.py` does, from the patterns of
`src/zeyrek/resources/deasciifier/patterns.tsv`. The binding has it as
`zeyrek_core.deasciify`.

`MorphAnalyzer` analyzes the sentences of a text in parallel, with rayon, in
`disambiguate`, `analyze_sentences` and `lemmatize`, and the words of a text in
`analyze`. Each search of the disambiguator takes a cache of weights of its own from a
pool, so that searches on other threads don't wait for it. `RAYON_NUM_THREADS` sets
how many threads they use.

`SpellChecker` checks the spelling of words and suggests corrections, as
`zeyrek/spelling.py` does: it builds the same letter graph of an analyzer's stems and
the endings of `endings.gz`, finds the same words one edit away, and ranks them with
the unigram model of `lm-unigram.gz`, which `UnigramModel` reads. Python's
`str.isalpha`, `str.isupper` and `str.islower`, which tell the case of a word, differ
from Rust's `char` methods, so `src/python_chars.rs` has the characters they're true
for, from Python 3.13. The binding has it as `zeyrek_core.SpellChecker`.

`Tokenizer` splits a text into tokens and sentences as `zeyrek/tokenization.py` does,
from `src/zeyrek/resources/tokenization`: `abbreviations.txt`, and Zemberek's
`sentence-boundary-model.bin`. `Tokenizer::tokenize` gives the same tokens, of the
same types, and `Tokenizer::sentence_spans` the same sentences. Its offsets are in
bytes, where Python's are in characters. Python's `str.isspace` and `str.isdigit`
differ from Rust's `char` methods, so the tokenizer has tables of the characters
they're true for, from Python 3.13.

`Weights` reads Zemberek's disambiguation model,
`src/zeyrek/resources/tr/ambiguity/model_15k_v25.bin`, and `Weights::best_path` is the
Viterbi search of `Disambiguator._search`: it chooses the same analyses of a sentence,
from the same features. It adds the weights in the order Python does, so that ties
break the same way. `Weights::best_analyses` adds zeyrek's two rules around the
search, as `Disambiguator.best_analyses` does: it drops the proper-noun analyses of
lowercase words, and searches again when the agreement rules correct a choice.
`Analysis::word` makes the parts of an analysis that the features and the rules are
made of, as `_word` in Python does, from the analysis's path. `Analysis::morpheme_steps` gives
its morphemes and inflectional groups, as `analysis_of` makes them.

`Analyzer::bundled(true)` is the analyzer of `MorphAnalyzer(informal=True)`, with the
files built into the crate. It's in the default `bundled` feature, which
`zeyrek-analyze` needs too. `Analyzer::new` reads the files it's given instead.

## In Python

`rust/zeyrek-core-py` builds the `zeyrek-core` package, whose `zeyrek_core` module
`RuleBasedAnalyzer` searches with when it's installed (`pip install zeyrek[fast]`).
`zeyrek/rust_search.py` passes it the lexicon cache and graph files of the analyzer,
without the `bundled` feature, and makes a `SingleAnalysis` from the parts of each
analysis it finds. It
leaves the search to Python when items have been added to the analyzer with
`add_dictionary`, which only Python knows about. The analyses it finds carry the
`Word` that `Analysis::word` made for them. `zeyrek/disambiguation.py` passes the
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
