import pytest

from zeyrek import DependencyParser, MorphAnalyzer, SpellChecker


@pytest.fixture(scope="session", autouse=True)
def _analyzer(doctest_namespace):
    """Gives the examples in docstrings an `analyzer`, a spell `checker` and a
    dependency `parser`."""
    analyzer = MorphAnalyzer()
    doctest_namespace["analyzer"] = analyzer
    doctest_namespace["checker"] = SpellChecker(analyzer)
    doctest_namespace["parser"] = DependencyParser(analyzer)
