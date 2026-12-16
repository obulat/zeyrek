# Benchmarks

These scripts measure how well zeyrek chooses lemmas and analyses, on Turkish
corpora annotated by people, and compare it with other versions of zeyrek and
with Zemberek. The latest results are in [RESULTS.md](RESULTS.md).

## Running them

You need [uv](https://docs.astral.sh/uv/).

```shell
benchmarks/run.sh          # writes benchmarks/out/results.md
```

The corpora are in [corpora](corpora/README.md), each under its own licence, with
corrections to their annotations.

By default, `run.sh` compares the latest zeyrek on PyPI and the zeyrek of this
checkout, analyzing in Python (`python`) and in Rust (`.`). `.` builds zeyrek-rs,
so it needs [Rust](https://rustup.rs/). It can compare any other versions of
zeyrek, such as a branch or a wheel, given as `NAME=REQUIREMENT`, and any other
analyzer, given as `NAME=run:COMMAND`:

```shell
benchmarks/run.sh zeyrek-0.2.0=zeyrek==0.2.0 \
    new=git+https://github.com/obulat/zeyrek@some-branch \
    wheel=./dist/zeyrek-0.3.0-py3-none-any.whl \
    zeyrek-checkout-python=python zeyrek-checkout=. \
    zemberek=run:path/to/run-zemberek.sh
```

`DATASETS="trmor2016 ud-boun"` chooses the corpora, and `LIMIT=100` reads only
the first 100 sentences of each. To see a system's mistakes:

```shell
uv run python benchmarks/score.py trmor2016 \
    zeyrek=benchmarks/out/trmor2016/zeyrek-checkout.jsonl --errors zeyrek
```

## Corpora

| Name | Corpus | Annotation | Size |
|---|---|---|---|
| `trmor2016` | [TrMor2016](https://github.com/ai-ku/TrMor2018) test set, news ([Yildiz et al. 2016](https://arxiv.org/abs/1702.03654)) | analyses, by hand | 1,286 sentences, 19,262 words |
| `trmor2006` | [TrMor2006](https://github.com/ai-ku/TrMor2018) test set, news ([Yuret & Türe 2006](https://aclanthology.org/N06-1042/)) | analyses, by hand | 42 sentences, 862 words |
| `trmor2018` | [TrMor2018](https://github.com/ai-ku/TrMor2018), mixed genres ([Akyürek et al. 2019](https://aclanthology.org/Q19-1036/)) | analyses, semi-automatically, about 95.6% correct | 34,673 sentences, 460,669 words |
| `ud-boun` | [UD Turkish BOUN](https://github.com/UniversalDependencies/UD_Turkish-BOUN) test set | lemmas, corrected by hand | 979 sentences, 12,015 words |
| `ud-imst` | [UD Turkish IMST](https://github.com/UniversalDependencies/UD_Turkish-IMST) test set, also used in [SIGMORPHON 2019](https://arxiv.org/abs/1910.11493) | lemmas | 1,100 sentences, 9,750 words |

TrMor gives each word all the analyses of Kemal Oflazer's analyzer, the correct
one first, so it measures the disambiguator. The treebanks give a lemma for each
word, so they measure lemmatization.

The TrMor2018 repository also has `handtagged/trmor2018.gold`, which its authors
keep to measure the accuracy of `trmor2018.train`. They ask that it not be used
to train or test models, so that it stays an independent reference, and the
scripts refuse to read it.

## Scores

Punctuation isn't scored. Words that TrMor2018 marks as having no correct
analysis are scored on their lemma only.

* **Lemma: root of the chosen analysis**: the dictionary root, such as "oku" for
  "okuyacağım", is the annotated lemma.
* **Lemma: any stem of the chosen analysis**: the annotated lemma is the root or
  one of the stems after a derivational suffix, from the root to the word without
  its inflections. The corpora disagree on what a lemma is: BOUN gives "boz" for
  "bozulmasına", IMST gives "eski" for "eskimeyecek" but "yaşlan" for
  "yaşlanmayacağız", and TrMor gives "liderlik" for "liderliğinde".
* **Lemma: any stem of the chosen analysis, notation aside**: the same, but a
  question particle such as "mı" counts as "mi", as BOUN and IMST write all of
  them.
* **Lemma: among the stems of any analysis**: the best a disambiguator could do
  with the analyses the analyzer gives.
* **Analysis: chosen one is correct**: the whole analysis is the annotated one.
* **Analysis: chosen one is correct, notation aside**: the chosen analysis reads
  the word as the annotation does, though it may write it differently:
  * a stem that one lexicon lists and the other derives, such as "yürüt", which
    Oflazer's analyzer derives from "yürü", and "oyuncu", which Zemberek derives
    from "oyun";
  * a compound that Zemberek's lexicon lists with its possessive suffix, which
    Oflazer's analyzer splits: `cumhurbaşkan+P3sg` is "cumhurbaşkanı";
  * the proper noun tag;
  * "ise", which Oflazer's analyzer writes as `i+Verb+Pos+Cond+A3sg`;
  * an adjective used as a noun, such as "karşı" in "karşısında", which Oflazer's
    analyzer writes as `Adj^DB+Noun+Zero`, and the participle in -mIş, which it
    writes as `Narr^DB+Adj+Zero`.
* **Analysis: part of speech and inflections are correct**: the part of speech
  after the last derivation, and the number, person, possessive, case, tense and
  mood are correct. This doesn't depend on how the lexicon derives words:
  Oflazer's analyzer derives "çıkardı" from "çık", Zemberek has "çıkar" as a
  word.
* **Analysis: correct one is among the analyses**: the best a disambiguator could
  do.
* **Analysis: correct, among ambiguous words it covers**: the accuracy of the
  disambiguator alone, on the words that have more than one analysis, one of them
  correct.

Each table is followed by the speed of each system on that corpus:

* **Whole text**: the main measure of speed. The whole corpus is one text, a
  sentence on each line, which each system analyzes as an application would: zeyrek
  with `MorphAnalyzer.disambiguate`, and Zemberek by splitting it into sentences
  with `TurkishSentenceExtractor` and calling `analyzeAndDisambiguate` on each. It
  gets a new analyzer: zeyrek after the passes below, with its caches emptied, and
  Zemberek in a JVM of its own, which hasn't compiled Zemberek's code yet, as in one
  run of an application. zeyrek in Rust analyzes the
  sentences of a text in parallel, so this is the speed it gets on many cores. The
  text is split into sentences and words again, so its words can differ from the
  corpus's; the scores come from the passes below.
* **Startup**: creating the analyzer and loading the disambiguator's model.
* **Sentence by sentence**: analyzing every word of each sentence of the corpus, as
  the corpus splits it, and choosing an analysis, without the startup, and without
  writing the results, on the first pass. These are the analyses that are scored.
* **Warmed up**: the same on the last pass. `PASSES` (2 by default) sets how many
  times each system analyzes each corpus, each time with a new analyzer and, for
  zeyrek, with its caches emptied. Zemberek runs on the JVM, which compiles the
  code that runs most only after it has run for a while, so its later passes are
  faster. zeyrek's passes take about the same time.
* **Peak memory**: the peak resident memory of the process after the first pass.
  Zemberek's includes the JVM's heap.

The times vary by a few percent from run to run, and on a laptop they rise over
a long run. To compare two versions, run them in turns.

The analyses are compared in Oflazer's style. Zemberek's tags differ from
Oflazer's, so `score.py` reduces both to what they have in common: it removes
`Pnon`, `Nom` and `Pos`, which Zemberek doesn't mark, and `Time`, which Oflazer
doesn't, treats abbreviations as proper nouns, writes `Able+Neg` as `Unable`,
and so on. Differences of the lexicons remain, so the scores are lower than
those reported by systems trained on TrMor's own analyses, such as Yildiz et al.
and Akyürek et al.; they compare zeyrek with Zemberek, not with those systems.

## How it works

1. `datasets.py` reads a corpus and writes its words, a sentence per line.
2. `run_zeyrek.py` runs whichever zeyrek is installed on them, in Rust if it
   has zeyrek-rs, and writes, for each word, the chosen analysis and all the
   others, as JSON lines, with the speed and memory in a `.stats.json` file next
   to them. Versions of zeyrek
   without the disambiguator choose the first analysis left after the rule that
   `lemmatize` uses. A `run:` command, such as a program that runs Zemberek,
   writes the same files. With `--inner-roots`, the analyzer has
   `inner_roots=True`; in `run.sh`, a system such as `inner=. --inner-roots`
   passes it.
3. `score.py` compares the predictions with the annotations.
