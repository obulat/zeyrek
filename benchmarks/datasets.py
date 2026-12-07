"""
Readers for the annotated Turkish corpora that the benchmarks score analyzers on.

Each reader returns sentences as lists of `GoldToken`s. A token has its word, its
annotated lemma, and, in the TrMor corpora, its annotated analysis in the style of
Kemal Oflazer's analyzer.

* TrMor (https://github.com/ai-ku/TrMor2018): each token is followed by the analyses
  of Oflazer's analyzer, the correct one first.
* Universal Dependencies treebanks in CoNLL-U: each token has a lemma.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

# The corpora, with the corrections in corpora/corrections.tsv applied.
DATA = Path(__file__).parent / "corpora"
# The corpora as fetch_data.sh downloads them, which correct_corpora.py corrects.
UPSTREAM = Path(__file__).parent / "data"


@dataclass(frozen=True)
class GoldToken:
    word: str
    lemma: str | None
    # The annotated analysis, in Oflazer's style; None in the UD treebanks.
    analysis: str | None = None
    # Whether the token is punctuation; punctuation is not scored.
    punctuation: bool = False


@dataclass(frozen=True)
class Dataset:
    name: str
    path: Path
    kind: str  # "trmor" or "conllu"
    description: str

    def read(self, limit: int | None = None) -> list[list[GoldToken]]:
        reader = read_trmor if self.kind == "trmor" else read_conllu
        sentences = []
        for sentence in reader(self.path):
            if limit is not None and len(sentences) >= limit:
                break
            sentences.append(sentence)
        return sentences


DATASETS = {
    dataset.name: dataset
    for dataset in [
        Dataset(
            "trmor2016",
            DATA / "TrMor2018/TrMor2016/trmor2016.test",
            "trmor",
            "TrMor2016 test: 1,286 news sentences, tagged by hand (Yildiz et al. 2016)",
        ),
        Dataset(
            "trmor2006",
            DATA / "TrMor2018/TrMor2006/trmor2006.test",
            "trmor",
            "TrMor2006 test: 42 news sentences, tagged by hand (Yuret & Türe 2006)",
        ),
        Dataset(
            "trmor2018",
            DATA / "TrMor2018/TrMor2018/trmor2018.train",
            "trmor",
            "TrMor2018: 34,673 mixed-genre sentences, tagged semi-automatically,"
            " about 95.6% correct (Akyürek et al. 2019)",
        ),
        Dataset(
            "ud-boun",
            DATA / "UD_Turkish-BOUN/tr_boun-ud-test.conllu",
            "conllu",
            "UD Turkish BOUN test: 979 sentences, lemmas corrected by hand",
        ),
        Dataset(
            "ud-imst",
            DATA / "UD_Turkish-IMST/tr_imst-ud-test.conllu",
            "conllu",
            "UD Turkish IMST test: 1,100 sentences, also used by SIGMORPHON 2019",
        ),
    ]
}


def _check_not_trmor_gold(path: Path):
    # The TrMor2018 authors keep `handtagged/trmor2018.gold` to measure the
    # accuracy of `trmor2018.train`, and ask that it not be used to train or test
    # models, so that it stays an independent reference.
    if path.name == "trmor2018.gold" or "handtagged" in path.parts:
        raise ValueError(
            f"{path}: the TrMor2018 authors ask that trmor2018.gold not be used to"
            " test models"
        )


def oflazer_lemma(analysis: str) -> str:
    """The lemma of an analysis in Oflazer's style: `kitap` in `kitap+Noun+A3sg`."""
    # The lemma can itself be "+", as in "++Punc".
    return analysis[: analysis.index("+", 1)]


_TAG = re.compile(r"</?([A-Z]+)[ >]")


def read_trmor(path: Path) -> Iterator[list[GoldToken]]:
    """
    Reads a TrMor file. A line is either an XML-like tag, such as `<S>` or
    `</S>`, or a word followed by its analyses, the correct one first. TrMor2006
    and TrMor2016 separate them with spaces, TrMor2018 with tabs. In TrMor2018,
    the first analysis is "?" when none of them is correct; such tokens, and
    unknown words, have no annotated analysis.
    """
    _check_not_trmor_gold(path)
    sentence: list[GoldToken] = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        tag = _TAG.match(line)
        if tag:
            # `<S>`, `</S>` or `<S id="0.1.1">` start or end a sentence; `<DOC>`
            # and the like are ignored.
            if tag[1] == "S" and sentence:
                yield sentence
                sentence = []
            continue
        fields = line.split("\t") if "\t" in line else line.split(" ")
        word = fields[0]
        gold = fields[1] if len(fields) > 1 else None
        if gold is None or gold == "?" or "UNKNOWN" in gold or "+" not in gold[1:]:
            sentence.append(GoldToken(word, None))
            continue
        sentence.append(GoldToken(word, oflazer_lemma(gold), gold, "+Punc" in gold))
    if sentence:
        yield sentence


def read_conllu(path: Path) -> Iterator[list[GoldToken]]:
    """
    Reads a CoNLL-U file. Some treebanks split a word into several syntactic
    words, such as "ağlayacaktı" into "ağlayacak" and "tı"; the word is then one
    token, and its lemma is the lemma of its first part.
    """
    sentence: list[GoldToken] = []
    until = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line:
            if sentence:
                yield sentence
            sentence, until = [], 0
            continue
        if line.startswith("#"):
            continue
        fields = line.split("\t")
        token_id, word, lemma, upos = fields[0], fields[1], fields[2], fields[3]
        if "." in token_id:
            continue  # An empty node.
        if "-" in token_id:
            until = int(token_id.split("-")[1])
            sentence.append(GoldToken(word, None))
            continue
        if until and int(token_id) <= until:
            if sentence[-1].lemma is None:
                first = sentence[-1]
                sentence[-1] = GoldToken(first.word, lemma, None, upos == "PUNCT")
            continue
        sentence.append(GoldToken(word, lemma, None, upos == "PUNCT"))
    if sentence:
        yield sentence


def write_sentences(sentences: list[list[GoldToken]], path: Path):
    """Writes the words of each sentence on a line, separated by tabs."""
    path.write_text(
        "".join("\t".join(t.word for t in s) + "\n" for s in sentences),
        encoding="utf-8",
    )


def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Writes the words of a corpus for the analyzers to read."
    )
    parser.add_argument("dataset", choices=DATASETS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--limit", type=int, help="read only this many sentences")
    args = parser.parse_args()
    sentences = DATASETS[args.dataset].read(args.limit)
    write_sentences(sentences, args.output)
    words = sum(len(s) for s in sentences)
    print(f"{args.dataset}: {len(sentences)} sentences, {words} words")


if __name__ == "__main__":
    main()
