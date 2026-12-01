"""
Restoring the Turkish letters of text typed without them.

This is a port of Zemberek's `Deasciifier`, which comes from Deniz Yüret's Emacs Turkish
mode through Emre Sevinç's Python version and Ahmet Alp Balkan's Java one. For each
letter that could be a Turkish one (c, g, i, o, s, u and their Turkish forms), it looks
up the letters around it in a table of patterns learned from a corpus, and decides from
the pattern that matches best whether to toggle the letter. The table is in
`resources/deasciifier/patterns.tsv`.
"""

import functools
from importlib import resources

_PATTERNS = resources.files("zeyrek") / "resources" / "deasciifier" / "patterns.tsv"

_ASCIIFY = str.maketrans("çÇğĞöÖıİşŞ", "cCgGoOiIsS")

_TOGGLE_ACCENT = dict(
    zip("cCgGoOuUiIsSçÇğĞöÖüÜıİşŞ", "çÇğĞöÖüÜıİşŞcCgGoOuUiIsS", strict=True)
)

_LOWER_ASCII = {chr(c): chr(c).lower() for c in range(ord("A"), ord("Z") + 1)}
_LOWER_ASCII.update({chr(c): chr(c) for c in range(ord("a"), ord("z") + 1)})

# Before the letter being decided, the context marks a Turkish letter by its ASCII one in
# uppercase. After it, the text isn't deasciified yet, so Turkish letters are read as ASCII.
_CONTEXT_AFTER = dict(
    _LOWER_ASCII, **dict(zip("çÇğĞöÖıİşŞüÜ", "ccggooiissuu", strict=True))
)
_CONTEXT_BEFORE = dict(
    _LOWER_ASCII, **dict(zip("çÇğĞöÖıİşŞüÜ", "CCGGOOIiSSUU", strict=True))
)


@functools.cache
def _patterns() -> dict[str, dict[str, int]]:
    table: dict[str, dict[str, int]] = {}
    with _PATTERNS.open(encoding="utf-8") as f:
        for line in f:
            letter, pattern, rank = line.rstrip("\n").split("\t")
            table.setdefault(letter, {})[pattern] = int(rank)
    return table


def _context(chars: list[str], point: int, size: int) -> str:
    context = [" "] * (2 * size + 1)
    context[size] = "X"

    i = size + 1
    index = point + 1
    while i < len(context) and index < len(chars):
        letter = _CONTEXT_AFTER.get(chars[index])
        i += 1
        index += 1
        if letter is None:
            break
        context[i - 1] = letter
    del context[i:]

    i = size - 1
    index = point - 1
    space = False
    while i >= 0 and index >= 0:
        letter = _CONTEXT_BEFORE.get(chars[index])
        if letter is not None:
            context[i] = letter
            i -= 1
            space = False
        elif not space:
            i -= 1
            space = True
        index -= 1
    return "".join(context)


def _matches(patterns: dict[str, int], context: str, size: int) -> bool:
    rank = 2 * len(patterns)
    for start in range(size + 1):
        for end in range(size + 1, len(context) + 1):
            r = patterns.get(context[start:end])
            if r is not None and abs(r) < abs(rank):
                rank = r
    return rank > 0


def _needs_toggle(chars: list[str], point: int, size: int) -> bool:
    letter = chars[point]
    ascii_letter = letter.translate(_ASCIIFY)
    patterns = _patterns().get(ascii_letter.lower())
    matched = patterns is not None and _matches(
        patterns, _context(chars, point, size), size
    )
    if ascii_letter == "I":
        return not matched if letter == ascii_letter else matched
    return matched if letter == ascii_letter else not matched


def deasciify(text: str, context_size: int = 10) -> str:
    """Restore the Turkish letters of text typed with ASCII letters only.

    Each c, g, i, o, s and u is decided from up to `context_size` letters on each side of
    it. The text isn't checked against a dictionary, so a word can come out wrong.

    >>> from zeyrek.deasciifier import deasciify
    >>> deasciify("Kitabimizdaymis, ogretmenimiz soyledi.")
    'Kitabımızdaymış, öğretmenimiz söyledi.'
    """
    chars = list(text)
    for point, letter in enumerate(chars):
        if letter in _TOGGLE_ACCENT and _needs_toggle(chars, point, context_size):
            chars[point] = _TOGGLE_ACCENT[letter]
    return "".join(chars)
