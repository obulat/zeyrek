"""
The neural network of Zemberek's dependency parser, which reads its model file,
`dep_boun_medium_int8.bin.gz` of the zeyrek-dependency-model package. Java:
`BiaffineDependencyModel` and `ChuLiuEdmonds` of Zemberek's `zemberek-dependency`.
Rust: `zeyrek-core/src/dependency.rs`.

Each UD word is its lemma, the letters of its form, its UPOS, XPOS and features.
A bidirectional GRU, two layers in the bundled model, reads the words of the
sentence, a biaffine scorer scores every head each word can have, and the best tree
with a single root is chosen with the Chu-Liu/Edmonds algorithm. Another biaffine scorer then labels each
word's relation to its head (Dozat and Manning, 2017).

The model file is gzipped, big-endian, with its weight matrices quantized to int8
with a scale for each row. The weights are rounded to 32-bit floats as Java has them,
but the sums are 64-bit, where Java's and zeyrek-core's are 32-bit, so a near-tie
between two heads or labels could go the other way.
"""

import gzip
import math
import struct
import sys
import zlib
from array import array
from collections.abc import Sequence
from operator import mul
from pathlib import Path
from typing import NamedTuple

from zeyrek.spelling import _lower

if hasattr(math, "sumprod"):
    dot = math.sumprod
else:  # Python 3.11

    def dot(a, b):
        return sum(map(mul, a, b))


ROOT_ID = 1
UNK_ID = 2
CHAR_PAD_ID = 0
CHAR_BOS_ID = 1
CHAR_EOS_ID = 2
CHAR_UNK_ID = 3
MAX_WORD_CHARS = 32
LEAKY_RELU_SLOPE = 0.1
LAYER_NORM_EPS = 1e-5
MAGIC = 0x5A444550  # "ZDEP"
FP32 = 0
INT8 = 1

Matrix = list[list[float]]


class Linear(NamedTuple):
    weights: Matrix
    bias: list[float]

    def __call__(self, x: Sequence[float]) -> list[float]:
        return [dot(row, x) + b for row, b in zip(self.weights, self.bias, strict=True)]


class Gru(NamedTuple):
    input: Linear
    hidden: Linear

    def run(self, inputs: list[list[float]], size: int) -> list[list[float]]:
        """The hidden states of the GRU over the inputs, with PyTorch's gates."""
        h = [0.0] * size
        out = []
        for x in inputs:
            gi = self.input(x)
            gh = self.hidden(h)
            h = [
                (1.0 - z) * math.tanh(gi[2 * size + i] + r * gh[2 * size + i])
                + z * h[i]
                for i, r, z in (
                    (
                        i,
                        sigmoid(gi[i] + gh[i]),
                        sigmoid(gi[size + i] + gh[size + i]),
                    )
                    for i in range(size)
                )
            ]
            out.append(h)
        return out


class Embedding(NamedTuple):
    """A matrix whose rows are read one at a time. An int8 matrix stays quantized,
    which keeps the lemma embedding, 21,375 rows in the bundled model, small in
    memory."""

    values: "array | list[float]"
    scales: list[float] | None
    cols: int

    def row(self, r: int) -> list[float]:
        values = self.values[r * self.cols : (r + 1) * self.cols]
        if self.scales is None:
            return list(values)
        return to_float32([v * self.scales[r] for v in values])


def sigmoid(x: float) -> float:
    # math.exp raises OverflowError past about 709, where Java's Math.exp gives
    # infinity and the sigmoid 0.
    return 1.0 / (1.0 + math.exp(-x)) if x > -700 else 0.0


def leaky_relu(values: list[float]) -> list[float]:
    return [v if v >= 0 else v * LEAKY_RELU_SLOPE for v in values]


def to_float32(values: list[float]) -> list[float]:
    """The values rounded to 32-bit floats, as the Java model has them."""
    return array("f", values).tolist()


class Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def take(self, size: int) -> bytes:
        chunk = self.data[self.pos : self.pos + size]
        if len(chunk) != size:
            raise ValueError("The dependency model file is truncated")
        self.pos += size
        return chunk

    def integer(self) -> int:
        return struct.unpack(">i", self.take(4))[0]

    def raw_floats(self, count: int) -> list[float]:
        values = array("f", self.take(4 * count))
        if sys.byteorder == "little":
            values.byteswap()
        return values.tolist()

    def floats(self, size: int) -> list[float]:
        """An array of floats, written after its length."""
        count = self.integer()
        if count != size:
            raise ValueError(f"Expected {size} values, not {count}")
        return self.raw_floats(count)

    def strings(self) -> list[str]:
        return [self.take(self.integer()).decode() for _ in range(self.integer())]

    def embedding(self, rows: int, cols: int) -> Embedding:
        """A matrix, either 32-bit floats or int8 with the scale of each row."""
        dtype = self.take(1)[0]
        shape = (self.integer(), self.integer())
        if shape != (rows, cols):
            raise ValueError(f"Expected a {rows}x{cols} matrix, not {shape}")
        if dtype == FP32:
            return Embedding(self.raw_floats(rows * cols), None, cols)
        if dtype == INT8:
            scales = self.raw_floats(rows)
            return Embedding(array("b", self.take(rows * cols)), scales, cols)
        raise ValueError(f"Unsupported matrix type {dtype}")

    def matrix(self, rows: int, cols: int) -> Matrix:
        embedding = self.embedding(rows, cols)
        return [embedding.row(r) for r in range(rows)]

    def linear(self, rows: int, cols: int) -> Linear:
        return Linear(self.matrix(rows, cols), self.floats(rows))


def transpose(matrix: Matrix) -> Matrix:
    return [list(column) for column in zip(*matrix, strict=True)]


class BiaffineModel:
    """
    Zemberek's dependency parser model. `parse` gives the head and relation of each
    UD word of a sentence.

    Args:
        path: The model file, in Zemberek's ZDEP format, gzipped or not.
    """

    def __init__(self, path: Path):
        raw = path.read_bytes()
        if raw[:2] == b"\x1f\x8b":
            try:
                raw = gzip.decompress(raw)
            except (EOFError, OSError, zlib.error) as error:
                raise ValueError(f"Can't read the gzip file {path}: {error}") from error
        r = Reader(raw)
        if r.integer() != MAGIC or r.integer() != 1:
            raise ValueError(f"{path} is not a dependency model of Zemberek 0.21.0")
        lemma_dim, char_dim = r.integer(), r.integer()
        self.kernel_sizes = [r.integer() for _ in range(r.integer())]
        filters, upos_dim, xpos_dim, feat_dim = (r.integer() for _ in range(4))
        proj_dim, layers, self.hidden = (r.integer() for _ in range(3))
        arc_dim, rel_dim = r.integer(), r.integer()

        lemmas, chars, upos, xpos, feats = (r.strings() for _ in range(5))
        self.labels = r.strings()
        self.lemma_ids = vocabulary(lemmas)
        self.upos_ids = vocabulary(upos)
        self.xpos_ids = vocabulary(xpos)
        self.feat_ids = vocabulary(feats)
        # A character is its vocabulary entry's first code point, and the last
        # entry wins, as in Zemberek.
        self.char_ids = {c[0]: i for i, c in enumerate(chars) if i > CHAR_UNK_ID and c}
        self.root_label = self.labels.index("root")

        self.lemma_embedding = r.embedding(len(lemmas), lemma_dim)
        char_embedding = r.embedding(len(chars), char_dim)
        self.char_vectors = [char_embedding.row(i) for i in range(len(chars))]
        self.convolutions = [r.linear(filters, k * char_dim) for k in self.kernel_sizes]
        self.upos_embedding = r.embedding(len(upos), upos_dim)
        self.xpos_embedding = r.embedding(len(xpos), xpos_dim)
        self.feat_embedding = r.embedding(len(feats), feat_dim)
        self.feat_dim = feat_dim
        self.char_out = len(self.kernel_sizes) * filters

        raw_dim = lemma_dim + self.char_out + upos_dim + xpos_dim + feat_dim
        self.projection = r.linear(proj_dim, raw_dim)
        self.gamma = r.floats(proj_dim)
        self.beta = r.floats(proj_dim)
        self.layers: list[tuple[Gru, Gru]] = []
        for layer in range(layers):
            in_dim = proj_dim if layer == 0 else 2 * self.hidden
            forward, backward = (
                Gru(
                    r.linear(3 * self.hidden, in_dim),
                    r.linear(3 * self.hidden, self.hidden),
                )
                for _ in range(2)
            )
            self.layers.append((forward, backward))
        enc_dim = 2 * self.hidden
        self.arc_dep = r.linear(arc_dim, enc_dim)
        self.arc_head = r.linear(arc_dim, enc_dim)
        self.arc_biaffine = transpose(r.matrix(arc_dim + 1, arc_dim + 1))
        self.rel_dep = r.linear(rel_dim, enc_dim)
        self.rel_head = r.linear(rel_dim, enc_dim)
        self.rel_biaffine = [r.matrix(rel_dim + 1, rel_dim + 1) for _ in self.labels]

    def char_features(self, form: str) -> list[float]:
        """The character CNN's features of a word: the maximum of each filter over
        the windows of its letters."""
        ids = [CHAR_BOS_ID]
        ids += [self.char_ids.get(c, CHAR_UNK_ID) for c in form[:MAX_WORD_CHARS]]
        ids.append(CHAR_EOS_ID)
        length = len(ids)
        ids += [CHAR_PAD_ID] * (max(self.kernel_sizes) - length)
        vectors = [self.char_vectors[i] for i in ids]
        features = []
        for k, convolution in zip(self.kernel_sizes, self.convolutions, strict=True):
            best = [-math.inf] * len(convolution.bias)
            for start in range(max(length, k) - k + 1):
                window = [v for vector in vectors[start : start + k] for v in vector]
                best = [
                    max(b, v) for b, v in zip(best, convolution(window), strict=True)
                ]
            features += [max(b, 0.0) for b in best]
        return features

    def word_input(self, form: str, lemma: str, upos: str, xpos: str, feats: str):
        lemma_id = self.lemma_ids.get(_lower(lemma), UNK_ID)
        feat_ids = [
            self.feat_ids[f]
            for f in feats.split("|")
            if feats != "_" and f in self.feat_ids
        ]
        feat_vector = [0.0] * self.feat_dim
        for feat_id in feat_ids:
            feat_vector = list(
                map(
                    sum, zip(feat_vector, self.feat_embedding.row(feat_id), strict=True)
                )
            )
        if len(feat_ids) > 1:
            scale = 1.0 / len(feat_ids)
            feat_vector = [v * scale for v in feat_vector]
        return [
            *self.lemma_embedding.row(lemma_id),
            *(self.char_features(form) if form else [0.0] * self.char_out),
            *self.upos_embedding.row(self.upos_ids.get(upos, UNK_ID)),
            *self.xpos_embedding.row(self.xpos_ids.get(xpos, UNK_ID)),
            *feat_vector,
        ]

    def root_input(self) -> list[float]:
        return [
            *self.lemma_embedding.row(ROOT_ID),
            *[0.0] * self.char_out,
            *self.upos_embedding.row(ROOT_ID),
            *self.xpos_embedding.row(ROOT_ID),
            *[0.0] * self.feat_dim,
        ]

    def project(self, raw: list[float]) -> list[float]:
        """The input projection, layer normalization and ReLU."""
        x = self.projection(raw)
        mean = sum(x) / len(x)
        variance = sum((v - mean) ** 2 for v in x) / len(x)
        scale = 1.0 / math.sqrt(variance + LAYER_NORM_EPS)
        return [
            max((v - mean) * scale * g + b, 0.0)
            for v, g, b in zip(x, self.gamma, self.beta, strict=True)
        ]

    def parse(
        self, words: Sequence[tuple[str, str, str, str, str]]
    ) -> list[tuple[int, str]]:
        """
        The head and relation of each word.

        Args:
            words: The form, lemma, UPOS, XPOS and features of each UD word.

        Returns:
            The id of each word's head, 0 for the root, and its relation.
        """
        if not words:
            return []
        states = [self.project(self.root_input())]
        states += [self.project(self.word_input(*word)) for word in words]
        for forward, backward in self.layers:
            ahead = forward.run(states, self.hidden)
            behind = backward.run(states[::-1], self.hidden)[::-1]
            states = [f + b for f, b in zip(ahead, behind, strict=True)]

        arc_heads = [[*leaky_relu(self.arc_head(s)), 1.0] for s in states]
        scores = [[0.0] * len(states)]
        for dep, state in enumerate(states[1:], 1):
            arc_dep = [*leaky_relu(self.arc_dep(state)), 1.0]
            projected = [dot(arc_dep, column) for column in self.arc_biaffine]
            row = [dot(projected, head) for head in arc_heads]
            row[dep] = -1e9
            scores.append(row)
        heads = decode_single_root(scores)

        rel_deps = [[*leaky_relu(self.rel_dep(s)), 1.0] for s in states]
        rel_heads = [[*leaky_relu(self.rel_head(s)), 1.0] for s in states]
        result = []
        for dep in range(1, len(states)):
            head = heads[dep]
            if head == 0:
                result.append((0, "root"))
                continue
            u, v = rel_deps[dep], rel_heads[head]
            best, best_score = 0, -math.inf
            for label, matrix in enumerate(self.rel_biaffine):
                if label == self.root_label:
                    continue
                score = dot(u, [dot(row, v) for row in matrix])
                if score > best_score:
                    best, best_score = label, score
            result.append((head, self.labels[best]))
        return result


def vocabulary(words: list[str]) -> dict[str, int]:
    ids: dict[str, int] = {}
    for i, word in enumerate(words):
        ids.setdefault(word, i)
    return ids


def decode_single_root(scores: list[list[float]]) -> list[int]:
    """
    The heads of the best tree with a single word under the root, from the score of
    each arc: `scores[dep][head]`. Node 0 is the root, and `heads[0]` is -1.
    """
    size = len(scores)
    if size <= 1:
        return [-1]
    if size == 2:
        return [-1, 0]
    heads = decode_arborescence(scores)
    if heads[1:].count(0) == 1:
        return heads
    # Try each word as the root's only child, and keep the best tree.
    best_total = -math.inf
    best_heads = heads
    for root in range(1, size):
        constrained = [list(row) for row in scores]
        for dep in range(1, size):
            if dep == root:
                constrained[dep] = [-1e18] * size
                constrained[dep][0] = scores[dep][0]
            else:
                constrained[dep][0] = -1e18
        candidate = decode_arborescence(constrained)
        total = sum(constrained[dep][candidate[dep]] for dep in range(1, size))
        if root == 1 or total > best_total:
            best_total = total
            best_heads = candidate
    return best_heads


def decode_arborescence(scores: list[list[float]]) -> list[int]:
    """The heads of the maximum spanning arborescence rooted at node 0, with the
    Chu-Liu/Edmonds algorithm."""
    n = len(scores)
    best_head = [-1]
    for dep in range(1, n):
        row = scores[dep]
        argmax, best = 0, -math.inf
        for head in range(n):
            if head != dep and row[head] > best:
                best, argmax = row[head], head
        best_head.append(argmax)

    cycle = find_cycle(best_head)
    if cycle is None:
        return best_head

    # Contract the cycle into one node, numbered after the others.
    component = [0] * n
    original = [0]
    for v in range(1, n):
        if v not in cycle:
            component[v] = len(original)
            original.append(v)
    cycle_id = len(original)
    for v in cycle:
        component[v] = cycle_id
    m = cycle_id + 1
    c_scores = [[-math.inf] * m for _ in range(m)]
    best_dep = [[-1] * m for _ in range(m)]
    best_from = [[-1] * m for _ in range(m)]
    for dep in range(1, n):
        cd = component[dep]
        for head in range(n):
            ch = component[head]
            if head == dep or ch == cd:
                continue
            w = scores[dep][head]
            inside = scores[dep][best_head[dep]]
            if dep in cycle and math.isfinite(w) and math.isfinite(inside):
                # The arc replaces the dependent's arc inside the cycle.
                w -= inside
            if w > c_scores[cd][ch] or best_from[cd][ch] == -1:
                c_scores[cd][ch] = w
                best_from[cd][ch] = head
                best_dep[cd][ch] = dep

    c_heads = decode_arborescence(c_scores)
    result = [-1] * n
    for c_node in range(1, cycle_id):
        result[original[c_node]] = best_from[c_node][c_heads[c_node]]
    entered = best_dep[cycle_id][c_heads[cycle_id]]
    for v in cycle:
        result[v] = (
            best_from[cycle_id][c_heads[cycle_id]] if v == entered else best_head[v]
        )
    return result


def find_cycle(heads: list[int]) -> set[int] | None:
    """The nodes of the first cycle of the heads, as Zemberek finds it, or `None`."""
    visited = [0] * len(heads)
    visited[0] = -1
    for start in range(1, len(heads)):
        if visited[start] != 0:
            continue
        node = start
        while node != 0 and visited[node] == 0:
            visited[node] = start
            node = heads[node]
        if node != 0 and visited[node] == start:
            cycle = {node}
            other = heads[node]
            while other != node:
                cycle.add(other)
                other = heads[other]
            return cycle
        node = start
        while node != 0 and visited[node] == start:
            visited[node] = -1
            node = heads[node]
    return None
