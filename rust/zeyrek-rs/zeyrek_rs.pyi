"""zeyrek's analyzer in Rust. `zeyrek.MorphAnalyzer`, `zeyrek.SpellChecker`,
`zeyrek.LatticeDeasciifier` and `zeyrek.SentenceNormalizer` use its classes of the same
names when it's installed, and `zeyrek.DependencyParser` its `DependencyModel`. It reads
its data files from the installed zeyrek package.

`Tokenizer`, `WordAnalyzer`, `Formatter` and `deasciify` do parts of the analyzer's
work on their own, for the tests that compare them with zeyrek's.
"""

import os
from typing import NamedTuple, TypeAlias

class Tokenizer:
    """Splits a text into tokens and sentences. Python: `zeyrek.tokenization`."""

    def __init__(self) -> None:
        """The tokenizer of zeyrek's abbreviations and Zemberek's sentence boundary
        model."""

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

    def __init__(self, informal: bool = False, ignore_diacritics: bool = False) -> None:
        """The analyzer of `MorphAnalyzer(informal=..., ignore_diacritics=...)`."""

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
        dialect: str | None = None,
        add_lemma_and_surface: bool = True,
        separator: str = " ",
    ) -> None:
        """The formatter of a class of `zeyrek.formatters`, named without
        `Formatter`: `Default`, `Morphemes`, `Oflazer`, `Sequence`, `StemEnding`,
        `UD`, `Readable`, `Conllu`, `Apertium`, `UniMorph`, `StrictOflazer` or
        `Segmented`, with the arguments of that class. Without a `dialect`, `Conllu`
        and `StrictOflazer` use the one their class defaults to. Raises `ValueError`
        for another name, style, dialect or separator, or a `Sequence` without
        surfaces and morphemes."""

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
    inner_roots: bool

    def __init__(
        self,
        formatter: Formatter | str | None = None,
        return_all_lemmas: bool = False,
        cache_size: int = 10_000,
        informal: bool = False,
        ignore_diacritics: bool = False,
        result_types: tuple[type, type, type] | None = None,
        inner_roots: bool = False,
    ) -> None:
        """An analyzer with the options of `zeyrek.MorphAnalyzer`. `formatter` is a
        name from `zeyrek.MorphAnalyzer.formatters` or a `Formatter`, and an unknown
        name raises `KeyError`. `result_types` are the named tuple classes it
        returns instead of `Parse`, `WordAnalysis` and `SentenceAnalysis`, such as
        zeyrek's, which `zeyrek.MorphAnalyzer` passes."""

    def analyze_word(self, word: str) -> list[Parse]: ...
    def analyze(self, text: str) -> list[list[Parse]]: ...
    def disambiguate(self, text: str) -> list[Parse]: ...
    def analyze_sentences(self, text: str) -> list[SentenceAnalysis]: ...
    def lemmatize(self, text: str) -> list[str] | list[tuple[str, list[str]]]: ...
    def derived_lemmas(self, word: str) -> list[list[str]]: ...
    def generate(self, stem: str, morphemes: list[str]) -> list[Parse]:
        """The words that the morphemes make with the dictionary items that `stem`
        names, as parses whose `word` is the generated word. Raises `ValueError` for a
        morpheme the graph doesn't have. Python: `zeyrek.MorphAnalyzer.generate`."""
    def generate_from_item(self, item_id: str, morphemes: list[str]) -> list[Parse]:
        """The words that the stems of a dictionary item make with the morphemes,
        as parses whose `word` is the generated word. Raises `ValueError` for an
        unknown item id, or a morpheme the graph doesn't have. Python:
        `zeyrek.MorphAnalyzer.generate_from_item`."""
    def to_formal(self, word: str) -> list[Parse | None]:
        """One item for each parse of `analyze_word`, in its order: the parse of the
        formal word, written in lowercase, the parse itself for an analysis without
        informal morphemes, or `None` when the formal morphemes make no word. Python:
        `zeyrek.MorphAnalyzer.to_formal`."""
    def add_dictionary(self, path_to_dictionary: str | os.PathLike[str]) -> None: ...
    def _best_analyses(self, words: list[str]) -> list[Parse | None]:
        """The most likely analysis of each word of a sentence that is already split
        into words, or `None` for a word without analyses. zeyrek's benchmarks call
        it. Python: `MorphAnalyzer._best_analyses`."""
    def _best_word_parts(self, words: list[str]) -> list[WordParts | None]:
        """The most likely analysis of each word of a sentence that is already split
        into words, as `WordParts`, or `None` for a word without analyses.
        `zeyrek.DependencyParser` reads the morphemes of each."""

def deasciify(text: str, context_size: int = 10) -> str:
    """Restores the Turkish letters of text typed with ASCII letters only. Whether
    each c, g, i, o, s and u gets its Turkish letter depends on up to `context_size`
    letters on each side of it. Python: `zeyrek.deasciifier.deasciify`."""

class LatticeDeasciifier:
    """Restores the Turkish letters of text word by word, with the analyses of each
    word and the words around it. Python: `zeyrek.LatticeDeasciifier`. Its files are
    read the first time it restores a text, and every instance shares them."""

    def __init__(self) -> None: ...
    def deasciify(self, text: str, circumflex: str = "disambiguation_only") -> str:
        """Returns the text with its Turkish letters restored. `circumflex` is the
        value of a `zeyrek.lattice_deasciifier.CircumflexMode`."""
    def deasciify_known_words(
        self, text: str, circumflex: str = "disambiguation_only"
    ) -> str:
        """Returns the text with the Turkish letters of the words the dictionaries
        know restored, and the other words as they are."""

class SentenceNormalizer:
    """Rewrites noisy Turkish sentences in standard Turkish. Python:
    `zeyrek.SentenceNormalizer`. Its files are read the first time it normalizes a
    sentence, and every instance shares them."""

    def __init__(self) -> None: ...
    def normalize(self, sentence: str) -> str:
        """Returns the sentence in standard Turkish."""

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
    def suggest_in_context(
        self, word: str, left: str | None = None, right: str | None = None
    ) -> list[str]:
        """Words one edit away from a word, most likely first between `left` and
        `right`. `None` is the start or the end of a sentence."""

class DependencyModel:
    """The neural network of Zemberek's dependency parser. Python:
    `zeyrek.biaffine.BiaffineModel`."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        """Reads a model file in Zemberek's format, gzipped or not. Raises `OSError`
        if the file can't be read, and `ValueError` if it isn't a model."""
    def parse(
        self, words: list[tuple[str, str, str, str, str]]
    ) -> list[tuple[int, str]]:
        """The head and relation of each UD word, given as its form, lemma, UPOS,
        XPOS and features: the head's id, from 1, or 0 for the root."""
    def confidences(
        self, words: list[tuple[str, str, str, str, str]]
    ) -> list[
        tuple[
            int,
            str,
            float,
            float,
            float,
            float,
            int | None,
            str | None,
            str | None,
        ]
    ]:
        """The head and relation of each word, with how sure the network is of them,
        as the fields of `zeyrek.biaffine.Confidence`."""
