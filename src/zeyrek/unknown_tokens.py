"""Analyses of tokens that aren't in the lexicon, ported from Zemberek's
`UnidentifiedTokenAnalyzer`: proper nouns and abbreviations written with an
apostrophe, numbers, dates, clock times, percentages, Roman numerals, URLs, emails,
hashtags and mentions.

Zemberek adds a dictionary item for the unknown stem, analyzes the word, then
removes the item again. Here the stem is analyzed with the item directly.
"""

import functools
import re
from importlib import resources

from zeyrek import tr
from zeyrek.attributes import PrimaryPos, RootAttribute, SecondaryPos
from zeyrek.lexicon import DictionaryItem, RootLexicon
from zeyrek.lexicon_helpers import (
    guess_for_abbreviation,
    replace_english_specific_chars,
    to_turkish_letter_pronunciation,
    turkish_numbers_to_string,
)
from zeyrek.morphotactics import StemTransition, TurkishMorphotactics, p3sg
from zeyrek.rulebasedanalyzer import RuleBasedAnalyzer, SingleAnalysis
from zeyrek.tokenization import Token, TokenType

# Zemberek's TextUtil.normalizeApostrophes turns these into "'".
_APOSTROPHES = str.maketrans(dict.fromkeys("`\u0091\u0092´‘’′", "'"))
_LETTERS = set("abcçdefgğhıijklmnoöprsştuüvyzxwqâîû")
_LETTERS |= {tr.upper(letter) for letter in _LETTERS}
_FOREIGN_DIACRITICS = str.maketrans(
    "ÀÁÂÃÄÅÈÉÊËÌÍÎÏÑÒÓÔÕÙÚÛàáâãäåèéêëìíîïñòóôõùúû",
    "AAAAAAEEEEIIIINOOOOUUUaaaaaaeeeeiiiinoooouuu",
)
_ROMAN_NUMERAL = re.compile(
    r"(M{0,3})(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})", re.IGNORECASE
)
_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
# The kinds of numbers, as in Zemberek. A number can be of several kinds: "10.30"
# is a real number and a clock time.
_NUMERALS = [
    (re.compile(r"[+\-]?\d+"), SecondaryPos.Cardinal),
    (re.compile(r"[+\-]?\d+\."), SecondaryPos.Ordinal),
    (re.compile(r"[+\-]?\d+-\d+"), SecondaryPos.Range),
    (re.compile(r"[+\-]?\d+/\d+"), SecondaryPos.Ratio),
    (re.compile(r"[+\-]?\d+[.,]\d+"), SecondaryPos.Real),
    (re.compile(r"[+\-]?%\d+(?:[.,]\d+)?"), SecondaryPos.Percentage),
    (
        re.compile(
            r"(?:(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?|(?:[01]\d|2[0-3]|[1-9])\.[0-5]\d)"
        ),
        SecondaryPos.Clock,
    ),
    (
        re.compile(
            r"(?:0?[1-9]|[12]\d|3[01])([./])(?:0?[1-9]|1[0-2])\1(?:\d{4}|\d{2})"
        ),
        SecondaryPos.Date,
    ),
]
# zeyrek reads "1.000" as "bin", a whole number, where Zemberek reads it as a real
# number that ends in "sıfır".
_THOUSANDS = re.compile(r"[+-]?\d{1,3}(?:\.\d{3})+")
_PROPER = (SecondaryPos.ProperNoun, SecondaryPos.Abbreviation)

_UNITS = ["", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
_TENS = [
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
# The word for the n-th trailing zero: "0" is "sıfır", "100" is "yüz", "1000" is "bin".
_ZEROS = ["sıfır", "yüz", *["bin"] * 3, *["milyon"] * 3, *["milyar"] * 3]

_TOKEN_KINDS = {
    TokenType.Email: SecondaryPos.Email,
    TokenType.URL: SecondaryPos.Url,
    TokenType.HashTag: SecondaryPos.HashTag,
    TokenType.Mention: SecondaryPos.Mention,
    TokenType.Emoji: SecondaryPos.Emoticon,
    TokenType.Emoticon: SecondaryPos.Emoticon,
    TokenType.RomanNumeral: SecondaryPos.RomanNumeral,
    TokenType.Abbreviation: SecondaryPos.Abbreviation,
    TokenType.Date: SecondaryPos.Date,
    TokenType.Time: SecondaryPos.Clock,
}


def normalize_apostrophes(text: str) -> str:
    return text.translate(_APOSTROPHES)


def normalize(text: str) -> str:
    """Lowercases text, as Zemberek's TurkishAlphabet.normalize does.

    Characters other than letters, dots and hyphens become "?".
    """
    lowered = normalize_apostrophes(tr.lower(text))
    return "".join(c if c in _LETTERS or c in ".-" else "?" for c in lowered)


def capitalize(word: str) -> str:
    return tr.upper(word[:1]) + tr.lower(word[1:])


def numeral_ending(number: str) -> str:
    """The last word of how a number is read: "123" is "üç", "12300" is "yüz".

    It's "" when the number doesn't end in a digit.
    """
    zeros = -1
    for char in reversed(number):
        if not "0" <= char <= "9":
            return "sıfır" if zeros >= 0 else ""
        digit = int(char)
        if zeros == -1:
            if digit:
                return _UNITS[digit]
            zeros = 0
        elif digit:
            return _TENS[digit] if zeros == 0 else _ZEROS[zeros]
        else:
            zeros += 1
            if zeros == len(_ZEROS):
                return ""
    return _ZEROS[zeros] if zeros >= 0 else ""


def roman_to_decimal(numeral: str) -> int:
    if not numeral or not _ROMAN_NUMERAL.fullmatch(numeral):
        return -1
    result = previous = 0
    for char in reversed(numeral.upper()):
        value = _ROMAN_VALUES[char]
        result += -value if value < previous else value
        previous = value
    return result


@functools.cache
def ordinals() -> dict[str, str]:
    """The ordinal of each number word: "iki" is "ikinci"."""
    path = resources.files("zeyrek") / "resources/tr/turkish-ordinal-numbers.txt"
    lines = path.read_text(encoding="utf8").splitlines()
    return dict(line.split(":") for line in lines if line)


def _split_numeral(text: str) -> tuple[str, str]:
    """Splits "10'da" or "10da" into the number and its suffixes."""
    if "'" in text:
        stem, _, ending = text.partition("'")
        return stem, ending
    cut = len(text)
    while cut > 0 and text[cut - 1] != "." and not "0" <= text[cut - 1] <= "9":
        cut -= 1
    return text[:cut], text[cut:]


def _guess_pronunciation(stem: str) -> str:
    if tr.contains_vowel(stem):
        return replace_english_specific_chars(stem)
    return to_turkish_letter_pronunciation(stem)


def _guess_stem_pronunciation(raw_stem: str, stem: str, kind: SecondaryPos) -> str:
    """How an unknown stem is read, which decides the vowels of its suffixes.

    Stems with digits, like "S3", are read letter by letter and number by number.
    So is a last part without vowels after a dot, like ".tr" in "meb.gov.tr".
    """
    if kind in _PROPER and any(c.isdigit() for c in raw_stem):
        return to_turkish_letter_pronunciation(tr.lower(raw_stem).replace(".", ""))
    last_dot = raw_stem.rfind(".")
    if 0 <= last_dot < len(raw_stem) - 1:
        last_part = normalize(raw_stem[last_dot + 1 :])
        if last_part and not tr.contains_vowel(last_part):
            prefix = normalize(raw_stem[:last_dot]).replace(".", "")
            return prefix + to_turkish_letter_pronunciation(last_part)
    if kind == SecondaryPos.Abbreviation:
        return guess_for_abbreviation(stem)
    return _guess_pronunciation(stem)


class UnknownTokenAnalyzer:
    def __init__(
        self,
        analyzer: RuleBasedAnalyzer,
        morphotactics: TurkishMorphotactics,
        lexicon: RootLexicon,
    ):
        self.analyzer = analyzer
        self.morphotactics = morphotactics
        self.lexicon = lexicon

    def analyze(self, token: Token) -> list[SingleAnalysis]:
        kind = _TOKEN_KINDS.get(token.type)
        # Zemberek reads only straight apostrophes here, so "Ali’nin" is straightened.
        word = normalize_apostrophes(token.text)
        if kind is None:
            if "?" in word:
                return []
            if any(c.isdigit() for c in word):
                numerals = self._numeral(word)
                if numerals:
                    return numerals
            kind = SecondaryPos.Abbreviation if "." in word else SecondaryPos.ProperNoun
            return self.analyze_word(word, kind)
        if kind == SecondaryPos.RomanNumeral:
            return self._roman_numeral(word)
        if kind in (SecondaryPos.Date, SecondaryPos.Clock):
            return self._numeral(word)
        if kind in (
            SecondaryPos.HashTag,
            SecondaryPos.Email,
            SecondaryPos.Url,
            SecondaryPos.Mention,
        ):
            return self.analyze_word(word, kind)
        letters = "".join(c for c in word if c in _LETTERS)
        if not letters:
            return []
        item = DictionaryItem(word, word, PrimaryPos.Noun, kind, set(), letters, 0)
        return self._with_item(item, word, word)

    def analyze_word(self, word: str, kind: SecondaryPos) -> list[SingleAnalysis]:
        if "'" in word:
            return self._with_apostrophe(word, kind)
        if kind in _PROPER:
            # Unknown capitalized words without an apostrophe aren't proper nouns.
            return []
        return self._without_apostrophe(word, kind)

    def _without_apostrophe(
        self, word: str, kind: SecondaryPos
    ) -> list[SingleAnalysis]:
        normalized = normalize(word.translate(_FOREIGN_DIACRITICS))
        pronunciation = _guess_pronunciation(normalized.replace(".", ""))
        if not tr.contains_vowel(pronunciation):
            return []
        item = DictionaryItem(
            normalized, normalized, PrimaryPos.Noun, kind, set(), pronunciation, 0
        )
        return self._with_item(item, normalized, normalized)

    def _with_apostrophe(self, word: str, kind: SecondaryPos) -> list[SingleAnalysis]:
        index = word.rfind("'")
        if index <= 0 or index == len(word) - 1:
            return []
        stem, ending = word[:index], word[index + 1 :]
        clean_stem = stem.replace("'", "")
        if kind in _PROPER and any(c.isdigit() for c in clean_stem):
            stem_normalized = tr.normalize_circumflex(tr.lower(clean_stem))
        else:
            stem_normalized = normalize(clean_stem)
        stem_normalized = stem_normalized.replace(".", "")
        pronunciation = _guess_stem_pronunciation(clean_stem, stem_normalized, kind)
        if not tr.contains_vowel(pronunciation):
            return []
        lemma = capitalize(stem) if kind in _PROPER else stem
        item = DictionaryItem(
            lemma, stem_normalized, PrimaryPos.Noun, kind, set(), pronunciation, 0
        )
        return self._with_item(
            item, stem_normalized, stem_normalized + normalize(ending)
        )

    def _with_item(
        self, item: DictionaryItem, stem: str, word: str
    ) -> list[SingleAnalysis]:
        """The analyses of a word with this stem, as if the item were in the lexicon."""
        analyses = [a for a in self.analyzer.analyze(word) if a.stem == stem]
        if self.lexicon.get_item_by_id(item.id_) is None:
            root = self.morphotactics.get_root_state(item)
            transition = StemTransition(item, root, surface=stem)
            analyses += self.analyzer.analyze_with_stem(transition, word[len(stem) :])
        return analyses

    def _numeral_lemma(self, lemma: str, ending: str) -> list[SingleAnalysis]:
        if lemma == "dört" and ending and tr.is_vowel(ending[0]):
            lemma = "dörd"
        return [
            a
            for a in self.analyzer.analyze(lemma + ending)
            if a.dict_item.primary_pos == PrimaryPos.Numeral
        ]

    @staticmethod
    def _copy_for(analysis: SingleAnalysis, item: DictionaryItem, stem: str):
        (morpheme, _), *rest = analysis.morphemes
        return analysis._replace(
            dict_item=item, stem=stem, morphemes=[(morpheme, stem), *rest]
        )

    def _numeral(self, text: str) -> list[SingleAnalysis]:
        text = tr.lower(text)
        stem, ending = _split_numeral(text)
        if _THOUSANDS.fullmatch(stem):
            kinds = [SecondaryPos.Cardinal]
            lemma = turkish_numbers_to_string(
                stem.lstrip("+-").replace(".", "")
            ).split()[-1]
        else:
            kinds = [kind for pattern, kind in _NUMERALS if pattern.fullmatch(stem)]
            if stem.endswith("."):
                lemma = ordinals().get(numeral_ending(stem[:-1]), "")
            else:
                lemma = numeral_ending(stem)
        if not kinds or not lemma:
            return []
        ending = normalize(ending)
        results = []
        for kind in kinds:
            reading = lemma
            if (
                kind == SecondaryPos.Clock
                and stem.endswith("00")
                and 4 <= len(stem) <= 5
            ):
                # "10.00" is read "on", not "sıfır".
                reading = numeral_ending(stem[:-3])
            item = DictionaryItem(
                stem, stem, PrimaryPos.Numeral, kind, set(), text + reading, 0
            )
            results += [
                self._copy_for(a, item, stem)
                for a in self._numeral_lemma(reading, ending)
            ]
        return results

    def _roman_numeral(self, text: str) -> list[SingleAnalysis]:
        stem, _, ending = text.partition("'")
        decimal = roman_to_decimal(stem.removesuffix("."))
        if decimal == -1:
            return []
        lemma = numeral_ending(str(decimal))
        if stem.endswith("."):
            lemma = ordinals().get(lemma, "")
        if not lemma:
            return []
        item = DictionaryItem(
            stem,
            stem,
            PrimaryPos.Numeral,
            SecondaryPos.RomanNumeral,
            set(),
            text + lemma,
            0,
        )
        return [
            self._copy_for(a, item, stem)
            for a in self._numeral_lemma(lemma, normalize(ending))
        ]


def should_add_proper_nouns(word: str, analyses: list[SingleAnalysis]) -> bool:
    """Whether "Irak'ta" should get a proper noun reading besides "ırak" + -ta.

    It does when the stem before the apostrophe is a common word.
    """
    index = word.rfind("'")
    if index <= 0 or index == len(word) - 1:
        return False
    stem = normalize(word[:index].replace("'", ""))
    has_common_stem = False
    for analysis in analyses:
        if analysis.dict_item.secondary_pos not in (
            SecondaryPos.NONE,
            SecondaryPos.Time,
        ):
            return False
        if analysis.stem == stem and not analysis.dict_item.has_attribute(
            RootAttribute.CompoundP3sg
        ):
            has_common_stem = True
    return has_common_stem


def analyze_with_apostrophe(
    analyzer: RuleBasedAnalyzer, word: str
) -> list[SingleAnalysis]:
    """Analyzes "Hastanesi'ne" as "hastanesine", keeping the nouns whose stem is the
    part before the apostrophe, or that have P3sg."""
    index = word.rfind("'")
    if index <= 0 or index == len(word) - 1:
        return []
    stem = tr.normalize_circumflex(normalize(word[:index].replace("'", "")))
    return [
        a
        for a in analyzer.analyze(word.replace("'", ""))
        if a.dict_item.primary_pos == PrimaryPos.Noun
        and (a.stem == stem or any(m == p3sg for m, _ in a.morphemes))
    ]
