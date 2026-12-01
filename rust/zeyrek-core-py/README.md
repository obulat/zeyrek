# zeyrek-core

The search of [zeyrek](https://github.com/obulat/zeyrek), a morphological analyzer of
Turkish, in Rust. `pip install zeyrek[fast]` installs it, and zeyrek's analyzer uses it
to find the paths of a word through the morphotactics graph, and to choose the
analyses of a sentence with Zemberek's disambiguation model. It's built from
`rust/zeyrek-core`, and reads the lexicon cache, graph files and model that zeyrek
passes it.

```shell
uv sync --extra fast  # builds it into the virtual environment
```
