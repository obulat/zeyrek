# Corpora

The annotated corpora that the benchmarks score analyzers on, with corrections to
their annotations. Each is a copy of the file the benchmarks read, from its
repository at the commit below. Its licence and README are in its folder, copied
from that repository.

| Folder | Files | Repository and commit | Licence |
|---|---|---|---|
| `TrMor2018` | `TrMor2006/trmor2006.test`, `TrMor2016/trmor2016.test`, `TrMor2018/trmor2018.train` | [ai-ku/TrMor2018](https://github.com/ai-ku/TrMor2018) at [`481721b`](https://github.com/ai-ku/TrMor2018/tree/481721b4aed8af6ea895d42f97bba46d559ec1dd) | MIT, `TrMor2018/LICENSE` |
| `UD_Turkish-BOUN` | `tr_boun-ud-test.conllu` | [UniversalDependencies/UD_Turkish-BOUN](https://github.com/UniversalDependencies/UD_Turkish-BOUN) at [`09521f4`](https://github.com/UniversalDependencies/UD_Turkish-BOUN/tree/09521f40c90904df85524b8e0b43afba6e4c7823) | CC BY-SA 4.0, `UD_Turkish-BOUN/LICENSE.txt` |
| `UD_Turkish-IMST` | `tr_imst-ud-test.conllu` | [UniversalDependencies/UD_Turkish-IMST](https://github.com/UniversalDependencies/UD_Turkish-IMST) at [`2301d24`](https://github.com/UniversalDependencies/UD_Turkish-IMST/tree/2301d245401cc5f90ee5491c9396ba6e451a146a) | CC BY-NC-SA 4.0, `UD_Turkish-IMST/LICENSE.txt` |

zeyrek's MIT licence doesn't cover these files. Each stays under its own licence,
corrections included: the BOUN copy may be shared and changed if the changes are
shared under CC BY-SA 4.0, and the IMST copy only for non-commercial use, under CC
BY-NC-SA 4.0. Cite the papers that each README asks for.

## Corrections

`corrections.tsv` lists the corrections, one token a row:

| Column | |
|---|---|
| `corpus` | the corpus, as `datasets.py` names it, such as `trmor2016` |
| `sentence`, `word_index` | where the token is, both counted from 1, punctuation included, as `datasets.py` reads the corpus |
| `word` | the token |
| `old` | its annotation in the repository: the first analysis in TrMor, the lemma in UD |
| `new` | the corrected annotation; empty when none of the analyses TrMor gives the word is right, and one has to be written |
| `reason` | why the annotation is wrong |
| `source` | who proposed it |
| `checked_by` | who checked it; empty until a person has |

Only corrections with `checked_by` and `new` are applied. The others are
proposals: most come from comparing the corpora with zeyrek, where a model read
each sentence and judged the corpus wrong, and they need a person to check
them. The files here match their repositories until then.

`correct_corpora.py` writes the files from the repositories, which
`fetch_data.sh` downloads, and the corrections:

```shell
benchmarks/fetch_data.sh
uv run python benchmarks/correct_corpora.py           # writes the files here
uv run python benchmarks/correct_corpora.py --check   # fails if they differ
```

It stops when a correction's `old` isn't the annotation in the repository, so a
new release of a corpus can't silently move a correction to another word. The
files keep their line endings and byte-order marks, which `.gitattributes` keeps
git from changing.
