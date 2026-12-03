"""
Splitting Turkish words into syllables, and hyphenating them.

This is a port of Zemberek's `TurkishSyllableExtractor` and `TurkishHyphenator`. A word
is split by the rules of Turkish syllables, in which a syllable has one vowel and
usually starts with at most one consonant. Words that don't follow them, mostly
loanwords, can't be split and get no syllables:

- words whose first syllable starts with two consonants and ends in one, such as
  "tren" and "kral" ("kredi" is "kre" and "di"), and words that start with three,
  such as "strateji";
- words that end in three consonants, such as "world" and "tekst", or have four
  together, such as "ekstra";
- words without a vowel, such as "2023".

Anything that isn't a vowel counts as a consonant, so digits and punctuation stay in
the syllable next to them: "kitap." is "ki" and "tap.". Each function takes `strict`,
for Zemberek's `STRICT` extractor and hyphenator, in which no syllable can end in two
consonants, so "kart", "türkçe" and "kontrol" can't be split either.
"""

from zeyrek.tr import is_vowel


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


def syllable_boundaries(word: str, strict: bool = False) -> list[int]:
    """The index in `word` where each of its syllables starts.

    Returns [] if the word can't be split into syllables.

    >>> from zeyrek.hyphenation import syllable_boundaries
    >>> syllable_boundaries("merhaba")
    [0, 3, 5]
    >>> syllable_boundaries("tren")
    []
    """
    starts = []
    end = len(word)
    while end > 0:
        length = _last_syllable_length(word, end, strict)
        if length == -1:
            return []
        end -= length
        starts.append(end)
    return starts[::-1]


def syllables(word: str, strict: bool = False) -> list[str]:
    """The syllables of a word.

    Returns [] if the word can't be split. With `strict`, no syllable can end in two
    consonants.

    >>> from zeyrek.hyphenation import syllables
    >>> syllables("İstanbul")
    ['İs', 'tan', 'bul']
    >>> syllables("türkçe"), syllables("türkçe", strict=True)
    (['türk', 'çe'], [])
    """
    starts = syllable_boundaries(word, strict)
    ends = [*starts[1:], len(word)] if starts else []
    return [word[start:end] for start, end in zip(starts, ends, strict=True)]


def split_index(word: str, space: int, strict: bool = False) -> int:
    """Where to break a word at the end of a line with `space` characters left.

    Returns the length of the word if it fits in `space`. Otherwise, returns the end of
    the longest run of whole syllables that leaves a character for the hyphen, or -1 if
    not even the first syllable does, or if the word can't be split into syllables.

    >>> from zeyrek.hyphenation import split_index
    >>> word = "merhaba"
    >>> split_index(word, 6), split_index(word, 4), split_index(word, 3)
    (5, 3, -1)
    >>> index = split_index(word, 6)
    >>> word[:index] + "-", word[index:]
    ('merha-', 'ba')
    """
    if space >= len(word):
        return len(word)
    index = -1
    for end in syllable_boundaries(word, strict)[1:]:
        if end >= space:
            break
        index = end
    return index
