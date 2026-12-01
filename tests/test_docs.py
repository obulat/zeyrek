"""Runs the examples in the README and the docs."""

import doctest
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
# Doctest would read the closing fence of a code block as part of the output.
FENCE = re.compile(r"^```.*$", re.MULTILINE)
PAGES = ["README.md", *(f"docs/{page.name}" for page in (ROOT / "docs").glob("*.md"))]


@pytest.mark.parametrize("page", sorted(PAGES))
def test_examples(page):
    text = FENCE.sub("", (ROOT / page).read_text(encoding="utf-8"))
    test = doctest.DocTestParser().get_doctest(text, {}, page, page, 0)
    output = []
    # A failing example shows a diff of its expected and actual output.
    runner = doctest.DocTestRunner(optionflags=doctest.ELLIPSIS | doctest.REPORT_UDIFF)
    if runner.run(test, out=output.append).failed:
        pytest.fail("".join(output), pytrace=False)
