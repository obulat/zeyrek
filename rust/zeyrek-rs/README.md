# zeyrek-rs

The Rust version of [zeyrek](https://github.com/obulat/zeyrek), the Turkish natural
language processing library. zeyrek installs it on the platforms it has wheels for, and
its analyzer, spell checker, deasciifier, normalizer and dependency parser run in it
there. The results are the same as in Python, and come faster. It's released with
zeyrek, at the same version, and reads its data files from the installed zeyrek package.

Use it through zeyrek:

```python
>>> import zeyrek
>>> analyzer = zeyrek.MorphAnalyzer()
>>> analyzer.uses_rust
True
>>> analyzer.lemmatize("Kitapları masaya koydum.")
['kitap', 'masa', 'koymak', '.']
```

`zeyrek.MorphAnalyzer(pure_python=True)` analyzes in Python instead.

It's built from `rust/zeyrek-core`.
