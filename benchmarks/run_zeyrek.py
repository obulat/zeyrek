"""
Analyzes sentences with whichever version of zeyrek is installed, and writes the
analysis zeyrek chooses for each word, with all its other analyses, as JSON lines.

    python benchmarks/run_zeyrek.py SENTENCES OUTPUT

SENTENCES has a sentence on each line, its words separated by tabs. OUTPUT gets
a JSON list for each sentence, with an object for each word (see `token`). The
startup time, the time spent analyzing and the peak memory are written to a
`.stats.json` file next to it.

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


def peak_memory_mb() -> "float | None":
    """The peak resident memory of this process, or `None` on Windows."""
    try:
        import resource
    except ImportError:
        return None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # In bytes on macOS and in kilobytes on Linux.
    return peak / 2**20 if sys.platform == "darwin" else peak / 1024


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("sentences")
    parser.add_argument("output")
    args = parser.parse_args()
    # Startup: creating the analyzer, and loading the disambiguator's model, which
    # zeyrek loads on the first sentence.
    start = time.perf_counter()
    analyzer = MorphAnalyzer()
    disambiguates = hasattr(analyzer, "_best_analyses")
    # Whether zeyrek[fast] is installed and searches in Rust.
    rust = getattr(getattr(analyzer, "analyzer", None), "rust", None) is not None
    system = f"zeyrek {version('zeyrek')}" + (" (Rust)" if rust else "")
    choose(analyzer, ["ev"])
    startup = time.perf_counter() - start
    # Only analyzing and choosing is timed, not writing the results.
    seconds = 0.0
    count = 0
    with (
        open(args.sentences, encoding="utf-8") as lines,
        open(args.output, "w", encoding="utf-8") as output,
    ):
        for line in lines:
            words = line.rstrip("\n").split("\t") if line.strip() else []
            start = time.perf_counter()
            chosen, candidates = choose(analyzer, words) if words else ([], [])
            seconds += time.perf_counter() - start
            tokens = [token(*pair) for pair in zip(chosen, candidates, strict=True)]
            output.write(json.dumps(tokens, ensure_ascii=False) + "\n")
            count += len(words)
    stats = {
        "system": system,
        "startup_seconds": round(startup, 3),
        "words": count,
        "seconds": round(seconds, 3),
        "peak_memory_mb": peak_memory_mb(),
    }
    with open(stats_path(args.output), "w", encoding="utf-8") as file:
        json.dump(stats, file)
    print(
        f"{system}"
        f" ({'disambiguator' if disambiguates else 'first analysis'}):"
        f" started in {startup:.1f}s, {count} words in {seconds:.1f}s",
        file=sys.stderr,
    )


def stats_path(output: str) -> str:
    """Where the speed and memory of a run are written, next to its output."""
    return output.removesuffix(".jsonl") + ".stats.json"


if __name__ == "__main__":
    main()
