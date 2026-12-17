import logging
from enum import Enum
from pathlib import Path
from typing import ClassVar

from zeyrek import tr
from zeyrek.attributes import (
    PrimaryPos,
    RootAttribute,
    SecondaryPos,
    infer_morphemic_attributes,
    parse_attr_data,
)
from zeyrek.lexicon_helpers import (
    generate_root,
    get_pos_data,
    guess_for_abbreviation,
    parse_line_data,
    replace_english_specific_chars,
    to_turkish_letter_pronunciation,
    without_infinitive,
)

logger = logging.getLogger(__name__)


class MetaDataId(Enum):
    POS = "P"
    ATTRIBUTES = "A"
    REF_ID = "Ref"
    ROOTS = "Roots"
    PRONUNCIATION = "Pr"
    SUFFIX = "S"
    INDEX = "Index"


def item_id(
    lemma: str,
    primary_pos: PrimaryPos,
    secondary_pos: SecondaryPos | None,
    index: int = 0,
) -> str:
    """The id of a dictionary item, such as `kitap_Noun` or `kimi_Pron_Quant_1`."""
    result = [lemma, primary_pos.value]
    if secondary_pos is not None and secondary_pos != SecondaryPos.NONE:
        result.append(secondary_pos.value)
    if index > 0:
        result.append(str(index))
    return "_".join(result)


def reference_order(item: "DictionaryItem") -> tuple[bool, int, int]:
    """
    The key that sorts the items a compound can end in, best first: nouns before other
    words, and verbs last, so the root of "kuşekmeği" is like "ekmek", not like "ekmek"
    the verb.
    """
    if item.primary_pos == PrimaryPos.Noun:
        part_of_speech = 0 if item.secondary_pos == SecondaryPos.NONE else 1
    else:
        part_of_speech = 3 if item.primary_pos == PrimaryPos.Verb else 2
    return (item.has_attribute(RootAttribute.Dummy), part_of_speech, item.index)


class TextLexiconProcessor:
    """
    Class that processes dictionary lines and returns RootLexicon.
    Main method is ``process_lines``.
    """

    def __init__(self):
        self.lexicon = RootLexicon()
        self.late_entries = []

    def process_lines(self, lines: list[str]) -> "RootLexicon":
        for line in lines:
            line = line.strip()
            if len(line) > 0 and not line.startswith("##"):
                line = line.strip()
                line_data = parse_line_data(line)

                # if a line contains references to other lines, we add them to lexicon later.
                if (
                    MetaDataId.REF_ID not in line_data["metadata"]
                    and MetaDataId.ROOTS not in line_data["metadata"]
                ):
                    dict_item = self._parse_dict_item(line_data)
                    if dict_item is not None:
                        self.lexicon.add(dict_item)
                else:
                    self.late_entries.append(line_data)
        self._process_late_entries()
        return self.lexicon

    def _parse_dict_item(self, line_data: dict) -> "DictionaryItem":
        word = line_data["word"]
        metadata = line_data["metadata"]
        pos_info = get_pos_data(metadata.get(MetaDataId.POS), word)
        attr_data = metadata.get(MetaDataId.ATTRIBUTES)
        english = attr_data is not None and RootAttribute.LocaleEn.name in attr_data
        lower = str.lower if english else tr.lower
        clean_word = generate_root(word, pos_info, english)
        index_str = metadata.get(MetaDataId.INDEX)
        index = 0 if index_str is None else int(index_str)
        pronunciation = metadata.get(MetaDataId.PRONUNCIATION)
        pronunciation_guessed = False
        alternative_pronunciations = []
        secondary_pos = pos_info.secondary_pos
        if pronunciation is None:
            pronunciation_guessed = True
            source = clean_word.replace("-", "") or clean_word
            if pos_info.primary_pos == PrimaryPos.Punctuation:
                pronunciation = "a"
            elif secondary_pos == SecondaryPos.Abbreviation:
                pronunciation = guess_for_abbreviation(source)
            elif tr.contains_vowel(source):
                pronunciation = replace_english_specific_chars(source)
            elif secondary_pos == SecondaryPos.ProperNoun and "y" in source:
                # "Lynn" is read "linn", not letter by letter.
                pronunciation = replace_english_specific_chars(source).replace("y", "i")
            else:
                pronunciation = to_turkish_letter_pronunciation(source)
        else:
            # "AI [Pr:eyay,ai,eya]" can be read in several ways.
            pronunciation, *alternative_pronunciations = [
                part.strip() for part in lower(pronunciation).split(",") if part.strip()
            ]
            if pos_info.primary_pos == PrimaryPos.Verb:
                pronunciation = without_infinitive(pronunciation)
                alternative_pronunciations = [
                    without_infinitive(part) for part in alternative_pronunciations
                ]

        parsed_attributes = (
            parse_attr_data(attr_data) if attr_data is not None else None
        )
        attributes = infer_morphemic_attributes(
            pronunciation, pos_info, parsed_attributes, root=clean_word
        )
        if pronunciation_guessed and (
            secondary_pos in [SecondaryPos.ProperNoun, SecondaryPos.Abbreviation]
        ):
            attributes.add(RootAttribute.PronunciationGuessed)
            # here if there is an item with same lemma and pos values but attributes are different,
            # we increment the index.
        while True:
            id_ = item_id(word, pos_info.primary_pos, secondary_pos, index)
            existing_item = self.lexicon.id_dict.get(id_)

            if existing_item is not None and id_ == existing_item.id_:
                if attributes ^ existing_item.attributes <= {
                    RootAttribute.PronunciationGuessed
                }:
                    logger.warning("Item already defined: %s", existing_item)
                    break
                else:
                    index += 1
            else:
                break
        try:
            return DictionaryItem(
                lemma=word,
                root=clean_word,
                primary_pos=pos_info.primary_pos,
                secondary_pos=secondary_pos,
                attrs=attributes,
                pronunciation=pronunciation,
                index=index,
                alternative_pronunciations=alternative_pronunciations,
            )
        except Exception as e:  # noqa: BLE001 - skip a bad dictionary line and keep loading
            logger.warning("Could not create dictionary item %s/%s: %s", word, index, e)

    def _process_late_entries(self):
        for entry in self.late_entries:
            if MetaDataId.REF_ID in entry["metadata"]:
                reference_id = entry["metadata"].get(MetaDataId.REF_ID)
                if "_" not in reference_id:
                    reference_id = f"{reference_id}_Noun"

                ref_item = self.lexicon.id_dict.get(reference_id)
                if ref_item is None:
                    logger.warning("Cannot find reference item id %s", reference_id)
                item = self._parse_dict_item(entry)
                item.ref_item = ref_item
                self.lexicon.add(item)
            # this is a compound lemma with P3sg in it. Such as atkuyruğu
            if MetaDataId.ROOTS in entry["metadata"]:
                pos_data_str = entry["metadata"].get(MetaDataId.POS)
                pos_info = get_pos_data(pos_data_str, entry["word"])
                item = self.lexicon.id_dict.get(
                    item_id(entry["word"], pos_info.primary_pos, pos_info.secondary_pos)
                )
                if item is None:
                    item = self._parse_dict_item(entry)
                    self.lexicon.add(item)
                r = entry["metadata"].get(MetaDataId.ROOTS)  # at-kuyruk
                root = tr.normalize_circumflex(r.replace("-", ""))  # atkuyruk
                if "-" in r:
                    r = r[r.index("-") + 1 :]
                ref_items = self.lexicon.get_matching_items(
                    r
                )  # check lexicon for [kuyruk]
                if len(ref_items) > 0:
                    ref_item = min(ref_items, key=reference_order)
                    attr_set = ref_item.attributes.copy()
                else:
                    attr_set = infer_morphemic_attributes(root, pos_info, set())
                attr_set.add(RootAttribute.CompoundP3sgRoot)
                if RootAttribute.Ext in item.attributes:
                    attr_set.add(RootAttribute.Ext)
                if RootAttribute.Vulgar in item.attributes:
                    attr_set.add(RootAttribute.Vulgar)
                index = 0
                while (
                    item_id(root, item.primary_pos, item.secondary_pos, index)
                    in self.lexicon.id_dict
                ):
                    index += 1
                # generate a fake lemma for atkuyruk, use kuyruk's attributes.
                # But do not allow voicing.
                fake_root = DictionaryItem(
                    root,
                    root,
                    item.primary_pos,
                    item.secondary_pos,
                    attr_set,
                    root,
                    index,
                )
                fake_root.attributes.add(RootAttribute.Dummy)
                if RootAttribute.Voicing in fake_root.attributes:
                    fake_root.attributes.remove(RootAttribute.Voicing)
                fake_root.ref_item = item
                self.lexicon.add(fake_root)


class DictionaryItem:
    """
    This is a class for dictionary items in Lexicon.
    :param lemma: The exact surface form of the item used in dictionary.
    :type lemma: str
    :param root: Form which will be used during graph generation. Such as,
        dictionary Item [gelmek Verb]'s root is "gel"
    :type root: str
    :param primary_pos: Primary POS information
    :type primary_pos: PrimaryPos
    :param secondary_pos: Secondary POS information
    :type secondary_pos: SecondaryPos
    :param attrs: Attributes that this item carries. Such as voicing or vowel drop.
    :type attrs: RootAttribute
    :param pronunciation: Pronunciations of the item. TODO: This should be
    converted to an actual 'Pronunciation' item
    :type pronunciation: str

    :param index:
    :type: int
    """

    def __init__(
        self,
        lemma: str,
        root: str,
        primary_pos: PrimaryPos,
        secondary_pos: SecondaryPos,
        attrs: set[RootAttribute],
        pronunciation: str,
        index: int,
        alternative_pronunciations: "list[str] | None" = None,
    ):
        """
        :id_(str)is the unique ID of the item. It is generated from Pos and lemma.
        If there are multiple items with same POS and Lemma user needs to add an index for
        distinction. Structure of the ID: lemma_POS or lemma_POS_index
        """
        self.pronunciation = pronunciation
        # Other ways to read the word, which its suffixes can follow too.
        self.alternative_pronunciations = alternative_pronunciations or []
        self.lemma = lemma
        self.primary_pos = primary_pos
        self.secondary_pos = secondary_pos
        # normalized_lemma: if this is a Verb, removes -mek -mak suffix. Otherwise, returns the `lemma`
        self.normalized_lemma = (
            self.lemma[:-3] if self.primary_pos == PrimaryPos.Verb else self.lemma
        )
        self.attributes = attrs
        self.root = root
        self.index = index
        self.id_ = self.generate_id()
        self.ref_item: DictionaryItem | None = None

    def __str__(self):
        return f"{self.lemma} [P:{self.primary_pos.value}]"

    def __repr__(self):
        return f"DictionaryItem({self.id_})"

    def has_any_attribute(self, root_attrs: list[RootAttribute]):

        return bool(set(root_attrs) & self.attributes)

    def has_attribute(self, attr: RootAttribute):
        return attr in self.attributes

    def generate_id(self) -> str:
        return item_id(self.lemma, self.primary_pos, self.secondary_pos, self.index)

    def __hash__(self):
        return hash((self.id_, self.lemma, self.index))

    def __eq__(self, other):
        return (
            self.id_ == other.id_
            and self.lemma == other.lemma
            and self.index == other.index
        )


class RootLexicon:
    RESOURCES_DIR = Path(__file__).parent / "resources"
    DEFAULT_DICTIONARY_RESOURCES: ClassVar[list[str]] = [
        "tr/master-dictionary.dict",
        "tr/non-tdk.dict",
        "tr/proper.dict",
        "tr/proper-from-corpus.dict",
        "tr/abbreviations.dict",
        "tr/person-names.dict",
    ]

    def __init__(self):
        self.item_set: dict[DictionaryItem, None] = {}
        self.id_dict: dict[str, DictionaryItem] = {}
        self.item_dict: dict[str, list[DictionaryItem]] = {}
        self.compound_root_dict: dict[str, list[DictionaryItem]] = {}

    def add_lexicon(self, additional_lexicon: "RootLexicon"):
        for dict_item in additional_lexicon.items:
            self.add(dict_item)

    def add_dictionary_from_path(self, path_to_dictionary: str) -> "RootLexicon":
        # TODO: Add error checking
        dictionary_lines = (
            Path(path_to_dictionary).read_text(encoding="utf8").split("\n")
        )
        processor = TextLexiconProcessor()
        lexicon_from_path = processor.process_lines(dictionary_lines)
        self.add_lexicon(lexicon_from_path)
        return lexicon_from_path

    @classmethod
    def default_text_dictionaries(cls) -> "RootLexicon":
        lines = []
        for resource in cls.DEFAULT_DICTIONARY_RESOURCES:
            dict_path = cls.RESOURCES_DIR / resource
            new_lines = Path(dict_path).read_text(encoding="utf8").split("\n")
            lines.extend(new_lines)
        processor = TextLexiconProcessor()
        return processor.process_lines(lines)

    @classmethod
    def from_lines(cls, lines: list[str]) -> "RootLexicon":
        processor = TextLexiconProcessor()
        return processor.process_lines(lines)

    def add(self, item: DictionaryItem):
        existing = self.get_item_by_id(item.id_)
        if existing is not None:
            logger.warning("Duplicated item %s with %s", item, existing)
            return
        self.item_set[item] = None
        self.id_dict[item.id_] = item
        if item.lemma in self.item_dict:
            self.item_dict[item.lemma].append(item)
        else:
            self.item_dict[item.lemma] = [item]
        if item.ref_item is not None and item.has_attribute(RootAttribute.Dummy):
            self.compound_root_dict.setdefault(item.ref_item.id_, []).append(item)

    def get_matching_items(self, lemma: str) -> list[DictionaryItem]:
        return self.item_dict.get(lemma, [])

    def compound_roots(self, item: DictionaryItem) -> list[DictionaryItem]:
        """The `Dummy` items that refer to a compound, such as "zeytinyağ" for
        "zeytinyağı"."""
        return self.compound_root_dict.get(item.id_, [])

    def get_item_by_id(self, id_) -> "DictionaryItem | None":
        return self.id_dict.get(id_)

    def remove(self, item: DictionaryItem):
        self.item_dict.get(item.lemma)  # TODO: test if works
        self.id_dict.pop(item.id_)
        del self.item_set[item]

    def __len__(self):
        """The number of items, as Zemberek's `RootLexicon.size` counts them."""
        return len(self.id_dict)

    @property
    def items(self) -> list[DictionaryItem]:
        return list(self.item_set)
