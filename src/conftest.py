import pytest

from zeyrek import MorphAnalyzer, SpellChecker


@pytest.fixture(scope="session", autouse=True)
def _analyzer(doctest_namespace):
    """Gives the examples in docstrings an `analyzer` and a spell `checker`."""
    analyzer = MorphAnalyzer()
    doctest_namespace["analyzer"] = analyzer
    doctest_namespace["checker"] = SpellChecker(analyzer)
