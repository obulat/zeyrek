"""
Analyzes sentences with zeyrek_core, zeyrek in Rust, and writes what
benchmarks/run_zeyrek.py writes: the analysis chosen for each word, with all its
other analyses, as JSON lines, and the speed and memory in a `.stats.json` file.

    python run_zeyrek_core.py SENTENCES OUTPUT [--passes N]

It times what run_zeyrek.py times: the analyses of each word and the choice of the
disambiguator, here with `MorphAnalyzer.analyze_word` and `_best_analyses`. Writing
the output isn't timed; it takes the root and the stems of each analysis from
`zeyrek_core.WordAnalyzer`, which gives the analyses in the same order.
"""

import argparse
import gc
import itertools
import json
import sys
import time
from importlib import resources
from importlib.metadata import version

import zeyrek_core


def word_analyzer() -> "zeyrek_core.WordAnalyzer":
    from zeyrek import tokenization

    tr = resources.files("zeyrek") / "resources" / "tr"
    data = tokenization._RESOURCES
    return zeyrek_core.WordAnalyzer(
        (tr / "lexicon.cache").read_bytes(),
        [("morphotactics.txt", (tr / "morphotactics.txt").read_text("utf8"))],
        (data / "abbreviations.txt").read_text("utf8"),
        (data / "sentence-boundary-model.bin").read_bytes(),
        (tr / "turkish-ordinal-numbers.txt").read_text("utf8"),
    )


def lemmas(parts) -> list[str]:
    """The root, then the stem after each derivational suffix, as `lemmas` in
    run_zeyrek.py makes them with `_derived_lemmas`."""
    root, surfaces = parts[2], [surface for _, surface in parts[9]]
    boundaries = [*parts[10], len(surfaces)]
    stems = [root]
    stem = "".join(surfaces[: boundaries[1]])
    for start, end in itertools.pairwise(boundaries[1:]):
        lemma = stem + surfaces[start]
        stems.append(lemma[:-1] + "k" if lemma.endswith("ğ") else lemma)
        stem += "".join(surfaces[start:end])
    return list(dict.fromkeys(stems))


def token(chosen, candidates, parts) -> dict:
    index = candidates.index(chosen) if chosen is not None else None
    return {
        "root": parts[index][2] if index is not None else None,
        "lemmas": lemmas(parts[index]) if index is not None else [],
        "analysis": chosen.formatted if chosen is not None else None,
        "candidates": [c.formatted for c in candidates],
        "candidate_lemmas": sorted({lemma for p in parts for lemma in lemmas(p)}),
    }


def choose(analyzer, words: list[str]):
    candidates = [analyzer.analyze_word(word) for word in words]
    return analyzer._best_analyses(words), candidates


def write(sentences: list[list[str]], path: str, formatter):
    """Writes the output, after the timed passes, so that it isn't timed and the
    memory of what it keeps isn't counted."""
    analyzer = zeyrek_core.MorphAnalyzer(formatter=formatter)
    parts_of = word_analyzer().analyze
    with open(path, "w", encoding="utf-8") as output:
        for words in sentences:
            chosen, candidates = choose(analyzer, words) if words else ([], [])
            tokens = []
            for word, best, parses in zip(words, chosen, candidates, strict=True):
                parts = parts_of(word)
                # A word without analyses has one `Unk` parse.
                tokens.append(token(best, parses if parts else [], parts))
            output.write(json.dumps(tokens, ensure_ascii=False) + "\n")


def peak_memory_mb() -> float:
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 2**20 if sys.platform == "darwin" else peak / 1024


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("sentences")
    parser.add_argument("output")
    parser.add_argument("--passes", type=int, default=1)
    args = parser.parse_args()
    with open(args.sentences, encoding="utf-8") as lines:
        sentences = [
            line.rstrip("\n").split("\t") if line.strip() else [] for line in lines
        ]
    count = sum(len(words) for words in sentences)
    oflazer = zeyrek_core.Formatter("Oflazer", use_root=True)
    times = []
    for n in range(args.passes):
        start = time.perf_counter()
        analyzer = zeyrek_core.MorphAnalyzer(formatter=oflazer)
        choose(analyzer, ["ev"])
        if n == 0:
            startup = time.perf_counter() - start
        seconds = 0.0
        for words in sentences:
            start = time.perf_counter()
            if words:
                choose(analyzer, words)
            seconds += time.perf_counter() - start
        if n == 0:
            # The memory of one analyzer, before the next passes make more.
            memory = peak_memory_mb()
        times.append(seconds)
        del analyzer
        gc.collect()
    write(sentences, args.output, oflazer)
    text = "\n".join(" ".join(words) for words in sentences if words)
    analyzer = zeyrek_core.MorphAnalyzer()
    analyzer.disambiguate("ev")
    start = time.perf_counter()
    analyzer.disambiguate(text)
    text_seconds = round(time.perf_counter() - start, 3)
    system = f"zeyrek-core {version('zeyrek-core')}"
    stats = {
        "system": system,
        "startup_seconds": round(startup, 3),
        "words": count,
        "seconds": round(times[0], 3),
        "pass_seconds": [round(t, 3) for t in times],
        "peak_memory_mb": memory,
        "text_seconds": text_seconds,
    }
    with open(args.output.removesuffix(".jsonl") + ".stats.json", "w") as file:
        json.dump(stats, file)
    print(
        f"{system} (disambiguator): started in {startup:.1f}s, {count} words in "
        + ", then ".join(f"{t:.1f}s" for t in times),
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
