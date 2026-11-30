"""The search of zeyrek's `RuleBasedAnalyzer`, in Rust."""

Path = tuple[int, list[tuple[int, str]]]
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
        """Loads a lexicon cache, as its bytes, and graph files, each a file name, for
        errors, and its text. Raises `ValueError` if they can't be read."""

    def state_names(self) -> list[str]:
        """The name of each state of the graph, by its index."""

    def paths(self, word: str) -> list[Path]:
        """Every path through the graph that a normalized, lowercase word takes, in
        the order `RuleBasedAnalyzer.search` finds them."""

    def analyze(self, word: str) -> list[Path]:
        """The paths of the analyses that `RuleBasedAnalyzer.analyze` returns: of the
        paths that differ only in their dictionary item, the one whose item has the
        lowest index."""
