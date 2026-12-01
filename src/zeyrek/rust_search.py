"""The search of `RuleBasedAnalyzer` in Rust, from the `zeyrek-core` package.

``pip install zeyrek[fast]`` installs it. The analyzer searches with it when it can:
with the lexicon cache and before any dictionary items are added to the analyzer,
which only the Python search knows about.
"""

import logging

from zeyrek.lexicon import DictionaryItem
from zeyrek.lexicon_cache import CachedStemTransitions
from zeyrek.morphotactics import MorphemeState, TurkishMorphotactics

try:
    import zeyrek_core
except ImportError:
    zeyrek_core = None

logger = logging.getLogger(__name__)

Steps = list[tuple[MorphemeState, str]]
"""Each state a path reaches, starting with the root, and the letters it adds."""


class RustSearch:
    """Finds the paths of a word with zeyrek-core, as `DictionaryItem`s and
    `MorphemeState`s of `morphotactics`."""

    def __init__(self, morphotactics: TurkishMorphotactics, ignore_diacritics: bool):
        self.stems: CachedStemTransitions = morphotactics.stem_transitions
        graph_files = [
            (path.name, path.read_text("utf8")) for path in morphotactics.graph_files
        ]
        data = self.stems.cache.data
        self.analyzer = zeyrek_core.Analyzer(
            data if isinstance(data, bytes) else bytes(data),
            graph_files,
            ignore_diacritics,
        )
        self.states = [
            getattr(morphotactics, name) for name in self.analyzer.state_names()
        ]
        # The morpheme and the part of speech of each state, by its index.
        self.morphemes = [state.morpheme for state in self.states]
        self.pos = [state.morpheme.pos for state in self.states]

    @classmethod
    def load(
        cls, morphotactics: TurkishMorphotactics, ignore_diacritics: bool
    ) -> "RustSearch | None":
        """The search of `morphotactics`, or `None` without zeyrek-core or the
        lexicon cache, or when this zeyrek-core can't read the graph files or the
        cache, which a newer zeyrek may have changed."""
        if zeyrek_core is None or not isinstance(
            morphotactics.stem_transitions, CachedStemTransitions
        ):
            return None
        try:
            return cls(morphotactics, ignore_diacritics)
        except ValueError as e:
            logger.warning("zeyrek-core can't be used, searching in Python: %s", e)
            return None

    @property
    def has_every_stem(self) -> bool:
        """Whether every stem is in the cache: none were added to the analyzer."""
        return not (self.stems.single_stems or self.stems.multi_stems)

    @staticmethod
    def can_search(word: str) -> bool:
        """Whether zeyrek-core can take `word`: it can't take a lone surrogate, which
        has no UTF-8 encoding."""
        try:
            word.encode("utf8")
        except UnicodeEncodeError:
            return False
        return True

    def paths(self, word: str) -> list[tuple[DictionaryItem, Steps]]:
        """Every path of `word`, in the order `RuleBasedAnalyzer.search` finds them."""
        return self._items(self.analyzer.paths(word))

    def analyze(self, word: str) -> "list[tuple[tuple, zeyrek_core.Word]]":
        """The analyses of `word`, without the ones that `_deduplicate` drops. Each
        is the fields of its `SingleAnalysis`, as `analysis_of` makes them, and the
        parts of its disambiguation features that zeyrek-core made."""
        item, morphemes, pos = self.stems.lexicon.cached_item, self.morphemes, self.pos
        analyses = []
        for (
            row,
            stem,
            suffix,
            states,
            surfaces,
            boundaries,
            features,
        ) in self.analyzer.analyze(word):
            # The part of speech of the last inflectional group, as in `analysis_of`.
            last_pos = next(
                (pos[s] for s in states[boundaries[-1] :] if pos[s] is not None),
                "Unknown",
            )
            fields = (
                item(row),
                stem,
                suffix,
                tuple(zip(map(morphemes.__getitem__, states), surfaces, strict=True)),
                tuple(boundaries),
                last_pos,
            )
            analyses.append((fields, features))
        return analyses

    def _items(self, paths) -> list[tuple[DictionaryItem, Steps]]:
        states, items = self.states, self.stems.cache.columns["stem_item"]
        return [
            (
                self.stems.lexicon.cached_item(items[row]),
                [(states[state], surface) for state, surface in steps],
            )
            for row, steps in paths
        ]
