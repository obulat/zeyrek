"""The normalization of noisy Turkish text. Rust: `normalization/mod.rs`."""

import gzip
import os
import threading
from importlib import resources

try:
    import zeyrek_rs
except ImportError:
    zeyrek_rs = None

_RESOURCES = resources.files("zeyrek") / "resources"


class _Normalizer:
    """The normalizer in Python: the candidates of each sentence and the model that
    chooses among them."""

    def __init__(self):
        from zeyrek import tokenization
        from zeyrek.lattice_deasciifier import LatticeDeasciifier
        from zeyrek.lexicon_cache import CachedLexicon
        from zeyrek.morphology import MorphAnalyzer
        from zeyrek.normalization.decoder import Perceptron
        from zeyrek.normalization.generator import Generator
        from zeyrek.normalization.knowledge import Knowledge
        from zeyrek.normalization.morph import MorphSupport
        from zeyrek.normalization.spell import StemEndingSpellChecker
        from zeyrek.spelling import ENDINGS_PATH, _bigram_model

        def read(path: str) -> bytes:
            return (_RESOURCES / path).read_bytes()

        knowledge = Knowledge.read(read("normalization/knowledge.bin.gz"))
        self.perceptron = Perceptron.read(read("normalization/perceptron.bin.gz"))
        lexicon = CachedLexicon()

        def words(informal: bool, ignore_diacritics: bool = False) -> MorphAnalyzer:
            return MorphAnalyzer(
                lexicon=lexicon,
                informal=informal,
                ignore_diacritics=ignore_diacritics,
                pure_python=True,
            )

        strict = words(False)
        exact_informal = words(True)
        informal_ascii = words(True, True)
        endings = gzip.decompress(ENDINGS_PATH.read_bytes()).decode("utf-8")
        spell_checker = StemEndingSpellChecker(strict, endings)
        morph = MorphSupport(strict, exact_informal, informal_ascii, knowledge)
        self.generator = Generator(
            knowledge,
            morph,
            tokenization,
            LatticeDeasciifier(pure_python=True),
            spell_checker,
            _bigram_model(),
        )

    def normalize(self, sentence: str) -> str:
        from zeyrek.normalization.types import reconstruct_text

        if not sentence:
            return ""
        lattice = self.generator.build_lattice(sentence)
        if not lattice.tokens:
            return sentence
        path = self.perceptron.decode(self.generator, lattice)
        return reconstruct_text(lattice.tokens, path)


class SentenceNormalizer:
    """Rewrites noisy Turkish sentences in standard Turkish, as Zemberek's
    `TurkishSentenceNormalizer` does. It restores the Turkish letters of words typed
    without them, corrects misspellings, turns informal and shorthand words into
    formal ones, splits words written together and joins words written apart, and
    fixes casing and apostrophes. A model trained on noisy and clean sentences
    chooses among the candidates of the words, with the words around them.

    It runs in Rust when zeyrek-rs is installed, and in Python when it isn't, when
    made with `pure_python=True`, or when the environment variable
    `ZEYREK_PURE_PYTHON` is `1`. Its models and dictionaries are read the first time
    a sentence is normalized, and every instance shares them.

    >>> from zeyrek import SentenceNormalizer
    >>> normalizer = SentenceNormalizer()
    >>> normalizer.normalize("Tmm, yarin havuza giricem ve aksama kadar yaticam :)")
    'Tamam, yarın havuza gireceğim ve akşama kadar yatacağım :)'
    """

    _python: "_Normalizer | None" = None
    _python_lock = threading.Lock()

    def __init__(self, pure_python: bool = False):
        self._rust = None
        pure_python = pure_python or os.environ.get("ZEYREK_PURE_PYTHON") == "1"
        if zeyrek_rs is not None and not pure_python:
            self._rust = zeyrek_rs.SentenceNormalizer()

    @property
    def uses_rust(self) -> bool:
        """Whether the normalizer runs in Rust, with zeyrek-rs."""
        return self._rust is not None

    def normalize(self, sentence: str) -> str:
        """Returns the sentence in standard Turkish. An empty sentence stays empty.

        >>> SentenceNormalizer().normalize("saat 3te geliyomusun")
        "saat 3'te geliyor musun"
        """
        if self._rust is not None:
            return self._rust.normalize(sentence)
        return SentenceNormalizer._python_normalizer().normalize(sentence)

    @staticmethod
    def _python_normalizer() -> "_Normalizer":
        """The normalizer in Python, which loads its models the first time any
        thread needs it."""
        if SentenceNormalizer._python is None:
            with SentenceNormalizer._python_lock:
                if SentenceNormalizer._python is None:
                    SentenceNormalizer._python = _Normalizer()
        return SentenceNormalizer._python
