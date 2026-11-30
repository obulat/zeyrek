# zeyrek-core

zeyrek's rule-based analysis of Turkish words in Rust, to make the Python package
faster and to run zeyrek in the browser through WebAssembly.

It reads the same files as the Python analyzer, from `src/zeyrek/resources/tr`, and
builds them into the crate:

- `morphotactics.txt` and `morphotactics-informal.txt`: the morphotactics graph, its
  states and the suffixes between them. `zeyrek/graph_source.py` describes the format,
  and `src/source.rs` reads it too.
- `lexicon.cache`: the dictionary items and their stems (`zeyrek/lexicon_cache.py`).

`Analyzer::analyze` returns the same analyses, in the same order, as
`RuleBasedAnalyzer.analyze`: it finds every path through the graph, gives each
`Dummy` item's analyses to the item it refers to, and drops the analyses that differ
only in their dictionary item. `Analyzer::paths` returns the paths before that.
`Analyzer::bundled(true)` is the analyzer of `MorphAnalyzer(informal=True)`, and
`.ignoring_diacritics()` analyzes words as `MorphAnalyzer(ignore_diacritics=True)`
does. Normalizing words, analyzing words the lexicon doesn't have, disambiguation and
formatting are still only in Python, and there are no Python or WebAssembly bindings
yet.

## Build and test

```shell
cargo test
cargo build --release
echo evlerimizden | target/release/zeyrek-analyze
echo geliyom | target/release/zeyrek-analyze --informal
echo cocuklari | target/release/zeyrek-analyze --ignore-diacritics
```

`tests/test_rust_core.py` compares the paths and analyses with zeyrek's, on 30,000
words with the formal graph, 10,000 with the informal one, and 20,000 written without
some of their diacritics:

```shell
ZEYREK_CORE_BIN=rust/zeyrek-core/target/release/zeyrek-analyze uv run pytest tests/test_rust_core.py
```

A change to the graph files or the dictionaries reaches the crate when it's rebuilt.
After changing a dictionary, rebuild the cache first with
`uv run scripts/build_lexicon_cache.py`.
