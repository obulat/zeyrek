"""zeyrek's analyzer in Rust.

`Tokenizer` splits text into tokens and sentences, and `WordAnalyzer` analyzes any
word or token. `Analyzer` and `Weights` are the graph search and the disambiguator
that zeyrek uses when zeyrek-core is installed.
"""

from typing import TypeAlias

Path: TypeAlias = tuple[int, list[tuple[int, str]]]
"""The row of the path's stem in the stem columns of the lexicon cache, and each
state it reaches, starting with the root, as its index in `Analyzer.state_names`,
with the letters it adds."""

class Analyzer:
    """An analyzer of a lexicon cache and graph files."""

    def __init__(
        self,
        lexicon_cache: bytes,
        graph_files: list[tuple[str, str]],
        ignore_diacritics: bool = False,
    ) -> None:
        """Loads a lexicon cache from its bytes, and graph files as pairs of a name,
        which errors mention, and the text. Raises `ValueError` if they can't be
        read."""

    def state_names(self) -> list[str]:
        """The name of each state of the graph, by its index."""

    def paths(self, word: str) -> list[Path]:
        """Every path through the graph that a normalized, lowercase word takes, in
        the order `RuleBasedAnalyzer.search` finds them."""

    def analyze(
        self, word: str
    ) -> list[tuple[int, str, str, list[int], list[str], list[int], Word]]:
        """The analyses that `RuleBasedAnalyzer.analyze` returns: of the paths that
        differ only in their dictionary item, the one whose item has the lowest
        index. Each is the parts of its `SingleAnalysis`, as `analysis_of` makes
        them: the row of its item in the lexicon cache, its stem and the rest of the
        word, the index in `state_names` of the state that adds each morpheme with
        the letters it adds, and the index where each inflectional group starts.
        Then the `Word` of its disambiguation features."""

class Word:
    """The parts of an analysis that the disambiguation features are made of, and the
    parts that the rules before and after the search check. The rules check the
    dictionary item's id, whether it's a proper noun, the part of speech of the last
    inflectional group, and the id of each morpheme, without `Nom` and `Pnon`.
    Python: `_Word` in `zeyrek.disambiguation`."""

    def __init__(
        self,
        lemma: str,
        groups: list[str],
        lemma_and_groups: str,
        is_verb: bool,
        ends_sentence: bool,
        upper_proper: bool,
        lower_proper: bool,
        item: str = "",
        proper_noun: bool = False,
        pos: str = "",
        morphemes: list[str] = ...,
    ) -> None: ...
    @property
    def lemma(self) -> str: ...
    @property
    def groups(self) -> list[str]: ...
    @property
    def lemma_and_groups(self) -> str: ...
    @property
    def is_verb(self) -> bool: ...
    @property
    def ends_sentence(self) -> bool: ...
    @property
    def upper_proper(self) -> bool: ...
    @property
    def lower_proper(self) -> bool: ...
    @property
    def item(self) -> str: ...
    @property
    def proper_noun(self) -> bool: ...
    @property
    def pos(self) -> str: ...
    @property
    def morphemes(self) -> list[str]: ...

class Weights:
    """The feature weights of Zemberek's disambiguation model."""

    def __init__(self, model: bytes) -> None:
        """Reads a model file, as its bytes. Raises `ValueError` if it can't be
        read."""

    def __len__(self) -> int:
        """How many features the model has."""

    def get(self, feature: str) -> float:
        """The weight of a feature, or 0 if the model doesn't have it."""

    def best_path(self, sentence: list[list[Word]]) -> list[int]:
        """The index of the best candidate of each word, as
        `Disambiguator._search` chooses them. Raises `ValueError` if a word has no
        candidates."""

    def best_analyses(
        self, tokens: list[str], analyses: list[list[Word]]
    ) -> list[int | None]:
        """The index of the chosen analysis of each word, or `None` for a word
        without analyses. Before the search, a lowercase word loses its proper-noun
        analyses if it has others and the sentence has capital letters. After it,
        the agreement rules can correct a choice with a second search. Raises
        `ValueError` if `tokens` and `analyses` differ in length. Python:
        `Disambiguator.best_analyses`."""

class Tokenizer:
    """Splits a text into tokens and sentences. Python: `zeyrek.tokenization`."""

    def __init__(self, abbreviations: str, model: bytes) -> None:
        """Reads the abbreviations, as the text of zeyrek's `abbreviations.txt`, and
        Zemberek's sentence boundary model, as its bytes. Raises `ValueError` if the
        model can't be read."""

    def tokenize(
        self, text: str, keep_spaces: bool = False
    ) -> list[tuple[str, str, int, int]]:
        """The tokens of `text`, each as its text, the name of its `TokenType`, and
        where it starts and ends, in characters. With `keep_spaces`, the spaces and
        line breaks are tokens too. Python: `zeyrek.tokenization.tokenize`."""

    def sentence_spans(self, text: str) -> list[tuple[int, int]]:
        """Where each sentence of `text` starts and ends, in characters. Python:
        `zeyrek.tokenization.sentence_spans`."""

WordParts: TypeAlias = tuple[
    str, str, str, str, str, str, int, str, str, list[tuple[str, str]], list[int], str
]

class WordAnalyzer:
    """Analyzes any word or token. It normalizes the word, reads a suffix after an
    apostrophe, and analyzes tokens the lexicon doesn't have, such as proper nouns,
    numbers and URLs. Python: `MorphAnalyzer._analyze`."""

    def __init__(
        self,
        lexicon_cache: bytes,
        graph_files: list[tuple[str, str]],
        abbreviations: str,
        boundary_model: bytes,
        ordinals: str,
        ignore_diacritics: bool = False,
    ) -> None: ...
    def analyze(self, word: str) -> list[WordParts]:
        """The analyses of a word. Each is the id, lemma, root, primary and
        secondary part of speech, pronunciation and index of its dictionary item,
        then the stem, the suffix, each morpheme id with its letters, the index of
        the morpheme each inflectional group starts with, and the part of speech of
        the last group. Raises `ValueError` for a number too large to read. Python:
        `MorphAnalyzer._parse`."""
