"""`DependencyParser` gives the trees of Zemberek 0.22.0's dependency parser, with the
network in Python and, when zeyrek-rs is installed, in Rust.

`tests/data/dependency-zemberek.conllu` has Zemberek's trees for its sentences. Each
backend must give the same CoNLL-U from the sentence, and the same heads and
relations from Zemberek's own UD words, which tests the network apart from the
analysis it reads. For seven of them, the relations a word can have decide its head.

`tests/data/dependency-diagnostics-zemberek.tsv` has the fields of the diagnostics
Zemberek's `parseWithDiagnostics` gives each word of these sentences. Its head margin
and other head are not compared: zeyrek takes them from the scores that choose the head.
"""

import gzip
import math
import pickle
import random
import struct
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest

import zeyrek
from tests.pyodide import needs_processes
from zeyrek.biaffine import FP32, MAGIC, Confidence
from zeyrek.dependency import DependencyTree, default_model, read_conllu

try:
    import zeyrek_rs
except ImportError:
    zeyrek_rs = None

ZEMBEREK_OUTPUT = Path(__file__).parent / "data" / "dependency-zemberek.conllu"
ZEMBEREK_TREES = read_conllu(ZEMBEREK_OUTPUT.read_text(encoding="utf-8"))
ZEMBEREK_DIAGNOSTICS = ZEMBEREK_OUTPUT.with_name("dependency-diagnostics-zemberek.tsv")


def expected_tree(tree: DependencyTree) -> DependencyTree:
    """Zemberek's tree, but for a head that its new XPOS tags change: its "Ben" depends
    on the auxiliary "değilim" instead of the root, "kanısında"."""
    if not tree.text.startswith("Ben bu adi katillerin"):
        return tree
    assert (tree[1].form, tree[1].head, tree.root.id) == ("Ben", 12, 11)
    nodes = [tree[1]._replace(head=11), *list(tree)[1:]]
    return DependencyTree(tree.text, nodes, tree.multiword_tokens)


needs_rust = pytest.mark.skipif(zeyrek_rs is None, reason="zeyrek-rs isn't installed")


@pytest.fixture(
    scope="module",
    params=[True, pytest.param(False, marks=needs_rust)],
    ids=["python", "rust"],
)
def parser(request, monkeypatch_module):
    if not request.param:
        monkeypatch_module.delenv("ZEYREK_PURE_PYTHON", raising=False)
    parser = zeyrek.DependencyParser(zeyrek.MorphAnalyzer(pure_python=request.param))
    assert parser.uses_rust is not request.param
    return parser


@pytest.fixture(scope="module")
def monkeypatch_module():
    with pytest.MonkeyPatch.context() as patch:
        yield patch


@pytest.mark.parametrize("zemberek", ZEMBEREK_TREES, ids=lambda tree: tree.text)
def test_parse_gives_zemberek_tree(parser, zemberek):
    expected = expected_tree(zemberek).to_conllu()
    if zemberek.text == "Öğrencilerin bu kitabı okumaları gerekiyor.":
        # Zemberek 0.22.0, with an older disambiguation model, reads "okumaları" as
        # "their reading"; zeyrek reads it as "his readings".
        theirs, his = "Number=Sing|Number[psor]=Plur", "Number=Plur|Number[psor]=Sing"
        assert expected.count(theirs) == 1
        expected = expected.replace(theirs, his)
    # "dahil" and "dâhil" are both nouns in the dictionary, with the same score.
    expected = expected.replace("dâhil", "dahil")
    assert parser.parse(zemberek.text).to_conllu() == expected


@pytest.mark.parametrize(
    ("word", "parts"),
    [
        ("Ali'ydi", ["Ali", "ydi"]),
        ("Ankara’daydı", ["Ankara'da", "ydı"]),
        ("evdeki", ["evde", "ki"]),
    ],
)
def test_the_host_of_a_split_word_has_no_final_apostrophe(parser, word, parts):
    tree = parser.parse(word)
    assert [node.form for node in tree] == parts


def test_parse_conllu_gives_zemberek_heads_from_its_words(parser):
    words = [
        DependencyTree(tree.text, [node._replace(head=-1, deprel="_") for node in tree])
        for tree in ZEMBEREK_TREES
    ]
    trees = parser.parse_conllu("\n".join(tree.to_conllu() for tree in words))
    assert [[(node.head, node.deprel) for node in tree] for tree in trees] == [
        [(node.head, node.deprel) for node in expected_tree(tree)]
        for tree in ZEMBEREK_TREES
    ]


def test_tags_newer_than_the_model_dont_change_the_tree(parser):
    """With Zemberek's tags for "hiçbir" and ".", "şey" would be the subject."""
    sentence = "Bakın Deniz Feneri ile ilgili olarak hiçbir şey konuşmuyo."
    tree = parser.parse(sentence)
    assert [(node.form, node.xpos, node.deprel) for node in tree][6:] == [
        ("hiçbir", "Det", "det"),
        ("şey", "_", "obj"),
        ("konuşmuyo", "_", "root"),
        (".", "Stop", "punct"),
    ]
    (parsed,) = parser.parse_conllu(tree.to_conllu())
    assert parsed.to_conllu() == tree.to_conllu()


def test_confidences_are_those_of_zemberek(parser):
    """Zemberek writes null for a missing relation."""
    text = ZEMBEREK_DIAGNOSTICS.read_text(encoding="utf-8")
    for tree, lines in zip(ZEMBEREK_TREES, text.split("\n\n"), strict=True):
        confidences = parser._model.confidences([node[1:6] for node in tree])
        rows = [line.split("\t") for line in lines.splitlines()]
        for confidence, row in zip(confidences, rows, strict=True):
            mine = Confidence(*confidence)
            assert [
                str(mine.head),
                mine.deprel,
                mine.other_deprel or "null",
            ] == [row[1], row[2], row[10]]
            assert [
                mine.head_probability,
                mine.deprel_probability,
                mine.probability,
                mine.deprel_margin,
            ] == pytest.approx(
                [float(value) for value in (*row[3:6], row[7])], abs=1e-4
            )


@pytest.mark.parametrize(
    ("start", "form", "other_head", "margin"),
    [
        # By the head scores alone, as in Zemberek, these win by 1.19 and 1.41.
        ("QuasarXyz123", "demeyin", 0, 0.726),
        ("Yarın hava", "olur", 12, 0.485),
    ],
)
def test_a_head_that_barely_won_with_its_relation_is_uncertain(
    parser, start, form, other_head, margin
):
    (tree,) = [tree for tree in ZEMBEREK_TREES if tree.text.startswith(start)]
    confidences = parser._model.confidences([node[1:6] for node in tree])
    (confidence,) = [
        Confidence(*confidence)
        for node, confidence in zip(tree, confidences, strict=True)
        if node.form == form
    ]
    assert confidence.other_head == other_head
    assert confidence.head_margin == pytest.approx(margin, abs=1e-3)
    assert confidence.is_uncertain(1.0)


def test_diagnostics_have_the_tree_and_its_uncertain_words(parser):
    sentence = "Küçük sarı kuş yavaşça penceremin kenarına kondu."
    diagnostics = parser.parse_with_diagnostics(sentence)
    assert diagnostics.tree.to_conllu() == parser.parse(sentence).to_conllu()
    assert diagnostics.mean_probability == pytest.approx(0.948, abs=1e-3)
    assert [node.form for node in diagnostics.uncertain_words(1.0)] == ["sarı"]
    assert diagnostics.uncertain_words(0.1) == []
    yellow = diagnostics.confidences[1]
    assert (yellow.head, yellow.other_head, yellow.other_head_deprel) == (1, 3, "amod")


def test_diagnostics_of_one_word_and_of_none(parser):
    (confidence,) = parser.parse_with_diagnostics("Geldim").confidences
    assert confidence == Confidence(
        0, "root", 1.0, 1.0, math.inf, math.inf, None, None, None
    )
    empty = parser.parse_with_diagnostics("")
    assert (len(empty.tree), empty.confidences, empty.mean_probability) == (0, [], 1)


def test_letters_with_separate_marks_are_parsed_like_composed_ones(parser):
    tree = next(tree for tree in ZEMBEREK_TREES if tree.text.startswith("Küçük"))
    heads = [(node.head, node.deprel) for node in tree]
    (parsed,) = parser.parse_conllu(unicodedata.normalize("NFD", tree.to_conllu()))
    assert [(node.head, node.deprel) for node in parsed] == heads
    assert parsed[1].form == unicodedata.normalize("NFD", "Küçük")


@needs_rust
def test_rust_and_python_networks_agree_on_any_words():
    """Words the treebank never had: unknown lemmas and tags, long and empty forms,
    other scripts, and many features."""
    rng = random.Random(7)
    lemmas = ["ev", "git", "kitap", "Ankara", "QWERTY", "ﬁ", "", "İSTANBUL"]
    forms = ["evde", "x" * 50, "", "日本語", "İıI", "123,5", "...", "a'b"]
    upos = ["NOUN", "VERB", "PROPN", "PUNCT", "NOPE", ""]
    xpos = ["_", "Ptcp", "Zero", "?"]
    feats = ["_", "Case=Loc", "Case=Dat|Number=Plur|Person=3|Foo=Bar", "|"]
    sentences = [
        [
            (rng.choice(forms), rng.choice(lemmas), rng.choice(upos), rng.choice(xpos))
            + (rng.choice(feats),)
            for _ in range(rng.randint(1, 30))
        ]
        for _ in range(40)
    ]
    rust = zeyrek_rs.DependencyModel(default_model())
    python = zeyrek.DependencyParser(zeyrek.MorphAnalyzer(pure_python=True))._model
    for words in sentences:
        assert rust.parse(words) == python.parse(words), words
        for theirs, mine in zip(
            rust.confidences(words), python.confidences(words), strict=True
        ):
            assert theirs[:2] + theirs[6:] == mine[:2] + mine[6:], words
            assert theirs[2:6] == pytest.approx(mine[2:6], abs=1e-3), words


def test_conllu_is_read_and_written_back_as_it_was():
    text = ZEMBEREK_OUTPUT.read_text(encoding="utf-8")
    sentences = text.split("\n\n")[1:]
    assert [tree.to_conllu() for tree in ZEMBEREK_TREES] == [
        f"{sentence.strip()}\n" for sentence in sentences
    ]


@pytest.mark.parametrize("sentence", ["", "   "])
def test_an_empty_sentence_has_no_words(parser, sentence):
    tree = parser.parse(sentence)
    assert len(tree) == 0
    assert tree.root is None


def test_a_word_alone_is_the_root(parser):
    tree = parser.parse("Geldim")
    assert [(node.form, node.head, node.deprel) for node in tree] == [
        ("Geldim", 0, "root")
    ]
    assert tree.root == tree[1]


def test_a_tree_gives_its_words_by_id():
    tree = ZEMBEREK_TREES[0]
    assert [node.id for node in tree] == list(range(1, len(tree) + 1))
    assert tree[1].form == "Küçük"
    assert [node.form for node in tree.children(tree.root.id)] == [
        "kuş",
        "yavaşça",
        "kenarına",
        ".",
    ]
    for id_ in (0, len(tree) + 1):
        with pytest.raises(IndexError):
            tree[id_]


def test_a_word_without_a_head_is_written_without_one():
    tree = read_conllu("1\tGeldim\tgel\tVERB\t_\t_\t_\t_\t_\t_\n")[0]
    assert tree[1].head == -1
    assert tree.to_conllu() == "1\tGeldim\tgel\tVERB\t_\t_\t_\t_\t_\t_\n"


@pytest.mark.parametrize(
    "line", ["1\tGeldim\n", "1\tGeldim\tgel\tVERB\t_\t_\t_\t_\t_\t_\t_\n"]
)
def test_a_line_without_ten_columns_is_an_error(line):
    with pytest.raises(ValueError, match="10 columns"):
        read_conllu(line)


def test_empty_nodes_and_comments_are_left_out():
    text = (
        "# sent_id = 1\n# text = Geldim.\n"
        "1\tGeldim\tgel\tVERB\t_\t_\t0\troot\t_\tSpaceAfter=No\n"
        "1.1\tgel\tgel\tVERB\t_\t_\t_\t_\t_\t_\n"
        "2\t.\t.\tPUNCT\tPunc\t_\t1\tpunct\t_\t_\n"
    )
    [tree] = read_conllu(text)
    assert tree.text == "Geldim."
    assert [node.form for node in tree] == ["Geldim", "."]


MODEL = default_model().read_bytes()


@pytest.mark.parametrize("pure_python", [True, pytest.param(False, marks=needs_rust)])
@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"not a model",
        gzip.compress(b"ZDEP and more"),
        MODEL[:-9],
        gzip.compress(gzip.decompress(MODEL)[:-9]),
    ],
    ids=["empty", "text", "gzipped text", "gzip cut short", "model cut short"],
)
def test_a_file_that_isnt_a_model_is_an_error(tmp_path, pure_python, content):
    path = tmp_path / "model.bin.gz"
    path.write_bytes(content)
    analyzer = zeyrek.MorphAnalyzer(pure_python=pure_python)
    with pytest.raises(ValueError):
        zeyrek.DependencyParser(analyzer, model=path)


def weightless_model(kernel_size: int) -> bytes:
    """A model whose layers have no weights, except a projection to one value, and
    whose character CNN has one kernel of `kernel_size`."""

    def ints(*values):
        return struct.pack(f">{len(values)}i", *values)

    def strings(*words):
        return ints(len(words)) + b"".join(ints(len(w)) + w.encode() for w in words)

    def matrix(rows, cols):
        return bytes([FP32]) + ints(rows, cols) + bytes(4 * rows * cols)

    def floats(count):
        return ints(count) + bytes(4 * count)

    def linear(rows, cols):
        return matrix(rows, cols) + floats(rows)

    tags = strings("<pad>", "<root>", "<unk>")
    return b"".join(
        [
            ints(MAGIC, 1, 0, 0, 1, kernel_size, 0, 0, 0, 0, 1, 0, 0, 0, 0),
            tags,
            strings("<pad>", "<bos>", "<eos>", "<unk>"),
            tags,
            tags,
            tags,
            strings("root"),
            matrix(3, 0),
            matrix(4, 0),
            linear(0, 0),
            matrix(3, 0),
            matrix(3, 0),
            matrix(3, 0),
            linear(1, 0),
            floats(1),
            floats(1),
            linear(0, 0),
            linear(0, 0),
            matrix(1, 1),
            linear(0, 0),
            linear(0, 0),
            matrix(1, 1),
        ]
    )


@pytest.mark.parametrize("pure_python", [True, pytest.param(False, marks=needs_rust)])
@pytest.mark.parametrize("kernel_size", [1, 34])
def test_a_model_with_kernels_up_to_the_longest_word_parses(
    tmp_path, pure_python, kernel_size
):
    path = tmp_path / "model.bin"
    path.write_bytes(weightless_model(kernel_size))
    analyzer = zeyrek.MorphAnalyzer(pure_python=pure_python)
    parser = zeyrek.DependencyParser(analyzer, model=path)
    assert [node.deprel for node in parser.parse("Kitap")] == ["root"]


# A model without weights is a few hundred bytes whatever its kernel size, and each
# word was padded to its longest kernel: 2**31 - 1 took gigabytes a word.
@pytest.mark.parametrize("pure_python", [True, pytest.param(False, marks=needs_rust)])
@pytest.mark.parametrize("kernel_size", [0, 35, 2**31 - 1])
def test_a_kernel_size_outside_1_to_the_longest_word_is_an_error(
    tmp_path, pure_python, kernel_size
):
    path = tmp_path / "model.bin"
    path.write_bytes(weightless_model(kernel_size))
    analyzer = zeyrek.MorphAnalyzer(pure_python=pure_python)
    with pytest.raises(ValueError, match="kernel size"):
        zeyrek.DependencyParser(analyzer, model=path)


@pytest.mark.parametrize("pure_python", [True, pytest.param(False, marks=needs_rust)])
def test_without_the_model_package_only_a_model_path_works(
    monkeypatch, tmp_path, pure_python
):
    path = tmp_path / "model.bin.gz"
    path.write_bytes(MODEL)
    # None in sys.modules makes importing the package fail, as if it weren't installed.
    monkeypatch.setitem(sys.modules, "zeyrek_dependency_model", None)
    analyzer = zeyrek.MorphAnalyzer(pure_python=pure_python)
    with pytest.raises(ImportError, match=r"zeyrek\[dependency\]"):
        zeyrek.DependencyParser(analyzer)
    parser = zeyrek.DependencyParser(analyzer, model=path)
    assert [node.deprel for node in parser.parse("Geldim.")] == ["root", "punct"]


@needs_processes
def test_importing_zeyrek_and_analyzing_dont_load_the_parser():
    code = (
        "import sys, zeyrek\n"
        "zeyrek.MorphAnalyzer().analyze_sentences('Kitapları masaya koydum.')\n"
        "loaded = {'zeyrek.dependency', 'zeyrek.biaffine', 'zeyrek.ud', "
        "'zeyrek_dependency_model'} & set(sys.modules)\n"
        "assert not loaded, loaded\n"
        "assert zeyrek.DependencyParser.__module__ == 'zeyrek.dependency'\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_a_tree_repr_shows_its_sentence():
    assert repr(DependencyTree("Geldim.", [])) == "DependencyTree('Geldim.')"


def test_a_pickled_parser_parses_like_the_parser(parser):
    sentence = "Evdeki çocuklar İstanbul'daydı."

    unpickled = pickle.loads(pickle.dumps(parser))

    assert unpickled.uses_rust == parser.uses_rust
    assert unpickled.parse(sentence).to_conllu() == parser.parse(sentence).to_conllu()
