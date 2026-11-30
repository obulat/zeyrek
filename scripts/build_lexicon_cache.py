"""Rebuilds the lexicon cache from the text dictionaries in `zeyrek/resources/tr`.

Run it after changing a dictionary, or code that parses dictionaries or generates
stems: ``uv run scripts/build_lexicon_cache.py``.
"""

from zeyrek import lexicon_cache

lexicon_cache.CACHE_PATH.write_bytes(lexicon_cache.build())
print(f"Wrote {lexicon_cache.CACHE_PATH}")
