"""
Scores the predictions of analyzers against an annotated corpus, and prints a
table that compares them.

    python benchmarks/score.py DATASET NAME=PREDICTIONS [NAME=PREDICTIONS ...]

DATASET is a name from `datasets.DATASETS`. Each PREDICTIONS file has a JSON list
for each sentence, as `run_zeyrek.py` and the Zemberek runner write them. Only as
many sentences as the predictions have are scored. Punctuation isn't scored.

Lemmas are compared in lowercase and without circumflexes. Treebanks disagree on
what a lemma is: BOUN gives "boz" for "bozulmasına", IMST gives "eski" for
"eskimeyecek" but "yaşlan" for "yaşlanmayacağız". So there are two scores: the
root of the chosen analysis, and any stem along its derivations, from the root to
the stem after the last derivational suffix.

Analyses are compared in Oflazer's style, after removing what Zemberek's tags
don't mark: `Pnon`, `Nom` and `Pos`, and the position of `Prop`.

The scores "notation aside" also count an analysis as correct when it reads the
word as the annotation does and only writes it differently, as `same_reading`
tells. Oflazer's analyzer derives stems that Zemberek's lexicon lists, as
`yürü+Verb^DB+Verb+Caus` for "yürüt", and splits compounds, as `cumhurbaşkan+P3sg`
for "cumhurbaşkanı". The treebanks write every question particle as "mi".
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from datasets import DATASETS, GoldToken, oflazer_lemma

# Tags of Oflazer's analyzer that Zemberek writes differently, or not at all.
_RENAMED = {
    "PersP": "Pers",
    "DemonsP": "Demons",
    "QuesP": "Ques",
    "ReflexP": "Reflex",
    "QuantP": "Quant",
    "Adv": "Adverb",
}
_UNMARKED = {"Pnon", "Nom", "Pos"}
_ACCENTS = str.maketrans("âîûÂÎÛ", "aiuAIU")


def normalize_lemma(lemma: str) -> str:
    lemma = lemma.translate(_ACCENTS).replace("I", "ı").replace("İ", "i")
    return lemma.lower()


def _replace(tags: list[str], old: list[str], new: list[str]) -> list[str]:
    i = 0
    while i <= len(tags) - len(old):
        if tags[i : i + len(old)] == old:
            tags[i : i + len(old)] = new
            i += len(new)
        else:
            i += 1
    return tags


def analysis_key(analysis: str) -> tuple:
    """
    An analysis in Oflazer's style, reduced to what both tag sets mark, as the
    lemma, whether it is a proper noun, and the tags.
    """
    lemma = oflazer_lemma(analysis)
    rest = analysis[len(lemma) + 1 :].replace("^DB", "+^DB")
    tags = [_RENAMED.get(tag, tag) for tag in rest.split("+") if tag]
    # Oflazer's analyzer marks abbreviations such as "ABD" as proper nouns, and
    # doesn't mark nouns of time.
    proper = "Prop" in tags or "Abbrv" in tags
    tags = [tag for tag in tags if tag not in _UNMARKED | {"Prop", "Abbrv", "Time"}]
    # "gidemez": Oflazer's `Verb^DB+Verb+Able+Neg` is Zemberek's `Verb+Unable`.
    tags = _replace(tags, ["^DB", "Verb", "Able", "Neg"], ["Unable"])
    # "gelenler": Oflazer's `Adj+PresPart^DB+Noun+Zero` is Zemberek's
    # `Noun+PresPart`.
    for participle in ("PresPart", "PastPart", "FutPart", "AorPart", "NarrPart"):
        tags = _replace(
            tags, ["Adj", participle, "^DB", "Noun", "Zero"], ["Noun", participle]
        )
    # "gelecektir": Oflazer writes `Fut+Cop+A3sg`, Zemberek `Fut+A3sg+Cop`.
    groups = _groups(tags)
    for group in groups:
        if "Cop" in group:
            group.remove("Cop")
            group.append("Cop")
    tags = [
        tag for i, group in enumerate(groups) for tag in (["^DB"] if i else []) + group
    ]
    lemma = normalize_lemma(lemma)
    if lemma[:1].isdigit():
        lemma = lemma.rstrip(".'")  # "1." and "27'" are numbers.
    return lemma, proper, tuple(tags)


def _groups(tags) -> list[list[str]]:
    """Splits tags into inflectional groups at each derivation."""
    groups: list[list[str]] = [[]]
    for tag in tags:
        if tag == "^DB":
            groups.append([])
        else:
            groups[-1].append(tag)
    return groups


# Inflectional tags: number and person, possession, case, and tense, mood and
# person of verbs.
_INFLECTIONS = {
    *(f"A{p}{n}" for p in "123" for n in ("sg", "pl")),
    *(f"P{p}{n}" for p in "123" for n in ("sg", "pl")),
    *["Acc", "Dat", "Loc", "Abl", "Gen", "Ins", "Equ"],
    *[
        "Past",
        "Narr",
        "Fut",
        "Aor",
        "Pres",
        "Prog1",
        "Prog2",
        "Cond",
        "Imp",
        "Opt",
        "Desr",
        "Neces",
        "Cop",
        "Neg",
    ],
}


def inflection_key(analysis: str) -> tuple:
    """
    The part of speech of an analysis, after its last derivation, and its
    inflections. It doesn't depend on how the analyzers' lexicons derive words:
    "çıkardı" is `çık+Verb^DB+Verb+Caus+Past+A3sg` in Oflazer's analyzer and
    `çıkar+Verb+Past+A3sg` in Zemberek, but `Verb Past A3sg` in both.
    """
    last = _groups(analysis_key(analysis)[2])[-1]
    return last[0] if last else None, tuple(t for t in last if t in _INFLECTIONS)


_SOFTENED = str.maketrans("kpçt", "ğbcd")
_QUESTION_PARTICLES = {"mı", "mu", "mü"}


def notation_lemma(lemma: str) -> str:
    """
    A lemma, compared without the treebanks' convention of writing every question
    particle as "mi".
    """
    lemma = normalize_lemma(lemma)
    return "mi" if lemma in _QUESTION_PARTICLES else lemma


def _notation_groups(analysis: str) -> tuple[str, bool, list[list[str]]]:
    lemma, proper, tags = analysis_key(analysis)
    groups = _groups(tags)
    # "karşısında": Oflazer's `karşı+Adj^DB+Noun+Zero` is Zemberek's `karşı+Noun`.
    if len(groups) > 1 and groups[0] == ["Adj"] and groups[1][:2] == ["Noun", "Zero"]:
        groups = [["Noun", *groups[1][2:]], *groups[2:]]
    # "seçilmiş": Oflazer's `Narr^DB+Adj+Zero` is Zemberek's `^DB+Adj+NarrPart`.
    for i in range(len(groups) - 1):
        if groups[i][-1:] == ["Narr"] and groups[i + 1][:2] == ["Adj", "Zero"]:
            groups[i] = groups[i][:-1]
            groups[i + 1] = ["Adj", "NarrPart", *groups[i + 1][2:]]
    return lemma, proper, groups


def _is_stem(stem: str, root: str) -> bool:
    """Whether `stem` begins with `root`, whose last consonant may soften."""
    softened = root[:-1] + root[-1:].translate(_SOFTENED)
    return stem != root and stem.startswith((root, softened))


def _derives(root, groups, stem, stem_groups) -> bool:
    """
    Whether an analysis from `root` derives `stem` and then reads as the analysis
    from `stem`: Oflazer's `yürü+Verb^DB+Verb+Caus+Past+A3sg` is Zemberek's
    `yürüt+Verb+Past+A3sg`, as it lists "yürütmek". The derivational suffix that
    makes the stem is the tag after the part of speech of its group.
    """
    if not _is_stem(stem, root):
        return False
    first, *rest = stem_groups
    for k in range(1, len(groups)):
        group = groups[k]
        if [group[0], *group[2:]] == first and groups[k + 1 :] == rest:
            return True
    return False


def _read_compounds() -> dict[str, set[str]]:
    """
    The compounds that Zemberek's lexicon lists with their possessive suffix, as
    "cumhurbaşkanı", and the ways Oflazer's analyzer writes their root.
    """
    compounds = {}
    lexicon = Path(__file__).parent.parent / "src" / "zeyrek" / "resources" / "tr"
    for path in lexicon.glob("*.dict"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if "CompoundP3sg" not in line or "Roots:" not in line:
                continue
            word = normalize_lemma(line.split()[0])
            root = normalize_lemma(line.split("Roots:")[1].rstrip("]").replace("-", ""))
            compounds[word] = {root, root[:-1] + root[-1:].translate(_SOFTENED)}
    return compounds


_COMPOUNDS = _read_compounds()


def _compound(lemma, groups, compound) -> list[list[str]] | None:
    """
    Oflazer's analysis of a compound such as "cumhurbaşkanı", which it splits as
    `cumhurbaşkan+P3sg`, as Zemberek's analysis of `compound` would write it: the
    possessive suffix is part of the stem, so the analysis has none.
    """
    if lemma not in _COMPOUNDS.get(compound, ()) or "P3sg" not in groups[0]:
        return None
    return [[tag for tag in groups[0] if tag != "P3sg"], *groups[1:]]


def same_reading(gold: str, chosen: str) -> bool:
    """
    Whether two analyses in Oflazer's style read a word the same way and differ
    only in notation: in whether a stem is listed or derived, in how a compound is
    split, in the proper noun tag, and in a few tags that Oflazer's analyzer
    and Zemberek write differently.
    """
    gold_lemma, _, gold_groups = _notation_groups(gold)
    lemma, _, groups = _notation_groups(chosen)
    if gold_groups == groups and gold_lemma == lemma:
        return True
    # "ise" is Oflazer's `i+Verb+Pos+Cond+A3sg`, a conjunction in Zemberek.
    if gold_lemma == "i" and gold_groups == [["Verb", "Cond", "A3sg"]]:
        return lemma == "ise" and len(groups) == 1
    return (
        _compound(gold_lemma, gold_groups, lemma) == groups
        or _derives(gold_lemma, gold_groups, lemma, groups)
        or _derives(lemma, groups, gold_lemma, gold_groups)
    )


@dataclass
class Score:
    counts: Counter = field(default_factory=Counter)
    totals: Counter = field(default_factory=Counter)
    errors: list = field(default_factory=list)

    def add(self, metric: str, correct: bool):
        self.totals[metric] += 1
        self.counts[metric] += correct

    def rate(self, metric: str) -> str:
        total = self.totals[metric]
        if not total:
            return "–"
        return f"{self.counts[metric] / total:.1%}"


METRICS = [
    ("lemma", "Lemma: root of the chosen analysis"),
    ("lemma_stem", "Lemma: any stem of the chosen analysis"),
    ("lemma_notation", "Lemma: any stem of the chosen analysis, notation aside"),
    ("lemma_possible", "Lemma: among the stems of any analysis"),
    ("analysis", "Analysis: chosen one is correct"),
    ("analysis_notation", "Analysis: chosen one is correct, notation aside"),
    ("inflection", "Analysis: part of speech and inflections are correct"),
    ("analysis_possible", "Analysis: correct one is among the analyses"),
    ("analysis_ambiguous", "Analysis: correct, among ambiguous words it covers"),
]


def score_token(gold: GoldToken, predicted: dict, score: Score, where: str):
    lemma = normalize_lemma(gold.lemma)
    stems = {normalize_lemma(stem) for stem in predicted["lemmas"]}
    root = normalize_lemma(predicted["root"]) if predicted["root"] else None
    score.add("lemma", root == lemma)
    score.add("lemma_stem", lemma in stems)
    score.add(
        "lemma_notation",
        notation_lemma(gold.lemma) in {notation_lemma(stem) for stem in stems},
    )
    score.add(
        "lemma_possible",
        lemma in {normalize_lemma(stem) for stem in predicted["candidate_lemmas"]},
    )
    if gold.analysis is None:
        if root != lemma:
            score.errors.append((where, gold.word, gold.lemma, predicted["root"]))
        return
    key = analysis_key(gold.analysis)
    chosen = predicted["analysis"]
    correct = chosen is not None and analysis_key(chosen) == key
    score.add("analysis", correct)
    score.add(
        "analysis_notation", chosen is not None and same_reading(gold.analysis, chosen)
    )
    score.add(
        "inflection",
        chosen is not None and inflection_key(chosen) == inflection_key(gold.analysis),
    )
    candidates = {analysis_key(a) for a in predicted["candidates"]}
    score.add("analysis_possible", key in candidates)
    if key in candidates and len(candidates) > 1:
        score.add("analysis_ambiguous", correct)
    if not correct:
        score.errors.append((where, gold.word, gold.analysis, chosen))


def score_file(gold: list[list[GoldToken]], path: Path) -> Score:
    score = Score()
    with path.open(encoding="utf-8") as lines:
        for number, (sentence, line) in enumerate(zip(gold, lines, strict=False), 1):
            predicted = json.loads(line)
            if len(predicted) != len(sentence):
                raise ValueError(f"{path}:{number}: the words don't match the corpus")
            for word, (g, p) in enumerate(zip(sentence, predicted, strict=True), 1):
                if g.lemma is not None and not g.punctuation:
                    score_token(g, p, score, f"{number}.{word}")
    return score


def _count_lines(path: Path) -> int:
    with path.open(encoding="utf-8") as lines:
        return sum(1 for _ in lines)


def warm_seconds(stats: dict) -> float:
    """The time of the last pass, or of the only one."""
    return stats.get("pass_seconds", [stats["seconds"]])[-1]


def print_speed(systems: dict[str, str]):
    """
    Prints the startup time, the speed and the peak memory of each system, from
    the `.stats.json` file its runner writes next to its predictions.

    The first pass is what one run of a system gets. A runner that analyzes the
    sentences again, with a new analyzer each time, also gives the last pass's time:
    by then a JVM has compiled the code that runs most, but the caches start empty.

    The first rows are the time of the whole corpus as one text, as an application
    analyzes a text, which zeyrek in Rust does a sentence on each thread. The others
    are the time of the passes that the scores come from, a sentence at a time.
    """
    stats = {}
    for name, path in systems.items():
        stats_path = Path(path.removesuffix(".jsonl") + ".stats.json")
        if stats_path.exists():
            stats[name] = json.loads(stats_path.read_text(encoding="utf-8"))
    if not stats:
        return
    print("| Speed | " + " | ".join(stats) + " |")
    print("|---|" + "---:|" * len(stats))
    rows = [
        (
            "Words per second, whole text",
            lambda s: (
                f"{s['words'] / s['text_seconds']:,.0f}"
                if s.get("text_seconds")
                else "–"
            ),
        ),
        (
            "Analysis time, whole text (s)",
            lambda s: f"{s['text_seconds']:.1f}" if s.get("text_seconds") else "–",
        ),
        ("Startup (s)", lambda s: f"{s['startup_seconds']:.1f}"),
        (
            "Words per second, sentence by sentence",
            lambda s: f"{s['words'] / s['seconds']:,.0f}",
        ),
        ("Analysis time, sentence by sentence (s)", lambda s: f"{s['seconds']:.1f}"),
        (
            "Words per second, sentence by sentence, warmed up",
            lambda s: f"{s['words'] / warm_seconds(s):,.0f}",
        ),
        (
            "Analysis time, sentence by sentence, warmed up (s)",
            lambda s: f"{warm_seconds(s):.1f}",
        ),
        (
            "Peak memory (MB)",
            lambda s: f"{s['peak_memory_mb']:,.0f}" if s["peak_memory_mb"] else "–",
        ),
    ]
    for label, value in rows:
        print(f"| {label} | " + " | ".join(value(s) for s in stats.values()) + " |")
    print()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dataset", choices=DATASETS)
    parser.add_argument("predictions", nargs="+", metavar="NAME=PREDICTIONS")
    parser.add_argument("--errors", metavar="NAME", help="list a system's mistakes")
    args = parser.parse_args()
    dataset = DATASETS[args.dataset]
    systems = dict(p.split("=", 1) for p in args.predictions)
    sentences = max(_count_lines(Path(path)) for path in systems.values())
    gold = dataset.read(sentences)
    scores = {name: score_file(gold, Path(path)) for name, path in systems.items()}

    words = next(iter(scores.values())).totals["lemma"]
    print(f"### {dataset.name}\n\n{dataset.description}.")
    print(f"Scored {words} words of {len(gold)} sentences.\n")
    print("| | " + " | ".join(systems) + " |")
    print("|---|" + "---:|" * len(systems))
    for metric, label in METRICS:
        if any(score.totals[metric] for score in scores.values()):
            row = " | ".join(score.rate(metric) for score in scores.values())
            print(f"| {label} | {row} |")
    print()
    print_speed(systems)
    if args.errors:
        for where, word, gold_value, chosen in scores[args.errors].errors:
            print(f"{where}\t{word}\n  gold:   {gold_value}\n  chosen: {chosen}")


if __name__ == "__main__":
    main()
