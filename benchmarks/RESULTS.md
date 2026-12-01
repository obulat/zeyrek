# Benchmark results

Measured on 2026-12-01 with `benchmarks/run.sh`, on the corpora at the commits in
`fetch_data.sh`:

* **zeyrek-0.2.0**: the latest release on PyPI. It has no disambiguator, so it
  chooses the first analysis left after the rule `lemmatize` uses: proper nouns
  for capitalized words, other analyses for lowercase ones.
* **main**: `main` at commit 825d711, not released yet, with the disambiguator. (`run.sh`
  calls this column `zeyrek-checkout`: the code checked out where it runs.)
* **zemberek**: Zemberek 0.17.1, with its disambiguator.

See [README.md](README.md) for what the scores mean. The analyses are compared
after reducing Oflazer's and Zemberek's tags to what they have in common, so the
TrMor scores compare zeyrek with Zemberek, not with systems trained on TrMor.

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

### ud-boun

UD Turkish BOUN test: 979 sentences, lemmas corrected by hand.
Scored 9987 words of 979 sentences.

| | zeyrek-0.2.0 | main | zemberek |
|---|---:|---:|---:|
| Lemma: root of the chosen analysis | 86.4% | 91.3% | 91.7% |
| Lemma: any stem of the chosen analysis | 89.3% | 94.2% | 95.0% |
| Lemma: among the stems of any analysis | 96.9% | 97.2% | 97.2% |

### ud-imst

UD Turkish IMST test: 1,100 sentences, also used by SIGMORPHON 2019.
Scored 7817 words of 1100 sentences.

| | zeyrek-0.2.0 | main | zemberek |
|---|---:|---:|---:|
| Lemma: root of the chosen analysis | 86.8% | 93.6% | 93.0% |
| Lemma: any stem of the chosen analysis | 89.2% | 96.0% | 95.9% |
| Lemma: among the stems of any analysis | 98.3% | 98.5% | 98.5% |

