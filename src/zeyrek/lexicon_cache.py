"""A prebuilt copy of the default lexicon and its stems, so analyzers start fast.

Parsing the text dictionaries and generating the stems of every item takes about a
second. The cache stores the result as columns that load in a few milliseconds.
`CachedLexicon` and `CachedStemTransitions` read it, and create a `DictionaryItem` or
`StemTransition` only when a word needs it. Items added later, with
`MorphAnalyzer.add_dictionary`, are kept as `RootLexicon` keeps them.

The file is built from the text dictionaries with `scripts/build_lexicon_cache.py`
and committed; `test_cache_is_current` fails when it is out of date. It has no
Python objects, so other implementations can read it too.

Layout, all integers little-endian::

    b"ZYLX"  u32 format version  u32 header length  header (UTF-8 JSON)  column data

The header lists each column's `name`, `type`, `count`, `offset` and
`length`, with offsets from the start of the column data. It also has the names of
the attributes, in the order of their bits, and the value of each `SecondaryPos` by
its name, which the graph files use; version 1 had no such map, so only zeyrek
reads it. A `str` column is its
values in UTF-8, separated by NUL bytes. `u64` and `i32` columns are packed arrays.

Item columns, one row per dictionary item in lexicon order: `item_lemma`,
`item_root`, `item_primary_pos` and `item_secondary_pos` (enum values, `""`
for none), `item_pronunciation`, `item_alternative_pronunciations` (joined with
commas), `item_id`, `item_attributes` (bit `i` set for the `i`-th
`RootAttribute`), `item_index` and `item_ref` (the row of the referenced item, or
-1).

Stem columns, one row per stem, in the order the stems are generated from the
items: `stem_surface`, `stem_state` (the id of the root state), `stem_item` (an
item row) and `stem_attributes` (bit `i` set for the `i`-th `PhoneticAttribute`).
"""

import functools
import json
import struct
import sys
from array import array
from pathlib import Path

from zeyrek.attributes import PhoneticAttribute, PrimaryPos, RootAttribute, SecondaryPos
from zeyrek.lexicon import DictionaryItem, RootLexicon
from zeyrek.morphotactics import (
    StemTransition,
    StemTransitionsMapBased,
    TurkishMorphotactics,
)

MAGIC = b"ZYLX"
FORMAT_VERSION = 2
READABLE_VERSIONS = (1, FORMAT_VERSION)
RESOURCES_DIR = Path(__file__).parent / "resources"
CACHE_PATH = RESOURCES_DIR / "tr" / "lexicon.cache"

_ROOT_ATTRIBUTES = tuple(RootAttribute)
_PHONETIC_ATTRIBUTES = tuple(PhoneticAttribute)
_PRIMARY_POS = {pos.value: pos for pos in PrimaryPos}
_SECONDARY_POS = {pos.value or "": pos for pos in SecondaryPos}
_ARRAY_TYPES = {"u64": "Q", "i32": "i"}
_SEPARATOR = "\0"


def _mask(attributes, table) -> int:
    positions = {attribute: i for i, attribute in enumerate(table)}
    mask = 0
    for attribute in attributes:
        mask |= 1 << positions[attribute]
    return mask


@functools.lru_cache(maxsize=1024)
def _unmask(mask: int, table: tuple) -> frozenset:
    return frozenset(attribute for i, attribute in enumerate(table) if mask >> i & 1)


def dump(lexicon: RootLexicon, stems: StemTransitionsMapBased) -> bytes:
    """Serializes a lexicon and the stems generated from it."""
    items = lexicon.items
    rows = {item: row for row, item in enumerate(items)}
    # The stems of one surface are then in the order the analyzer tries them, and
    # the stems of one item in the order `transitions_from_item` returns them.
    generated = [t for item in items for t in stems.transitions_from_item(item)]
    columns: dict[str, tuple[str, list]] = {
        "item_lemma": ("str", [item.lemma for item in items]),
        "item_root": ("str", [item.root for item in items]),
        "item_primary_pos": ("str", [item.primary_pos.value for item in items]),
        "item_secondary_pos": (
            "str",
            [item.secondary_pos.value or "" for item in items],
        ),
        "item_pronunciation": ("str", [item.pronunciation for item in items]),
        "item_alternative_pronunciations": (
            "str",
            [",".join(item.alternative_pronunciations) for item in items],
        ),
        "item_id": ("str", [item.id_ for item in items]),
        "item_attributes": (
            "u64",
            [_mask(item.attributes, _ROOT_ATTRIBUTES) for item in items],
        ),
        "item_index": ("i32", [item.index for item in items]),
        "item_ref": (
            "i32",
            [-1 if item.ref_item is None else rows[item.ref_item] for item in items],
        ),
        "stem_surface": ("str", [t.surface for t in generated]),
        "stem_state": ("str", [t.to_.id_ for t in generated]),
        "stem_item": ("i32", [rows[t.dict_item] for t in generated]),
        "stem_attributes": (
            "u64",
            [_mask(t.attrs, _PHONETIC_ATTRIBUTES) for t in generated],
        ),
    }

    data = bytearray()
    header_columns = []
    for name, (type_, values) in columns.items():
        if type_ == "str":
            if any(_SEPARATOR in value for value in values):
                raise ValueError(f"A value of column {name} contains a NUL character")
            encoded = _SEPARATOR.join(values).encode()
        else:
            packed = array(_ARRAY_TYPES[type_], values)
            if sys.byteorder == "big":
                packed.byteswap()
            encoded = packed.tobytes()
        header_columns.append(
            {
                "name": name,
                "type": type_,
                "count": len(values),
                "offset": len(data),
                "length": len(encoded),
            }
        )
        data += encoded
    header = json.dumps(
        {
            "root_attributes": [attribute.name for attribute in _ROOT_ATTRIBUTES],
            "phonetic_attributes": [
                attribute.name for attribute in _PHONETIC_ATTRIBUTES
            ],
            "secondary_pos": {pos.name: pos.value or "" for pos in SecondaryPos},
            "columns": header_columns,
        },
        ensure_ascii=False,
        indent=1,
    ).encode()
    return MAGIC + struct.pack("<II", FORMAT_VERSION, len(header)) + header + data


def build() -> bytes:
    """Builds the cache from the default text dictionaries."""
    lexicon = RootLexicon.default_text_dictionaries()
    return dump(lexicon, TurkishMorphotactics(lexicon).stem_transitions)


class LexiconCache:
    """The columns of a lexicon cache, with lookups by id, lemma and stem surface."""

    def __init__(self, data: bytes):
        self.data = data
        """The bytes of the cache."""
        if data[:4] != MAGIC:
            raise ValueError("Not a zeyrek lexicon cache")
        version, header_length = struct.unpack_from("<II", data, 4)
        if version not in READABLE_VERSIONS:
            raise ValueError(f"Unsupported lexicon cache version {version}")
        start = 12 + header_length
        header = json.loads(data[12:start])
        if header["root_attributes"] != [a.name for a in _ROOT_ATTRIBUTES] or header[
            "phonetic_attributes"
        ] != [a.name for a in _PHONETIC_ATTRIBUTES]:
            raise ValueError("The lexicon cache was built with other attributes")
        view = memoryview(data)[start:]
        columns = {}
        for column in header["columns"]:
            raw = view[column["offset"] : column["offset"] + column["length"]]
            if column["type"] == "str":
                values = str(raw, "utf8").split(_SEPARATOR) if column["count"] else []
            else:
                values = array(_ARRAY_TYPES[column["type"]])
                values.frombytes(raw)
                if sys.byteorder == "big":
                    values.byteswap()
            if len(values) != column["count"]:
                raise ValueError(f"Column {column['name']} has the wrong length")
            columns[column["name"]] = values
        self.columns = columns
        self.rows_by_id = {id_: row for row, id_ in enumerate(columns["item_id"])}
        self.rows_by_lemma: dict[str, list[int]] = {}
        for row, lemma in enumerate(columns["item_lemma"]):
            self.rows_by_lemma.setdefault(lemma, []).append(row)
        self.stem_rows: dict[str, list[int]] = {}
        for row, surface in enumerate(columns["stem_surface"]):
            self.stem_rows.setdefault(surface, []).append(row)

    @functools.cached_property
    def stem_rows_by_item(self) -> dict[int, list[int]]:
        result: dict[int, list[int]] = {}
        for stem_row, item_row in enumerate(self.columns["stem_item"]):
            result.setdefault(item_row, []).append(stem_row)
        return result

    @functools.cached_property
    def compound_root_rows(self) -> dict[int, list[int]]:
        """The rows of the `Dummy` items that refer to each compound."""
        dummy = _mask({RootAttribute.Dummy}, _ROOT_ATTRIBUTES)
        result: dict[int, list[int]] = {}
        for row, ref in enumerate(self.columns["item_ref"]):
            if ref >= 0 and self.columns["item_attributes"][row] & dummy:
                result.setdefault(ref, []).append(row)
        return result

    def item(self, row: int) -> DictionaryItem:
        """A new `DictionaryItem` for a row, without its `ref_item`."""
        c = self.columns
        alternatives = c["item_alternative_pronunciations"][row]
        return DictionaryItem(
            lemma=c["item_lemma"][row],
            root=c["item_root"][row],
            primary_pos=_PRIMARY_POS[c["item_primary_pos"][row]],
            secondary_pos=_SECONDARY_POS[c["item_secondary_pos"][row]],
            attrs=set(_unmask(c["item_attributes"][row], _ROOT_ATTRIBUTES)),
            pronunciation=c["item_pronunciation"][row],
            index=c["item_index"][row],
            alternative_pronunciations=alternatives.split(",") if alternatives else [],
        )

    def stem_attributes(self, row: int) -> set[PhoneticAttribute]:
        mask = self.columns["stem_attributes"][row]
        return set(_unmask(mask, _PHONETIC_ATTRIBUTES))


@functools.cache
def bundled_cache() -> LexiconCache:
    """The cache in the package, read once and shared by every analyzer."""
    return LexiconCache(CACHE_PATH.read_bytes())


class CachedLexicon(RootLexicon):
    """The default dictionaries, read from the cache.

    The items of the cache are looked up in it, and the ones added with `add` are
    kept in `RootLexicon`'s dictionaries.
    """

    def __init__(self, cache: "LexiconCache | None" = None):
        super().__init__()
        self.cache = cache or bundled_cache()
        self._cached_items: list[DictionaryItem | None] = [None] * len(
            self.cache.rows_by_id
        )

    def cached_item(self, row: int) -> DictionaryItem:
        """The item in a row of the cache, created the first time it is needed, so
        that each item and its `ref_item` stay one object."""
        item = self._cached_items[row]
        if item is None:
            item = self.cache.item(row)
            self._cached_items[row] = item
            ref = self.cache.columns["item_ref"][row]
            if ref >= 0:
                item.ref_item = self.cached_item(ref)
        return item

    def get_item_by_id(self, id_) -> "DictionaryItem | None":
        row = self.cache.rows_by_id.get(id_)
        return super().get_item_by_id(id_) if row is None else self.cached_item(row)

    def get_matching_items(self, lemma: str) -> list[DictionaryItem]:
        rows = self.cache.rows_by_lemma.get(lemma, [])
        cached = [self.cached_item(row) for row in rows]
        return cached + super().get_matching_items(lemma)

    def compound_roots(self, item: DictionaryItem) -> list[DictionaryItem]:
        rows = self.cache.compound_root_rows.get(
            self.cache.rows_by_id.get(item.id_, -1), []
        )
        cached = [self.cached_item(row) for row in rows]
        return cached + super().compound_roots(item)

    def remove(self, item: DictionaryItem):
        if item.id_ in self.cache.rows_by_id:
            raise ValueError(
                f"{item.id_} is in the cache and can't be removed. Load the lexicon "
                "with `RootLexicon.default_text_dictionaries` to remove it."
            )
        super().remove(item)

    def __len__(self):
        return len(self.cache.rows_by_id) + len(self.id_dict)

    @property
    def items(self) -> list[DictionaryItem]:
        cached = [self.cached_item(row) for row in range(len(self._cached_items))]
        return cached + super().items


class CachedStemTransitions(StemTransitionsMapBased):
    """The stems of a `CachedLexicon`, read from its cache.

    The stems of items added later are generated and kept in
    `StemTransitionsMapBased`'s maps.
    """

    def __init__(self, morphotactics: TurkishMorphotactics):
        # Not `super().__init__`, which generates the stems of every item.
        self.lexicon: CachedLexicon = morphotactics.lexicon
        self.morphotactics = morphotactics
        self.multi_stems: dict[str, list[StemTransition]] = {}
        self.single_stems: dict[str, StemTransition] = {}
        self.different_stem_items: dict[DictionaryItem, list[StemTransition]] = {}
        self.ascii_keys: dict[str, dict[str, None]] | None = None
        self.ascii_table_size = 0
        self.cache = self.lexicon.cache
        self._states = {state.id_: state for state in morphotactics.states()}
        self._cached_transitions: dict[int, StemTransition] = {}

    def cached_transition(self, row: int) -> StemTransition:
        """The stem in a row of the cache, created the first time it is needed."""
        transition = self._cached_transitions.get(row)
        if transition is None:
            c = self.cache.columns
            transition = StemTransition(
                self.lexicon.cached_item(c["stem_item"][row]),
                self._states[c["stem_state"][row]],
                self.cache.stem_attributes(row),
                c["stem_surface"][row],
            )
            self._cached_transitions[row] = transition
        return transition

    def surfaces(self) -> list[str]:
        return [*self.cache.stem_rows, *super().surfaces()]

    def surfaces_with_pos(self) -> list[tuple[str, PrimaryPos, SecondaryPos]]:
        # From the cache's columns, without creating the transitions and their items.
        c = self.cache.columns
        primary, secondary = c["item_primary_pos"], c["item_secondary_pos"]
        cached = [
            (surface, _PRIMARY_POS[primary[item]], _SECONDARY_POS[secondary[item]])
            for surface, item in zip(c["stem_surface"], c["stem_item"], strict=True)
        ]
        return cached + super().surfaces_with_pos()

    def transitions_from_stem(self, stem: str) -> list[StemTransition]:
        rows = self.cache.stem_rows.get(stem, [])
        cached = [self.cached_transition(row) for row in rows]
        return cached + super().transitions_from_stem(stem)

    def transitions_from_item(self, dict_item: DictionaryItem) -> list[StemTransition]:
        row = self.cache.rows_by_id.get(dict_item.id_)
        if row is None:
            return super().transitions_from_item(dict_item)
        rows = self.cache.stem_rows_by_item.get(row, [])
        return [self.cached_transition(stem_row) for stem_row in rows]
