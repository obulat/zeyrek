vowels_lower = "aeıioöuüâîû"
vowels_upper = "AEIİOÖUÜÂÎÛ"
all_lower = "abcçdefgğhıijklmnoöprsştuüvyzxwqâîû"
all_upper = "ABCÇDEFGĞHIİJKLMNOÖPRSŞTUÜVYZXWQÂÎÛ"
consonants_lower = "bcçdfgğhjklmnprsştvyzxwq"
consonants_upper = "BCÇDFGĞHJKLMNPRSŞTVYZXWQ"
voiceless_consonants = "çfhkpsşt"
all_lower_set = {
    "û",
    "r",
    "h",
    "z",
    "s",
    "i",
    "ü",
    "d",
    "ı",
    "ç",
    "ö",
    "ğ",
    "î",
    "g",
    "w",
    "k",
    "b",
    "c",
    "f",
    "y",
    "p",
    "u",
    "ş",
    "l",
    "n",
    "e",
    "o",
    "a",
    "j",
    "m",
    "x",
    "t",
    "q",
    "â",
    "v",
}
vowels_lower_set = {"î", "û", "e", "o", "ı", "a", "i", "ü", "â", "ö", "u"}
vowels_upper_set = {"İ", "Ö", "I", "Ü", "Û", "Â", "Î", "E", "A", "O", "U"}
consonants_lower_set = {
    "r",
    "h",
    "z",
    "s",
    "d",
    "ç",
    "ğ",
    "g",
    "w",
    "k",
    "b",
    "c",
    "f",
    "y",
    "p",
    "ş",
    "l",
    "n",
    "j",
    "m",
    "x",
    "t",
    "q",
    "v",
}
consonants_upper_set = {
    "H",
    "B",
    "T",
    "V",
    "X",
    "N",
    "W",
    "F",
    "S",
    "Ş",
    "L",
    "R",
    "Q",
    "K",
    "C",
    "M",
    "J",
    "Ğ",
    "D",
    "Y",
    "Ç",
    "Z",
    "P",
    "G",
}
consonants_voiceless_set = {"ş", "k", "h", "ç", "s", "t", "f", "p"}
consonants_voiceless_stop_set = {"ç", "k", "p", "t"}
consonants_voiced_stop_set = {"c", "g", "b", "d"}

vowels_back_set = {"a", "ı", "o", "u"}  # TODO: sapkalilar?
vowels_rounded_set = {"o", "u", "ö", "ü", "û"}

lower_to_upper = str.maketrans(all_lower, all_upper)
upper_to_lower = str.maketrans(all_upper, all_lower)
voicing = str.maketrans("çgkpt", "cğğbd")
devoicing = str.maketrans("bcdgğ", "pçtkk")

single_map = str.maketrans(
    """‚ƒ„†ˆ‹‘’“”•–—˜›""",  # <1>
    """'f"*^<''""---~>""",
)

multi_map = str.maketrans(
    {  # <2>
        "€": "<euro>",
        "…": "...",
        "Œ": "OE",
        "™": "(TM)",
        "œ": "oe",
        "‰": "<per mille>",
        "‡": "**",
    }
)

multi_map.update(single_map)  # <3>


def dewinize(txt):
    """Replace Win1252 symbols with ASCII chars or sequences"""
    return txt.translate(multi_map)  # <4>


def voice(letter):
    return letter.translate(voicing)


def devoice(letter):
    return letter.translate(devoicing)


def lower(word) -> str:
    return word.translate(upper_to_lower)


def upper(word) -> str:
    return word.translate(lower_to_upper)


def is_upper(symbol) -> bool:
    if len(symbol) > 1:
        raise ValueError(f"Is upper argument can only be one symbol, not {symbol}")
    return symbol in all_upper  # TODO: create set


def is_lower(symbol) -> bool:
    if len(symbol) > 1:
        raise ValueError(f"Is lower argument can only be one symbol, not {symbol}")
    return symbol in all_lower_set


def get_last_vowel(word):
    for letter in reversed(word):
        if letter in vowels_lower_set:
            return letter
    return None


def contains_vowel(word):
    return any(letter in vowels_lower_set for letter in word)


def vowel_count(word):
    return sum(1 for _ in word if _ in vowels_lower_set or _ in vowels_upper_set)


def is_vowel(symbol):
    return symbol in vowels_lower_set or symbol in vowels_upper_set


def is_voiceless_stop_consonant(symbol):
    symbol = lower(symbol)
    return symbol in consonants_voiceless_stop_set


circumflex = "âîûÂÎÛ"
noncircumflex = "aiuAIU"
decircumflex = str.maketrans(circumflex, noncircumflex)


def normalize_circumflex(word):
    return word.translate(decircumflex)


turkish_to_ascii = str.maketrans("çÇğĞıİöÖşŞüÜâîûÂÎÛ", "cCgGiIoOsSuUaiuAIU")
# Each letter and the same letter with its diacritic added or removed: "c" and "ç".
ascii_equal = dict(
    zip("cCgGiIoOsSuUçÇğĞıİöÖşŞüÜ", "çÇğĞıİöÖşŞüÜcCgGiIoOsSuU", strict=True)
)


def to_ascii(word: str) -> str:
    """Writes a word without Turkish letters: "çocuğu" is "cocugu"."""
    return word.translate(turkish_to_ascii)


def contains_ascii_related(word: str) -> bool:
    """Whether the word has a letter that is written differently without diacritics."""
    return any(letter in ascii_equal for letter in word)


def is_ascii_equal(letter: str, other: str) -> bool:
    """Whether two letters are the same letter with or without diacritics: "s" and "ş"."""
    return letter == other or ascii_equal.get(letter) == other


def starts_with_ignore_diacritics(word: str, prefix: str) -> bool:
    """Whether the word starts with the prefix, ignoring diacritics: "kışı" and "kis"."""
    return len(word) >= len(prefix) and all(
        is_ascii_equal(letter, other)
        for letter, other in zip(word, prefix, strict=False)
    )


def _last_syllable_length(word: str, end: int, strict: bool) -> int:
    """The length of the syllable that ends at `end`, or -1 if there isn't one."""
    if end == 0:
        return -1
    if is_vowel(word[end - 1]):
        if end == 1 or is_vowel(word[end - 2]):
            return 1
        if end == 2:
            return 2
        if end == 3 and not is_vowel(word[0]):
            return 3
        return 2
    if end == 1:
        return -1
    if is_vowel(word[end - 2]):
        if end == 2 or is_vowel(word[end - 3]):
            return 2
        if end == 3 or is_vowel(word[end - 4]):
            return 3
        # The word starts with two consonants, as in "tren".
        return -1 if end == 4 else 3
    if strict or end == 2 or not is_vowel(word[end - 3]):
        return -1
    return 4 if end > 3 and not is_vowel(word[end - 4]) else 3


def syllables(word: str, strict: bool = False) -> list[str]:
    """Splits a word into syllables, or returns [] if it can't be split.

    In strict mode, words that end in two consonants, like "kart", can't be split.
    """
    result = []
    end = len(word)
    while end > 0:
        length = _last_syllable_length(word, end, strict)
        if length == -1:
            return []
        result.append(word[end - length : end])
        end -= length
    return result[::-1]
