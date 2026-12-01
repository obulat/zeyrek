"""Rebuilds `zeyrek/resources/tr/lm-unigram.gz` from Zemberek's unigram language model.

Zemberek keeps the model in `lm-unigram.slm`, a binary format. First write it out as
text with `DumpUnigram.java`, which needs Zemberek's normalization module on the
classpath:

    java -cp <zemberek classpath> scripts/DumpUnigram.java unigram.tsv

Then convert the text:

    uv run scripts/build_unigram_lm.py unigram.tsv
"""

import collections
import gzip
import sys

from zeyrek import spelling


def build(dump_path: str) -> bytes:
    with open(dump_path, encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        log_base = header[1]
        groups = collections.defaultdict(list)
        for line in f:
            word, probability = line.rstrip("\n").rsplit("\t", 1)
            groups[probability].append(word)
    lines = [f"log_base\t{log_base}"]
    for probability, words in sorted(groups.items(), key=lambda g: -float(g[0])):
        lines.append(f"{probability}\t{' '.join(sorted(words))}")
    return gzip.compress(("\n".join(lines) + "\n").encode(), mtime=0)


spelling.UNIGRAM_PATH.write_bytes(build(sys.argv[1]))
print(f"Wrote {spelling.UNIGRAM_PATH}")
