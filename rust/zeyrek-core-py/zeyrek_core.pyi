"""The search of zeyrek's `RuleBasedAnalyzer` and of its `Disambiguator`, in Rust."""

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
    """The parts of an analysis the disambiguation features are made of, as
    `_Word` in `zeyrek.disambiguation` has them, and the parts zeyrek's rules look
    at: the dictionary item's id, whether it's a proper noun, the part of speech of
    the last inflectional group, and the id of each morpheme."""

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
        without analyses, as `Disambiguator.best_analyses` chooses them: with
        zeyrek's rules before and after the search."""

class Tokenizer:
    """zeyrek's tokenizer and sentence extractor, as `zeyrek.tokenization` has
    them."""

    def __init__(self, abbreviations: str, model: bytes) -> None:
        """Reads zeyrek's `abbreviations.txt` and Zemberek's sentence boundary
        model, as its bytes. Raises `ValueError` if the model can't be read."""

    def tokenize(
        self, text: str, keep_spaces: bool = False
    ) -> list[tuple[str, str, int, int]]:
        """The tokens of `text`, as `zeyrek.tokenization.tokenize` makes them: each
        token's text, the name of its `TokenType`, and where it starts and ends."""

    def sentence_spans(self, text: str) -> list[tuple[int, int]]:
        """Where each sentence of `text` starts and ends, as
        `zeyrek.tokenization.sentence_spans` finds them."""

WordParts: TypeAlias = tuple[
    str, str, str, str, str, str, int, str, str, list[tuple[str, str]], list[int], str
]

class WordAnalyzer:
    """zeyrek's analysis of any word or token, as `MorphAnalyzer._analyze` does it:
    with normalization, suffixes after an apostrophe, and the analyses of tokens
    the lexicon doesn't have, such as proper nouns, numbers and URLs."""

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
        """The analyses of a word, as `MorphAnalyzer._parse` finds them. Each is
        the id, lemma, root, primary and secondary part of speech, pronunciation and
        index of its item, then the stem, the suffix, each morpheme id with its
        letters, the index of the morpheme each group starts with, and the part of
        speech of the last group. Raises `ValueError` for a number too large to
        read."""

class Formatter:
    """A formatter of `zeyrek.formatters`, which writes an analysis as a string."""

    def __init__(
        self,
        kind: str,
        add_surface: bool = True,
        use_root: bool = False,
        add_morphemes: bool = True,
        style: str = "leipzig",
    ) -> None:
        """The formatter of a class of `zeyrek.formatters`, by the class name
        without `Formatter`: `Default`, `Morphemes`, `Oflazer`, `Sequence`,
        `StemEnding`, `UD` or `Readable`, with the arguments of that class. Raises
        `ValueError` for another name or style."""

    @staticmethod
    def named(name: str) -> Formatter:
        """The formatter `MorphAnalyzer.formatters` has by this name, such as `UD`
        or `oflazer`, or `default`."""

class Parse(NamedTuple):
    """One analysis of a word, as `zeyrek.Parse` has it."""

    word: str
    lemma: str
    pos: str
    morphemes: list[str]
    formatted: str

class WordAnalysis(NamedTuple):
    """A word in a sentence and its analyses, as `zeyrek.WordAnalysis` has it."""

    word: str
    start: int
    end: int
    best: Parse
    analyses: list[Parse]

class SentenceAnalysis(NamedTuple):
    """A sentence and the analyses of its words, as `zeyrek.SentenceAnalysis` has
    it."""

    text: str
    start: int
    end: int
    words: list[WordAnalysis]

class MorphAnalyzer:
    """zeyrek's analyzer, with the methods of `zeyrek.MorphAnalyzer`, all in Rust."""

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
        """The analyzer, with the options of `zeyrek.MorphAnalyzer`. `formatter` is
        a name from `zeyrek.MorphAnalyzer.formatters` or a `Formatter`; an unknown
        name raises `KeyError`. The analyzer reads zeyrek's files from the folder
        `resources`, by default the `resources` folder of the zeyrek package."""

    def analyze_word(self, word: str) -> list[Parse]: ...
    def analyze(self, text: str) -> list[list[Parse]]: ...
    def disambiguate(self, text: str) -> list[Parse]: ...
    def analyze_sentences(self, text: str) -> list[SentenceAnalysis]: ...
    def lemmatize(self, text: str) -> list[str] | list[tuple[str, list[str]]]: ...
    def derived_lemmas(self, word: str) -> list[list[str]]: ...
    def add_dictionary(self, path_to_dictionary: str | os.PathLike[str]) -> None: ...
    def _best_analyses(self, words: list[str]) -> list[Parse | None]:
        """The most likely analysis of each word of a sentence that is split into
        words already, as zeyrek's private `MorphAnalyzer._best_analyses` chooses
        them. zeyrek's benchmarks use it."""

def deasciify(text: str, context_size: int = 10) -> str:
    """Restores the Turkish letters of text typed with ASCII letters only, as
    `zeyrek.deasciifier.deasciify` does. Each c, g, i, o, s and u is decided from up
    to `context_size` letters on each side of it."""

class SpellChecker:
    """Checks the spelling of Turkish words and suggests corrections, as
    `zeyrek.SpellChecker` does, with the stems of a `MorphAnalyzer`."""

    analyzer: MorphAnalyzer
    def __init__(self, analyzer: MorphAnalyzer | None = None) -> None: ...
    def check(self, word: str) -> bool:
        """Whether a word is spelled right: whether one of its analyses, written in
        the word's case and with its apostrophe, is the word itself."""
    def suggest(self, word: str) -> list[str]:
        """Words one edit away from a word, most likely first."""
