"""
Writes the corrected corpora in benchmarks/corpora: the corpora that
`fetch_data.sh` downloads into benchmarks/data, with the corrections in
benchmarks/corpora/corrections.tsv applied.

Only corrections that a person has checked, with a name in `checked_by` and an
annotation in `new`, are applied. Each correction names its token as `datasets.py`
reads it: the sentence and the word in it, both counted from 1, punctuation
included. `old` must be the annotation there, or the script stops: the corpus has
changed, and the correction needs checking again.

* In TrMor, the annotation is the first analysis on the token's line, and the
  correction puts `new` first. If `new` is among the other analyses, it's moved.
* In UD, the annotation is the lemma. A word split into several syntactic words,
  as "ağlayacaktı" into "ağlayacak" and "tı", gets the lemma of its first part.

    benchmarks/fetch_data.sh
    uv run python benchmarks/correct_corpora.py           # writes benchmarks/corpora
    uv run python benchmarks/correct_corpora.py --check   # fails if they differ
"""

from __future__ import annotations

import argparse
import csv
import sys

from datasets import _TAG, DATA, DATASETS, UPSTREAM

CORRECTIONS = DATA / "corrections.tsv"


def read_corrections() -> dict[str, dict[tuple[int, int], dict]]:
    """The checked corrections of each corpus, by sentence and word."""
    corrections: dict[str, dict[tuple[int, int], dict]] = {}
    with CORRECTIONS.open(encoding="utf-8", newline="") as rows:
        for row in csv.DictReader(rows, delimiter="\t"):
            if not row["checked_by"].strip() or not row["new"].strip():
                continue
            key = (int(row["sentence"]), int(row["word_index"]))
            corrections.setdefault(row["corpus"], {})[key] = row
    return corrections


def correct_trmor(text: str, corrections: dict) -> tuple[str, set]:
    lines = text.splitlines(keepends=True)
    applied = set()
    sentence, word = 1, 0
    for n, line in enumerate(lines):
        stripped = line.strip().lstrip("\ufeff")
        if not stripped:
            continue
        tag = _TAG.match(stripped)
        if tag:
            if tag[1] == "S" and word:
                sentence, word = sentence + 1, 0
            continue
        word += 1
        row = corrections.get((sentence, word))
        if row is None:
            continue
        separator = "\t" if "\t" in stripped else " "
        fields = stripped.split(separator)
        check(row, fields[0], fields[1] if len(fields) > 1 else "")
        analyses = [row["new"]] + [a for a in fields[1:] if a != row["new"]]
        ending = line[len(line.rstrip("\r\n")) :]
        lines[n] = separator.join([fields[0], *analyses]) + ending
        applied.add((sentence, word))
    return "".join(lines), applied


def correct_conllu(text: str, corrections: dict) -> tuple[str, set]:
    lines = text.splitlines(keepends=True)
    applied = set()
    sentence, word, until, first_part, surface = 1, 0, 0, False, ""
    for n, line in enumerate(lines):
        stripped = line.rstrip("\r\n")
        if not stripped:
            if word:
                sentence, word, until = sentence + 1, 0, 0
            continue
        if stripped.startswith("#"):
            continue
        fields = stripped.split("\t")
        token_id = fields[0]
        if "." in token_id:
            continue
        if "-" in token_id:
            until, first_part, surface = int(token_id.split("-")[1]), True, fields[1]
            word += 1
            continue
        if until and int(token_id) <= until:
            if not first_part:
                continue
            first_part = False
        else:
            word += 1
            surface = fields[1]
        row = corrections.get((sentence, word))
        if row is None:
            continue
        check(row, surface, fields[2])
        fields[2] = row["new"]
        lines[n] = "\t".join(fields) + line[len(stripped) :]
        applied.add((sentence, word))
    return "".join(lines), applied


def check(row: dict, word: str, old: str):
    where = f"{row['corpus']} {row['sentence']}.{row['word_index']}"
    if row["word"] != word:
        sys.exit(f"{where}: the word is {word!r}, not {row['word']!r}")
    if row["old"] != old:
        sys.exit(f"{where}: the annotation is {old!r}, not {row['old']!r}")


def corrected(name: str, corrections: dict) -> str:
    dataset = DATASETS[name]
    source = UPSTREAM / dataset.path.relative_to(DATA)
    text = source.read_bytes().decode("utf-8")
    correct = correct_trmor if dataset.kind == "trmor" else correct_conllu
    text, applied = correct(text, corrections.get(name, {}))
    missing = set(corrections.get(name, {})) - applied
    if missing:
        sys.exit(f"{name}: no token at {sorted(missing)}")
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="only compare")
    args = parser.parse_args()
    corrections = read_corrections()
    unknown = set(corrections) - set(DATASETS)
    if unknown:
        sys.exit(f"Corrections for corpora that aren't in datasets.py: {unknown}")
    differ = []
    for name, dataset in DATASETS.items():
        text = corrected(name, corrections)
        count = len(corrections.get(name, {}))
        if args.check:
            if dataset.path.read_bytes() != text.encode("utf-8"):
                differ.append(name)
            continue
        dataset.path.write_bytes(text.encode("utf-8"))
        print(f"{name}: {count} corrections")
    if differ:
        sys.exit(f"Not the corpora with their corrections: {', '.join(differ)}")


if __name__ == "__main__":
    main()
