"""
Dependency parsing: the syntactic head of each word of a Turkish sentence, and its
relation to it, in Universal Dependencies v2, as Zemberek's dependency parser finds
them.

>>> import zeyrek
>>> parser = zeyrek.DependencyParser()
>>> tree = parser.parse("Kitapları masaya koydum.")
>>> for node in tree:
...     print(node.id, node.form, node.head, node.deprel)
1 Kitapları 3 obj
2 masaya 3 obl
3 koydum 0 root
4 . 3 punct
"""

import functools
import os
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

from zeyrek import tokenization, ud, unknown_tokens
from zeyrek.biaffine import BiaffineModel, Confidence
from zeyrek.extras import extra_files
from zeyrek.morphology import MorphAnalyzer
from zeyrek.spelling import _lower

try:
    import zeyrek_rs
except ImportError:
    zeyrek_rs = None

MODEL_FILE = "dep_boun_medium_int8.bin.gz"


def default_model() -> Path:
    """
    The path of Zemberek's model, which `pip install "zeyrek[dependency]"` installs
    in the `zeyrek_dependency_model` package.

    Raises:
        ImportError: If the package isn't installed.
    """
    files = extra_files(
        "zeyrek_dependency_model",
        "dependency",
        "pass the path of a model file as DependencyParser(model=...)",
    )
    return Path(str(files / MODEL_FILE))


class DependencyNode(NamedTuple):
    """
    A word of a dependency tree, with the columns of CoNLL-U.

    Attributes:
        id: The word's number in the sentence, from 1.
        form: The word as it is written. A word with a copula or "-ki" at its end
            is two words: "İstanbul'daydı" is "İstanbul'da" and "ydı".
        lemma: The word's lemma, such as "kitap" or "koy".
        upos: Its universal part of speech, such as `NOUN` or `VERB`.
        xpos: Its part of speech in UD_Turkish-BOUN, such as `Ptcp`, or `_`.
        feats: Its UD features, such as `Case=Dat|Number=Sing|Person=3`, or `_`.
        head: The id of the word's head, 0 for the root of the sentence, or -1
            if it has none, as `read_conllu` reads a HEAD of `_`.
        deprel: The word's UD relation to its head, such as `obj` or `root`.
        misc: Other information, such as `SpaceAfter=No`, or `_`.
    """

    id: int
    form: str
    lemma: str
    upos: str
    xpos: str
    feats: str
    head: int
    deprel: str
    misc: str = "_"

    def to_conllu(self) -> str:
        """The word as a line of CoNLL-U, without a line break."""
        return "\t".join(
            (
                str(self.id),
                self.form,
                self.lemma,
                self.upos,
                self.xpos,
                self.feats,
                str(self.head) if self.head >= 0 else "_",
                self.deprel,
                "_",
                self.misc,
            )
        )


class MultiwordToken(NamedTuple):
    """
    A word of the text that is two or more words of the tree, such as
    "İstanbul'daydı".

    Attributes:
        start: The id of its first word in the tree.
        end: The id of its last word in the tree.
        form: The word as it is written.
        misc: Other information, such as `SpaceAfter=No`, or `_`.
    """

    start: int
    end: int
    form: str
    misc: str = "_"

    def to_conllu(self) -> str:
        """The token as a line of CoNLL-U, without a line break."""
        columns = [f"{self.start}-{self.end}", self.form, *"_" * 7, self.misc]
        return "\t".join(columns)


class DependencyTree:
    """
    The dependency tree of a sentence: its words, each with its head and relation.
    Iterating over it gives its words in order, each a `DependencyNode`.

    Attributes:
        text: The sentence.
        nodes: The words of the sentence.
        multiword_tokens: The words of the text that are two or more words of the tree.
    """

    def __init__(
        self,
        text: str,
        nodes: list[DependencyNode],
        multiword_tokens: list[MultiwordToken] | None = None,
    ):
        self.text = text
        self.nodes = nodes
        self.multiword_tokens = multiword_tokens or []

    def __iter__(self) -> Iterator[DependencyNode]:
        return iter(self.nodes)

    def __len__(self) -> int:
        return len(self.nodes)

    def __getitem__(self, id_: int) -> DependencyNode:
        """The word with this id, from 1."""
        if not 1 <= id_ <= len(self.nodes):
            raise IndexError(f"No word with id {id_} in a tree of {len(self.nodes)}")
        return self.nodes[id_ - 1]

    def __repr__(self) -> str:
        return f"DependencyTree({self.text!r})"

    @property
    def root(self) -> DependencyNode | None:
        """The root of the sentence, or `None` if it has no words."""
        return next((node for node in self.nodes if node.head == 0), None)

    def children(self, id_: int) -> list[DependencyNode]:
        """The words whose head is the word with this id, in order. Id 0 gives the
        root."""
        return [node for node in self.nodes if node.head == id_]

    def to_conllu(self) -> str:
        """
        The tree in CoNLL-U, the format of Universal Dependencies treebanks, as
        Zemberek writes it: a `# text =` line if the tree has text, then a line for
        each word, with a multiword token's line before its first word, each ending
        with a line break.

        >>> print(parser.parse("Evdeydi.").to_conllu())  # doctest: +NORMALIZE_WHITESPACE
        # text = Evdeydi.
        1-2	Evdeydi	_	_	_	_	_	_	_	SpaceAfter=No
        1	Evde	ev	NOUN	_	Case=Loc|Number=Sing|Person=3	0	root	_	_
        2	ydi	i	AUX	Zero	Aspect=Perf|Evident=Fh|Number=Sing|Person=3|Tense=Past	1	cop	_	_
        3	.	.	PUNCT	Stop	_	1	punct	_	_
        <BLANKLINE>
        """
        lines = [f"# text = {self.text}"] if self.text else []
        starts = {token.start: token for token in self.multiword_tokens}
        for node in self.nodes:
            if node.id in starts:
                lines.append(starts[node.id].to_conllu())
            lines.append(node.to_conllu())
        return "".join(f"{line}\n" for line in lines)


class ParseDiagnostics(NamedTuple):
    """
    The dependency tree of a sentence, with how sure the parser is of it.

    Attributes:
        tree: The tree of the sentence.
        confidences: A `Confidence` for each word of the tree, in order.
    """

    tree: DependencyTree
    confidences: list[Confidence]

    @property
    def mean_probability(self) -> float:
        """The mean `probability` of the words, or 1 for an empty sentence."""
        if not self.confidences:
            return 1.0
        return sum(c.probability for c in self.confidences) / len(self.confidences)

    def uncertain_words(self, margin: float) -> list[DependencyNode]:
        """The words, without punctuation, whose head or relation won by less than
        `margin`."""
        return [
            node
            for node, confidence in zip(self.tree, self.confidences, strict=True)
            if node.upos != "PUNCT" and confidence.is_uncertain(margin)
        ]


_QUOTES_AND_DASHES = str.maketrans(
    dict.fromkeys("“”»«″\u0093\u0094", '"') | dict.fromkeys("\u0096\u0097–", "-")
)


def _normalize_quotes(text: str) -> str:
    """The text with straight quotes and apostrophes, and hyphens for dashes, as
    Zemberek's `TurkishMorphology.analyzeSentence` reads a sentence. The forms of
    the tree, and so the letters the network reads, are those of this text."""
    text = text.replace("''", '"').translate(_QUOTES_AND_DASHES)
    return unknown_tokens.normalize_apostrophes(text)


def _compose(text: str) -> str:
    """The text with each letter and its marks as one character where Unicode has
    one, and without the dot that lowercasing "İ" can leave after "i"."""
    return unicodedata.normalize("NFC", text).replace("i\u0307", "i")


def _network_word(
    form: str, lemma: str, upos: str, xpos: str, feats: str
) -> tuple[str, str, str, str, str]:
    """A UD word as the network reads it, with the composed letters and the XPOS it
    was trained on."""
    # Zemberek 0.22.0 gives the network its new tags ("Stop", "Det", "Conj"...), but
    # the model was trained before them, and reads them as unknown, or "?" as "mi".
    if upos == "PUNCT":
        xpos = "Punc"
    elif xpos in ("Det", "Indef", "Conj"):
        xpos = "_"
    return _compose(form), _compose(_lower(_compose(lemma))), upos, xpos, feats


@functools.cache
def _load_model(path: Path, rust: bool) -> "BiaffineModel | zeyrek_rs.DependencyModel":
    return zeyrek_rs.DependencyModel(path) if rust else BiaffineModel(path)


def read_conllu(text: str) -> list[DependencyTree]:
    """
    The sentences of a CoNLL-U text. Comments other than `# text =` and the empty
    nodes of enhanced dependencies, such as "5.1", are left out.

    Args:
        text: Sentences in CoNLL-U, separated by empty lines.

    Returns:
        A tree for each sentence. A word without a head has the head -1.
    """
    trees = []
    sentence = ""
    nodes: list[DependencyNode] = []
    tokens: list[MultiwordToken] = []
    for line in [*text.splitlines(), ""]:
        if not line.strip():
            if nodes:
                trees.append(DependencyTree(sentence, nodes, tokens))
            sentence, nodes, tokens = "", [], []
            continue
        if line.startswith("#"):
            if line.startswith("# text ="):
                sentence = line.removeprefix("# text =").strip()
            continue
        columns = line.split("\t")
        if len(columns) != 10:
            raise ValueError(f"A CoNLL-U line has 10 columns: {line!r}")
        id_, form, lemma, upos, xpos, feats, head, deprel, _, misc = columns
        if "." in id_:
            continue
        if "-" in id_:
            start, end = id_.split("-")
            tokens.append(MultiwordToken(int(start), int(end), form, misc))
            continue
        head_id = -1 if head == "_" else int(head)
        nodes.append(
            DependencyNode(
                int(id_), form, lemma, upos, xpos, feats, head_id, deprel, misc
            )
        )
    return trees


def _tree(
    sentence: str,
    words: list[ud.Word],
    tokens: list[tuple[int, int, str, str]],
    heads: list[tuple[int, str]],
) -> DependencyTree:
    nodes = [
        DependencyNode(i, *word[:5], head, deprel, word.misc)
        for i, (word, (head, deprel)) in enumerate(zip(words, heads, strict=True), 1)
    ]
    return DependencyTree(sentence, nodes, [MultiwordToken(*t) for t in tokens])


class DependencyParser:
    """
    Finds the dependency tree of a sentence, with the model of Zemberek's
    `TurkishDependencyParser`, trained on the UD_Turkish-BOUN treebank.

    The parser splits the sentence into words with `zeyrek.tokenization`, and
    chooses the analysis of each word with `MorphAnalyzer`. Each word becomes one
    or two UD words, with their lemma, part of speech and features, as Zemberek's
    `ConlluFormatter` makes them. A neural network then finds the head of each
    word, and its relation to it.

    The network runs in Rust if the analyzer does when the parser is made, and in
    Python otherwise. Parsers with the same model file and backend share one copy
    of the model, read when the first of them is made.

    Args:
        analyzer: The analyzer that chooses the analysis of each word. Defaults
            to a new `MorphAnalyzer()`.
        model: The path of a model file in Zemberek's format. Defaults to the
            model of Zemberek 0.22.0, which `pip install "zeyrek[dependency]"`
            installs.

    Raises:
        ImportError: If `model` isn't given and the model isn't installed.
    """

    def __init__(
        self,
        analyzer: MorphAnalyzer | None = None,
        model: "str | os.PathLike[str] | None" = None,
    ):
        self.analyzer = analyzer if analyzer is not None else MorphAnalyzer()
        self._path = Path(model) if model is not None else default_model()
        self._model = _load_model(self._path, self.analyzer.uses_rust)

    def __getstate__(self) -> dict:
        """What a pickle or a copy of the parser keeps: its analyzer and the path of
        its model, which the copy reads again."""
        return {name: value for name, value in vars(self).items() if name != "_model"}

    def __setstate__(self, state: dict):
        vars(self).update(state)
        self._model = _load_model(self._path, self.analyzer.uses_rust)

    @property
    def uses_rust(self) -> bool:
        """Whether the network runs in Rust, with zeyrek-rs."""
        return not isinstance(self._model, BiaffineModel)

    def _analyses(self, words: list[str]) -> list[ud.Analysis | None]:
        """The best analysis of each word of a sentence, from either analyzer."""
        rust = self.analyzer._rust
        if rust is not None:
            return [
                None
                if parts is None
                else ud.Analysis.of(*parts[1:5], parts[9], parts[10])
                for parts in rust._best_word_parts(words)
            ]
        return [
            None
            if analysis is None
            else ud.Analysis.of(
                analysis.dict_item.lemma,
                analysis.dict_item.root,
                analysis.dict_item.primary_pos.value,
                analysis.dict_item.secondary_pos.value,
                [(morpheme.id_, letters) for morpheme, letters in analysis.morphemes],
                list(analysis.group_boundaries),
            )
            for analysis in self.analyzer._best_analyses(words)
        ]

    def parse(self, sentence: str) -> DependencyTree:
        """
        The dependency tree of a sentence. The text is parsed as one sentence; split
        longer texts with `zeyrek.tokenization.sentences` first.

        >>> tree = parser.parse("Evdeki çocuklar İstanbul'daydı.")
        >>> [(node.form, node.deprel) for node in tree.children(tree.root.id)]
        [('çocuklar', 'nsubj'), ('ydı', 'cop'), ('.', 'punct')]

        Args:
            sentence: The sentence to parse.

        Returns:
            The tree of the sentence. An empty sentence has no words.
        """
        words, tokens = self._project(sentence)
        heads = self._model.parse([_network_word(*word[:5]) for word in words])
        return _tree(sentence, words, tokens, heads)

    def parse_with_diagnostics(self, sentence: str) -> ParseDiagnostics:
        """
        The dependency tree of a sentence, with how sure the parser is of the head and
        relation of each word, and the next best ones. Java: `parseWithDiagnostics`.

        >>> diagnostics = parser.parse_with_diagnostics("Kitapları masaya koydum.")
        >>> round(diagnostics.mean_probability, 2)
        0.97
        >>> [node.form for node in diagnostics.uncertain_words(margin=1.0)]
        []

        Args:
            sentence: The sentence to parse, as for `parse`.

        Returns:
            The tree and a `Confidence` for each of its words.
        """
        words, tokens = self._project(sentence)
        confidences = [
            Confidence(*confidence)
            for confidence in self._model.confidences(
                [_network_word(*word[:5]) for word in words]
            )
        ]
        heads = [(confidence.head, confidence.deprel) for confidence in confidences]
        return ParseDiagnostics(_tree(sentence, words, tokens, heads), confidences)

    def _project(
        self, sentence: str
    ) -> tuple[list[ud.Word], list[tuple[int, int, str, str]]]:
        """The UD words of a sentence and its multiword tokens."""
        forms = [t.text for t in tokenization.tokenize(_normalize_quotes(sentence))]
        # Zemberek looks for the words in the sentence as it was written, so a quote
        # it normalized isn't found, and neither it nor the word before it gets
        # SpaceAfter=No.
        return ud.project_sentence(sentence, forms, self._analyses(forms))

    def parse_conllu(self, text: str) -> list[DependencyTree]:
        """
        Parses sentences already split into UD words, such as Zemberek's or a
        treebank's, in CoNLL-U. Each word's FORM, LEMMA, UPOS, XPOS and FEATS are
        read, and its HEAD and DEPREL are replaced.

        >>> conllu = "1\\tEve\\tev\\tNOUN\\t_\\tCase=Dat\\t_\\t_\\t_\\t_\\n2\\tgittim\\tgit\\tVERB\\t_\\t_\\t_\\t_\\t_\\t_\\n"
        >>> [(node.form, node.head, node.deprel) for node in parser.parse_conllu(conllu)[0]]
        [('Eve', 2, 'obl'), ('gittim', 0, 'root')]

        Args:
            text: Sentences in CoNLL-U, separated by empty lines.

        Returns:
            The tree of each sentence.
        """
        trees = read_conllu(text)
        for tree in trees:
            heads = self._model.parse([_network_word(*node[1:6]) for node in tree])
            tree.nodes = [
                node._replace(head=head, deprel=deprel)
                for node, (head, deprel) in zip(tree.nodes, heads, strict=True)
            ]
        return trees
