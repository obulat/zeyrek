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
import contextlib
import gc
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
    parser.add_argument(
        "--passes",
        type=int,
        default=1,
        help="how many times to analyze the sentences, each with a new analyzer",
    )
    args = parser.parse_args()
    with open(args.sentences, encoding="utf-8") as lines:
        sentences = [
            line.rstrip("\n").split("\t") if line.strip() else [] for line in lines
        ]
    count = sum(len(words) for words in sentences)
    times = []
    for n in range(args.passes):
        # Startup: creating the analyzer, and loading the disambiguator's model,
        # which zeyrek loads on the first sentence. Each pass starts with a new
        # analyzer, so its caches start empty.
        if n > 0:
            clear_caches()
        start = time.perf_counter()
        analyzer = MorphAnalyzer()
        choose(analyzer, ["ev"])
        if n == 0:
            startup = time.perf_counter() - start
            # Whether zeyrek[fast] is installed and searches in Rust.
            searcher = getattr(analyzer, "analyzer", None)
            rust = getattr(searcher, "rust", None) is not None
        # Only analyzing and choosing is timed, not writing the results.
        seconds = 0.0
        # Only the first pass writes the results.
        writing = n == 0
        with (
            open(args.output, "w", encoding="utf-8")
            if writing
            else contextlib.nullcontext()
        ) as output:
            for words in sentences:
                start = time.perf_counter()
                chosen, candidates = choose(analyzer, words) if words else ([], [])
                seconds += time.perf_counter() - start
                if writing:
                    pairs = zip(chosen, candidates, strict=True)
                    tokens = [token(*pair) for pair in pairs]
                    output.write(json.dumps(tokens, ensure_ascii=False) + "\n")
        if writing:
            # The memory of one analyzer, before the next passes make more.
            memory = peak_memory_mb()
        times.append(seconds)
        del analyzer
        gc.collect()
    disambiguates = hasattr(MorphAnalyzer, "_best_analyses")
    text_seconds = time_text(MorphAnalyzer, sentences)
    system = f"zeyrek {version('zeyrek')}" + (" (Rust)" if rust else "")
    stats = {
        "system": system,
        "startup_seconds": round(startup, 3),
        "words": count,
        "seconds": round(times[0], 3),
        "pass_seconds": [round(t, 3) for t in times],
        "peak_memory_mb": memory,
        "text_seconds": text_seconds,
    }
    with open(stats_path(args.output), "w", encoding="utf-8") as file:
        json.dump(stats, file)
    print(
        f"{system}"
        f" ({'disambiguator' if disambiguates else 'first analysis'}):"
        f" started in {startup:.1f}s, {count} words in "
        + ", then ".join(f"{t:.1f}s" for t in times),
        file=sys.stderr,
    )


def time_text(analyzer_class, sentences: list[list[str]]) -> "float | None":
    """The time `disambiguate` takes on the whole corpus as one text, a sentence on
    each line, with a new analyzer, or `None` for a version without it. The text is
    split into sentences and words again, so the words can differ from the corpus's,
    and only the time is kept."""
    if not hasattr(analyzer_class, "disambiguate"):
        return None
    text = "\n".join(" ".join(words) for words in sentences if words)
    clear_caches()
    analyzer = analyzer_class()
    analyzer.disambiguate("ev")
    start = time.perf_counter()
    analyzer.disambiguate(text)
    return round(time.perf_counter() - start, 3)


def clear_caches():
    """Empties the caches that zeyrek keeps for the whole process, such as the
    lexicon cache and the disambiguator's weights, which a new analyzer would
    otherwise share with the earlier ones."""
    for name, module in list(sys.modules.items()):
        if name == "zeyrek" or name.startswith("zeyrek."):
            for value in vars(module).values():
                if callable(getattr(value, "cache_clear", None)):
                    value.cache_clear()


def stats_path(output: str) -> str:
    """Where the speed and memory of a run are written, next to its output."""
    return output.removesuffix(".jsonl") + ".stats.json"


if __name__ == "__main__":
    main()
