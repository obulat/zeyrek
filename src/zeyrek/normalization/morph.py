"""
The analyses the normalizer asks about candidate words: by the formal analyzer, by
the informal one, and by the informal one ignoring diacritics. Also the formal
spelling of informal words, proper nouns with their apostrophe, and vowel harmony.

Rust: `normalization/morph.rs`. Zemberek: `LatticeMorphologySupport`.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Generic, TypeVar

from zeyrek import tr
from zeyrek.attributes import PrimaryPos, RootAttribute, SecondaryPos
from zeyrek.binary import f32
from zeyrek.normalization.types import (
    HEAD_SYNTAX_FINITE_OR_CONVERB,
    HEAD_SYNTAX_NOMINAL,
    HEAD_SYNTAX_OTHER,
    HEAD_SYNTAX_PRON_ADV_CONJ,
    SRC_FORMAL_MORPH,
    SRC_INFORMAL_EXACT,
    SRC_INFORMAL_MORPH,
    tr_capitalize,
    tr_lower,
)
from zeyrek.rulebasedanalyzer import SingleAnalysis
from zeyrek.spelling import _is_vulgar, _upper
from zeyrek.tr import to_ascii

if TYPE_CHECKING:
    from zeyrek.lexicon import DictionaryItem
    from zeyrek.morphology import MorphAnalyzer
    from zeyrek.normalization.knowledge import Knowledge

DETACHED_NUM_SUFFIXES = (
    "da", "de", "ta", "te", "dan", "den", "tan", "ten", "a", "e", "ya", "ye", "ı", "i", "u", "ü",
    "yı", "yi", "yu", "yü", "ın", "in", "un", "ün", "nın", "nin", "nun", "nün", "la", "le", "yla",
    "yle", "ar", "er", "şar", "şer", "ıncı", "inci", "uncu", "üncü", "ncı", "nci", "ncu", "ncü",
    "sini", "sını", "sunu", "sünü", "ini", "ını", "unu", "ünü", "si", "sı", "su", "sü", "nde", "nda",
    "nden", "ndan", "lı", "li", "lu", "lü", "lık", "lik", "luk", "lük", "lılar", "liler", "lular",
    "lüler", "lar", "ler", "dı", "di", "du", "dü", "tı", "ti", "tu", "tü", "dır", "dir", "dur", "dür",
    "tır", "tir", "tur", "tür",
)  # fmt: skip

DETACHED_WORD_APOSTROPHE_SUFFIXES = (
    "da", "de", "ta", "te", "dan", "den", "tan", "ten", "a", "e", "ya", "ye", "ı", "i", "u", "ü",
    "yı", "yi", "yu", "yü", "ın", "in", "un", "ün", "nın", "nin", "nun", "nün", "ini", "ını", "unu",
    "ünü", "si", "sı", "su", "sü", "nde", "nda", "nden", "ndan", "la", "le", "yla", "yle", "lı", "li",
    "lu", "lü", "lık", "lik", "luk", "lük", "lılar", "liler", "lular", "lüler", "lar", "ler", "dı",
    "di", "du", "dü", "tı", "ti", "tu", "tü",
)  # fmt: skip

_NEG_VERB_ASCII_INFIXES = (
    "miyor", "muyor", "mayacak", "meyecek", "micak", "micek", "mucak", "mucek",
)  # fmt: skip

_NEG_VERB_ASCII_SUFFIXES = (
    "miyo", "muyo", "miyolar", "muyolar", "mazlar", "mezler", "mazsin", "mezsin",
)  # fmt: skip

# The parts of speech in the order of Zemberek's `PrimaryPos`.
_PRIMARY_POS = (
    "Noun", "Adj", "Adv", "Conj", "Interj", "Verb", "Pron", "Num", "Det", "Postp", "Ques", "Dup",
    "Punc", "Unk",
)  # fmt: skip

_CACHE_LIMIT = 65_536

_SUFFIX_PRECISION_INFORMAL_EXACT = f32(0.93)
_SUFFIX_PRECISION_INFORMAL = f32(0.82)

_K = TypeVar("_K")
_V = TypeVar("_V")


@dataclass(frozen=True)
class MorphSummary:
    """What the formal analyses of a word say about it."""

    coarse_tag: int
    syntax_class: int
    verb_person: int
    verb_polarity: int
    is_regular: bool
    is_proper_or_abbr: bool
    is_strict_regular_common: bool
    is_vulgar_only: bool


@dataclass
class MorphItem:
    """A formal spelling of a word by its analyses."""

    fixed_proper_surface: str | None
    """The spelling of a proper noun, capitalized and with its apostrophe."""
    norm_lower: str
    sources: int
    suffix_precision: float
    edit_cost: float
    diacritic_diffs: int


class _Cache(Generic[_K, _V]):
    """A map that stops growing at `_CACHE_LIMIT` entries."""

    def __init__(self):
        self.map: dict[_K, _V] = {}

    def get_or(self, key: _K, compute: Callable[[], _V]) -> _V:
        try:
            return self.map[key]
        except KeyError:
            pass
        v = compute()
        if len(self.map) < _CACHE_LIMIT:
            self.map[key] = v
        return v


class Morphology:
    """An analyzer and the root attributes the normalizer checks."""

    def __init__(self, words: "MorphAnalyzer"):
        self.words = words
        self.analyses: _Cache[str, tuple[SingleAnalysis, ...]] = _Cache()

    def analyze(self, word: str) -> tuple[SingleAnalysis, ...]:
        """The analyses of a word, as Zemberek's `TurkishMorphology.analyze` gives
        them, without the unknown analysis."""
        return self.analyses.get_or(word, lambda: self.words._parse(word))


def _has(item: "DictionaryItem", attribute: RootAttribute) -> bool:
    return attribute in item.attributes


def _pos_index(pos: str) -> int | None:
    try:
        return _PRIMARY_POS.index(pos)
    except ValueError:
        return None


def _pos_name(a: SingleAnalysis) -> str:
    """The part of speech of the last inflectional group, as Rust's
    `WordAnalysis.pos` has it: "Verb", "Noun", ... or "Unknown"."""
    return a.pos.value if isinstance(a.pos, PrimaryPos) else a.pos


def encode_morph_tag(pos: str | None, case: str | None) -> int:
    """The tag of a part of speech and a case: the position of the part of speech in
    `PrimaryPos` plus one, shifted by four bits, and the case's number."""
    i = None if pos is None else _pos_index(pos)
    p = 0 if i is None else i + 1
    return (p << 4) | (0 if case is None else _case_code(case))


_CASE_CODES = {"Nom": 1, "Acc": 2, "Dat": 3, "Loc": 4, "Abl": 5, "Gen": 6, "Ins": 7}
_VERB_PERSON_CODES = {"A1sg": 1, "A2sg": 2, "A3sg": 3, "A1pl": 4, "A2pl": 5, "A3pl": 6}


def _case_code(id_: str) -> int:
    return _CASE_CODES.get(id_, 0)


def _verb_person_code(id_: str) -> int:
    return _VERB_PERSON_CODES.get(id_, 0)


def _syntax_role(root_pos: str, final_pos: str) -> int:
    if final_pos == "Verb":
        return HEAD_SYNTAX_FINITE_OR_CONVERB
    if final_pos == "Adv" and root_pos == "Verb":
        return HEAD_SYNTAX_FINITE_OR_CONVERB
    if final_pos in ("Pron", "Adv", "Conj", "Postp"):
        return HEAD_SYNTAX_PRON_ADV_CONJ
    if final_pos in ("Noun", "Adj", "Num"):
        return HEAD_SYNTAX_NOMINAL
    return HEAD_SYNTAX_OTHER


def is_proper_noun(item: "DictionaryItem") -> bool:
    return item.secondary_pos == SecondaryPos.ProperNoun


def is_abbreviation(item: "DictionaryItem") -> bool:
    return item.secondary_pos == SecondaryPos.Abbreviation


def _has_ending(a: SingleAnalysis) -> bool:
    return a.suffix != ""


def _contains_informal_morpheme(a: SingleAnalysis) -> bool:
    return any(m.id_.endswith("_Informal") for m, _ in a.morphemes)


def equals_ignore_diacritics(a: str, b: str) -> bool:
    """Whether two words of the same length differ at most by the dots and cedillas
    of their letters: Zemberek's `equalsIgnoreDiacritics`."""
    return len(a) == len(b) and all(map(tr.is_ascii_equal, a, b))


_STRIPPED_DIACRITICS = frozenset(
    [
        ("ç", "c"), ("Ç", "C"), ("ğ", "g"), ("Ğ", "G"), ("ö", "o"),
        ("Ö", "O"), ("ş", "s"), ("Ş", "S"), ("ü", "u"), ("Ü", "U"),
    ]
)  # fmt: skip


def strips_explicit_diacritic(source: str, candidate: str) -> bool:
    """Whether the candidate writes a "ç", "ğ", "ö", "ş" or "ü" of the source without
    its mark, the words having the same length."""
    return len(source) == len(candidate) and any(
        pair in _STRIPPED_DIACRITICS for pair in zip(source, candidate, strict=True)
    )


def strips_explicit_stem_diacritic(source: str, candidate: str) -> bool:
    """Whether the candidate, lowercased, writes a "ç", "ğ", "ö", "ş" or "ü" among
    the first three letters of the source without its mark."""
    candidate = tr_lower(candidate)
    n = min(3, len(source), len(candidate))
    return n > 0 and strips_explicit_diacritic(source[:n], candidate[:n])


def last_turkish_vowel(s: str) -> str | None:
    """The last vowel of a word, lowercase, or `None` when it has none or its last
    vowel is uppercase, as in Zemberek's `getLastVowel`."""
    for c in reversed(s):
        if tr.is_vowel(c):
            return c if c in "aeıioöuüâîû" else None
    return None


def is_front_vowel(v: str) -> bool:
    """Whether a vowel is a front vowel. "û" counts as a back vowel."""
    return v in ("e", "i", "ö", "ü", "î")


def _front_harmonized_twin(v: str) -> str:
    if v in ("a", "â"):
        return "e"
    if v == "ı":
        return "i"
    if v == "o":
        return "ö"
    if v in ("u", "û"):
        return "ü"
    return v


def _question_high_vowel(v: str) -> str | None:
    if v in ("e", "i", "î"):
        return "i"
    if v in ("ö", "ü"):
        return "ü"
    if v in ("o", "u", "û"):
        return "u"
    if v in ("a", "ı", "â"):
        return "ı"
    return None


class MorphSupport:
    def __init__(
        self,
        strict: "MorphAnalyzer",
        exact_informal: "MorphAnalyzer",
        informal_ascii: "MorphAnalyzer",
        knowledge: "Knowledge",
    ):
        self.vulgar = RootAttribute.Vulgar
        self.ext = RootAttribute.Ext
        self.no_quote = RootAttribute.NoQuote
        self.locale_en = RootAttribute.LocaleEn
        self.inverse_harmony = RootAttribute.InverseHarmony
        self.strict = Morphology(strict)
        self.exact_informal = Morphology(exact_informal)
        self.informal_ascii = Morphology(informal_ascii)
        self.knowledge = knowledge
        self.summaries: _Cache[str, MorphSummary] = _Cache()
        self.valid_words: _Cache[str, str | None] = _Cache()
        self.realizations: _Cache[str, list[MorphItem]] = _Cache()
        self.question_vowels: _Cache[str, str | None] = _Cache()

    def strict_analyses(self, word: str) -> tuple[SingleAnalysis, ...]:
        return self.strict.analyze(word)

    def is_known_lexical(self, a: SingleAnalysis) -> bool:
        """Whether an analysis's item is in the lexicon: Zemberek's `isKnownLexical`.
        The items made for unknown tokens aren't."""
        return self.strict.words.lexicon.get_item_by_id(a.dict_item.id_) is not None

    def _is_regular_word(self, a: SingleAnalysis) -> bool:
        return (
            self.is_known_lexical(a)
            and not is_proper_noun(a.dict_item)
            and not is_abbreviation(a.dict_item)
        )

    def _is_ext_interjection(self, item: "DictionaryItem") -> bool:
        return item.primary_pos == PrimaryPos.Interjection and _has(item, self.ext)

    def is_vulgar_analysis(self, a: SingleAnalysis) -> bool:
        return _is_vulgar(a)

    def summarize(self, word: str) -> MorphSummary:
        return self.summaries.get_or(word, lambda: self._compute_summary(word))

    def _compute_summary(self, word: str) -> MorphSummary:
        apostrophe: int | None = word.find("'")
        if apostrophe <= 0:
            apostrophe = None
        query = (
            word if apostrophe is None else word[:apostrophe] + word[apostrophe + 1 :]
        )
        analyses = self.strict.analyze(query)
        best_regular = best_any = None
        neg_verb = pos_verb = non_verb = False
        vulgar = clean_lexical = False
        for a in analyses:
            if self.is_known_lexical(a):
                if self.is_vulgar_analysis(a):
                    vulgar = True
                else:
                    clean_lexical = True
            if best_any is None:
                best_any = a
            if self._is_regular_word(a) and not self._is_ext_interjection(a.dict_item):
                if best_regular is None:
                    best_regular = a
                if _pos_name(a) == "Verb":
                    if any(m.id_ in ("Neg", "Unable") for m, _ in a.morphemes):
                        neg_verb = True
                    else:
                        pos_verb = True
                else:
                    non_verb = True
        chosen = best_regular if best_regular is not None else best_any
        if chosen is None:
            attested = self.knowledge.clean_lm.unigram_count(word) >= 8
            return MorphSummary(
                coarse_tag=0,
                syntax_class=HEAD_SYNTAX_NOMINAL if attested else HEAD_SYNTAX_OTHER,
                verb_person=0,
                verb_polarity=0,
                is_regular=attested,
                is_proper_or_abbr=apostrophe is not None,
                is_strict_regular_common=False,
                is_vulgar_only=False,
            )
        if not non_verb and neg_verb != pos_verb:
            polarity = -1 if neg_verb else 1
        else:
            polarity = 0
        item = chosen.dict_item
        chosen_pos = _pos_name(chosen)
        is_verb = chosen_pos == "Verb"
        last_case = None
        person = 0
        for m, _ in chosen.morphemes:
            if _case_code(m.id_) != 0:
                last_case = m.id_
            if is_verb:
                p = _verb_person_code(m.id_)
                if p != 0:
                    person = p
        has_regular = best_regular is not None
        proper_no_quote_derivative = (
            is_proper_noun(item)
            and _has_ending(chosen)
            and not self.proper_noun_takes_apostrophe(chosen)
        )
        return MorphSummary(
            coarse_tag=encode_morph_tag(chosen_pos, last_case),
            syntax_class=_syntax_role(item.primary_pos.value, chosen_pos),
            verb_person=person,
            verb_polarity=polarity,
            is_regular=has_regular or proper_no_quote_derivative,
            is_proper_or_abbr=is_abbreviation(item)
            or (is_proper_noun(item) and not proper_no_quote_derivative),
            is_strict_regular_common=apostrophe is None and has_regular,
            is_vulgar_only=vulgar and not clean_lexical,
        )

    def has_regular_strict_analysis(self, word: str) -> bool:
        return (
            word != ""
            and "'" not in word
            and self.summarize(word).is_strict_regular_common
        )

    def is_vulgar_only(self, word: str) -> bool:
        return word != "" and self.summarize(word).is_vulgar_only

    def contains_vulgar_word(self, norm_lower: str) -> bool:
        return any(self.is_vulgar_only(part) for part in norm_lower.split(" "))

    def is_strict_proper_or_abbr_only(self, word: str) -> bool:
        proper = False
        for a in self.strict.analyze(word):
            if not self.is_known_lexical(a):
                continue
            if is_proper_noun(a.dict_item) or is_abbreviation(a.dict_item):
                if not _has_ending(a):
                    proper = True
            else:
                return False
        return proper

    def is_bare_imperative_verb_only(self, word: str) -> bool:
        bare_verb = False
        for a in self.strict.analyze(word):
            if not self.is_known_lexical(a):
                continue
            if a.dict_item.primary_pos == PrimaryPos.Verb and not _has_ending(a):
                bare_verb = True
            else:
                return False
        return bare_verb

    def is_verb_root_candidate(self, stem: str) -> bool:
        return any(
            self.is_known_lexical(a)
            and a.dict_item.primary_pos == PrimaryPos.Verb
            and not _has_ending(a)
            for a in self.informal_ascii.analyze(stem)
        )

    def is_known_strict_abbreviation(self, word: str) -> bool:
        return any(
            self.is_known_lexical(a)
            and not _has_ending(a)
            and is_abbreviation(a.dict_item)
            for a in self.strict.analyze(word)
        )

    def has_raw_negative_verb_cue(self, raw_lower: str) -> bool:
        """Whether a raw word looks like a negative verb, by its analyses or its
        ASCII letters."""
        if len(raw_lower) < 5:
            return False
        summary = self.summarize(raw_lower)
        if summary.verb_polarity != 0:
            return summary.verb_polarity < 0
        ascii_ = to_ascii(raw_lower)
        if any(i in ascii_ for i in _NEG_VERB_ASCII_INFIXES) or ascii_.endswith(
            _NEG_VERB_ASCII_SUFFIXES
        ):
            return True
        if ascii_.endswith(("marlar", "merler")) and len(raw_lower) >= 8:
            return self.is_verb_root_candidate(raw_lower[: len(raw_lower) - 6])
        return False

    def morph_realizations(self, low: str) -> list[MorphItem]:
        """The formal spellings of a word: those of its informal analyses, then the
        six most frequent of those that ignore its missing diacritics."""
        return self.realizations.get_or(low, lambda: self._compute_realizations(low))

    def _compute_realizations(self, low: str) -> list[MorphItem]:
        from zeyrek.normalization.generator import (
            count_diacritic_diffs,
            weighted_edit_cost,
        )

        out = [
            MorphItem(
                fixed_proper_surface=None,
                edit_cost=weighted_edit_cost(low, nl),
                diacritic_diffs=count_diacritic_diffs(low, nl),
                norm_lower=nl,
                sources=SRC_INFORMAL_EXACT | SRC_INFORMAL_MORPH,
                suffix_precision=_SUFFIX_PRECISION_INFORMAL_EXACT,
            )
            for nl in self._exact_informal_realizations(low, low, None)
        ]
        pool: list[MorphItem] = []

        def consumer(a: SingleAnalysis, nl: str, informal: bool) -> None:
            if informal:
                pool.append(
                    MorphItem(
                        fixed_proper_surface=None,
                        norm_lower=nl,
                        sources=SRC_INFORMAL_MORPH,
                        suffix_precision=_SUFFIX_PRECISION_INFORMAL,
                        edit_cost=weighted_edit_cost(low, nl),
                        diacritic_diffs=count_diacritic_diffs(low, nl),
                    )
                )
                return
            proper = is_proper_noun(a.dict_item)
            if nl != low or proper:
                fixed = self.format_proper_or_abbr(a, nl) if proper else None
                final_low = nl if fixed is None else tr_lower(fixed)
                pool.append(
                    MorphItem(
                        edit_cost=weighted_edit_cost(low, final_low),
                        diacritic_diffs=count_diacritic_diffs(low, final_low),
                        fixed_proper_surface=fixed,
                        norm_lower=final_low,
                        sources=SRC_FORMAL_MORPH,
                        suffix_precision=0.0,
                    )
                )

        self.for_each_ascii_realization(low, low, consumer)
        if len(pool) > 1:
            lm = self.knowledge.clean_lm
            # A stable sort, highest log probability first.
            pool.sort(key=lambda x: lm.unigram_log_prob(x.norm_lower), reverse=True)
        out.extend(pool[:6])
        return out

    def realize_valid_word(self, candidate: str) -> str | None:
        """A valid spelling of a candidate word, or `None`: the word itself if it's
        a regular formal word, the formal word of its informal analysis, or the most
        frequent formal word that its letters make with diacritics, or else the
        first proper noun they make."""
        if not candidate:
            return None
        return self.valid_words.get_or(
            candidate, lambda: self._compute_valid_word(candidate)
        )

    def _compute_valid_word(self, candidate: str) -> str | None:
        if self.has_regular_strict_analysis(candidate):
            return candidate
        informal = self.first_exact_informal(candidate, candidate)
        if informal is not None:
            return informal
        lm = self.knowledge.clean_lm
        best_regular: tuple[str, float] | None = None
        fallback_proper: str | None = None

        def consumer(a: SingleAnalysis, nl: str, _informal: bool) -> None:
            nonlocal best_regular, fallback_proper
            if is_abbreviation(a.dict_item):
                return
            if not is_proper_noun(a.dict_item):
                lp = lm.unigram_log_prob(nl)
                if best_regular is None or lp > best_regular[1]:
                    best_regular = (nl, lp)
            elif fallback_proper is None:
                fallback_proper = nl

        self.for_each_ascii_realization(candidate, candidate, consumer)
        return best_regular[0] if best_regular is not None else fallback_proper

    def first_exact_informal(self, query: str, raw: str) -> str | None:
        found = self._exact_informal_realizations(query, raw, 1)
        return found[0] if found else None

    def _exact_informal_realizations(
        self, query: str, raw: str, limit: int | None
    ) -> list[str]:
        """The formal spellings, in lowercase, of the word's informal analyses, at
        most `limit` of them (all of them for `None`)."""
        out: list[str] = []
        for a in self.exact_informal.analyze(query):
            if (
                not self.is_known_lexical(a)
                or not _contains_informal_morpheme(a)
                or self._is_ext_interjection(a.dict_item)
                or self.is_vulgar_analysis(a)
            ):
                continue
            surface = self._to_formal_surface(a)
            if surface is not None and not strips_explicit_stem_diacritic(raw, surface):
                out.append(tr_lower(surface))
                if limit is not None and len(out) >= limit:
                    break
        return out

    def _to_formal_surface(self, a: SingleAnalysis) -> str | None:
        """The formal word of an analysis with informal morphemes: Zemberek's
        `InformalAnalysisConverter.convert`."""
        formal = self.strict.words._generator.to_formal(a)
        if formal is None:
            return None
        return formal.stem + formal.suffix

    def for_each_ascii_realization(
        self,
        query: str,
        raw: str,
        consumer: Callable[[SingleAnalysis, str, bool], None],
    ) -> None:
        """Calls `consumer` with each analysis of a word that ignores its missing
        diacritics, the formal word it makes and whether the analysis is informal."""
        for a in self.informal_ascii.analyze(query):
            if not self.is_known_lexical(a) or self.is_vulgar_analysis(a):
                continue
            if self._is_ext_interjection(a.dict_item):
                continue
            if _contains_informal_morpheme(a):
                surface = self._to_formal_surface(a)
                if surface is not None and not strips_explicit_stem_diacritic(
                    raw, surface
                ):
                    consumer(a, tr_lower(surface), True)
            elif not is_abbreviation(a.dict_item):
                ids = [m.id_ for m, _ in a.morphemes]
                try:
                    generated = self.strict.words._generator.generate_from_item(
                        a.dict_item, ids
                    )
                except ValueError:
                    generated = []
                for g in generated:
                    surface = g.stem + g.suffix
                    if equals_ignore_diacritics(query, surface):
                        nl = tr_lower(surface)
                        if not strips_explicit_diacritic(raw, nl):
                            consumer(a, nl, False)

    def format_proper_or_abbr(
        self, a: SingleAnalysis, generated: str | None
    ) -> str | None:
        """A proper noun capitalized, with an apostrophe before its suffixes where
        the spelling rules want one, or an abbreviation in uppercase. `None` for
        other words. `generated` is the word the analysis generated, in lowercase."""
        item = a.dict_item
        english = _has(item, self.locale_en)
        ending = _analysis_ending(a, generated)
        lemma = item.normalized_lemma
        if is_abbreviation(item):
            upper = lemma.upper() if english else _upper(lemma)
            return upper if not ending else f"{upper}'{ending}"
        if not is_proper_noun(item):
            return None
        title = tr_capitalize(lemma)
        if not ending:
            return title
        if self.proper_noun_takes_apostrophe(a):
            return f"{title}'{ending}"
        if generated is not None:
            return tr_capitalize(generated)
        stem = lemma if _has(item, self.no_quote) else a.stem
        return tr_capitalize(stem + ending)

    def proper_noun_takes_apostrophe(self, a: SingleAnalysis) -> bool:
        """Whether a proper noun's suffixes need an apostrophe: they do unless the
        item has `NoQuote` or the first suffix with letters is the plural or
        derivational."""
        if not _has_ending(a) or _has(a.dict_item, self.no_quote):
            return False
        for m, surface in a.morphemes[1:]:
            if surface:
                return m.id_ != "A3pl" and not m.derivational
        return False

    def expected_question_vowel(self, prev: str) -> str | None:
        """The vowel of the question clitic after a word: "ı", "i", "u" or "ü", or
        `None` when the word's analyses disagree or it has no vowel."""
        if not prev:
            return None
        a = prev.rfind("'")
        if a >= 0:
            if a == 0 or a + 1 >= len(prev):
                return None
            suffix = prev[a + 1 :]
            if (
                suffix not in DETACHED_NUM_SUFFIXES
                and suffix not in DETACHED_WORD_APOSTROPHE_SUFFIXES
            ):
                return None
            v = last_turkish_vowel(suffix)
            return None if v is None else _question_high_vowel(v)
        return self.question_vowels.get_or(
            prev, lambda: self._compute_question_vowel(prev)
        )

    def _compute_question_vowel(self, prev: str) -> str | None:
        inverse = normal = False
        for a in self.strict.analyze(prev):
            item = a.dict_item
            if (
                not self._is_regular_word(a)
                or _has(item, self.locale_en)
                or self._is_ext_interjection(item)
            ):
                continue
            if not _has_ending(a) and _has(item, self.inverse_harmony):
                inverse = True
            else:
                normal = True
        if inverse == normal:
            return None
        v = last_turkish_vowel(prev)
        if v is None:
            return None
        if inverse:
            v = _front_harmonized_twin(v)
        return _question_high_vowel(v)


def _analysis_ending(a: SingleAnalysis, generated: str | None) -> str:
    """The suffixes of an analysis, as they are in the generated word when there is
    one."""
    ending = a.suffix
    if generated is not None and ending:
        lemma = tr_lower(a.dict_item.normalized_lemma)
        if generated.startswith(lemma):
            stem_len = len(lemma)
        else:
            stem_len = min(len(generated), len(a.stem))
        if stem_len < len(generated):
            return generated[stem_len:]
    return ending
