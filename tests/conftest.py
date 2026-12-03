import pytest


@pytest.fixture(autouse=True)
def _rust_by_default(request, monkeypatch):
    """
    The `test_rust_*` modules compare `zeyrek.MorphAnalyzer()`, which runs in Rust,
    with the analyzer in Python, so `ZEYREK_PURE_PYTHON` set in the environment
    mustn't turn the Rust one into Python too.
    """
    if request.module.__name__.rpartition(".")[2].startswith("test_rust_"):
        monkeypatch.delenv("ZEYREK_PURE_PYTHON", raising=False)
