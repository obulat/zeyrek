"""
Analyzes sentences with whichever version of zeyrek is installed, and writes the
analysis zeyrek chooses for each word, with all its other analyses, as JSON lines.

    python benchmarks/run_zeyrek.py SENTENCES OUTPUT [--inner-roots]

SENTENCES has a sentence on each line, its words separated by tabs. OUTPUT gets
a JSON list for each sentence, with an object for each word (see `token`). The
startup time, the time spent analyzing and the peak memory are written to a
`.stats.json` file next to it.

The script uses only what every published version of zeyrek has, so that the
benchmarks can compare them: versions with `MorphAnalyzer.disambiguate` choose
with the disambiguator, older ones with the rule `lemmatize` used, the first
analysis left after preferring proper nouns for capitalized words.

An analyzer that runs in Rust, with zeyrek-rs, is timed on the same work, with
zeyrek-rs's `_best_analyses`: analyzing each word of a sentence and choosing an
analysis. `ZEYREK_PURE_PYTHON=1` runs it in Python.

`--inner-roots` makes each analyzer with `inner_roots=True`, which versions of
zeyrek before it don't have.

Only that is timed. The other analyses of each word, which the scores need, are
made afterwards, when the output is written.
"""

import argparse
import gc
import itertools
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


def rust_lemmas(parts) -> list[str]:
    """`lemmas` for an analysis of `zeyrek_rs.WordAnalyzer`: its root, then the stem
    after each derivational suffix, as `_derived_lemmas` makes them."""
    root, surfaces = parts[2], [surface for _, surface in parts[9]]
    boundaries = [*parts[10], len(surfaces)]
    stems = [root]
    stem = "".join(surfaces[: boundaries[1]])
    for start, end in itertools.pairwise(boundaries[1:]):
        lemma = stem + surfaces[start]
        stems.append(lemma[:-1] + "k" if lemma.endswith("ğ") else lemma)
        stem += "".join(surfaces[start:end])
    return list(dict.fromkeys(stems))


def rust_token(chosen, candidates, parts) -> dict:
    """`token` for the parses of an analyzer in Rust, which are already written in
    Oflazer's style. `parts` are the same analyses from `zeyrek_rs.WordAnalyzer`,
    in the same order, which have the root and the stems."""
    index = candidates.index(chosen) if chosen is not None else None
    return {
        "root": parts[index][2] if index is not None else None,
        "lemmas": rust_lemmas(parts[index]) if index is not None else [],
        "analysis": chosen.formatted if chosen is not None else None,
        "candidates": [c.formatted for c in candidates],
        "candidate_lemmas": sorted({lemma for p in parts for lemma in rust_lemmas(p)}),
    }


def uses_rust(analyzer: MorphAnalyzer) -> bool:
    return getattr(analyzer, "uses_rust", False)


# The options of each analyzer, from the command line.
OPTIONS: dict = {}


def new_analyzer(**options) -> MorphAnalyzer:
    analyzer = MorphAnalyzer(**{**OPTIONS, **options})
    if uses_rust(analyzer):
        from zeyrek.formatters import OflazerFormatter

        analyzer.formatter = OflazerFormatter(use_root=True)
    return analyzer


def choose(analyzer: MorphAnalyzer, words: list[str]) -> list:
    """The analysis chosen for each word of a sentence, or `None` for a word without
    analyses. This is the work that is timed: analyzing each word and choosing."""
    if uses_rust(analyzer):
        return analyzer._rust._best_analyses(words)
    if hasattr(analyzer, "_best_analyses"):
        return analyzer._best_analyses(words)
    chosen = []
    for word in words:
        left = analyzer.filter_proper_nouns(word, list(analyzer._parse(word)))
        chosen.append(left[0] if left else None)
    return chosen


def all_analyses(analyzer: MorphAnalyzer, word: str) -> list:
    """All the analyses of a word, for the output. They aren't timed: an analyzer in
    Rust formats each of them and makes a Python object of it, which choosing
    doesn't need."""
    if uses_rust(analyzer):
        return analyzer.analyze_word(word)
    if hasattr(analyzer, "_analyses"):
        return analyzer._analyses(word)
    return list(analyzer._parse(word))


def write(sentences: list[list[str]], path: str):
    """Writes the output, after the timed passes, so that it isn't timed and the
    memory of what it keeps isn't counted."""
    analyzer = new_analyzer()
    if uses_rust(analyzer):
        import zeyrek_rs

        parts_of = zeyrek_rs.WordAnalyzer().analyze
        # `WordAnalyzer` gives every analysis, in the order of an analyzer without
        # `inner_roots`, and the parts of those that `inner_roots` leaves out go.
        every = new_analyzer(inner_roots=False) if OPTIONS.get("inner_roots") else None
    with open(path, "w", encoding="utf-8") as output:
        for words in sentences:
            chosen = choose(analyzer, words) if words else []
            tokens = []
            for word, best in zip(words, chosen, strict=True):
                parses = all_analyses(analyzer, word)
                if uses_rust(analyzer):
                    parts = parts_of(word)
                    if every is not None:
                        all_parses = every.analyze_word(word)
                        parts = [
                            part
                            for parse, part in zip(all_parses, parts, strict=False)
                            if parse in parses
                        ]
                    # A word without analyses has one `Unk` parse.
                    tokens.append(rust_token(best, parses if parts else [], parts))
                else:
                    tokens.append(token(best, parses))
            output.write(json.dumps(tokens, ensure_ascii=False) + "\n")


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
    parser.add_argument(
        "--inner-roots",
        action="store_true",
        help="analyze listed words from the roots they're derived from",
    )
    args = parser.parse_args()
    if args.inner_roots:
        OPTIONS["inner_roots"] = True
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
        analyzer = new_analyzer()
        choose(analyzer, ["ev"])
        if n == 0:
            startup = time.perf_counter() - start
            rust = uses_rust(analyzer)
        # Only analyzing and choosing is timed.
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
    clear_caches()
    write(sentences, args.output)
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
    analyzer = analyzer_class(**OPTIONS)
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
