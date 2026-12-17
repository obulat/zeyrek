import logging
import re
from pathlib import Path

from zeyrek import tr
from zeyrek.attributes import (
    PosInfo,
    PrimaryPos,
    SecondaryPos,
    primary_pos_set,
    secondary_pos_set,
)
from zeyrek.hyphenation import syllables
from zeyrek.numbers import digits_to_words

RESOURCES_DIR = Path(__file__).parent / "resources"

logger = logging.getLogger(__name__)


def load_dict(path):
    result = {}
    with open(path, encoding="utf8") as inf:
        for line in inf:
            if line.strip().startswith("##") or len(line.strip()) == 0:
                continue
            k, v = [_.strip() for _ in line.split("=")]
            result[k] = v
    return result


tr_letter_pron = load_dict(
    RESOURCES_DIR / "tr" / "phonetics" / "turkish-letter-names.txt"
)


def to_turkish_letter_pronunciation(word):
    if bool(re.search(r"\d", word)):
        return to_turkish_letter_pronunciation_with_digit(word)
    result = []
    for i in range(len(word)):
        c = word[i].lower()
        if c == "-":
            continue
        if c in tr_letter_pron:
            if i == len(word) - 1 and c == "k":
                result.append("ka")
            else:
                result.append(tr_letter_pron[c])
        else:
            logger.debug("Cannot guess pronunciation of letter %s in %s", c, word)
    return "".join(result)


# The longest number that has a name. A longer one is read by its last digits, which
# decide the vowels of its suffixes.
_MAX_DIGITS = 18


def to_turkish_letter_pronunciation_with_digit(word):
    """How a word with digits is read: "5g" is "beşge" and "covid19" "covidondokuz"."""
    pieces = [piece for piece in re.split(r"(\d+)", word) if piece]
    result = []
    for i, piece in enumerate(pieces):
        if piece[0].isdecimal():
            result.append(digits_to_words(piece[-_MAX_DIGITS:]))
        elif i < len(pieces) - 1:
            result.append(guess_for_abbreviation(piece))
        elif tr.contains_vowel(piece):
            result.append(replace_english_specific_chars(piece))
        else:
            result.append(to_turkish_letter_pronunciation(piece))
    return "".join(result).replace(" ", "")


def replace_english_specific_chars(word):
    replacement = {"w": "v", "q": "k", "x": "ks", "-": "", "'": ""}
    return "".join([replacement.get(sym, sym) for sym in word])


def guess_for_abbreviation(word):
    """Tries to guess turkish abbreviation pronunciation."""
    if re.search(r"\d", word):
        return to_turkish_letter_pronunciation(word)
    first_two_cons = len(word) > 2 and not tr.contains_vowel(word[:2])
    if not syllables(word, strict=True) or len(word) < 3 or first_two_cons:
        return to_turkish_letter_pronunciation(word)
    else:
        return replace_english_specific_chars(word)


#  A function that parses raw word and metadata information. Represents a single line in dictionary.
def parse_line_data(line):
    from .lexicon import MetaDataId

    word = line.split(" ")[0]
    metadata = {}
    if len(word) == 0:
        raise ValueError(f"Line {line} has no word data")
    meta = line[len(word) :].strip()
    if len(meta) == 0:
        return {"word": word, "metadata": metadata}
    if not meta.startswith("[") or not meta.endswith("]"):
        raise ValueError(
            f"Malformed metadata, missing brackets. Should be: [metadata]. Line: {line}"
        )
    meta = meta[1:-1]
    for chunk in meta.split(";"):
        if ":" not in chunk:
            raise ValueError(
                f"Line {line} has malformed metadata chunk {chunk}. It should have a ':' symbol."
            )
        token_id_str, chunk_data = [_.strip() for _ in chunk.split(":")]
        if len(chunk_data) == 0:
            raise ValueError(
                f"Line {line} has malformed metadata chunk {chunk} with no chunk data available"
            )
        data_id = MetaDataId(token_id_str)
        metadata[data_id] = chunk_data

    return {"word": word, "metadata": metadata}


def is_verb(word):
    return len(word) > 3 and (word.endswith(("mek", "mak"))) and tr.is_lower(word[0])


def without_infinitive(word):
    return word[:-3] if is_verb(word) else word


def infer_primary_pos(word):
    return PrimaryPos.Verb if is_verb(word) else PrimaryPos.Noun


def infer_secondary_pos(word):
    if tr.is_upper(word[0]):
        return SecondaryPos.ProperNoun
    else:
        return SecondaryPos.NONE


def generate_root(word, pos_info, english=False):
    """
    The root of a dictionary word: lowercase, without -mek or -mak for verbs, and
    without apostrophes and dots. Hyphens stay, as in "e-posta". An `english` word,
    with the LocaleEn attribute, is lowercased with English rules.
    """
    if pos_info.primary_pos == PrimaryPos.Punctuation:
        return word
    #  Strip -mek -mak from verbs.
    if pos_info.primary_pos == PrimaryPos.Verb:
        word = without_infinitive(word)
    word = tr.normalize_circumflex(word.lower() if english else tr.lower(word))
    return word.replace("'", "").replace(".", "")


def get_pos_data(pos_str, word):
    if pos_str is None:
        # infer the type
        return PosInfo(infer_primary_pos(word), infer_secondary_pos(word))
    primary_pos = None
    secondary_pos = None
    tokens = [_.strip() for _ in pos_str.split(",")]
    if len(tokens) > 2:
        raise ValueError(f"Only two POS tokens are allowed in data chunk: {pos_str}")
    for token in tokens:
        if token not in primary_pos_set and token not in secondary_pos_set:
            raise ValueError(
                f"Unrecognized pos data [{token}] in data chunk: {pos_str}"
            )

        #  Ques POS causes some trouble here. Because it is defined in both primary and secondary pos.
    for token in tokens:
        if token in primary_pos_set:
            if primary_pos is None:
                primary_pos = PrimaryPos(token)
                continue
            else:
                if pos_str != "Pron,Ques":
                    raise ValueError(f"Multiple primary pos in data chunk: {pos_str}")
                primary_pos = PrimaryPos("Pron")
                secondary_pos = SecondaryPos("Ques")
        elif token in secondary_pos_set:
            if secondary_pos is not None:
                raise ValueError(f"Multiple secondary pos in data chunk: {pos_str}")

            secondary_pos = SecondaryPos(token)  # TODO: Test this works
            continue
    # If there are no primary or secondary pos defined, try to infer them.
    if primary_pos is None:
        primary_pos = infer_primary_pos(word)

    if secondary_pos is None:
        secondary_pos = infer_secondary_pos(word)

    return PosInfo(primary_pos, secondary_pos)
