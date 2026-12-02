"""zeyrek's analyzer in Rust.

`MorphAnalyzer` analyzes, disambiguates and lemmatizes text. `Tokenizer`,
`WordAnalyzer`, `Formatter`, `deasciify` and `SpellChecker` do parts of that work on
their own. `Analyzer` and `Weights` are the graph search and the disambiguator that
zeyrek uses when zeyrek-core is installed.
"""

import os
from typing import NamedTuple, TypeAlias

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
    def formatted(self, word: str, formatter: Formatter) -> list[str]:
        """Each analysis of a word, as the formatter writes it."""

    def analyze(self, word: str) -> list[WordParts]:
        """The analyses of a word. Each is the id, lemma, root, primary and
        secondary part of speech, pronunciation and index of its dictionary item,
        then the stem, the suffix, each morpheme id with its letters, the index of
        the morpheme each inflectional group starts with, and the part of speech of
        the last group. Raises `ValueError` for a number too large to read. Python:
        `MorphAnalyzer._parse`."""

class Formatter:
    """Writes an analysis as a string, in a format of `zeyrek.formatters`."""

    def __init__(
        self,
        kind: str,
        add_surface: bool = True,
        use_root: bool = False,
        add_morphemes: bool = True,
        style: str = "leipzig",
    ) -> None:
        """The formatter of a class of `zeyrek.formatters`, named without
        `Formatter`: `Default`, `Morphemes`, `Oflazer`, `Sequence`, `StemEnding`,
        `UD` or `Readable`, with the arguments of that class. Raises `ValueError` for
        another name or style, or a `Sequence` without surfaces and morphemes."""

    @staticmethod
    def named(name: str) -> Formatter:
        """The formatter of this name in `MorphAnalyzer.formatters`, such as
        `default`, `UD` or `oflazer`. Raises `ValueError` for an unknown name."""

class Parse(NamedTuple):
    """One analysis of a word: the word, its lemma, its part of speech, its
    morphemes, and the analysis as the formatter writes it."""

    word: str
    lemma: str
    pos: str
    morphemes: list[str]
    formatted: str

class WordAnalysis(NamedTuple):
    """A word in a sentence, where it starts and ends, its most likely analysis, and
    all its analyses."""

    word: str
    start: int
    end: int
    best: Parse
    analyses: list[Parse]

class SentenceAnalysis(NamedTuple):
    """A sentence, where it starts and ends, and the analyses of its words."""

    text: str
    start: int
    end: int
    words: list[WordAnalysis]

class MorphAnalyzer:
    """A morphological analyzer of Turkish. It has the options and methods of
    `zeyrek.MorphAnalyzer`."""

    formatter: Formatter | str | None
    return_all_lemmas: bool

    def __init__(
        self,
        formatter: Formatter | str | None = None,
        return_all_lemmas: bool = False,
        cache_size: int = 10_000,
        informal: bool = False,
        ignore_diacritics: bool = False,
        resources: str | None = None,
    ) -> None:
        """An analyzer with the options of `zeyrek.MorphAnalyzer`. `formatter` is a
        name from `zeyrek.MorphAnalyzer.formatters` or a `Formatter`, and an unknown
        name raises `KeyError`. The analyzer reads its data files from the folder
        `resources`, by default the `resources` folder of the installed zeyrek
        package. Raises `ValueError` if a file can't be read."""

    def analyze_word(self, word: str) -> list[Parse]: ...
    def analyze(self, text: str) -> list[list[Parse]]: ...
    def disambiguate(self, text: str) -> list[Parse]: ...
    def analyze_sentences(self, text: str) -> list[SentenceAnalysis]: ...
    def lemmatize(self, text: str) -> list[str] | list[tuple[str, list[str]]]: ...
    def derived_lemmas(self, word: str) -> list[list[str]]: ...
    def add_dictionary(self, path_to_dictionary: str | os.PathLike[str]) -> None: ...
    def _best_analyses(self, words: list[str]) -> list[Parse | None]:
        """The most likely analysis of each word of a sentence that is already split
        into words, or `None` for a word without analyses. zeyrek's benchmarks call
        it. Python: `MorphAnalyzer._best_analyses`."""

def deasciify(text: str, context_size: int = 10) -> str:
    """Restores the Turkish letters of text typed with ASCII letters only. Whether
    each c, g, i, o, s and u gets its Turkish letter depends on up to `context_size`
    letters on each side of it. Python: `zeyrek.deasciifier.deasciify`."""

class SpellChecker:
    """Checks the spelling of Turkish words and suggests corrections, from the stems
    of a `MorphAnalyzer`. Python: `zeyrek.SpellChecker`."""

    analyzer: MorphAnalyzer
    def __init__(self, analyzer: MorphAnalyzer | None = None) -> None: ...
    def check(self, word: str) -> bool:
        """Whether a word is spelled right: whether one of its analyses, written in
        the word's case and with its apostrophe, is the word itself."""
    def suggest(self, word: str) -> list[str]:
        """Words one edit away from a word, most likely first."""
