# Benchmark results

Measured on 2026-12-17 with `benchmarks/run.sh`, on the
[corpora in the repository](https://github.com/obulat/zeyrek/blob/main/benchmarks/corpora/README.md),
with their checked corrections:

* **1.0.0**: the previous release of zeyrek, from PyPI, analyzing in Rust.
* **1.1.0, Python**: zeyrek 1.1.0 analyzing in Python, as it does on a platform
  zeyrek-rs has no wheel for. (`zeyrek-checkout-python` in `run.sh`.)
* **1.1.0**: the same version analyzing in Rust, with zeyrek-rs, as it does by
  default. (`run.sh` calls this column `zeyrek-checkout`: the code checked out
  where it runs.)
* **zemberek**: Zemberek 0.22.0 (86304da6), with its disambiguator, built from
  its source and run in Docker on Java 21.

Each percentage is the share of the scored words where the system's choice
matches the annotation; see the [benchmarks' README](https://github.com/obulat/zeyrek/blob/main/benchmarks/README.md) for each measure. The analyses
are compared after reducing Oflazer's and Zemberek's tags to what they have in
common, so the TrMor scores compare zeyrek with Zemberek, not with the systems
under "Published results", which were trained on these corpora.

The speed was measured on an Apple M4 Pro, with free-threaded CPython 3.14.9, in one run of
`run.sh` with `PASSES=3`. Zemberek ran in Docker's Linux virtual machine, and zeyrek
on macOS. Other programs were running at the same time, so small differences mean
little: run in turn on TrMor2018, 1.0.0 and 1.1.0 each took about 4 seconds.

"Whole text" is the main measure. Each system gets the whole corpus as one text,
as an application passes it, and splits it into sentences and words itself.
Zemberek
analyzes the whole text in a JVM of its own, which hasn't compiled its code yet, as
in one run of an application.

The scores can't come from that pass: splitting the joined text again gives other
words in some sentences, which then don't line up with the annotated ones. So each
system also analyzes the corpus's own words, sentence by sentence, three times, with
a new analyzer each time and zeyrek's caches emptied. "Sentence by sentence" is the
first pass, and "warmed up" the third. By then the JVM has compiled Zemberek's code,
which makes it up to three and a half times as fast on the small corpora, while
zeyrek's passes take about the same time.

## Scores by corpus

### trmor2016

TrMor2016 test: 1,286 news sentences, tagged by hand (Yildiz et al. 2016).
Scored 16858 words of 1286 sentences.

| | 1.0.0 | 1.1.0, Python | 1.1.0 | zemberek |
|---|---:|---:|---:|---:|
| Lemma: root of the chosen analysis | 93.8% | 93.8% | 93.8% | 93.7% |
| Lemma: any stem of the chosen analysis | 94.6% | 94.6% | 94.6% | 94.6% |
| Lemma: any stem of the chosen analysis, notation aside | 94.6% | 94.6% | 94.6% | 94.6% |
| Lemma: among the stems of any analysis | 98.0% | 98.0% | 98.0% | 98.0% |
| Analysis: chosen one is correct | 83.7% | 84.6% | 84.6% | 83.9% |
| Analysis: chosen one is correct, notation aside | 90.4% | 91.0% | 91.0% | 90.4% |
| Analysis: part of speech and inflections are correct | 91.0% | 91.7% | 91.7% | 91.1% |
| Analysis: correct one is among the analyses | 92.7% | 93.1% | 93.1% | 92.7% |
| Analysis: correct, among ambiguous words it covers | 84.8% | 85.8% | 85.8% | 85.2% |

| Speed | 1.0.0 | 1.1.0, Python | 1.1.0 | zemberek |
|---|---:|---:|---:|---:|
| Words per second, whole text | 315,770 | 2,850 | 287,493 | 38,757 |
| Analysis time, whole text (s) | 0.1 | 6.8 | 0.1 | 0.5 |
| Startup (s) | 0.0 | 0.1 | 0.0 | 0.6 |
| Words per second, sentence by sentence | 87,158 | 2,778 | 59,086 | 43,092 |
| Analysis time, sentence by sentence (s) | 0.2 | 6.9 | 0.3 | 0.4 |
| Words per second, sentence by sentence, warmed up | 95,831 | 2,856 | 67,350 | 78,943 |
| Analysis time, sentence by sentence, warmed up (s) | 0.2 | 6.7 | 0.3 | 0.2 |
| Peak memory (MB) | 139 | 206 | 131 | 382 |

### trmor2006

TrMor2006 test: 42 news sentences, tagged by hand (Yuret & Türe 2006).
Scored 787 words of 42 sentences.

| | 1.0.0 | 1.1.0, Python | 1.1.0 | zemberek |
|---|---:|---:|---:|---:|
| Lemma: root of the chosen analysis | 92.1% | 91.7% | 91.7% | 91.6% |
| Lemma: any stem of the chosen analysis | 93.3% | 92.9% | 92.9% | 92.8% |
| Lemma: any stem of the chosen analysis, notation aside | 93.3% | 92.9% | 92.9% | 92.8% |
| Lemma: among the stems of any analysis | 97.3% | 97.2% | 97.2% | 97.2% |
| Analysis: chosen one is correct | 82.0% | 82.1% | 82.1% | 80.9% |
| Analysis: chosen one is correct, notation aside | 90.9% | 91.0% | 91.0% | 89.6% |
| Analysis: part of speech and inflections are correct | 92.8% | 92.8% | 92.8% | 91.6% |
| Analysis: correct one is among the analyses | 91.4% | 91.5% | 91.5% | 91.4% |
| Analysis: correct, among ambiguous words it covers | 82.0% | 81.9% | 81.9% | 79.9% |

| Speed | 1.0.0 | 1.1.0, Python | 1.1.0 | zemberek |
|---|---:|---:|---:|---:|
| Words per second, whole text | 143,667 | 2,408 | 172,400 | 12,493 |
| Analysis time, whole text (s) | 0.0 | 0.4 | 0.0 | 0.1 |
| Startup (s) | 0.0 | 0.1 | 0.0 | 0.4 |
| Words per second, sentence by sentence | 61,571 | 2,491 | 66,308 | 12,141 |
| Analysis time, sentence by sentence (s) | 0.0 | 0.3 | 0.0 | 0.1 |
| Words per second, sentence by sentence, warmed up | 78,364 | 2,506 | 71,833 | 41,048 |
| Analysis time, sentence by sentence, warmed up (s) | 0.0 | 0.3 | 0.0 | 0.0 |
| Peak memory (MB) | 102 | 130 | 102 | 222 |

### trmor2018

TrMor2018: 34,673 mixed-genre sentences, tagged semi-automatically, about 95.6% correct (Akyürek et al. 2019).
Scored 384952 words of 34673 sentences.

| | 1.0.0 | 1.1.0, Python | 1.1.0 | zemberek |
|---|---:|---:|---:|---:|
| Lemma: root of the chosen analysis | 93.2% | 93.2% | 93.2% | 93.1% |
| Lemma: any stem of the chosen analysis | 94.3% | 94.3% | 94.3% | 94.2% |
| Lemma: any stem of the chosen analysis, notation aside | 94.3% | 94.3% | 94.3% | 94.2% |
| Lemma: among the stems of any analysis | 98.1% | 98.1% | 98.1% | 98.1% |
| Analysis: chosen one is correct | 83.8% | 83.8% | 83.8% | 83.7% |
| Analysis: chosen one is correct, notation aside | 89.0% | 89.3% | 89.3% | 89.0% |
| Analysis: part of speech and inflections are correct | 90.2% | 90.4% | 90.4% | 90.3% |
| Analysis: correct one is among the analyses | 94.5% | 94.6% | 94.6% | 94.5% |
| Analysis: correct, among ambiguous words it covers | 82.4% | 82.3% | 82.3% | 82.3% |

| Speed | 1.0.0 | 1.1.0, Python | 1.1.0 | zemberek |
|---|---:|---:|---:|---:|
| Words per second, whole text | 376,671 | 4,343 | 357,108 | 120,720 |
| Analysis time, whole text (s) | 1.2 | 106.1 | 1.3 | 3.8 |
| Startup (s) | 0.0 | 0.1 | 0.0 | 0.5 |
| Words per second, sentence by sentence | 117,040 | 4,407 | 120,468 | 146,198 |
| Analysis time, sentence by sentence (s) | 3.9 | 104.5 | 3.8 | 3.2 |
| Words per second, sentence by sentence, warmed up | 115,746 | 4,452 | 120,279 | 183,900 |
| Analysis time, sentence by sentence, warmed up (s) | 4.0 | 103.5 | 3.8 | 2.5 |
| Peak memory (MB) | 247 | 558 | 254 | 927 |

### ud-boun

UD Turkish BOUN test: 979 sentences, lemmas corrected by hand.
Scored 9987 words of 979 sentences.

| | 1.0.0 | 1.1.0, Python | 1.1.0 | zemberek |
|---|---:|---:|---:|---:|
| Lemma: root of the chosen analysis | 91.3% | 91.3% | 91.3% | 91.3% |
| Lemma: any stem of the chosen analysis | 94.2% | 94.3% | 94.3% | 94.3% |
| Lemma: any stem of the chosen analysis, notation aside | 94.4% | 94.5% | 94.5% | 94.5% |
| Lemma: among the stems of any analysis | 97.2% | 97.2% | 97.2% | 97.2% |

| Speed | 1.0.0 | 1.1.0, Python | 1.1.0 | zemberek |
|---|---:|---:|---:|---:|
| Words per second, whole text | 261,196 | 2,902 | 250,312 | 35,442 |
| Analysis time, whole text (s) | 0.0 | 4.1 | 0.0 | 0.3 |
| Startup (s) | 0.0 | 0.1 | 0.0 | 0.5 |
| Words per second, sentence by sentence | 78,529 | 2,996 | 81,735 | 31,870 |
| Analysis time, sentence by sentence (s) | 0.2 | 4.0 | 0.1 | 0.4 |
| Words per second, sentence by sentence, warmed up | 88,346 | 2,929 | 84,021 | 68,267 |
| Analysis time, sentence by sentence, warmed up (s) | 0.1 | 4.1 | 0.1 | 0.2 |
| Peak memory (MB) | 131 | 204 | 130 | 366 |

### ud-imst

UD Turkish IMST test: 1,100 sentences, also used by SIGMORPHON 2019.
Scored 7817 words of 1100 sentences.

| | 1.0.0 | 1.1.0, Python | 1.1.0 | zemberek |
|---|---:|---:|---:|---:|
| Lemma: root of the chosen analysis | 93.6% | 93.6% | 93.6% | 93.7% |
| Lemma: any stem of the chosen analysis | 96.0% | 96.1% | 96.1% | 96.1% |
| Lemma: any stem of the chosen analysis, notation aside | 96.5% | 96.6% | 96.6% | 96.6% |
| Lemma: among the stems of any analysis | 98.5% | 98.6% | 98.6% | 98.6% |

| Speed | 1.0.0 | 1.1.0, Python | 1.1.0 | zemberek |
|---|---:|---:|---:|---:|
| Words per second, whole text | 237,805 | 2,902 | 237,805 | 43,919 |
| Analysis time, whole text (s) | 0.0 | 3.4 | 0.0 | 0.2 |
| Startup (s) | 0.0 | 0.1 | 0.0 | 0.4 |
| Words per second, sentence by sentence | 91,981 | 3,114 | 94,660 | 39,959 |
| Analysis time, sentence by sentence (s) | 0.1 | 3.1 | 0.1 | 0.2 |
| Words per second, sentence by sentence, warmed up | 98,485 | 3,157 | 98,485 | 77,381 |
| Analysis time, sentence by sentence, warmed up (s) | 0.1 | 3.1 | 0.1 | 0.1 |
| Peak memory (MB) | 114 | 172 | 114 | 321 |

## Published results

Scores that papers and shared tasks report on the same corpora. They are **not
directly comparable** with the tables above:

* The systems were trained on the corpus's own training data, so they learned
  its conventions: Oflazer's tags and lexicon in TrMor, and the lemmas of each
  treebank in UD, such as BOUN's "boz" for "bozulmasına". zeyrek and Zemberek
  were trained on neither.
* They score their own analyses directly, without the normalisation that
  `score.py` needs to compare Zemberek's tags with Oflazer's.
* Some use other versions of the corpora, or raw text instead of the corpus's
  words, which adds tokenization errors.

### Disambiguation on TrMor

Accuracy of the lemma and all tags, on all words, as reported in Akyürek et al.
2019, Table 7. That paper masks digits and `Prop` tags. Its TrMor2018 scores are
averages over 5 random 80/10/10 splits, so they are on a tenth of TrMor2018, not
the whole corpus.

| System | TrMor2006 | TrMor2016 | TrMor2018 |
|---|---:|---:|---:|
| Yuret & Türe 2006, decision lists | 95.82 | | |
| Sak et al. 2007, perceptron | 96.28 | | |
| Shen et al. 2016 | 96.41 | | |
| Yildiz et al. 2016 | | 92.20 | |
| Morse (Akyürek et al. 2019), generates analyses | 95.94 | 92.63 | 97.67 |
| MorseDisamb (Akyürek et al. 2019), chooses among the analyzer's | 96.52 | 92.82 | 98.59 |

* Yuret & Türe 2006 report 95.82% on their hand-tagged test set of 958 words
  (§4.5), which TrMor2006 counts as 862.
* On ambiguous words only, Yildiz et al. 2016 report 85.18% on TrMor2016 for
  their model, 83.31% for Yuret & Türe's decision lists and 82.13% for Sak et
  al.'s perceptron (Table 7). They also report 97.59% for lemmas (Table 6). The
  TrMor2016 test sentences are also in its training set, which Yildiz et al.
  did not exclude.
* Akyürek et al. 2019 report, for Morse on TrMor2018, 96.43% on ambiguous and
  98.80% on unambiguous words (Table 8).

### Lemmas on UD Turkish

Accuracy (SIGMORPHON) or F1 (CoNLL 2018, UDPipe, Stanza) of lemmas on the test
sets.

| System | IMST | BOUN | UD version | Words |
|---|---:|---:|---|---|
| SIGMORPHON 2019 baseline | 96.41 | | 2.3 | given |
| SIGMORPHON 2019 best, UFALPRAGUE-01 | 96.84 | | 2.3 | given |
| CoNLL 2018 baseline, UDPipe 1.2 | 89.45 | | 2.2 | raw text |
| CoNLL 2018 best, ICS PAS | 94.86 | | 2.2 | raw text |
| UDPipe 2, UD 2.17 models | 95.83 | 93.62 | 2.17 | given |
| UDPipe 2, UD 2.17 models | 93.52 | 90.59 | 2.17 | raw text |
| Stanza 1.5.1 | 95.55 | 90.37 | 2.12 | raw text |

The closest comparison is UDPipe 2 with given words. IMST and BOUN have been
revised since: UDPipe's BOUN lemma score is 94.26 with UD 2.10 models and 93.52
with UD 2.12 models.

### Sources

* Yuret & Türe 2006, Learning Morphological Disambiguation Rules for Turkish:
  https://aclanthology.org/N06-1042/
* Yildiz et al. 2016, A Morphology-Aware Network for Morphological
  Disambiguation: https://arxiv.org/abs/1702.03654
* Akyürek, Dayanık & Yuret 2019, Morphological Analysis Using a Sequence
  Decoder: https://aclanthology.org/Q19-1036/
* McCarthy et al. 2019, The SIGMORPHON 2019 Shared Task, Tables 6–9:
  https://arxiv.org/abs/1910.11493
* CoNLL 2018 shared task, lemma results for tr_imst:
  https://universaldependencies.org/conll18/results-lemmas.html
* UDPipe 2 model performance: https://ufal.mff.cuni.cz/udpipe/2/models
* Stanza performance on UD treebanks:
  https://stanfordnlp.github.io/stanza/performance.html
