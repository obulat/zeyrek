"""Main module."""

import copy
import functools
import itertools
import os
import re
from collections.abc import Callable, Iterator, Sequence
from functools import partial
from typing import ClassVar, NamedTuple

from zeyrek import tokenization, tr, unknown_tokens
from zeyrek.attributes import SecondaryPos
from zeyrek.disambiguation import Disambiguator
from zeyrek.formatters import (
    ApertiumFormatter,
    ConlluFormatter,
    DefaultFormatter,
    Formatter,
    MorphemesFormatter,
    OflazerFormatter,
    ReadableFormatter,
    SegmentedFormatter,
    SequenceFormatter,
    StemEndingFormatter,
    StrictOflazerFormatter,
    UDFormatter,
    UniMorphFormatter,
)
from zeyrek.generator import WordGenerator
from zeyrek.informal_morphotactics import InformalTurkishMorphotactics
from zeyrek.lexicon import RootLexicon
from zeyrek.lexicon_cache import CachedLexicon
from zeyrek.morphotactics import TurkishMorphotactics
from zeyrek.rulebasedanalyzer import RuleBasedAnalyzer, SingleAnalysis
from zeyrek.tokenization import Token, TokenType

try:
    import zeyrek_rs
except ImportError:
    zeyrek_rs = None

APOSTROPHE_ROOTS = (SecondaryPos.ProperNoun, SecondaryPos.Abbreviation)
# Ottoman Turkish joins nouns with the Persian izafet, "bakiye-i ömür", and the
# Arabic article, "Şeyh-ül İslam", written after a hyphen.
OTTOMAN_LINK = re.compile(r"(\w+)-(?:ı|i|u|ü|ul|ül)")


class Parse(NamedTuple):
    """
    One analysis of a word, with the fields of pymorphy2's `Parse`:
    https://github.com/kmike/pymorphy2/blob/master/pymorphy2/analyzer.py

    >>> parse = analyzer.analyze_word("kitabımdan")[0]
    >>> parse.lemma, parse.morphemes, "P1sg" in parse
    ('kitap', ['Noun', 'A3sg', 'P1sg', 'Abl'], True)

    Attributes:
        word: The word as it was written.
        lemma: The dictionary form of the word, such as `yazmak` for `yazıldı`.
        pos: The part of speech of the word's last inflectional group. A Turkish word
            can be made of several inflectional groups, each with its own part of
            speech: `güzellik` is the adjective `güzel` made a noun with `-lik`.
        morphemes: The short names of the word's morphemes, such as
            `['Noun', 'A3pl', 'P1sg', 'Abl']`.
        formatted: The analysis as a string, written by the analyzer's formatter.
            See `zeyrek.formatters`.
    """

    word: str
    lemma: str
    pos: str
    morphemes: list[str]
    formatted: str

    def __contains__(self, item: str) -> bool:
        """
        Whether the word has a morpheme.

        Args:
            item: The short name of a morpheme, such as `Noun`, `Acc` or `FutPart`.

        Returns:
            True if the morpheme is in `morphemes`.
        """
        return item in self.morphemes

    def __len__(self):
        """
        Returns:
            The number of morphemes.
        """
        return len(self.morphemes)


class WordAnalysis(NamedTuple):
    """
    A word in a sentence and its analyses, from `MorphAnalyzer.analyze_sentences`.

    Attributes:
        word: The word as it is written in the text.
        start: Where the word starts in the text.
        end: Where the word ends in the text: the word is `text[start:end]`.
        best: The most likely analysis of the word in its sentence, the one
            `MorphAnalyzer.disambiguate` chooses.
        analyses: Every analysis of the word, as `MorphAnalyzer.analyze_word`
            returns them.
    """

    word: str
    start: int
    end: int
    best: Parse
    analyses: list[Parse]


class SentenceAnalysis(NamedTuple):
    """
    A sentence and the analyses of its words, from
    `MorphAnalyzer.analyze_sentences`.

    Attributes:
        text: The sentence as it is written in the text.
        start: Where the sentence starts in the text.
        end: Where the sentence ends in the text: the sentence is `text[start:end]`.
        words: The words of the sentence.
    """

    text: str
    start: int
    end: int
    words: list[WordAnalysis]


def _normalize(word: str) -> str:
    """Lowercases a word, drops dots and straightens apostrophes: "Prof." is "prof"."""
    word = tr.lower(word)
    return unknown_tokens.normalize_apostrophes(word.replace(".", "") or word)


def _tokenize_text(text: str) -> list[str]:
    return tokenization.tokenize_to_strings(text)


def _derived_lemmas(analysis: SingleAnalysis) -> list[str]:
    """
    The lemma, then the stem after each derivational suffix, as Zemberek's
    `SingleAnalysis.getLemmas` does.
    """

    lemmas = [analysis.dict_item.normalized_lemma]
    surfaces = [surface for _, surface in analysis.morphemes]
    boundaries = [*analysis.group_boundaries, len(surfaces)]
    stem = "".join(surfaces[: boundaries[1]])
    # The stem as it's written with no suffix after it: "çocuk" for "çocuğ", but
    # "dağ" and "zeytinyağ" keep the "ğ" of their roots.
    bare = stem
    if stem.endswith("ğ") and analysis.dict_item.root.endswith(("k", "g")):
        bare = stem[:-1] + analysis.dict_item.root[-1]
    for start, end in itertools.pairwise(boundaries[1:]):
        suffix = surfaces[start]
        if suffix:
            lemma = stem + suffix
            if lemma.endswith("ğ"):
                # "çocukluğ-umuz" is "çocukluk" without its suffixes.
                lemma = lemma[:-1] + "k"
        else:
            lemma = bare
        if lemma not in lemmas:
            lemmas.append(lemma)
        group = "".join(surfaces[start:end])
        if group:
            stem += group
            bare = lemma if group == suffix else stem
    return lemmas


def _derives(other: SingleAnalysis, analysis: SingleAnalysis) -> bool:
    """
    Whether `other` derives the stem that `analysis` starts from with a suffix, and
    then has the same morphemes. A derivation without letters doesn't count, so
    "çıkardı" from "çıkarmak" isn't the noun "çıkar" made a verb.
    """
    morphemes = other.morphemes
    stem = analysis.morphemes[0][1]
    ids = [morpheme.id_ for morpheme, _ in analysis.morphemes]
    surfaces = [surface for _, surface in analysis.morphemes[1:]]
    return any(
        morphemes[start][1]
        and "".join(surface for _, surface in morphemes[: start + 1]) == stem
        and [morpheme.id_ for morpheme, _ in morphemes[start + 1 :]] == ids
        and [surface for _, surface in morphemes[start + 2 :]] == surfaces
        for start in other.group_boundaries[1:]
    )


def _inner_root(
    analysis: SingleAnalysis, analyses: Sequence[SingleAnalysis]
) -> SingleAnalysis:
    """
    The analysis among `analyses` that reads the word as `analysis` does, from its
    inner root. Each step goes to the analysis that derives the stem of the one
    before with the fewest letters added, until none does: "yapılandırılmış" from
    "yapılandırmak" is "yapılanmak" with -dır, then "yapı" with -lan. A step at a
    time keeps a stem that a longer root explains: "beklenmedik" is "beklemek" with
    the passive -n, not "bek" with -len. Proper nouns and abbreviations keep their
    own analyses.
    """
    if analysis.dict_item.secondary_pos in APOSTROPHE_ROOTS:
        return analysis
    while True:
        roots = [
            other
            for other in analyses
            if other.dict_item.secondary_pos not in APOSTROPHE_ROOTS
            and len(other.morphemes[0][1]) < len(analysis.morphemes[0][1])
            and _derives(other, analysis)
        ]
        if not roots:
            return analysis
        analysis = max(roots, key=lambda other: len(other.morphemes[0][1]))


def _rust_formatter(formatter: Formatter) -> "zeyrek_rs.Formatter | None":
    """The formatter of zeyrek-rs that writes what `formatter` writes, or `None` for
    a formatter of another class, which only Python can use."""
    kind = type(formatter)
    if kind is DefaultFormatter:
        return zeyrek_rs.Formatter("Default", add_surface=formatter.add_surface)
    if kind is MorphemesFormatter:
        return zeyrek_rs.Formatter("Morphemes", add_surface=formatter.add_surface)
    if kind is OflazerFormatter:
        return zeyrek_rs.Formatter("Oflazer", use_root=formatter.use_root)
    if kind is SequenceFormatter:
        return zeyrek_rs.Formatter(
            "Sequence",
            add_surface=formatter.add_surface,
            add_morphemes=formatter.add_morphemes,
        )
    if kind is StemEndingFormatter:
        return zeyrek_rs.Formatter("StemEnding")
    if kind is UDFormatter:
        return zeyrek_rs.Formatter("UD", add_surface=formatter.add_surface)
    if kind is ReadableFormatter:
        return zeyrek_rs.Formatter("Readable", style=formatter.style)
    if kind is ConlluFormatter:
        return zeyrek_rs.Formatter("Conllu", dialect=formatter.dialect)
    if kind is ApertiumFormatter:
        return zeyrek_rs.Formatter("Apertium")
    if kind is UniMorphFormatter:
        return zeyrek_rs.Formatter(
            "UniMorph", add_lemma_and_surface=formatter.add_lemma_and_surface
        )
    if kind is StrictOflazerFormatter:
        return zeyrek_rs.Formatter("StrictOflazer", dialect=formatter.dialect)
    if kind is SegmentedFormatter:
        return zeyrek_rs.Formatter("Segmented", separator=formatter.separator)
    return None


class MorphAnalyzer:
    """
    A morphological analyzer for Turkish. It finds every possible analysis of a word.

    Create a :class:`MorphAnalyzer` object ::

        >>> import zeyrek
        >>> lemmer = zeyrek.MorphAnalyzer()

    The analyzer uses Zemberek's dictionaries, which are in `resources/tr`. As in
    Zemberek, words missing from them are analyzed too:
    proper nouns and abbreviations written with an apostrophe, such as "Melik'in",
    numbers, dates, clock times, percentages, Roman numerals, URLs, emails, hashtags
    and mentions. You can also add your own dictionary files in .txt format, with
    each word on its own line.

        >>> lemmer.add_dictionary('/path/to/file')  # doctest: +SKIP

    The analyses of the last `cache_size` words are cached, so repeated words are
    analyzed once. Pass `cache_size=0` to turn the cache off.

    On the platforms zeyrek-rs has wheels for, zeyrek installs it, and the analyzer
    runs in Rust. The results are the same, and come faster. The analyzer runs in
    Python on other platforms, with `pure_python=True` or the environment variable
    `ZEYREK_PURE_PYTHON=1`, and when it's given a `lexicon` or a formatter of its own
    class, which only Python can use.

    Pass `informal=True` to also analyze informal, spoken Turkish, such as "geliyom"
    for "geliyorum", as Zemberek does with `useInformalAnalysis`.

    With `ignore_diacritics=True`, words are analyzed with or without the marks of
    Turkish letters, so "cocuk" is also "çocuk", as with Zemberek's
    `ignoreDiacriticsInAnalysis`.

    An analyzer can be pickled, to pass it to another process, and copied with
    `copy.deepcopy`. The copy has the same formatter, options and added dictionaries.

    MorphAnalyzer can analyze or lemmatize words and sentences, and generate words.

        >>> lemmer.lemmatize('beyazlaştırmak')
        ['beyaz']

    Args:
        lexicon: The dictionary items to analyze words with. Defaults to Zemberek's
            dictionaries.
        formatter: How to write the `formatted` field of each `Parse`: a name from
            `MorphAnalyzer.formatters` or a `Formatter`. Defaults to Zemberek's
            format. `"UD"` writes Universal Dependencies features, and `"leipzig"`,
            `"turkish"` and `"russian"` use the terms of a grammar tradition. The
            other names are Zemberek's other formats.
        return_all_lemmas: Whether `lemmatize` returns every possible lemma of each
            word, instead of the lemma of its most likely analysis.
        inner_roots: Whether to analyze a word that the dictionaries list, but that
            a shorter root and a suffix also make, from that root, a suffix at a
            time: "yürüttü" as "yürü" with the causative -t, rather than as
            "yürütmek", and "ilgili" as "ilgi" with -li. Each word keeps its other analyses, and the most likely
            one is chosen as without the option, then gets its inner root. The
            analyzer derives only what its suffixes make, so "çıkarmak" stays a
            word, and lexicalized meanings go: "gözlük" is "göz" with -lük.
        cache_size: The number of words whose analyses are cached. `0` turns the
            cache off.
        informal: Whether to also analyze informal, spoken Turkish, such as
            "geliyom" for "geliyorum".
        ignore_diacritics: Whether to also analyze words as if they had the marks
            of Turkish letters, so that "cocuk" is also "çocuk".
        pure_python: Whether to analyze in Python even when zeyrek-rs is installed.
            Setting the environment variable `ZEYREK_PURE_PYTHON=1` does the same
            for every analyzer.

    Attributes:
        formatter: The `Formatter` that writes the `formatted` field of each
            `Parse`. Set it to change the format.
    """

    formatters: ClassVar[dict[str, Callable[[], Formatter]]] = {
        "UD": UDFormatter,
        "lexical": partial(DefaultFormatter, add_surface=False),
        "morphemes": partial(MorphemesFormatter, add_surface=False),
        "oflazer": OflazerFormatter,
        "sequence": SequenceFormatter,
        "lexical_sequence": partial(SequenceFormatter, add_surface=False),
        "surface_sequence": partial(SequenceFormatter, add_morphemes=False),
        "stem_ending": StemEndingFormatter,
        "leipzig": partial(ReadableFormatter, "leipzig"),
        "turkish": partial(ReadableFormatter, "turkish"),
        "russian": partial(ReadableFormatter, "russian"),
        "conllu": ConlluFormatter,
        "apertium": ApertiumFormatter,
        "unimorph": UniMorphFormatter,
        "oflazer_strict": StrictOflazerFormatter,
        "canonical_surface_sequence": SegmentedFormatter,
    }

    def __init__(
        self,
        lexicon: "RootLexicon | None" = None,
        formatter: "Formatter | str | None" = None,
        return_all_lemmas: bool = False,
        cache_size: int = 10_000,
        informal: bool = False,
        ignore_diacritics: bool = False,
        pure_python: bool = False,
        inner_roots: bool = False,
    ):
        self._lexicon = lexicon
        self._informal = informal
        self._ignore_diacritics = ignore_diacritics
        # The dictionaries added with `add_dictionary`, for the analyzer in Python
        # to add if it's made after them.
        self._dictionaries: list[str] = []
        if formatter is None:
            self._formatter: Formatter = DefaultFormatter(True)
        elif isinstance(formatter, Formatter):
            self._formatter = formatter
        else:
            self._formatter = MorphAnalyzer.formatters[formatter]()
        self._return_all_lemmas = return_all_lemmas
        self._inner_roots = inner_roots
        self._cache_size = cache_size
        self._rust = None
        pure_python = pure_python or os.environ.get("ZEYREK_PURE_PYTHON") == "1"
        if zeyrek_rs is not None and not pure_python and lexicon is None:
            rust_formatter = _rust_formatter(self._formatter)
            if rust_formatter is not None:
                self._rust = self._make_rust_analyzer(rust_formatter)
        self._cached_analyses = self._make_analysis_cache()
        self._disambiguator: Disambiguator | None = None
        if self._rust is None:
            self._make_python_analyzer()

    def _make_rust_analyzer(
        self, rust_formatter: "zeyrek_rs.Formatter"
    ) -> "zeyrek_rs.MorphAnalyzer":
        return zeyrek_rs.MorphAnalyzer(
            rust_formatter,
            self._return_all_lemmas,
            self._cache_size,
            self._informal,
            self._ignore_diacritics,
            (Parse, WordAnalysis, SentenceAnalysis),
            self._inner_roots,
        )

    def _make_analysis_cache(self) -> Callable[[str], tuple[SingleAnalysis, ...]]:
        return functools.lru_cache(maxsize=self._cache_size)(
            lambda word: tuple(self._analyze(word))
        )

    def __getstate__(self) -> dict:
        """What a pickle or a copy of the analyzer keeps: everything but the analyzer
        in Rust, the cache of analyses and the disambiguator, which the copy makes
        again."""
        state = {
            name: value
            for name, value in vars(self).items()
            if name not in ("_rust", "_cached_analyses")
        }
        state["_disambiguator"] = None
        state["uses_rust"] = self._rust is not None
        return state

    def __setstate__(self, state: dict):
        """Makes the analyzer in Rust again, with the dictionaries that were added
        to it. Where zeyrek-rs isn't installed, the analyzer runs in Python."""
        state = dict(state)
        uses_rust = state.pop("uses_rust")
        vars(self).update(state)
        self._cached_analyses = self._make_analysis_cache()
        self._rust = None
        if uses_rust and zeyrek_rs is not None:
            self._rust = self._make_rust_analyzer(_rust_formatter(self._formatter))
            for path in self._dictionaries:
                self._rust.add_dictionary(path)
        elif "analyzer" not in vars(self):
            self._make_python_analyzer()

    def __deepcopy__(self, memo: dict) -> "MorphAnalyzer":
        """A copy that analyzes like this analyzer, with the same formatter and
        dictionaries, and changes without it."""
        copied = object.__new__(type(self))
        memo[id(self)] = copied
        copied.__setstate__(copy.deepcopy(self.__getstate__(), memo))
        return copied

    def _make_python_analyzer(self):
        """Makes the analyzer in Python: its lexicon, morphotactics, search, word
        generator and analyzer of unknown tokens. With zeyrek-rs, they're made only
        when something uses them, such as `_parse` or `SpellChecker`."""
        self.lexicon = self._lexicon or CachedLexicon()
        morphotactics = (
            InformalTurkishMorphotactics if self._informal else TurkishMorphotactics
        )
        self.morphotactics = morphotactics(self.lexicon)
        self.analyzer = RuleBasedAnalyzer(self.morphotactics, self._ignore_diacritics)
        self.unknown_tokens = unknown_tokens.UnknownTokenAnalyzer(
            self.analyzer, self.morphotactics, self.lexicon
        )
        self._generator = WordGenerator(self.morphotactics)
        for path in self._dictionaries:
            self._add_dictionary(path)

    def __getattr__(self, name: str):
        # Called only for an attribute the analyzer doesn't have yet.
        if name in (
            "lexicon",
            "morphotactics",
            "analyzer",
            "unknown_tokens",
            "_generator",
        ):
            self._make_python_analyzer()
            return getattr(self, name)
        raise AttributeError(
            f"{type(self).__name__!r} object has no attribute {name!r}"
        )

    @property
    def uses_rust(self) -> bool:
        """Whether the analyzer runs in Rust, with zeyrek-rs."""
        return self._rust is not None

    @property
    def formatter(self) -> Formatter:
        return self._formatter

    @formatter.setter
    def formatter(self, formatter: Formatter):
        self._formatter = formatter
        if self._rust is not None:
            rust_formatter = _rust_formatter(formatter)
            if rust_formatter is None:
                # Only the Python analyzer can use this formatter.
                self._rust = None
                if "analyzer" not in vars(self):
                    self._make_python_analyzer()
            else:
                self._rust.formatter = rust_formatter

    @property
    def return_all_lemmas(self) -> bool:
        return self._return_all_lemmas

    @return_all_lemmas.setter
    def return_all_lemmas(self, value: bool):
        self._return_all_lemmas = value
        if self._rust is not None:
            self._rust.return_all_lemmas = value

    @property
    def inner_roots(self) -> bool:
        return self._inner_roots

    @inner_roots.setter
    def inner_roots(self, value: bool):
        self._inner_roots = value
        if self._rust is not None:
            self._rust.inner_roots = value

    def _parse(self, word: str) -> tuple[SingleAnalysis, ...]:
        """Parses a word and returns SingleAnalysis result."""
        return self._cached_analyses(word)

    def _analyses(self, word: str) -> list[SingleAnalysis]:
        """The analyses of a word, without those that `inner_roots` replaces."""
        analyses = self._parse(word)
        if not self._inner_roots:
            return list(analyses)
        return [a for a in analyses if _inner_root(a, analyses) is a]

    def _analyze(self, word: str) -> list[SingleAnalysis]:
        """Analyzes a word as Zemberek's TurkishMorphology does."""
        if tokenization.is_one_token(word):
            # It's one token, which only words the analyzer doesn't know need.
            token = None
        else:
            tokens = tokenization.tokenize(word)
            if len(tokens) == 1:
                token = tokens[0]
            elif tokens and "'" in _normalize(word) and " " not in word:
                token = Token(word, TokenType.WordAlphanumerical, 0, len(word))
            else:
                return []
        raw = _normalize(word)
        if not raw:
            return []
        # The search keeps the circumflexes, to check them against the stems.
        normalized = tr.normalize_circumflex(raw)
        if "'" in raw and len(raw) > 1:
            analyses = unknown_tokens.analyze_with_apostrophe(self.analyzer, raw, word)
        else:
            analyses = self.analyzer.analyze(raw)
        analyses = analyses or self._parse_ottoman_link(raw)
        if token is None and not analyses:
            token = tokenization.tokenize(word)[0]
        if not analyses:
            analyses = self.unknown_tokens.analyze(token)
            if not analyses and 0 < raw.find("'") < len(raw) - 1:
                analyses = self._parse_ottoman_word(raw)
            return analyses
        if (
            normalized.find("'") > 0
            and word[:1].isupper()
            and unknown_tokens.should_add_proper_nouns(normalized, analyses, word)
        ):
            for proper in self.unknown_tokens.analyze(token):
                if proper.dict_item.secondary_pos in APOSTROPHE_ROOTS:
                    analyses.append(proper)
        return analyses

    def _parse_ottoman_word(self, word: str) -> list[SingleAnalysis]:
        """
        Analyzes an Ottoman word such as "Mün'im" or "te'lif" without its
        apostrophe, which stands for a letter. The stem has to go on for two letters
        after the apostrophe, so "Matt'in" isn't "Matti" with -n, and "Levi's"
        isn't "Levis".
        """
        index = word.find("'")
        if word.count("'") > 1:
            return []
        without = word.replace("'", "")
        analyses = self.analyzer.analyze(without) or self._parse_ottoman_link(without)
        return [a for a in analyses if len(a.stem) >= index + 2]

    def _parse_ottoman_link(self, word: str) -> list[SingleAnalysis]:
        """Analyzes the noun of "bakiye-i", without the izafet after the hyphen."""
        match = OTTOMAN_LINK.fullmatch(word)
        return self.analyzer.analyze(match[1]) if match else []

    def _to_parse(self, word: str, analysis: "SingleAnalysis | None") -> Parse:
        if analysis is None:
            return Parse(word, "Unk", "Unk", ["Unk"], "Unk")
        return Parse(
            word,
            analysis.dict_item.lemma,
            analysis.pos.value,
            [m[0].id_ for m in analysis.morphemes],
            self.formatter.format(analysis),
        )

    def analyze_word(self, word: str) -> list[Parse]:
        """
        The analyses of one word, without tokenizing it.

        >>> [parse.formatted for parse in analyzer.analyze_word("evde")]
        ['[ev:Noun] ev:Noun+A3sg+de:Loc']
        >>> analyzer.analyze_word("xqz")
        [Parse(word='xqz', lemma='Unk', pos='Unk', morphemes=['Unk'], formatted='Unk')]

        Args:
            word: The word to analyze.

        Returns:
            The analyses of the word, or a single `Unk` parse if it has none.
        """
        if self._rust is not None:
            return self._rust.analyze_word(word)
        return [self._to_parse(word, a) for a in self._analyses(word) or [None]]

    def analyze(self, text: str) -> list[list[Parse]]:
        """
        The analyses of each word of a text.

        >>> [[parse.pos for parse in word] for word in analyzer.analyze("Ev güzel.")]
        [['Noun'], ['Adj', 'Adv', 'Noun'], ['Punc']]

        Args:
            text: The text to analyze, split into words with
                `zeyrek.tokenization.tokenize`.

        Returns:
            A list of analyses for each word.
        """
        if self._rust is not None:
            return self._rust.analyze(text)
        return [self.analyze_word(word) for word in _tokenize_text(text)]

    def _best_analyses(self, words: list[str]) -> "list[SingleAnalysis | None]":
        if self._disambiguator is None:
            self._disambiguator = Disambiguator()
        analyses = [list(self._parse(word)) for word in words]
        best = self._disambiguator.best_analyses(words, analyses)
        if not self._inner_roots:
            return best
        return [
            analysis and _inner_root(analysis, word)
            for analysis, word in zip(best, analyses, strict=True)
        ]

    def _sentences(
        self, text: str
    ) -> "Iterator[tuple[int, int, list[Token], list[SingleAnalysis | None]]]":
        """Where each sentence starts and ends, its tokens and their best analyses."""
        for start, end in tokenization.sentence_spans(text):
            tokens = tokenization.tokenize(text[start:end])
            best = self._best_analyses([token.text for token in tokens])
            yield start, end, tokens, best

    def disambiguate(self, text: str) -> list[Parse]:
        """
        Returns the most likely analysis of each word of the text, chosen from the
        words around it with Zemberek's disambiguation model. A few rules correct
        the model's choices.

            >>> [parse.formatted for parse in analyzer.disambiguate("Bu kitabı okudum.")]
            ['[bu:Det] bu:Det', '[kitap:Noun] kitab:Noun+A3sg+ı:Acc', ...]

        Args:
            text: Text to analyze, split into sentences and words with
                `zeyrek.tokenization`

        Returns:
            One Parse for each word; an 'Unk' Parse if the word is unknown
        """
        if self._rust is not None:
            return self._rust.disambiguate(text)
        return [
            self._to_parse(token.text, analysis)
            for _, _, tokens, best in self._sentences(text)
            for token, analysis in zip(tokens, best, strict=True)
        ]

    def analyze_sentences(self, text: str) -> list[SentenceAnalysis]:
        """
        Splits a text into sentences and analyzes their words. Each word has its
        most likely analysis, the one `disambiguate` chooses, and all its analyses.
        Sentences and words have their start and end in the text.

            >>> text = "Kitabı okudum. Güzeldi!"
            >>> for sentence in analyzer.analyze_sentences(text):
            ...     print(sentence.start, sentence.end, sentence.text)
            ...     for word in sentence.words:
            ...         print(" ", word.start, word.end, word.word, word.best.lemma)
            0 14 Kitabı okudum.
              0 6 Kitabı kitap
              7 13 okudum okumak
              13 14 . .
            15 23 Güzeldi!
              15 22 Güzeldi güzel
              22 23 ! !

        Args:
            text: The text to analyze, split into sentences and words with
                `zeyrek.tokenization`.

        Returns:
            The sentences of the text, in order.
        """
        if self._rust is not None:
            return self._rust.analyze_sentences(text)
        return [
            SentenceAnalysis(
                text[start:end],
                start,
                end,
                [
                    WordAnalysis(
                        token.text,
                        start + token.start,
                        start + token.end,
                        self._to_parse(token.text, analysis),
                        self.analyze_word(token.text),
                    )
                    for token, analysis in zip(tokens, best, strict=True)
                ],
            )
            for start, end, tokens, best in self._sentences(text)
        ]

    def lemmatize(self, text: str) -> "list[tuple[str, list]] | list[str]":
        """
        Returns the lemma of each word of the text, from its most likely analysis in
        the sentence, as `disambiguate` chooses it. With `return_all_lemmas`, returns
        every possible lemma of each word instead.

        >>> analyzer.lemmatize("Kitabı okudum.")
        ['kitap', 'okumak', '.']

        Args:
            text: The text to lemmatize.

        Returns:
            A list of lemmas, or a list of tuples of each word and its lemmas.
            A word without analyses is its own lemma.
        """
        if self._rust is not None:
            return self._rust.lemmatize(text)
        if not self.return_all_lemmas:
            return [
                analysis.dict_item.lemma if analysis else token.text
                for _, _, tokens, best in self._sentences(text)
                for token, analysis in zip(tokens, best, strict=True)
            ]
        result = []
        for word in _tokenize_text(text):
            analysis = self._analyses(word)
            lemmas = list({a.dict_item.lemma: None for a in analysis}) or [word]
            result.append((word, lemmas))
        return result

    def derived_lemmas(self, word: str) -> list[list[str]]:
        """
        Lemmas of a word for each of its analyses, from the root to the stem after
        the last derivational suffix. That last stem is the word without its
        inflectional suffixes, so it keeps the word's meaning.

            >>> analyzer.derived_lemmas("çekilişle")
            [['çekiliş'], ['çekil', 'çekiliş'], ['çek', 'çekil', 'çekiliş']]

        Args:
            word: The word to analyze.

        Returns:
            A list of lemmas for each analysis, empty if the word is unknown.
        """
        if self._rust is not None:
            return self._rust.derived_lemmas(word)
        result = []
        for analysis in self._parse(word):
            lemmas = _derived_lemmas(analysis)
            if lemmas not in result:
                result.append(lemmas)
        return result

    def generate(self, stem: str, morphemes: Sequence[str]) -> list[Parse]:
        """
        Generates the words that a list of morphemes makes with a stem, as Zemberek's
        `WordGenerator` does. Each result is a `Parse` whose `word` is the generated
        word.

        The morphemes are their short names, as in `Parse.morphemes`. Morphemes
        without letters, such as `A3sg`, `Pnon` and `Nom`, can be left out, and the
        list can start with the part of speech of the stem, such as `Noun`.

            >>> [parse.word for parse in analyzer.generate("elma", ["A3pl", "P1pl"])]
            ['elmalarımız']
            >>> analyzer.generate("elma", ["Dat"])[0].formatted
            '[elma:Noun] elma:Noun+A3sg+ya:Dat'
            >>> [parse.word for parse in analyzer.generate("git", ["Prog1", "A1sg"])]
            ['gidiyorum']

        The stem is a word of the dictionaries, or a verb without its "-mak" or "-mek".
        Several dictionary items can have the same stem, and each makes its words.
        `generate_from_item` generates from a single item. If no item has the stem, it
        can be one that a word takes before a suffix, such as "kitab".

        Args:
            stem: The stem, such as `kitap`, or `oku` or `okumak` for the verb.
            morphemes: The ids of the morphemes, in order. Empty ids are skipped.

        Returns:
            The analysis of each word generated, or an empty list if the morphemes
            make no word.

        Raises:
            ValueError: If a morpheme isn't one of the analyzer's.
        """
        if self._rust is not None:
            return self._rust.generate(stem, list(morphemes))
        return self._generated(self._generator.generate(stem, morphemes))

    def generate_from_item(self, item_id: str, morphemes: Sequence[str]) -> list[Parse]:
        """
        Generates the words that a dictionary item makes with a list of morphemes,
        like `generate`, but only from the stems of that item.

            >>> [p.word for p in analyzer.generate_from_item("yapmak_Verb", ["Opt", "A1pl"])]
            ['yapalım']
            >>> [p.word for p in analyzer.generate_from_item("kitap_Noun", ["P1sg", "Acc"])]
            ['kitabımı']

        Args:
            item_id: The id of the item, as in Zemberek: the lemma, the part of
                speech and, for some items, a secondary part of speech or an index,
                such as `kitap_Noun`, `ben_Pron_Pers` or `avuç_Noun_1`.
            morphemes: The ids of the morphemes, in order. Empty ids are skipped.

        Returns:
            The analysis of each word generated, or an empty list if the morphemes
            make no word.

        Raises:
            ValueError: If the lexicon has no item with that id, or a morpheme isn't
                one of the analyzer's.
        """
        if self._rust is not None:
            return self._rust.generate_from_item(item_id, list(morphemes))
        item = self.lexicon.get_item_by_id(item_id)
        if item is None:
            raise ValueError(f'Unknown dictionary item "{item_id}"')
        return self._generated(self._generator.generate_from_item(item, morphemes))

    def to_formal(self, word: str) -> "list[Parse | None]":
        """
        Converts each analysis of an informal word to the formal word, as Zemberek's
        `InformalAnalysisConverter` does. The informal morphemes are replaced by the
        formal ones they stand for, and the analysis's dictionary item generates the
        word from them:

            >>> informal = MorphAnalyzer(informal=True)
            >>> [parse.word for parse in informal.to_formal("yapıcam")]
            ['yapacağım']
            >>> informal.to_formal("geliyom")[0].formatted
            '[gelmek:Verb] gel:Verb+iyor:Prog1+um:A1sg'

        An analysis without informal morphemes, such as each analysis of a formal
        word, stays as `analyze_word` returns it, with the word as it was written.
        A converted word is written as `generate` writes it, in lowercase and without
        an apostrophe, as in Zemberek, so one result can mix both:

            >>> [parse.word for parse in informal.to_formal("Gidicem")]
            ['gideceğim', 'Gidicem']

        An analyzer made without `informal=True` gives no word informal morphemes,
        so it returns the analyses of `analyze_word` unchanged.

        Args:
            word: The word to convert.

        Returns:
            One item for each parse that `analyze_word` returns, in its order: the
            parse of the formal word, whose `word` is the formal word; the parse
            itself, when the analysis has no informal morphemes; or `None`, when the
            formal morphemes make no word.
        """
        if self._rust is not None:
            return self._rust.to_formal(word)
        analyses = self._parse(word)
        if not analyses:
            return [self._to_parse(word, None)]
        result: list[Parse | None] = []
        for analysis in analyses:
            formal = self._generator.to_formal(analysis)
            if formal is analysis:
                result.append(self._to_parse(word, analysis))
            elif formal is None:
                result.append(None)
            else:
                result.append(self._generated_parse(formal))
        return result

    def _generated(self, analyses: list[SingleAnalysis]) -> list[Parse]:
        return [self._generated_parse(a) for a in analyses]

    def _generated_parse(self, analysis: SingleAnalysis) -> Parse:
        """The parse of a generated analysis, whose `word` is the generated word."""
        return self._to_parse(analysis.stem + analysis.suffix, analysis)

    @staticmethod
    def filter_proper_nouns(word: str, analysis: Sequence[SingleAnalysis]):
        if word[0].isupper():
            only_proper_nouns = [
                a
                for a in analysis
                if a.dict_item.secondary_pos == SecondaryPos.ProperNoun
            ]
            analysis = only_proper_nouns if only_proper_nouns else analysis
        else:
            without_proper_nouns = [
                a
                for a in analysis
                if a.dict_item.secondary_pos != SecondaryPos.ProperNoun
            ]
            if without_proper_nouns:
                analysis = without_proper_nouns
        return analysis

    def add_dictionary(self, path_to_dictionary: str):
        """
        Adds the words of a dictionary file to the analyzer.

        The file has a word on each line, in the format of Zemberek's dictionaries,
        with its attributes in brackets: `biyomedikal [P:Adj; A:InverseHarmony]`.
        A word without a part of speech is a noun. The root attributes are in
        :py:class:`~zeyrek.attributes.RootAttribute`.

        Args:
            path_to_dictionary: The path to the dictionary file.
        """
        if self._rust is not None:
            self._rust.add_dictionary(path_to_dictionary)
            self._dictionaries.append(path_to_dictionary)
            if "analyzer" not in vars(self):
                # The Python analyzer adds the dictionary when it's made.
                return
        self._add_dictionary(path_to_dictionary)

    def _add_dictionary(self, path_to_dictionary: str):
        lexicon_from_path = self.lexicon.add_dictionary_from_path(path_to_dictionary)
        added = [
            item
            for item in lexicon_from_path.items
            if self.lexicon.get_item_by_id(item.id_) is item
        ]
        self.morphotactics.stem_transitions.add_lexicon_items(added)
        self._cached_analyses.cache_clear()
