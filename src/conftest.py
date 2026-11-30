import pytest

from zeyrek import MorphAnalyzer


@pytest.fixture(scope="session", autouse=True)
def _analyzer(doctest_namespace):
    """Gives the examples in docstrings an `analyzer`."""
    doctest_namespace["analyzer"] = MorphAnalyzer()
