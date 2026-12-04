"""Turkish natural language processing, ported from Zemberek."""

__author__ = """Olga Bulat"""
__email__ = "obulat@gmail.com"
from importlib.metadata import version

__version__ = version("zeyrek")

from .lattice_deasciifier import CircumflexMode, LatticeDeasciifier
from .morphology import MorphAnalyzer, Parse, SentenceAnalysis, WordAnalysis
from .normalization import SentenceNormalizer
from .spelling import SpellChecker

__all__ = [
    "CircumflexMode",
    "DependencyParser",
    "LatticeDeasciifier",
    "MorphAnalyzer",
    "Parse",
    "SentenceAnalysis",
    "SentenceNormalizer",
    "SpellChecker",
    "WordAnalysis",
]


def __getattr__(name: str):
    # The parser's modules are imported when `zeyrek.DependencyParser` is first
    # looked up, so that importing zeyrek takes no longer for those who don't use it.
    if name == "DependencyParser":
        from .dependency import DependencyParser

        return DependencyParser
    raise AttributeError(f"module 'zeyrek' has no attribute {name!r}")
