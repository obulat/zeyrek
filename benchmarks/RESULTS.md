# Benchmark results

Measured on 2026-12-01 with `benchmarks/run.sh`, on the corpora at the commits in
`fetch_data.sh`:

* **zeyrek-0.2.0**: the latest release on PyPI. It has no disambiguator, so it
  chooses the first analysis left after the rule `lemmatize` uses: proper nouns
  for capitalized words, other analyses for lowercase ones.
* **main**: `main` at commit 825d711, not released yet, with the disambiguator.
  (`run.sh` calls this column `zeyrek-checkout`: the code checked out where it
  runs.)
* **zemberek**: Zemberek 0.17.1, with its disambiguator, in Docker on Java 17.

Each percentage is the share of the scored words where the system's choice
matches the annotation; see [README.md](README.md) for each measure. The analyses
are compared after reducing Oflazer's and Zemberek's tags to what they have in
common, so the TrMor scores compare zeyrek with Zemberek, not with the systems
under "Published results", which were trained on these corpora.

The speed was measured on 4 cores of an Intel Xeon at 2.30 GHz, with Python
3.13, one run each.

### trmor2016

TrMor2016 test: 1,286 news sentences, tagged by hand (Yildiz et al. 2016).
Scored 16858 words of 1286 sentences.

| | zeyrek-0.2.0 | main | zemberek |
|---|---:|---:|---:|
| Lemma: root of the chosen analysis | 87.9% | 93.8% | 94.7% |
| Lemma: any stem of the chosen analysis | 88.9% | 94.6% | 95.7% |
| Lemma: among the stems of any analysis | 97.4% | 98.0% | 98.0% |
| Analysis: chosen one is correct | 62.4% | 83.5% | 82.9% |
| Analysis: part of speech and inflections are correct | 69.7% | 90.9% | 88.5% |
| Analysis: correct one is among the analyses | 92.0% | 92.6% | 92.2% |
| Analysis: correct, among ambiguous words it covers | 49.6% | 84.7% | 84.4% |

| Speed | zeyrek-0.2.0 | main | zemberek |
|---|---:|---:|---:|
| Startup (s) | 1.0 | 0.1 | 0.5 |
| Words per second | 2,809 | 2,189 | 18,052 |
| Analysis time (s) | 6.9 | 8.8 | 1.1 |
| Peak memory (MB) | 108 | 193 | 488 |

### trmor2006

TrMor2006 test: 42 news sentences, tagged by hand (Yuret & Türe 2006).
Scored 787 words of 42 sentences.

| | zeyrek-0.2.0 | main | zemberek |
|---|---:|---:|---:|
| Lemma: root of the chosen analysis | 84.0% | 92.1% | 94.3% |
| Lemma: any stem of the chosen analysis | 85.4% | 93.3% | 95.3% |
| Lemma: among the stems of any analysis | 96.2% | 97.3% | 97.5% |
| Analysis: chosen one is correct | 62.4% | 82.0% | 83.7% |
| Analysis: part of speech and inflections are correct | 71.0% | 92.8% | 90.7% |
| Analysis: correct one is among the analyses | 90.7% | 91.4% | 90.7% |
| Analysis: correct, among ambiguous words it covers | 44.5% | 82.0% | 86.7% |

| Speed | zeyrek-0.2.0 | main | zemberek |
|---|---:|---:|---:|
| Startup (s) | 0.9 | 0.1 | 0.6 |
| Words per second | 2,962 | 1,937 | 4,085 |
| Analysis time (s) | 0.3 | 0.4 | 0.2 |
| Peak memory (MB) | 108 | 97 | 318 |

### trmor2018

TrMor2018: 34,673 mixed-genre sentences, tagged semi-automatically, about 95.6% correct (Akyürek et al. 2019).
Scored 384952 words of 34673 sentences.

| | zeyrek-0.2.0 | main | zemberek |
|---|---:|---:|---:|
| Lemma: root of the chosen analysis | 87.8% | 93.2% | 94.1% |
| Lemma: any stem of the chosen analysis | 88.9% | 94.2% | 95.2% |
| Lemma: among the stems of any analysis | 97.8% | 98.1% | 98.1% |
| Analysis: chosen one is correct | 61.8% | 83.8% | 82.8% |
| Analysis: part of speech and inflections are correct | 68.7% | 90.2% | 88.4% |
| Analysis: correct one is among the analyses | 94.2% | 94.5% | 94.2% |
| Analysis: correct, among ambiguous words it covers | 46.8% | 82.4% | 81.3% |

| Speed | zeyrek-0.2.0 | main | zemberek |
|---|---:|---:|---:|
| Startup (s) | 0.9 | 0.1 | 0.5 |
| Words per second | 3,085 | 2,994 | 28,295 |
| Analysis time (s) | 149.3 | 153.9 | 16.3 |
| Peak memory (MB) | 108 | 413 | 775 |

### ud-boun

UD Turkish BOUN test: 979 sentences, lemmas corrected by hand.
Scored 9987 words of 979 sentences.

| | zeyrek-0.2.0 | main | zemberek |
|---|---:|---:|---:|
| Lemma: root of the chosen analysis | 86.4% | 91.3% | 91.7% |
| Lemma: any stem of the chosen analysis | 89.3% | 94.2% | 95.0% |
| Lemma: among the stems of any analysis | 96.9% | 97.2% | 97.2% |

| Speed | zeyrek-0.2.0 | main | zemberek |
|---|---:|---:|---:|
| Startup (s) | 0.9 | 0.1 | 0.6 |
| Words per second | 3,072 | 1,927 | 12,124 |
| Analysis time (s) | 3.9 | 6.2 | 1.0 |
| Peak memory (MB) | 108 | 156 | 486 |

### ud-imst

UD Turkish IMST test: 1,100 sentences, also used by SIGMORPHON 2019.
Scored 7817 words of 1100 sentences.

| | zeyrek-0.2.0 | main | zemberek |
|---|---:|---:|---:|
| Lemma: root of the chosen analysis | 86.8% | 93.6% | 93.0% |
| Lemma: any stem of the chosen analysis | 89.2% | 96.0% | 95.9% |
| Lemma: among the stems of any analysis | 98.3% | 98.5% | 98.5% |

| Speed | zeyrek-0.2.0 | main | zemberek |
|---|---:|---:|---:|
| Startup (s) | 1.0 | 0.1 | 0.6 |
| Words per second | 3,109 | 2,151 | 10,967 |
| Analysis time (s) | 3.1 | 4.5 | 0.9 |
| Peak memory (MB) | 108 | 143 | 494 |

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
