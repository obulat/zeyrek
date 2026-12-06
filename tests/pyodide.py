"""Marks for the tests that can't run in Pyodide, the Python of the browser, which
starts neither threads nor processes."""

import sys

import pytest

IN_PYODIDE = sys.platform == "emscripten"

needs_threads = pytest.mark.skipif(IN_PYODIDE, reason="Pyodide can't start threads")
needs_processes = pytest.mark.skipif(IN_PYODIDE, reason="Pyodide can't start processes")
