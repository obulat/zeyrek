# zeyrek-dependency-model

The model of [Zemberek](https://github.com/ahmetaa/zemberek-nlp)'s Turkish dependency
parser, `dep_boun_medium_int8.bin.gz`, for zeyrek's `DependencyParser`. Install it with
zeyrek:

```sh
pip install "zeyrek[dependency]"
```

The package has only the model file, copied without changes from Zemberek 0.21.0. Its
version is the Zemberek release the model comes from.

## Provenance and license

Zemberek distributes the model under the Apache License 2.0, in its
[`zemberek-dependency`](https://github.com/ahmetaa/zemberek-nlp/tree/master/dependency)
module. According to Zemberek's README, the model was trained on the
[UD_Turkish-BOUN](https://github.com/UniversalDependencies/UD_Turkish-BOUN) treebank,
which is under CC BY-SA 4.0, and on about 78,000 sentences labelled by a larger BERTurk
teacher model. `LICENSE` has the license and these notes.
