"""
Analyzes sentences with whichever version of zeyrek is installed, and writes the
analysis zeyrek chooses for each word, with all its other analyses, as JSON lines.

    python benchmarks/run_zeyrek.py SENTENCES OUTPUT

SENTENCES has a sentence on each line, its words separated by tabs. OUTPUT gets
a JSON list for each sentence, with an object for each word (see `token`).

The script uses only what every published version of zeyrek has, so that the
benchmarks can compare them: versions with `MorphAnalyzer.disambiguate` choose
with the disambiguator, older ones with the rule `lemmatize` used, the first
analysis left after preferring proper nouns for capitalized words.
"""

import argparse
import json
import sys
import time
from importlib.metadata import version

from zeyrek import MorphAnalyzer, morphology


def oflazer(analysis) -> str:
    """
    The analysis in the style of Oflazer's analyzer, as `OflazerFormatter` with
    `use_root=True` writes it. It is copied here so that versions of zeyrek
    without that formatter can be scored the same way.
    """
    item = analysis.dict_item
    morphemes = analysis.morphemes
    pos = item.primary_pos.value
    result = [item.root, "+", "Adverb" if pos == "Adv" else pos]
    if item.secondary_pos.value not in ("None", "Unk", None, ""):
        result.append(f"+{item.secondary_pos.value}")
    if len(morphemes) > 1 and not morphemes[1][0].derivational:
        result.append("+")
    i = 1
    while i < len(morphemes):
        morpheme = morphemes[i][0]
        if morpheme.derivational:
            result.append("^DB+")
            if i + 1 < len(morphemes):
                result.append(f"{morphemes[i + 1][0].id_}+")
                i += 1
        result.append(morpheme.id_)
        if i < len(morphemes) - 1 and not morphemes[i + 1][0].derivational:
            result.append("+")
        i += 1
    return "".join(result)


def lemmas(analysis) -> list[str]:
    """The root, then the stem after each derivational suffix."""
    derived = morphology._derived_lemmas(analysis)
    return list(dict.fromkeys([analysis.dict_item.root, *derived[1:]]))


def token(analysis, candidates) -> dict:
    return {
        # The dictionary root, such as "oku" for "okudum".
        "root": analysis.dict_item.root if analysis else None,
        # The root and the stems after each derivation of the chosen analysis.
        "lemmas": lemmas(analysis) if analysis else [],
        # The chosen analysis, and all the analyses, in Oflazer's style.
        "analysis": oflazer(analysis) if analysis else None,
        "candidates": [oflazer(a) for a in candidates],
        # Every lemma of every analysis, to tell whether a lemma was possible.
        "candidate_lemmas": sorted({lemma for a in candidates for lemma in lemmas(a)}),
    }


def choose(analyzer: MorphAnalyzer, words: list[str]):
    candidates = [list(analyzer._parse(word)) for word in words]
    if hasattr(analyzer, "_best_analyses"):
        chosen = analyzer._best_analyses(words)
    else:
        chosen = []
        for word, analyses in zip(words, candidates, strict=True):
            left = analyzer.filter_proper_nouns(word, analyses)
            chosen.append(left[0] if left else None)
    return chosen, candidates


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("sentences")
    parser.add_argument("output")
    args = parser.parse_args()
    analyzer = MorphAnalyzer()
    disambiguates = hasattr(analyzer, "_best_analyses")
    start = time.perf_counter()
    count = 0
    with (
        open(args.sentences, encoding="utf-8") as lines,
        open(args.output, "w", encoding="utf-8") as output,
    ):
        for line in lines:
            words = line.rstrip("\n").split("\t") if line.strip() else []
            chosen, candidates = choose(analyzer, words) if words else ([], [])
            tokens = [token(*pair) for pair in zip(chosen, candidates, strict=True)]
            output.write(json.dumps(tokens, ensure_ascii=False) + "\n")
            count += len(words)
    seconds = time.perf_counter() - start
    print(
        f"zeyrek {version('zeyrek')}"
        f" ({'disambiguator' if disambiguates else 'first analysis'}):"
        f" {count} words in {seconds:.1f}s",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
