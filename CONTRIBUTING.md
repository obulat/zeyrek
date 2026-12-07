# Contributing

Contributions are welcome, and they are greatly appreciated! Every little bit
helps, and credit will always be given.

## Types of contributions

### Report bugs

Report bugs at https://github.com/obulat/zeyrek/issues.

If you are reporting a bug, please include:

- Your Python and Zeyrek versions, and your operating system.
- The words or text you analyzed, what Zeyrek returned, and what you expected.

### Fix bugs and implement features

Look through the GitHub issues. Anything tagged with "bug" or "enhancement" and
"help wanted" is open to whoever wants to implement it.

### Write documentation

Zeyrek could always use more documentation, whether in the official docs, in
docstrings, or on the web in blog posts and articles.

### Submit feedback

The best way to send feedback is to file an issue at
https://github.com/obulat/zeyrek/issues.

If you are proposing a feature:

- Explain in detail how it would work.
- Keep the scope as narrow as possible, to make it easier to implement.
- Remember that this is a volunteer-driven project, and that contributions are
  welcome :)

## Get started

1. Fork the `zeyrek` repo on GitHub, and clone your fork:

   ```shell
   git clone git@github.com:your_name_here/zeyrek.git
   ```

2. Install [uv](https://docs.astral.sh/uv/) and [Rust](https://rustup.rs/), then
   create the virtualenv with the package, zeyrek-rs, and the dev and docs
   dependencies. `uv sync` builds zeyrek-rs from `rust/zeyrek-rs`:

   ```shell
   cd zeyrek/
   uv sync
   uvx pre-commit install
   ```

   Without Rust, `uv sync --no-install-package zeyrek-rs` installs the rest, and
   the analyzer runs in Python.

   The pre-commit hooks format and lint the code with Ruff on every commit.

3. Create a branch for your change:

   ```shell
   git switch -c name-of-your-bugfix-or-feature
   ```

4. When you're done, run the tests, including on the oldest supported Python
   version, and format and lint the code:

   ```shell
   uv run pytest
   uv run --python 3.11 pytest
   uv run ruff format
   uv run ruff check --fix
   ```

   To run a subset of tests:

   ```shell
   uv run pytest tests/test_analysis.py -k stem_transition
   ```

   To run the tests on every core, which takes about a fifth of the time:

   ```shell
   uv run pytest -n auto
   ```

   The tests also run the examples in docstrings, in the README and in `docs/`.
   Docstrings use [Google style](https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings),
   and the API reference in `docs/api.md` is built from them.

   Build the docs once, or serve them with live reload:

   ```shell
   uv run make -C docs html
   uv run sphinx-autobuild docs/ docs/_build/ --watch src/zeyrek/
   ```

   The morphotactics graph, its states and the suffixes between them, is defined in
   `src/zeyrek/resources/tr/morphotactics.txt`, and the suffixes of informal Turkish
   in `morphotactics-informal.txt`. `zeyrek/graph_source.py` describes the format.
   `scripts/graph_tool.py` writes the files as Python code, or as Java to compare
   with Zemberek's `TurkishMorphotactics.java`, checks them for probable mistakes,
   and draws them with Graphviz:

   ```shell
   uv run scripts/graph_tool.py code --style java > TurkishMorphotactics.java
   uv run scripts/graph_tool.py check
   uv run scripts/graph_tool.py dot --state noun_S --depth 2 | dot -Tsvg > noun.svg
   ```

   The analyzer loads the default lexicon from a prebuilt cache,
   `src/zeyrek/resources/tr/lexicon.cache`. If you change a dictionary in
   `src/zeyrek/resources/tr/`, or the code that parses dictionaries or generates
   stems, rebuild it and commit it with your change. `test_cache_is_current`
   fails until you do:

   ```shell
   uv run scripts/build_lexicon_cache.py
   ```

   `rust/zeyrek-core` is the same analyzer in Rust, which the zeyrek-rs package is
   built from, and which `MorphAnalyzer` runs in when zeyrek-rs is installed. It
   reads the same graph files, cache and models. A change to the search, to which
   analyses it keeps, or to the disambiguator has to be made there too. Its README
   says how to check that both give the same results.

   The spell checker ranks its suggestions with Zemberek's unigram language model,
   `src/zeyrek/resources/tr/lm-unigram.gz`, and builds words from the endings in
   `src/zeyrek/resources/tr/endings.gz`, a gzipped copy of Zemberek's
   `normalization/src/main/resources/endings`. Zemberek keeps the model in a
   binary format, `lm-unigram.slm`. To rebuild it, write the model out as text
   with `scripts/DumpUnigram.java`, which needs Zemberek's normalization module
   on the classpath, then convert the text:

   ```shell
   java -cp <zemberek classpath> scripts/DumpUnigram.java unigram.tsv
   uv run scripts/build_unigram_lm.py unigram.tsv
   ```

   `suggest_in_context` ranks them with Zemberek's bigram model,
   `src/zeyrek/resources/tr/lm-bigram.gz`, written out the same way from Zemberek's
   `normalization/lm.2gram.slm.gz`:

   ```shell
   java -cp <zemberek classpath> scripts/DumpBigram.java bigram.tsv
   uv run scripts/build_bigram_lm.py bigram.tsv
   ```

5. Commit your changes, push your branch to GitHub, and open a pull request.

## Pull request guidelines

1. The pull request should include tests.
2. If the pull request adds functionality, update the docs in `docs/` and, for
   user-facing changes, the README.
3. CI must pass on every Python version in `.github/workflows/ci.yml`.

## Releasing

zeyrek and zeyrek-rs are released together, at the same version. The version is in
three places: zeyrek's `pyproject.toml`, the `zeyrek-rs==` requirement in the same file,
and `rust/zeyrek-rs/pyproject.toml`. The package and the docs read it from the first, and
`tests/test_packaging.py` fails when the three differ.

Bump the two versions with `uv version --bump` (`patch`, `minor`, `major`, `alpha`, `beta`,
`rc` or `stable`), change the requirement by hand, and update the lockfile. Add a
section for the version at the top of `CHANGELOG.md`, with what changed for those who use
zeyrek and a link to each pull request. Open a pull request with the change, and tag
`main` once it's merged:

```shell
uv version --frozen --bump patch
uv version --frozen --project rust/zeyrek-rs "$(uv version --short)"
# Change the version in "zeyrek-rs==..." in pyproject.toml, then:
uv lock
git commit -am "Release $(uv version --short)"
```

```shell
git switch main && git pull
git tag "v$(uv version --short)"
git push origin "v$(uv version --short)"
```

Then create a GitHub release from the tag, with the version's section of `CHANGELOG.md`
as its notes. Publishing the release runs `.github/workflows/publish_to_pypi.yml`, which
uploads four packages to PyPI:

- zeyrek and zeyrek-rs, at the version in `pyproject.toml`;
- zeyrek-langid-models and zeyrek-dependency-model, the models that the `langid` and
  `dependency` extras install, from `data-packages/`. Their version is the Zemberek
  release the models come from, so they are uploaded only when PyPI doesn't have that
  version yet. To publish new models, change the version in the package's
  `pyproject.toml` and the range of its extra in zeyrek's.

Each of the four has a trusted publisher on PyPI for the repository `obulat/zeyrek`,
the workflow `publish_to_pypi.yml` and the environment `pypi`. A pending publisher
doesn't work for a fifth package. PyPI gives the workflow the token of the publisher
the four share, and that token can't upload to a project it doesn't know. Upload the
new package's first version by hand, with a token for the whole account, then add the
publisher in the project's settings and delete the token.

If the upload fails partway, re-run the failed job. It skips what PyPI already has.

The docs are on GitHub Pages, built by `.github/workflows/docs.yml` into the `gh-pages`
branch. Each push to `main` updates `latest/`, and each tag gets its own folder, such as
`v0.2.0/`. The newest release is also in `stable/`, where the site's root redirects.
To publish the docs of an older tag, run the workflow by hand with that tag:

```shell
gh workflow run docs.yml -f ref=v0.2.0
```
