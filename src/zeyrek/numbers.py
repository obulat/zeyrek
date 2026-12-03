"""
Turkish numbers in words and in digits.

This is a port of Zemberek's `TurkishNumbers` and `TurkishTextToNumberConverter`. It
writes numbers from -999,999,999,999,999,999 to 999,999,999,999,999,999 in words and
reads them back, and returns -1 or raises `ValueError` where Zemberek returns -1 or
throws.
"""

import functools
import re
from collections.abc import Iterable
from importlib import resources

MAX_NUMBER = 999_999_999_999_999_999
MIN_NUMBER = -MAX_NUMBER

ONES = ["", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
TENS = [
    "",
    "on",
    "yirmi",
    "otuz",
    "kırk",
    "elli",
    "altmış",
    "yetmiş",
    "seksen",
    "doksan",
]
_POWERS = ["", "bin", "milyon", "milyar", "trilyon", "katrilyon"]

_WORD_VALUES = {
    "sıfır": 0,
    **{word: value for value, word in enumerate(ONES) if word},
    **{word: value * 10 for value, word in enumerate(TENS) if word},
    "yüz": 100,
    **{word: 1000**power for power, word in enumerate(_POWERS) if word},
    # Zemberek also reads this common misspelling of "altmış".
    "atmış": 60,
}

# Java's Long.parseLong: an optional sign, then decimal digits of any script.
_LONG = re.compile(r"[+-]?\d+")
_LONG_MAX = 2**63 - 1

# Java's CASE_INSENSITIVE folds only ASCII, so "ı" and "İ" aren't "I".
_ROMAN_NUMERAL = re.compile(
    r"(M{0,3})(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})",
    re.IGNORECASE | re.ASCII,
)
_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


@functools.cache
def _ordinals() -> dict[str, str]:
    path = resources.files("zeyrek") / "resources/tr/turkish-ordinal-numbers.txt"
    lines = path.read_text(encoding="utf8").splitlines()
    return dict(line.split(":") for line in lines if line)


def _parse_long(text: str) -> int:
    if not _LONG.fullmatch(text):
        raise ValueError(f"Not a number: {text!r}")
    number = int(text)
    if not -_LONG_MAX - 1 <= number <= _LONG_MAX:
        raise ValueError(f"Number is too large: {text}")
    return number


def _three_digits(number: int) -> list[str]:
    hundreds, rest = divmod(number, 100)
    words = []
    if hundreds:
        words += [ONES[hundreds], "yüz"] if hundreds > 1 else ["yüz"]
    return words + [word for word in (TENS[rest // 10], ONES[rest % 10]) if word]


def to_words(number: int) -> str:
    """Writes a number in Turkish words.

    Negative numbers start with "eksi". 1000 is "bin", not "bir bin", but 101,000 is
    "yüz bir bin".

    >>> to_words(1_234_567)
    'bir milyon iki yüz otuz dört bin beş yüz altmış yedi'
    >>> to_words(1001), to_words(-105)
    ('bin bir', 'eksi yüz beş')

    Raises:
        ValueError: The number is beyond ±999,999,999,999,999,999.
    """
    if number == 0:
        return "sıfır"
    if not MIN_NUMBER <= number <= MAX_NUMBER:
        raise ValueError(f"Number is out of bounds: {number}")
    groups = []
    rest = abs(number)
    for power in _POWERS:
        rest, group = divmod(rest, 1000)
        if group == 1 and power == "bin":
            groups.append(["bin"])
        elif group:
            groups.append(_three_digits(group) + ([power] if power else []))
    words = [word for group in reversed(groups) for word in group]
    return " ".join(["eksi", *words] if number < 0 else words)


def digits_to_words(digits: str) -> str:
    """Reads a string of digits, with an optional sign, in Turkish words.

    Unlike `to_words`, it reads each leading zero as "sıfır", as in a phone number. A
    "+" at the start is dropped.

    >>> digits_to_words("1990")
    'bin dokuz yüz doksan'
    >>> digits_to_words("0050")
    'sıfır sıfır elli'

    Raises:
        ValueError: After the leading zeros, the string isn't an integer within
            ±999,999,999,999,999,999.
    """
    digits = digits.removeprefix("+")
    rest = digits.lstrip("0")
    words = ["sıfır"] * (len(digits) - len(rest))
    if rest:
        words.append(to_words(_parse_long(rest)))
    return " ".join(words)


def ordinal(word: str) -> str | None:
    """The ordinal of a number word, or None if it isn't one.

    >>> ordinal("dört"), ordinal("yüz")
    ('dördüncü', 'yüzüncü')

    Like Zemberek, it has no ordinal for "milyon": its table has one for "milyonun".
    """
    return _ordinals().get(word)


def ordinal_to_words(number: str) -> str:
    """Reads an ordinal number, such as "101.", in Turkish words.

    The dot at the end is optional. If there is one, everything from the first dot on
    is dropped, so "1.5." is "birinci".

    >>> ordinal_to_words("101.")
    'yüz birinci'
    >>> ordinal_to_words("2000")
    'iki bininci'

    Raises:
        ValueError: The number isn't an integer within ±999,999,999,999,999,999, or
            it ends in "milyon", for which Zemberek has no ordinal.
    """
    if number.endswith("."):
        number = number.partition(".")[0]
    *words, last = to_words(_parse_long(number)).split(" ")
    last_ordinal = ordinal(last)
    if last_ordinal is None:
        raise ValueError(f"No ordinal for {last!r}")
    return " ".join([*words, last_ordinal])


def number_word_value(word: str) -> int:
    """The value of a single number word, such as "yedi" or "milyon".

    The word must be lowercase, without spaces.

    >>> number_word_value("milyon")
    1000000

    Raises:
        ValueError: The word isn't a number word.
    """
    value = _WORD_VALUES.get(word)
    if value is None:
        raise ValueError(f"Not a number word: {word!r}")
    return value


# Which state each kind of word leads to, from the states it can follow.
_NEXT_STATE = {
    "one": {
        "start": "ones1",
        "tens1": "ones3",
        "tens2": "ones4",
        "hundreds1": "ones4",
        "tens3": "ones5",
        "hundreds2": "ones5",
        "thousand": "ones5",
    },
    "two_to_nine": {
        "start": "ones2",
        "tens1": "ones3",
        "tens2": "ones4",
        "hundreds1": "ones4",
        "tens3": "ones5",
        "hundreds2": "ones5",
        "thousand": "ones6",
    },
    "tens": {
        "start": "tens1",
        "hundreds1": "tens2",
        "hundreds2": "tens3",
        "thousand": "tens3",
    },
    "hundred": {
        "start": "hundreds1",
        "ones2": "hundreds1",
        "thousand": "hundreds2",
        "ones6": "hundreds2",
    },
    "thousand": dict.fromkeys(
        ["start", "ones2", "ones3", "ones4", "tens1", "tens2", "hundreds1"],
        "thousand",
    ),
    "million_or_more": dict.fromkeys(
        ["ones1", "ones2", "ones3", "ones4", "tens1", "tens2", "hundreds1"],
        "start",
    ),
}


class _Reader:
    """Zemberek's state machine for reading number words, by the kind of each word."""

    def __init__(self):
        self.state = "start"
        self.total = 0
        self.group = 0
        self.last_power = 0

    def _add_to_total(self, power: int):
        self.total += self.group * power if self.group else power
        self.group = 0

    def read(self, value: int) -> bool:
        if value == 0:
            if self.state != "start" or self.total:
                return False
            self.state = "end"
            return True
        if value < 10:
            kind = "one" if value == 1 else "two_to_nine"
        elif value < 100:
            kind = "tens"
        elif value == 100:
            kind = "hundred"
        elif value == 1000:
            kind = "thousand"
        else:
            kind = "million_or_more"
        state = _NEXT_STATE[kind].get(self.state)
        if state is None:
            return False
        if kind == "hundred":
            self.group = self.group * 100 if self.group else 100
        elif kind == "thousand":
            self._add_to_total(value)
        elif kind == "million_or_more":
            # Each power must be smaller than the one before: no "milyar" or a second
            # "milyon" after "milyon".
            if self.last_power and self.last_power <= value:
                return False
            self.last_power = value
            self._add_to_total(value)
        else:
            self.group += value
        self.state = state
        return True


def to_number(text: str | Iterable[str] | None) -> int:
    """Reads a number written in Turkish words, or returns -1 if it can't.

    The text is split at spaces. A list of words is read as it is. The words must be
    lowercase and must make a number as it's written: "bir bin" and "on on" are -1.
    Negative numbers aren't read.

    >>> to_number("iki bin üç yüz kırk beş")
    2345
    >>> to_number(["seksen", "iki", "milyon", "iki"])
    82000002
    >>> to_number("bir bin"), to_number("bir armut"), to_number("")
    (-1, -1, -1)
    """
    if text is None:
        return -1
    words = (
        [word for word in text.split(" ") if word] if isinstance(text, str) else text
    )
    reader = _Reader()
    read_any = False
    for word in words:
        value = _WORD_VALUES.get(word)
        if value is None or not reader.read(value):
            return -1
        read_any = True
    return reader.total + reader.group if read_any else -1


def replace_number_words(
    words: Iterable[str], separate_connected: bool = False
) -> list[str]:
    """Replaces each number word in a list of words with its value in digits.

    With `separate_connected`, it also separates the other words with
    `separate_connected_numbers`, but leaves the separated words in letters, as
    Zemberek does.

    >>> replace_number_words(["saat", "on", "iki", "otuz", "beş"])
    ['saat', '10', '2', '30', '5']
    >>> replace_number_words(["oniki", "on"], separate_connected=True)
    ['on', 'iki', '10']
    """
    result = []
    for word in words:
        value = _WORD_VALUES.get(word)
        if value is not None:
            result.append(str(value))
        elif separate_connected:
            result += separate_connected_numbers(word)
        else:
            result.append(word)
    return result


def separate_connected_numbers(word: str) -> list[str]:
    """Separates number words written together, such as "onikibin".

    A word that isn't made only of number words is returned as it is.

    >>> separate_connected_numbers("onikibinaltıyüz")
    ['on', 'iki', 'bin', 'altı', 'yüz']
    >>> separate_connected_numbers("ikiiii")
    ['ikiiii']
    """
    words = []
    start = 0
    for end in range(1, len(word) + 1):
        if word[start:end] in _WORD_VALUES:
            words.append(word[start:end])
            start = end
    if not words or start != len(word):
        return [word]
    return words


def separate_numbers(text: str) -> list[str]:
    """Splits text into runs of digits and runs of other characters, without the spaces.

    Only the ASCII digits 0 to 9 count as digits.

    >>> separate_numbers("1A12'ye")
    ['1', 'A', '12', "'ye"]
    """
    return re.findall(r"[0-9]+|[^ 0-9]+", text)


def has_number(text: str) -> bool:
    """Whether the text has one of the ASCII digits 0 to 9.

    >>> has_number("F16")
    True
    """
    return any("0" <= char <= "9" for char in text)


def has_only_number(text: str) -> bool:
    """Whether the text is made only of the ASCII digits 0 to 9, and isn't empty.

    >>> has_only_number("0123"), has_only_number("12a"), has_only_number("")
    (True, False, False)
    """
    return bool(text) and all("0" <= char <= "9" for char in text)


def roman_to_decimal(numeral: str | None) -> int:
    """The value of a Roman numeral from I to MMMCMXCIX, or -1 if it isn't one.

    Lowercase numerals are read too, but not those with the Turkish "ı" or "İ".

    >>> roman_to_decimal("MCMLXXXVII"), roman_to_decimal("xxiv")
    (1987, 24)
    >>> roman_to_decimal("IIII")
    -1
    """
    if not numeral or not _ROMAN_NUMERAL.fullmatch(numeral):
        return -1
    result = previous = 0
    for char in reversed(numeral.upper()):
        value = _ROMAN_VALUES[char]
        result += -value if value < previous else value
        previous = value
    return result
