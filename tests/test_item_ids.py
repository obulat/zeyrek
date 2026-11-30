"""Checks that the dictionary items that the code and the morphotactics graph name
are in the default lexicon.

Looking up an id that isn't there returns `None`, and a condition with `None` never
matches, so a misspelled id, or a dictionary entry that changed its part of speech,
would otherwise turn rules off without an error.
"""

import re
from pathlib import Path

import pytest

import zeyrek
from zeyrek.informal_morphotactics import InformalTurkishMorphotactics
from zeyrek.lexicon_cache import CachedLexicon
from zeyrek.morphotactics import TurkishMorphotactics

SOURCE = Path(zeyrek.__file__).parent
POS = "Noun|Verb|Adj|Adv|Pron|Num|Det|Postp|Conj|Interj|Ques|Dup|Punc"
ITEM_ID = re.compile(rf'"([^"\s{{}}]+_(?:{POS})(?:_[A-Za-z]+)?(?:_\d+)?)"')


class RecordingLexicon(CachedLexicon):
    """The default lexicon, which remembers the ids it was asked for and didn't have."""

    def __init__(self):
        super().__init__()
        self.missing: list[str] = []

    def get_item_by_id(self, id_):
        item = super().get_item_by_id(id_)
        if item is None:
            self.missing.append(id_)
        return item


@pytest.mark.parametrize(
    "morphotactics", [TurkishMorphotactics, InformalTurkishMorphotactics]
)
def test_the_graph_names_items_that_are_in_the_lexicon(morphotactics):
    lexicon = RecordingLexicon()
    morphotactics(lexicon)
    assert lexicon.missing == []


def test_the_code_names_items_that_are_in_the_lexicon():
    lexicon = CachedLexicon()
    missing = [
        f"{path.name}:{number}: {id_}"
        for path in sorted(SOURCE.glob("*.py"))
        for number, line in enumerate(path.read_text("utf8").splitlines(), 1)
        for id_ in ITEM_ID.findall(line)
        if lexicon.get_item_by_id(id_) is None
    ]
    assert missing == []
