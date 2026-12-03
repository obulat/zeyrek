"""
What the normalizer knows from its corpora, `normalization/knowledge.bin.gz`: the
rewrites of noisy words seen in parallel text, the merges of split words, suffix
rules, how often each word is written in each case, a word trigram model and a
character model of Turkish words. Also the truecasing of candidates.
Rust: `normalization/knowledge.rs`. Zemberek: `NormalizationKnowledge`.
"""

import copy
import gzip
import math
import re
from array import array
from dataclasses import dataclass
from typing import TYPE_CHECKING

from zeyrek.attributes import SecondaryPos
from zeyrek.binary import (
    M32,
    M64,
    Mphf,
    Reader,
    f32,
    fnv1a64,
    from_utf16,
    mix64,
    utf16_units,
)
from zeyrek.normalization.types import (
    CasingShape,
    contains_digit,
    detect_shape,
    has_upper_turkish_diacritics,
    is_digits_or_punct_only,
    is_personal_initial,
    tr_capitalize,
    tr_lower,
    tr_upper,
)

if TYPE_CHECKING:
    from zeyrek.normalization.morph import MorphSupport

# The context of a token for truecasing, as bits.
CTX_SENT_TITLE_NOISY = 1
CTX_ADJ_DATE_NUM = 1 << 1
CTX_BEFORE_GAZETTEER_OR_HONORIFIC = 1 << 2
CTX_AFTER_NUMBER = 1 << 3
CTX_PROMOTE_PROPER_IN_CONTEXT = 1 << 4

_MONTHS_AND_DAYS = frozenset(
    [
        "ocak",
        "şubat",
        "mart",
        "nisan",
        "mayıs",
        "haziran",
        "temmuz",
        "ağustos",
        "eylül",
        "ekim",
        "kasım",
        "aralık",
        "pazartesi",
        "salı",
        "çarşamba",
        "perşembe",
        "cuma",
        "cumartesi",
        "pazar",
    ]
)

_LOWERCASE_HEADLINE_BIAS_STOPWORDS = frozenset(
    [
        "pro",
        "max",
        "plus",
        "mini",
        "ultra",
        "air",
        "ban",
        "old",
        "new",
        "free",
        "full",
        "two",
        "top",
        "big",
        "good",
        "bad",
        "come",
        "get",
        "set",
        "run",
        "aka",
        "prof",
        "vs",
        "vb",
        "edp",
        "edt",
        "angel",
        "price",
        "grey",
        "express",
        "number",
        "super",
        "rootlu",
        "demokrat",
        "bankası",
        "üniversitesi",
        "müdürlüğü",
        "başkanı",
        "başkanlığı",
        "bakanlığı",
        "belediyesi",
        "paşa",
        "reis",
        "makbule",
        "menteşe",
        "çat",
        "ikra",
    ]
)

_LOWERCASE_APOSTROPHE_SLANG_STEMS = frozenset(
    [
        "entry",
        "pp",
        "dm",
        "pm",
        "sub",
        "nick",
        "post",
        "story",
        "tweet",
        "fav",
        "rt",
        "mod",
        "ban",
        "bug",
        "lag",
        "ping",
        "fps",
        "btc-e",
        "recession",
        "spree",
    ]
)

_CANONICAL_UPPER_ACRONYM_STEMS = frozenset(
    ["seo", "php", "mp3", "mp4", "llm", "html", "sql", "smm", "asp", "iddk"]
)

_HOLIDAY_MODIFIERS = frozenset(
    ("sevgililer", "anneler", "babalar", "öğretmenler", "kadınlar")
)

_CANONICAL_DOTTED_ABBREVIATIONS = {
    "vb.": "vb.",
    "vs.": "vs.",
    "dr.": "Dr.",
    "prof.": "Prof.",
    "doç.": "Doç.",
    "av.": "Av.",
    "org.": "Org.",
    "alb.": "Alb.",
    "yrd.": "Yrd.",
    "arş.": "Arş.",
    "gör.": "Gör.",
    "uzm.": "Uzm.",
    "ecz.": "Ecz.",
    "müh.": "Müh.",
    "mim.": "Mim.",
    "vet.": "Vet.",
    "hz.": "Hz.",
    "ltd.": "Ltd.",
    "tic.": "Tic.",
    "şti.": "Şti.",
    "san.": "San.",
    "mah.": "Mah.",
    "cad.": "Cad.",
    "sok.": "Sok.",
    "apt.": "Apt.",
    "no.": "No.",
    "tel.": "Tel.",
}

_CANONICAL_TECH_TOKENS = {
    "2k": "2K",
    "4k": "4K",
    "8k": "8K",
    "i3": "i3",
    "i5": "i5",
    "i7": "i7",
    "i9": "i9",
    "ghz": "GHz",
    "mhz": "MHz",
    "mbps": "Mbps",
    "gbps": "Gbps",
    "mp3": "MP3",
    "mp4": "MP4",
    "seo": "SEO",
    "php": "PHP",
    "html": "HTML",
    "sql": "SQL",
}

_TECH_UNITS = {
    "ghz": "GHz",
    "mhz": "MHz",
    "khz": "kHz",
    "hz": "Hz",
    "mbps": "Mbps",
    "gbps": "Gbps",
    "kbps": "Kbps",
    "mah": "mAh",
}


@dataclass(slots=True)
class TargetCount:
    """A normalized word and how often it was seen."""

    norm_lower: str
    count: int


@dataclass(slots=True)
class RewriteEntry:
    """What a noisy word was normalized to in the parallel corpus."""

    total: int
    keep: int
    targets: list[TargetCount]

    def keep_prob(self) -> float:
        return f32(f32(f32(self.keep) + 1.5) / f32(f32(self.total) + 3.0))

    def prob_of(self, norm_lower: str) -> float:
        for t in self.targets:
            if t.norm_lower == norm_lower:
                return f32(f32(t.count) / f32(f32(self.total) + 3.0))
        return 0.0


@dataclass(slots=True)
class MergeEntry:
    """What two or three noisy words written together were merged into."""

    cooccur: int
    targets: list[TargetCount]

    def merge_prob(self, target: TargetCount) -> float:
        total = sum(t.count for t in self.targets) & M32
        return f32(f32(target.count) / f32(f32(max(self.cooccur, total)) + 3.0))


@dataclass(slots=True)
class SuffixRule:
    raw_suffix: str
    norm_suffix: str
    support: int
    precision: float


@dataclass(slots=True)
class CasingCounts:
    """How often a word was written in each case in the clean corpus."""

    lower: int = 0
    title: int = 0
    upper: int = 0
    mixed: int = 0
    apostrophe_stem: int = 0
    best_mixed_surface: str | None = None

    def total(self) -> int:
        return self.lower + self.title + self.upper + self.mixed


class _CountMap:
    """A table of counts by 64-bit key, with a minimal perfect hash, 8-, 12- or
    16-bit fingerprints and a codebook of 256 counts. Zemberek: `MphfCountMap`."""

    def __init__(self, reader: Reader):
        self.fingerprint_bits = reader.byte()
        count = reader.varint()
        self.mphf = Mphf()
        self.fingerprints: array | bytes = b""
        self.codes = b""
        self.codebook = [0] * 256
        if count == 0:
            return
        self.mphf = Mphf(reader)
        bits = self.fingerprint_bits
        if bits == 16:
            self.fingerprints = reader.array("H", count)
        elif bits == 8:
            self.fingerprints = reader.bytes(count)
        elif bits == 12:
            # Kept packed, two fingerprints in three bytes: `get` unpacks its slot.
            self.fingerprints = reader.bytes((count * 3 + 1) // 2)
        else:
            raise ValueError(
                "A count table of the normalization knowledge has no fingerprints"
            )
        self.codes = reader.bytes(count)
        self.codebook = [reader.varint() for _ in range(256)]

    def _fingerprint(self, slot: int) -> int:
        if self.fingerprint_bits != 12:
            return self.fingerprints[slot]
        packed = self.fingerprints
        b = (slot * 3) >> 1
        x, y = packed[b], packed[b + 1]
        if slot & 1 == 0:
            return ((x << 4) | (y >> 4)) & 0xFFFF
        return ((x & 0x0F) << 8) | y

    def get(self, key: int) -> int:
        if not self.codes:
            return 0
        if key == 0:
            key = 1
        slot = self.mphf.slot(key)
        bits = self.fingerprint_bits
        z = ((key ^ (key >> 23) ^ (key >> 47)) * 0x9E3779B97F4A7C15) & M64
        wanted = (z >> (64 - bits)) & ((1 << bits) - 1)
        if self._fingerprint(slot) == wanted:
            return self.codebook[self.codes[slot]]
        return 0


_BOS_HASH = 0x517CC1B727220A95
_EOS_HASH = 0x9E3779B97F4A7C15


def _word_hash(s: str) -> int:
    h = mix64(fnv1a64(utf16_units(s)))
    if h in (0, _BOS_HASH, _EOS_HASH):
        h ^= 0x27D4EB2F165667C5
    return h


def _bigram_hash(h1: int, h2: int) -> int:
    z = mix64(h1 ^ 0x9E3779B97F4A7C15) ^ mix64((h2 * 0xBF58476D1CE4E5B9) & M64)
    return z or 1


def _trigram_hash(h0: int, h1: int, h2: int) -> int:
    z = mix64((h0 * 0x94D049BB133111EB) & M64)
    z = mix64(z ^ h1)
    z = mix64(z ^ ((h2 * 0xBF58476D1CE4E5B9) & M64))
    return z or 1


class CleanWordLm:
    """A word trigram model of the clean corpus, by hashes of the words, interpolated
    with the bigram and unigram models. `None` is the start or the end of the
    sentence. Zemberek: `CleanWordLm`."""

    def __init__(
        self,
        unigrams: _CountMap,
        bigrams: _CountMap,
        trigrams: _CountMap,
        denominator: float,
    ):
        self.unigrams = unigrams
        self.bigrams = bigrams
        self.trigrams = trigrams
        self.denominator = denominator

    def unigram_count(self, word: str) -> int:
        if not word:
            return 0
        return self.unigrams.get(_word_hash(word))

    def bigram_count(self, prev: str | None, cur: str | None) -> int:
        h1 = _BOS_HASH if prev is None else _word_hash(prev)
        h2 = _EOS_HASH if cur is None else _word_hash(cur)
        return self.bigrams.get(_bigram_hash(h1, h2))

    def unigram_log_prob(self, word: str | None) -> float:
        return f32(
            math.log(
                self._unigram_prob(_EOS_HASH if word is None else _word_hash(word))
            )
        )

    def bigram_log_prob(self, prev: str | None, cur: str | None) -> float:
        h1 = _BOS_HASH if prev is None else _word_hash(prev)
        h2 = _EOS_HASH if cur is None else _word_hash(cur)
        return f32(math.log(self._bigram_prob(h1, h2)))

    def trigram_log_prob(
        self, prev2: str | None, prev1: str | None, cur: str | None
    ) -> float:
        h2 = _EOS_HASH if cur is None else _word_hash(cur)
        if prev1 is None:
            return f32(math.log(self._bigram_prob(_BOS_HASH, h2)))
        h0 = _BOS_HASH if prev2 is None else _word_hash(prev2)
        return f32(math.log(self._trigram_prob(h0, _word_hash(prev1), h2)))

    def _unigram_prob(self, h: int) -> float:
        return (self.unigrams.get(h) + 0.5) / self.denominator

    def _bigram_prob(self, prev: int, cur: int) -> float:
        p1 = self._unigram_prob(cur)
        c_prev = self.unigrams.get(prev)
        if c_prev == 0:
            return p1
        c_prev = float(c_prev)
        lam = 0.82 * (c_prev / (c_prev + 8.0))
        c_bi = self.bigrams.get(_bigram_hash(prev, cur))
        if c_bi == 0:
            return (1.0 - lam) * p1
        return lam * min(c_bi / c_prev, 1.0) + (1.0 - lam) * p1

    def _trigram_prob(self, prev2: int, prev1: int, cur: int) -> float:
        p2 = self._bigram_prob(prev1, cur)
        c_hist = self.bigrams.get(_bigram_hash(prev2, prev1))
        if c_hist == 0:
            return p2
        c_hist = float(c_hist)
        lam = 0.72 * (c_hist / (c_hist + 6.0))
        c_tri = self.trigrams.get(_trigram_hash(prev2, prev1, cur))
        if c_tri == 0:
            return (1.0 - lam) * p2
        return lam * min(c_tri / c_hist, 1.0) + (1.0 - lam) * p2


_PHONOTACTIC_MASK = (1 << 16) - 1
_DEFAULT_LOG_PROB = f32(-4.2)
_QWX_PENALTY = f32(1.35)
_SHORT_WORD_LOG_PROB = f32(-2.4)


def _hash_chars(s: "tuple[int, ...]") -> int:
    h = 0x811C9DC5
    for c in s:
        h = ((h ^ c) * 0x01000193) & M32
    return h ^ (h >> 16)


class CharPhonotacticModel:
    """How Turkish a word's letters look, by a hashed model of four-letter
    sequences. Zemberek: `CharPhonotacticModel`."""

    def __init__(self, four_grams: array, three_grams: array):
        self.four_grams = four_grams
        self.three_grams = three_grams

    def score_word(self, word: str) -> float:
        if not word:
            return _DEFAULT_LOG_PROB
        penalty = 0.0
        for c in word:
            if c in ("q", "w", "x"):
                penalty = f32(penalty - _QWX_PENALTY)
        padded = utf16_units(f"^{word}$")
        if len(padded) < 4:
            return f32(_SHORT_WORD_LOG_PROB + penalty)
        total = 0.0
        count = 0
        for i in range(len(padded) - 3):
            c4 = self.four_grams[_hash_chars(padded[i : i + 4]) & _PHONOTACTIC_MASK]
            c3 = max(
                c4,
                self.three_grams[_hash_chars(padded[i : i + 3]) & _PHONOTACTIC_MASK],
            )
            if c4 > 0:
                total = f32(total + f32(math.log((c4 + 0.5) / (c3 + 29.0))))
            else:
                total = f32(total + _DEFAULT_LOG_PROB)
            count += 1
        return f32(f32(total / max(count, 1)) + penalty)


_SURROGATE = re.compile("[\ud800-\udfff]")


def _front_coded(reader: Reader) -> list[str]:
    """Words written with the length of the UTF-16 prefix each shares with the word
    before it."""
    out: list[str] = []
    append = out.append
    prev = ""
    prev_has_surrogate = False
    for _ in range(reader.varint()):
        shared = reader.varint()
        if shared > len(prev):
            raise ValueError("A word of the normalization knowledge shares too much")
        suffix = reader.utf16()
        cur = prev[:shared] + suffix
        # Front coding works on UTF-16 code units, so the suffix of a word can begin
        # with the second half of a surrogate pair.
        has_surrogate = prev_has_surrogate or (
            not suffix.isascii() and _SURROGATE.search(suffix) is not None
        )
        append(from_utf16(cur, "replace") if has_surrogate else cur)
        prev = cur
        prev_has_surrogate = has_surrogate
    return out


def _targets(reader: Reader) -> list[TargetCount]:
    return [TargetCount(reader.utf(), reader.varint()) for _ in range(reader.varint())]


def _merge_map(reader: Reader) -> dict[str, MergeEntry]:
    return {
        key: MergeEntry(reader.varint(), _targets(reader))
        for key in _front_coded(reader)
    }


class Knowledge:
    """The normalizer's corpus knowledge."""

    parallel_1_to_n: dict[str, RewriteEntry]
    parallel_2_to_1: dict[str, MergeEntry]
    parallel_3_to_1: dict[str, MergeEntry]
    # The suffix rules by the last letter of the raw suffix.
    suffix_rules: dict[str, list[SuffixRule]]
    _casing: dict[str, CasingCounts]
    # The words that shorthands are matched against, in alphabetical order.
    shorthand_words: list[str]
    clean_lm: CleanWordLm
    char_phonotactics: CharPhonotacticModel

    @staticmethod
    def read(gzipped: bytes) -> "Knowledge":
        """Reads the gzipped knowledge file, version 5."""
        data = gzip.decompress(gzipped)
        reader = Reader(data, "normalization knowledge")
        reader.expect(0x5A4E5632, 5, "file")
        k = Knowledge()

        k.parallel_1_to_n = {
            key: RewriteEntry(reader.varint(), reader.varint(), _targets(reader))
            for key in _front_coded(reader)
        }

        k.parallel_2_to_1 = _merge_map(reader)
        k.parallel_3_to_1 = _merge_map(reader)

        k.suffix_rules = {}
        for _ in range(reader.varint()):
            key = reader.utf()
            k.suffix_rules[key] = [
                SuffixRule(
                    raw_suffix=reader.utf(),
                    norm_suffix=reader.utf(),
                    support=reader.varint(),
                    precision=reader.float(),
                )
                for _ in range(reader.varint())
            ]

        k._casing = {}
        for word in _front_coded(reader):
            flags = reader.byte()
            cc = CasingCounts()
            if flags & 1:
                cc.lower = reader.varint()
            if flags & 2:
                cc.title = reader.varint()
            if flags & 4:
                cc.upper = reader.varint()
            if flags & 8:
                cc.mixed = reader.varint()
            if flags & 16:
                cc.apostrophe_stem = reader.varint()
            if flags & 32:
                cc.best_mixed_surface = reader.utf()
            k._casing[word] = cc

        k.shorthand_words = _front_coded(reader)
        denominator = reader.double()
        k.clean_lm = CleanWordLm(
            _CountMap(reader), _CountMap(reader), _CountMap(reader), denominator
        )
        size = reader.varint()
        q4 = reader.bytes(size)
        q3 = reader.bytes(size)
        codebook = [reader.varint() for _ in range(256)]
        decoded = [0, *codebook[:255]]
        k.char_phonotactics = CharPhonotacticModel(
            array("L", map(decoded.__getitem__, q4)),
            array("L", map(decoded.__getitem__, q3)),
        )
        if len(k.char_phonotactics.four_grams) <= _PHONOTACTIC_MASK:
            raise ValueError(
                "The character model of the normalization knowledge is too small"
            )
        return k

    def lookup_casing(self, word: str) -> CasingCounts | None:
        """The casing counts of a word. A word that the corpus only has in lowercase
        isn't in the table, and gets its unigram count as its lowercase count."""
        cc = self._casing.get(word)
        if cc is not None:
            return copy.copy(cc)
        u = self.clean_lm.unigram_count(word)
        return CasingCounts(lower=u) if u > 0 else None

    def is_known_proper_or_acronym_stem(self, stem: str) -> bool:
        """Whether a stem is mostly written capitalized or in uppercase, as a proper
        noun or an acronym."""
        cc = self.lookup_casing(stem)
        if cc is None:
            return False
        if len(stem) < 2:
            return False
        votes = cc.title + cc.upper + cc.mixed
        if cc.apostrophe_stem >= 2 and votes + cc.apostrophe_stem * 2 > cc.lower * 2:
            return True
        return votes >= 4 and votes > cc.lower * 4

    def is_known_acronym_stem(self, stem: str) -> bool:
        n = len(stem)
        cc = self.lookup_casing(stem)
        return (
            cc is not None
            and 2 <= n <= 6
            and cc.upper >= 6
            and cc.upper > (cc.lower + cc.title) * 2
        )

    def is_known_brand_mixed_case(self, word: str) -> bool:
        cc = self.lookup_casing(word)
        return (
            cc is not None
            and cc.best_mixed_surface is not None
            and cc.mixed >= 3
            and cc.mixed > cc.lower + cc.title
        )

    def truecase(
        self,
        norm_lower: str,
        raw_shape: CasingShape,
        raw_surface: str,
        capitalize_start: bool,
        sentence_all_caps: bool,
        morph: "MorphSupport",
        context: int,
    ) -> str:
        """The spelling of a candidate in its context: its case by the corpus, the
        lexicon and how the raw token was written."""
        if not norm_lower:
            return ""
        casing = _Casing(self, morph, sentence_all_caps)
        if norm_lower.find(" ") > 0:
            return casing.multi_word_phrase(
                norm_lower, raw_shape, raw_surface, capitalize_start, context
            )
        return casing.single_word(
            norm_lower, raw_shape, raw_surface, capitalize_start, context
        )


@dataclass(slots=True)
class _LexiconRole:
    """What the strict analyses of a word say about its case."""

    has_common: bool = False
    only_bare_abbr: bool = False
    has_proper_no_apostrophe: bool = False
    has_any_proper: bool = False

    def has_any(self) -> bool:
        return self.has_common or self.has_any_proper


class _Casing:
    """The truecasing of one candidate."""

    def __init__(
        self, knowledge: Knowledge, morph: "MorphSupport", sentence_all_caps: bool
    ):
        self.knowledge = knowledge
        self.morph = morph
        self.sentence_all_caps = sentence_all_caps

    def multi_word_phrase(
        self,
        norm_lower: str,
        raw_shape: CasingShape,
        raw_surface: str,
        capitalize_start: bool,
        context: int,
    ) -> str:
        parts = norm_lower.split(" ")
        noisy = context & CTX_SENT_TITLE_NOISY
        holiday = (
            len(parts) == 2
            and parts[0] in _HOLIDAY_MODIFIERS
            and parts[1].startswith("günü")
        )
        out = []
        for i, part in enumerate(parts):
            if i == 0:
                part_context = context & (
                    CTX_SENT_TITLE_NOISY | CTX_ADJ_DATE_NUM | CTX_AFTER_NUMBER
                )
            elif i == len(parts) - 1:
                part_context = noisy | (context & CTX_BEFORE_GAZETTEER_OR_HONORIFIC)
            else:
                part_context = noisy
            if holiday:
                part_context |= CTX_PROMOTE_PROPER_IN_CONTEXT
            out.append(
                self.single_word(
                    part,
                    raw_shape if i == 0 else CasingShape.LOWER,
                    raw_surface if i == 0 else part,
                    i == 0 and capitalize_start,
                    part_context,
                )
            )
        return " ".join(out)

    def single_word(
        self,
        word: str,
        raw_shape: CasingShape,
        raw_surface: str | None,
        capitalize_start: bool,
        context: int,
    ) -> str:
        noisy_title = context & CTX_SENT_TITLE_NOISY != 0
        cased = self.dotted_or_initial(word, raw_shape, capitalize_start, context)
        if cased is not None:
            return cased
        tech = _CANONICAL_TECH_TOKENS.get(word)
        if tech is not None:
            return tech
        if word == "mah":
            return self.mah(raw_shape, capitalize_start, noisy_title, context)
        if contains_digit(word):
            cased = self.alphanumeric(word, raw_surface)
            if cased is not None:
                return cased
        apostrophe = word.find("'")
        if apostrophe > 0:
            return self.apostrophized(
                word[:apostrophe],
                word[apostrophe:],
                raw_shape,
                raw_surface,
                capitalize_start,
                noisy_title,
            )
        word = self.foreign_upper_ascii_i(word, raw_shape, raw_surface)
        if not self.sentence_all_caps and context & CTX_PROMOTE_PROPER_IN_CONTEXT:
            return tr_capitalize(word)
        if word in _MONTHS_AND_DAYS:
            date_context = (
                context & (CTX_ADJ_DATE_NUM | CTX_BEFORE_GAZETTEER_OR_HONORIFIC) != 0
            )
            author_title = (
                not self.sentence_all_caps
                and not noisy_title
                and raw_shape == CasingShape.TITLE
            )
            if capitalize_start or date_context or author_title:
                return tr_capitalize(word)
            return word
        cc = self.knowledge.lookup_casing(word)
        cased = _from_corpus_counts(word, raw_shape, capitalize_start, cc)
        if cased is not None:
            return cased
        cased = self.from_lexicon(word, cc)
        if cased is not None:
            return cased
        cased = self.author_casing(
            word, raw_shape, raw_surface, capitalize_start, noisy_title, context, cc
        )
        if cased is not None:
            return cased
        return tr_capitalize(word) if capitalize_start else word

    def dotted_or_initial(
        self,
        word: str,
        raw_shape: CasingShape,
        capitalize_start: bool,
        context: int,
    ) -> str | None:
        dotted = _CANONICAL_DOTTED_ABBREVIATIONS.get(word)
        if dotted is not None:
            lower_first = dotted[:1].islower()
            return tr_capitalize(dotted) if capitalize_start and lower_first else dotted
        if is_personal_initial(word):
            upper = (
                context & CTX_PROMOTE_PROPER_IN_CONTEXT != 0
                or capitalize_start
                or (not self.sentence_all_caps and raw_shape == CasingShape.TITLE)
            )
            return tr_upper(word) if upper else word
        return None

    def mah(
        self,
        raw_shape: CasingShape,
        capitalize_start: bool,
        noisy_title: bool,
        context: int,
    ) -> str:
        if context & CTX_AFTER_NUMBER:
            return "mAh"
        if (
            not self.sentence_all_caps
            and not noisy_title
            and (
                raw_shape == CasingShape.TITLE
                or context & CTX_BEFORE_GAZETTEER_OR_HONORIFIC
            )
        ):
            return "Mah"
        return "Mah" if capitalize_start else "mah"

    def alphanumeric(self, word: str, raw_surface: str | None) -> str | None:
        spec = _numeric_tech_spec(word)
        if spec is not None:
            return spec
        if raw_surface is None or self.sentence_all_caps:
            return None
        raw = raw_surface.replace("’", "'")
        if _has_any_upper_letter(raw) and tr_lower(raw) == word:
            return raw
        apostrophe = word.find("'")
        if apostrophe <= 0:
            return None
        if raw.find("'") == apostrophe:
            raw_stem = raw[:apostrophe]
            if (
                _has_any_upper_letter(raw_stem)
                and tr_lower(raw_stem) == word[:apostrophe]
            ):
                return raw_stem + word[apostrophe:]
        return None

    def apostrophized(
        self,
        stem: str,
        tail: str,
        raw_shape: CasingShape,
        raw_surface: str | None,
        capitalize_start: bool,
        noisy_title: bool,
    ) -> str:
        if is_digits_or_punct_only(stem):
            return stem + tail
        if stem in _CANONICAL_UPPER_ACRONYM_STEMS:
            return tr_upper(stem) + tail
        n = len(stem)
        if raw_surface is not None and not self.sentence_all_caps:
            raw = raw_surface.replace("’", "'")
            a = raw.find("'")
            raw_stem = raw[:a] if a > 0 else raw
            shape = detect_shape(raw_stem)
            if shape == CasingShape.UPPER and 2 <= n <= 6:
                return tr_upper(stem) + tail
            if (
                shape == CasingShape.MIXED
                and not noisy_title
                and tr_lower(raw_stem) == stem
                and not self.lexicon_role(stem).has_common
            ):
                return raw_stem + tail
        cc = self.knowledge.lookup_casing(stem)
        if cc is not None:
            mixed = cc.best_mixed_surface
            if mixed is not None and cc.mixed >= 4 and cc.mixed > cc.lower + cc.title:
                return mixed + tail
            if cc.upper >= 5 and cc.upper > (cc.lower + cc.title) * 2 and 2 <= n <= 6:
                return tr_upper(stem) + tail
        if (
            not self.sentence_all_caps
            and raw_shape == CasingShape.UPPER
            and 2 <= n <= 6
        ):
            return tr_upper(stem) + tail
        if not capitalize_start and raw_shape == CasingShape.LOWER:
            if (
                cc is not None
                and cc.lower >= 15
                and cc.lower > (cc.title + cc.upper + cc.apostrophe_stem) * 4
            ):
                return stem + tail
            raw_had_apostrophe = raw_surface is not None and (
                "'" in raw_surface or "’" in raw_surface
            )
            if raw_had_apostrophe and stem in _LOWERCASE_APOSTROPHE_SLANG_STEMS:
                return stem + tail
        return tr_capitalize(stem) + tail

    def foreign_upper_ascii_i(
        self, word: str, raw_shape: CasingShape, raw_surface: str | None
    ) -> str:
        """The word with its "ı" as "i" when it was written in uppercase with an "I"
        that can be a foreign "I", such as "DAVID", and the corpus has the "i"
        spelling."""
        raw = raw_surface
        if raw is None:
            return word
        if (
            self.sentence_all_caps
            or raw_shape != CasingShape.UPPER
            or "I" not in raw
            or has_upper_turkish_diacritics(raw)
            or "ı" not in word
        ):
            return word
        cc = self.knowledge.lookup_casing(word)
        if (cc is None or cc.total() < 3) and not self.lexicon_role(word).has_any():
            folded = word.replace("ı", "i")
            alt = self.knowledge.lookup_casing(folded)
            if alt is not None and alt.total() >= 4:
                return folded
        return word

    def from_lexicon(self, word: str, cc: CasingCounts | None) -> str | None:
        if (cc is not None and (cc.total() >= 5 or cc.lower >= 2)) or len(word) < 2:
            return None
        role = self.lexicon_role(word)
        if not role.has_common and role.only_bare_abbr and len(word) <= 5:
            return tr_upper(word)
        if not role.has_common and role.has_proper_no_apostrophe:
            return tr_capitalize(word)
        return None

    def author_casing(
        self,
        word: str,
        raw_shape: CasingShape,
        raw_surface: str | None,
        capitalize_start: bool,
        noisy_title: bool,
        context: int,
        cc: CasingCounts | None,
    ) -> str | None:
        if self.sentence_all_caps:
            return None
        if (
            not noisy_title
            and raw_shape == CasingShape.MIXED
            and raw_surface is not None
        ):
            mixed = self.camel_or_hyphen_case(word, raw_surface, cc)
            if mixed is not None:
                return mixed
        if raw_shape == CasingShape.TITLE and not capitalize_start:
            if not noisy_title:
                if (
                    context & CTX_BEFORE_GAZETTEER_OR_HONORIFIC
                    or cc is None
                    or cc.lower < 25
                    or cc.title * 5 >= cc.lower
                ):
                    return tr_capitalize(word)
            elif (cc is None or cc.lower < 3) and not self.lexicon_role(
                word
            ).has_common:
                return tr_capitalize(word)
        n = len(word)
        if raw_shape == CasingShape.UPPER and n >= 2:
            if n <= 5 and (cc is None or cc.lower < 15):
                return tr_upper(word)
            if (
                n <= 8
                and cc is not None
                and cc.upper >= 4
                and cc.upper > (cc.lower + cc.title) * 2
            ):
                return tr_upper(word)
        return None

    def camel_or_hyphen_case(
        self, word: str, raw: str, cc: CasingCounts | None
    ) -> str | None:
        raw = raw.replace("’", "'")
        if word.find("-") > 0 and tr_lower(raw) == word:
            return raw
        if (
            (cc is None or cc.lower < 5)
            and not _is_shift_slip_prefix(raw)
            and not self.lexicon_role(word).has_common
        ):
            raw_lower = tr_lower(raw)
            if raw_lower == word:
                return raw
            if (
                len(raw_lower) >= 4
                and len(word) > len(raw_lower)
                and word.startswith(raw_lower)
            ):
                return raw + word[len(raw) :]
        return None

    def lexicon_role(self, word: str) -> _LexiconRole:
        role = _LexiconRole()
        if len(word) < 2:
            return role
        for a in self.morph.strict_analyses(word):
            if not self.morph.is_known_lexical(a):
                continue
            has_ending = a.suffix != ""
            secondary_pos = a.dict_item.secondary_pos
            if secondary_pos == SecondaryPos.Abbreviation:
                role.has_any_proper = True
                if not has_ending:
                    role.only_bare_abbr = True
            elif secondary_pos == SecondaryPos.ProperNoun:
                role.has_any_proper = True
                if not has_ending or (
                    not self.morph.proper_noun_takes_apostrophe(a)
                    and not any(m.id_ == "A3pl" for m, _ in a.morphemes)
                ):
                    role.has_proper_no_apostrophe = True
            else:
                role.has_common = True
        return role


def _from_corpus_counts(
    word: str,
    raw_shape: CasingShape,
    capitalize_start: bool,
    cc: CasingCounts | None,
) -> str | None:
    if cc is None:
        return None
    mixed = cc.best_mixed_surface
    if (
        mixed is not None
        and cc.mixed >= 4
        and cc.mixed > cc.lower + cc.title + cc.upper
    ):
        return mixed
    n = len(word)
    if cc.upper >= 8 and cc.upper > (cc.lower + cc.title) * 2 and 2 <= n <= 6:
        return tr_upper(word)
    if (
        cc.total() >= 6
        and cc.title > cc.lower * 3
        and cc.title >= 5
        and (
            capitalize_start
            or raw_shape != CasingShape.LOWER
            or word not in _LOWERCASE_HEADLINE_BIAS_STOPWORDS
        )
    ):
        return tr_capitalize(word)
    return None


def _has_any_upper_letter(s: str) -> bool:
    return any(c.isalpha() and c.isupper() for c in s)


def _is_shift_slip_prefix(s: str) -> bool:
    """Whether a word starts with two capitals and has no others, as when the shift
    key was held too long."""
    return (
        len(s) >= 3
        and s[0].isupper()
        and s[1].isupper()
        and not any(c.isalpha() and c.isupper() for c in s[2:])
    )


def _numeric_tech_spec(word: str) -> str | None:
    """A number followed by a unit of frequency, bandwidth or charge, with the
    unit's usual case, such as "3GHz"."""
    digits = 0
    for c in word:
        if not c.isdecimal():
            break
        digits += 1
    if digits == 0 or digits >= len(word):
        return None
    unit = _TECH_UNITS.get(word[digits:])
    if unit is None:
        return None
    return word[:digits] + unit
