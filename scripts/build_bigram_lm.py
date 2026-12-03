"""Rebuilds `zeyrek/resources/tr/lm-bigram.gz` from Zemberek's bigram language model.

Zemberek keeps the model in `normalization/lm.2gram.slm.gz`, a binary format. First
write it out as text with `DumpBigram.java`, which needs Zemberek's normalization module
on the classpath:

    java -cp <zemberek classpath> scripts/DumpBigram.java bigram.tsv

Then convert the text:

    uv run scripts/build_bigram_lm.py bigram.tsv

The first line of the result has the base of the logarithms and the number of words.
Each of the next lines has a word, its log probability and its back-off weight; a
word's id is its place in this list. Each line after them has a word's id and the
words that follow it, sorted by id, as the difference from the previous id, a colon,
and the log probability of the pair.
"""

import collections
import gzip
import sys

from zeyrek import spelling


def build(dump_path: str) -> bytes:
    with open(dump_path, encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        fields = dict(zip(header[0::2], header[1::2], strict=True))
        expected = {"start": "<s>", "end": "</s>", "unknown": "<unk>"}
        if any(fields[name] != token for name, token in expected.items()):
            raise ValueError(f"Unexpected special tokens: {header}")
        words = []
        for line in f:
            if line == "#bigrams\n":
                break
            words.append(line.rstrip("\n"))
        ids = {line.split("\t")[0]: i for i, line in enumerate(words)}
        following = collections.defaultdict(list)
        for line in f:
            left, right, probability = line.rstrip("\n").split("\t")
            following[ids[left]].append((ids[right], probability))
    lines = [f"log_base\t{fields['#log_base']}\twords\t{len(words)}", *words]
    for left in sorted(following):
        previous = 0
        pairs = []
        for right, probability in sorted(following[left]):
            pairs.append(f"{right - previous}:{probability}")
            previous = right
        lines.append(f"{left}\t{' '.join(pairs)}")
    return gzip.compress(("\n".join(lines) + "\n").encode(), mtime=0)


spelling.BIGRAM_PATH.write_bytes(build(sys.argv[1]))
print(f"Wrote {spelling.BIGRAM_PATH}")
