# zeyrek-core

zeyrek's morphological analyzer of Turkish in Rust. The Python package zeyrek-rs, in
`rust/zeyrek-rs`, is built from it, and zeyrek's `MorphAnalyzer`, `SpellChecker`,
`LatticeDeasciifier` and `SentenceNormalizer` run in it when it's installed.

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

`Analyzer::generate` and `Analyzer::generate_from_item` walk the same graph the other
way, as Zemberek's `WordGenerator` does: from a stem or a dictionary item and a list of
morphemes, they return the paths that add those morphemes. Python:
`zeyrek/generator.py`.

`WordAnalyzer::analyze` analyzes any word or token. It normalizes the word, reads a
suffix after an apostrophe, as in "Hastanesi'ne", and analyzes Ottoman compounds with an
izafet after a hyphen, such as "bakiye-i". It also analyzes tokens the lexicon doesn't
have: proper nouns and abbreviations with a suffix after an apostrophe, numbers, dates,
clock times, Roman numerals, URLs, emails, hashtags, mentions and emoticons. Each such
token gets a dictionary item that isn't in the lexicon, and
`Analyzer::analyze_with_stem` searches the graph from its stem. The analyzer also reads
`turkish-ordinal-numbers.txt` from `src/zeyrek/resources/tr`. Python:
`MorphAnalyzer._analyze` and `UnknownTokenAnalyzer`.

`WordAnalyzer::to_formal` converts an analysis with informal morphemes, such as
`Prog1_Informal`, to the formal word, as Zemberek's `InformalAnalysisConverter` does: the
analysis's dictionary item generates the word from the formal morphemes. Python:
`WordGenerator.to_formal`.

`Formatter` writes an analysis as a string, with the options of the formatters of
`zeyrek/formatters.py`. It writes Zemberek's default format, the morphemes, Oflazer's
format, the morphemes in sequence, the stem and ending, or the Universal Dependencies
features. `Formatter::Readable` writes the analysis in the terms of the Leipzig Glossing
Rules, Turkish school grammar or Russian Turkology, from `src/terms.rs`.
`Formatter::named` returns the formatter of a name in `MorphAnalyzer.formatters`.

`MorphAnalyzer` has the options and methods of `zeyrek.MorphAnalyzer`: `analyze_word`,
`analyze`, `disambiguate`, `analyze_sentences`, `lemmatize`, `derived_lemmas`,
`generate`, `generate_from_item` and `to_formal`, which return the same results.
`Resources::from_folder` reads its files from a folder laid out as
`src/zeyrek/resources`. The binding's `zeyrek_rs.MorphAnalyzer` returns named tuples
with the fields of zeyrek's `Parse`, `WordAnalysis` and `SentenceAnalysis`.

`MorphAnalyzer::add_dictionary` adds the words of a dictionary in Zemberek's text format
that the lexicon doesn't have. `src/dictionary.rs` reads each line into a dictionary
item, with the attributes its pronunciation implies, and generates the item's stems.
From zeyrek's default dictionaries, it makes the same items and stems as
`lexicon.cache`, in the same order. Python: `TextLexiconProcessor` in
`zeyrek/lexicon.py` and `StemTransitionsMapBased` in `zeyrek/morphotactics.py`.

`Deasciifier` restores the Turkish letters of text typed with ASCII letters only, from
the patterns in `src/zeyrek/resources/deasciifier/patterns.tsv`. The binding has it as
`zeyrek_rs.deasciify`. Python: `zeyrek/deasciifier.py`.

`SentenceNormalizer` rewrites noisy sentences in standard Turkish, as Zemberek's
`TurkishSentenceNormalizer` does, in `src/normalization`. For each span of tokens, it
gathers candidates from the analyzers, `LatticeDeasciifier`, a spell checker of stems
and endings, and the rewrites, splits and merges in Zemberek's
`normalization/knowledge.bin.gz`. A beam search scores them with the weights in
`normalization/perceptron.bin.gz` and the bigram model in `tr/lm-bigram.gz`.
`SentenceNormalizer::from_folder` reads its files from a folder laid out as
`src/zeyrek/resources`. Arithmetic on 32-bit floats and the hashes of the features
follow Java's, so that it chooses the same candidates as Zemberek. The binding has it
as `zeyrek_rs.SentenceNormalizer`. Python: `zeyrek/normalization`.

`MorphAnalyzer` analyzes the sentences of a text in parallel, with rayon, in
`disambiguate`, `analyze_sentences` and `lemmatize`. It analyzes the words of a text in
parallel in `analyze`, and in `lemmatize` with `return_all_lemmas`. `RAYON_NUM_THREADS`
sets the number of threads. Each search of the disambiguator takes a weight cache of its
own from a pool, so that searches on other threads don't wait for it.

`SpellChecker` checks the spelling of words and suggests corrections. It builds a letter
graph of an analyzer's stems and the endings in `endings.gz`, finds the words one edit
away, and ranks them by the unigram model in `lm-unigram.gz`, which `UnigramModel`
reads. `suggest_in_context` ranks them by the words before and after instead, with the
bigram model in `lm-bigram.gz`, which `BigramModel` reads. It suggests the same words
as Python. Python's `str.isalpha`, `str.isupper` and `str.islower` tell the case of a
word there, and they're true for other characters than Rust's `char` methods. So
`src/python_chars.rs` lists the characters they're true for in Python 3.13. The binding has it as `zeyrek_rs.SpellChecker`. Python:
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
`parse_analysis` makes them.

The default `bundled` feature builds the graph files, the lexicon cache, the
tokenizer's files and the deasciifier's patterns into the crate, for `Analyzer::bundled`,
`WordAnalyzer::bundled`, `Tokenizer::bundled`, `Deasciifier::bundled`, the tests and
`zeyrek-analyze`. zeyrek-rs builds the crate without it: `Resources::from_folder` and the
`new` functions read the files they're given.

## In Python

`rust/zeyrek-rs` builds the `zeyrek-rs` package, whose `zeyrek_rs` module has
`MorphAnalyzer`, `SpellChecker`, `LatticeDeasciifier`, `SentenceNormalizer` and
`deasciify`, with the arguments and results of zeyrek's. It reads its files from the installed zeyrek package.

`zeyrek.MorphAnalyzer` makes a `zeyrek_rs.MorphAnalyzer` and passes its methods to
it. It doesn't when it's made with `pure_python=True`, a `lexicon` or a formatter of
its own class, which only Python can use, or when the environment variable
`ZEYREK_PURE_PYTHON` is `1`. `zeyrek.SpellChecker` uses `zeyrek_rs.SpellChecker` when
its analyzer runs in Rust. `zeyrek.SentenceNormalizer` uses `zeyrek_rs.SentenceNormalizer`
unless it's made with `pure_python=True` or `ZEYREK_PURE_PYTHON` is `1`. `Tokenizer`, `WordAnalyzer` and `Formatter` let the tests
compare parts of the analyzer with zeyrek's. `zeyrek_rs.pyi` has the types.

## Build and test

```shell
cd rust
cargo test
cargo build --release
echo evlerimizden | target/release/zeyrek-analyze
echo geliyom | target/release/zeyrek-analyze --informal
echo cocuklari | target/release/zeyrek-analyze --ignore-diacritics
```

`uv sync` builds zeyrek-rs into the virtual environment, which needs
[Rust](https://rustup.rs/), and every test of zeyrek runs with the analyzer in Rust. The
`tests/test_rust_*.py` files compare each part of it with the analyzer in Python.
`tests/test_rust_core.py` compares the analyses of 30,000 words with the formal graph,
10,000 with the informal one, and 20,000 written without some of their diacritics, and
the analyses the two disambiguators choose in 3,000 sentences of random frequent words:

```shell
uv sync
uv run pytest tests/test_rust_*.py
```

After changing the Rust code, run `uv sync --reinstall-package zeyrek-rs` to build it
again. After changing a dictionary, rebuild the cache first with
`uv run scripts/build_lexicon_cache.py`. To run the tests in Python only, without Rust:

```shell
uv sync --no-install-package zeyrek-rs
uv run --no-sync pytest
```

## Release

zeyrek-rs is released with zeyrek, at the same version, by the workflow that publishes
zeyrek (`.github/workflows/publish_to_pypi.yml`). zeyrek requires exactly that version
on the platforms zeyrek-rs has wheels for: CPython on Linux (glibc or musl) and macOS,
on x86-64 and ARM, and on Windows x86-64. Elsewhere, zeyrek analyzes in Python.
zeyrek-rs has wheels only, so pip never builds it from source.

Each platform gets an abi3 wheel, which works on every Python version, and a wheel for
each free-threaded version, because free-threaded Python can't load abi3 wheels. PyO3
builds the module to run without the GIL, and CI runs the tests on Python 3.14t and 3.15t.
