"""Analyses of tokens that aren't in the lexicon, ported from Zemberek's
`UnidentifiedTokenAnalyzer`: proper nouns and abbreviations written with an
apostrophe, numbers, dates, clock times, percentages, Roman numerals, URLs, emails,
hashtags and mentions.

Zemberek adds a dictionary item for the unknown stem, analyzes the word and removes
the item. zeyrek analyzes the stem with the item without adding it.
"""

import re

from zeyrek import tr
from zeyrek.attributes import PrimaryPos, RootAttribute, SecondaryPos
from zeyrek.lexicon import DictionaryItem, RootLexicon
from zeyrek.lexicon_helpers import (
    guess_for_abbreviation,
    replace_english_specific_chars,
    to_turkish_letter_pronunciation,
)
from zeyrek.morphotactics import StemTransition, TurkishMorphotactics, p3sg
from zeyrek.numbers import ONES, TENS, ordinal, roman_to_decimal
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
# Zemberek's number patterns. A number can match several: "10.30" is a real number
# and a clock time.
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
# Turkish separates thousands with dots, so "1.000" is "bin". Zemberek reads it as a
# real number that ends in "sıfır".
_THOUSANDS = re.compile(r"[+-]?\d{1,3}(?:\.\d{3})+")
_PROPER = (SecondaryPos.ProperNoun, SecondaryPos.Abbreviation)

# How numbers that end in zeros end: "0" is "sıfır", "100" is "yüz", "1000" is "bin".
_ZEROS = [
    "sıfır",
    "yüz",
    *(
        power
        for power in ("bin", "milyon", "milyar", "trilyon", "katrilyon")
        for _ in range(3)
    ),
]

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
                return ONES[digit]
            zeros = 0
        elif digit:
            return TENS[digit] if zeros == 0 else _ZEROS[zeros]
        else:
            zeros += 1
            if zeros == len(_ZEROS):
                return ""
    return "sıfır" if zeros >= 0 else ""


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
        # Unlike Zemberek, also read curly apostrophes, as in "Ali’nin".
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
            item.attributes.add(RootAttribute.Runtime)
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
            dict_item=item, stem=stem, morphemes=((morpheme, stem), *rest)
        )

    def _numeral(self, text: str) -> list[SingleAnalysis]:
        text = tr.lower(text)
        stem, ending = _split_numeral(text)
        if _THOUSANDS.fullmatch(stem):
            kinds = [SecondaryPos.Cardinal]
            lemma = numeral_ending(stem.lstrip("+-").replace(".", ""))
        else:
            kinds = [kind for pattern, kind in _NUMERALS if pattern.fullmatch(stem)]
            if stem.endswith("."):
                lemma = ordinal(numeral_ending(stem[:-1])) or ""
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
                stem,
                stem,
                PrimaryPos.Numeral,
                kind,
                {RootAttribute.Runtime},
                text + reading,
                0,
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
            lemma = ordinal(lemma) or ""
        if not lemma:
            return []
        item = DictionaryItem(
            stem,
            stem,
            PrimaryPos.Numeral,
            SecondaryPos.RomanNumeral,
            {RootAttribute.Runtime},
            text + lemma,
            0,
        )
        return [
            self._copy_for(a, item, stem)
            for a in self._numeral_lemma(lemma, normalize(ending))
        ]


def _apostrophe_stem(word: str, index: int) -> str:
    """The part of a word before the apostrophe at `index`, as stems are written:
    "5G'ye" has "5g"."""
    stem = normalize_apostrophes(tr.lower(word[:index])).replace("'", "")
    return tr.normalize_circumflex(stem)


def should_add_proper_nouns(
    word: str, analyses: list[SingleAnalysis], typed: str
) -> bool:
    """Whether "Irak'ta" should get a proper noun reading besides "ırak" + -ta.

    It does when the stem before the apostrophe is a common word. `typed` is the word
    before it was lowercased.
    """
    index = word.rfind("'")
    if index <= 0 or index == len(word) - 1:
        return False
    stem = _apostrophe_stem(word, index)
    if all(
        a.dict_item.secondary_pos == SecondaryPos.Abbreviation
        and not _is_written_as(a, stem, _has_either_i(typed))
        for a in analyses
    ):
        # "Sa'dan" can be a name, not only "Şa" without its diacritics.
        return True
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


def _has_turkish_letters(typed: str) -> bool:
    return any(letter in "çğıöşüÇĞÖŞÜ" for letter in typed)


def _has_either_i(typed: str) -> bool:
    """Whether the word has an "I" that can be an "i" too, as in "UNICEF".

    It can't in a word typed with Turkish letters, such as "DİYARBAKIR".
    """
    return "I" in typed and "İ" not in typed and not _has_turkish_letters(typed)


def _is_written_as(analysis: SingleAnalysis, stem: str, either_i: bool = False) -> bool:
    """Whether the analysis has the letters of the part before the apostrophe, and
    doesn't only look like it without diacritics."""
    surface = "".join(surface for _, surface in analysis.morphemes)
    if either_i:
        surface, stem = surface.replace("ı", "i"), stem.replace("ı", "i")
    return surface.startswith(stem)


def _is_without_diacritics(written: str, stem: str) -> bool:
    """Whether `written` is `stem`, maybe without its diacritics: "Sisli" is "Şişli",
    but "Şaş" isn't "Sas"."""
    return len(written) == len(stem) and all(
        letter == other or (tr.is_ascii_equal(letter, other) and letter not in "çğöşü")
        for letter, other in zip(written, stem, strict=True)
    )


def analyze_with_apostrophe(
    analyzer: RuleBasedAnalyzer, word: str, typed: str
) -> list[SingleAnalysis]:
    """Analyzes "Hastanesi'ne" as "hastanesine".

    Keeps the nouns whose stem is the part before the apostrophe, or that have P3sg.
    `typed` is the word before it was lowercased.
    """
    index = word.rfind("'")
    if index <= 0 or index == len(word) - 1:
        return []
    stem = _apostrophe_stem(word, index)

    def is_stem(other: str) -> bool:
        if analyzer.ignore_diacritics:
            return _is_without_diacritics(stem, other)
        return other == stem

    analyses = [
        a
        for a in analyzer.analyze(word.replace("'", ""))
        if a.dict_item.primary_pos == PrimaryPos.Noun
        and (is_stem(a.stem) or any(m == p3sg for m, _ in a.morphemes))
    ]
    if analyzer.ignore_diacritics and _has_turkish_letters(typed):
        # The word has its diacritics, so "Eğitim'in" is "eğitim", not "Egitim".
        return [a for a in analyses if _is_written_as(a, stem)] or analyses
    return analyses
