"""
Restoring the Turkish letters of text, with a lattice of candidate words.

It restores text as Zemberek's `LatticeDeasciifier` does. Unlike
`zeyrek.deasciifier.deasciify`, which decides each letter from the letters around it, it
restores whole words:

1. Each token gets its candidate spellings: the analyses of the token as if it had the
   diacritics it's missing (informal Turkish included), spellings seen in a corpus for
   the same ASCII letters, and, for words the lexicon doesn't have, the most likely
   spellings by a model of letters and vowel harmony.
2. A beam search from left to right chooses a candidate for each token, scored by the
   words before it.
3. A pass from right to left, and one back if that changed anything, change a token's
   candidate when the words on both sides and the content words further away prefer
   another one.

The scores are those of Zemberek's model, `resources/deasciifier/lattice_deasciifier.bin`:
corpus priors, the letter model and the weights of the sentence features. The
arithmetic is Java's: 64-bit hashes of the features and 32-bit float scores.
"""

import functools
import itertools
import math
import os
import re
import struct
from array import array
from collections import OrderedDict
from enum import Enum, IntEnum
from importlib import resources
from typing import NamedTuple

from zeyrek import tr
from zeyrek.attributes import PrimaryPos, RootAttribute, SecondaryPos
from zeyrek.informal_morphotactics import InformalTurkishMorphotactics
from zeyrek.lexicon import DictionaryItem
from zeyrek.lexicon_cache import CachedLexicon
from zeyrek.rulebasedanalyzer import RuleBasedAnalyzer, SingleAnalysis
from zeyrek.spelling import _lower as turkish_lower
from zeyrek.unknown_tokens import normalize_apostrophes

try:
    import zeyrek_rs
except ImportError:
    zeyrek_rs = None

_MODEL = (
    resources.files("zeyrek") / "resources" / "deasciifier" / "lattice_deasciifier.bin"
)


class CircumflexMode(Enum):
    """Which circumflexes (â, î, û) the deasciifier writes. Circumflexes already in the
    text are always kept."""

    NONE = "none"
    """No new circumflexes."""
    DISAMBIGUATION_ONLY = "disambiguation_only"
    """Only those that tell words apart, as in "kâr" and "kar" or "hâlâ" and "hala"."""
    FULL = "full"
    """Every circumflex the dictionaries or the corpus have."""


_DISAMBIGUATING_CIRCUMFLEX_LEMMAS = frozenset([
    "kâr", "hâlâ", "âdet", "âmâ", "dâhi", "dâhice", "âşık", "hâkim", "âlem", "yâr",
    "şûra", "tâbi", "vâris", "resmî", "askerî", "millî", "tarihî", "dinî", "ilmî",
    "edebî",
])  # fmt: skip
_BEAM_WIDTH = 4
_PLAIN_TOKEN_CACHE = 1024
_VULGAR_SURFACE_CACHE = 4096

# Java's float, int and long arithmetic.
_FLOAT = struct.Struct("f")
_M32 = 0xFFFFFFFF
_M64 = 0xFFFFFFFFFFFFFFFF


def _f32(x: float) -> float:
    return _FLOAT.unpack(_FLOAT.pack(x))[0]


def _round(x: float) -> int:
    """Java's `Math.round` of a float."""
    return math.floor(x + 0.5)


_NEG_INF = float("-inf")

# The features hash with SplitMix64, and words with FNV-1a over their UTF-16 code units.
_GOLDEN_GAMMA = 0x9E3779B97F4A7C15


def _mix64(z: int) -> int:
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _M64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _M64
    return z ^ (z >> 31)


def _hash1(namespace: int, a: int) -> int:
    return _mix64(((namespace * _GOLDEN_GAMMA) & _M64) ^ _mix64(a & _M64))


def _hash2(namespace: int, a: int, b: int) -> int:
    h = _mix64(((namespace * _GOLDEN_GAMMA) & _M64) ^ (a & _M64))
    return _mix64(h ^ ((b * _GOLDEN_GAMMA) & _M64))


def _hash3(namespace: int, a: int, b: int, c: int) -> int:
    h = _mix64(((namespace * _GOLDEN_GAMMA) & _M64) ^ (a & _M64))
    h = _mix64(h ^ ((b * _GOLDEN_GAMMA) & _M64))
    return _mix64(h ^ (c & _M64))


def _hash_string(text: str) -> int:
    h = 0xCBF29CE484222325
    for c in text:
        h = ((h ^ ord(c)) * 0x100000001B3) & _M64
    return _mix64(h)


def _hash_prefix(text: str, size: int) -> int:
    return _hash_string(text[:size])


def _hash_suffix(text: str, size: int) -> int:
    return _hash_string(text[max(0, len(text) - size) :])


class _Reader:
    """Reads the values Java's `DataOutputStream` writes."""

    def __init__(self, data: bytes):
        self.data = data
        self.offset = 0

    def unpack(self, fmt: str):
        values = struct.unpack_from(fmt, self.data, self.offset)
        self.offset += struct.calcsize(fmt)
        return values

    def int(self) -> int:
        return self.unpack(">i")[0]

    def bytes(self, size: int) -> bytes:
        value = self.data[self.offset : self.offset + size]
        self.offset += size
        return value

    def array(self, typecode: str, count: int) -> array:
        values = array(typecode)
        values.frombytes(self.bytes(count * values.itemsize))
        if struct.pack("=H", 1) != struct.pack(">H", 1):
            values.byteswap()
        return values

    def utf(self) -> str:
        (size,) = self.unpack(">H")
        return self.bytes(size).decode("utf-8")

    def expect(self, magic: int, version: int, name: str):
        if self.int() != magic or self.int() != version:
            raise ValueError(f"Not a {name} of the lattice deasciifier model")


class _WeightTable:
    """The weights of hashed features, found with Zemberek's `MultiLevelMphf`, a
    minimal perfect hash, and checked with a 16-bit fingerprint of the feature. A
    feature that isn't in the table weighs 0."""

    def __init__(self, reader: _Reader):
        reader.expect(0x5A4C5754, 1, "weight table")
        count = reader.int()
        self.size = count
        self.levels: list[tuple[int, int, bytes, array]] = []
        if count == 0:
            return
        for _ in range(reader.int()):
            key_count = reader.int()
            bucket_count = reader.int()
            seeds = reader.bytes(bucket_count)
            failed = reader.array("i", reader.int())
            self.levels.append((key_count, bucket_count, seeds, failed))
        self.fingerprints = reader.array("H", count)
        self.codes = reader.bytes(count)
        self.codebook = list(reader.array("f", 256))

    def get(self, key: int) -> float:
        if not self.levels:
            return 0.0
        k0 = key & _M32
        k1 = (key >> 32) & _M32
        initial = _mphf_hash(k0, k1, 0)
        slot = 0
        for level, (key_count, bucket_count, seeds, _) in enumerate(self.levels):
            seed = seeds[initial % bucket_count]
            if seed:
                slot = _mphf_hash(k0, k1, seed) % key_count
                if level:
                    slot = self.levels[level - 1][3][slot]
                break
        fingerprint = ((key >> 48) ^ (key >> 32) ^ (key >> 16)) & 0xFFFF
        if self.fingerprints[slot] != (fingerprint or 1):
            return 0.0
        return self.codebook[self.codes[slot]]

    def sum(self, keys: list[int]) -> float:
        total = 0.0
        for key in keys:
            weight = self.get(key)
            if weight:
                total = _f32(total + weight)
        return total


def _mphf_hash(k0: int, k1: int, seed: int) -> int:
    d = seed if seed > 0 else 0x811C9DC5
    d = ((d ^ k0) * 16777619) & _M32
    d = ((d ^ k1) * 16777619) & _M32
    return d & 0x7FFFFFFF


class _ConfusionSet(NamedTuple):
    """The spellings of an ASCII word seen in the corpus, most frequent first, with
    their log probabilities."""

    surfaces: tuple[str, ...]
    log_probs: tuple[float, ...]

    def log_prob(self, surface: str, unseen: float) -> float:
        for seen, log_prob in zip(self.surfaces, self.log_probs, strict=True):
            if seen == surface:
                return log_prob
        return unseen


_SEED_FOREIGN_KEEP = frozenset([
    "bios", "ram", "rom", "iso", "cpu", "gpu", "usb", "hdmi", "wifi", "pdf", "html",
    "http", "https", "url", "uri", "api", "sdk", "sql", "xml", "json", "css", "php",
    "linux", "windows", "macos", "android", "ios", "iphone", "ipad", "apple", "google",
    "microsoft", "youtube", "facebook", "twitter", "instagram", "whatsapp", "linkedin",
    "github", "docker", "kubernetes", "online", "superonline", "offline", "link",
    "email", "server", "client", "browser", "router", "bluetooth", "ssd", "hdd", "lcd",
    "oled", "uhd", "raid", "rfid", "midi", "ibm", "intel", "nvidia", "amd", "cisco",
    "oracle", "sap", "cia", "fbi", "nsa", "nato", "uefa", "fifa", "fiba", "nba", "ceo",
    "cfo", "cto", "coo", "vip", "dns", "vpn", "tcp", "udp", "ssh", "ftp", "smtp",
    "imap", "gui", "cli", "iot", "erp", "crm", "seo", "gif", "jpeg", "jpg", "png",
    "mp3", "mp4", "mkv", "rar", "exe", "dll", "apk", "ikea", "bim", "migros",
    "carrefour", "starbucks", "netflix", "spotify", "amazon", "tesla", "spacex",
    "boeing", "airbus", "ford", "fiat", "audi", "mini", "nikon", "canon", "sony",
    "samsung", "xiaomi", "huawei", "asus", "acer", "dell", "lenovo", "philips", "bosch",
    "siemens", "lg", "sdn",
])  # fmt: skip
_SEED_ALLCAPS_FOREIGN = frozenset([
    "it", "ai", "ui", "ux", "id", "ip", "os", "pc", "tv", "cd", "dvd", "hd", "sd",
    "sim", "pin", "bit", "ram", "rom", "iso", "bios", "cia", "fbi", "ibm", "avi", "zip",
    "bbc", "cnn", "ntv", "usb", "cpu", "gpu", "ssd",
])  # fmt: skip
_ALLCAPS_TURKISH_ACRONYMS = {
    "tuik": "tüik", "tubitak": "tübitak", "osym": "ösym", "iett": "iett",
    "iski": "iski", "aihm": "aihm", "dhmi": "dhmi", "disk": "disk", "tisk": "tisk",
    "igdas": "iğdaş", "tedas": "tedaş", "botas": "botaş", "tusas": "tusaş",
    "rtuk": "rtük", "tusiad": "tüsiad", "musiad": "müsiad", "turk": "türk",
    "turksat": "türksat", "turkcell": "turkcell", "ibb": "ibb", "ito": "ito",
    "itu": "itü", "odtu": "odtü", "ytu": "ytü", "ktu": "ktü", "ab": "ab", "abd": "abd",
    "tbmm": "tbmm", "kktc": "kktc", "tcdd": "tcdd", "thy": "thy", "tsk": "tsk",
    "sgk": "sgk", "kdv": "kdv", "trt": "trt", "ptt": "ptt", "kyk": "kyk", "meb": "meb",
    "egm": "egm", "hgs": "hgs", "ogs": "ogs", "pkk": "pkk", "chp": "chp", "akp": "akp",
    "mhp": "mhp", "tobb": "tobb", "bddk": "bddk", "spk": "spk", "epdk": "epdk",
    "kvkk": "kvkk", "kobi": "kobi", "toki": "toki", "afad": "afad", "umke": "umke",
    "iskur": "işkur", "kosgeb": "kosgeb", "otv": "ötv", "mit": "mit", "ais": "ais",
    "ales": "ales", "kpss": "kpss", "yks": "yks", "lgs": "lgs", "tff": "tff",
    "tcmb": "tcmb", "tmsf": "tmsf",
}  # fmt: skip
_SEED_UNLISTED_TURKISH = {
    "superpozisyon": "süperpozisyon", "superpozisyonu": "süperpozisyonu",
    "tensor": "tensör", "tensorler": "tensörler", "tensorlere": "tensörlere",
    "kubit": "kübit", "kubitler": "kübitler", "kubitlerin": "kübitlerin",
    "kubitlerinin": "kübitlerinin", "sarj": "şarj", "sarji": "şarjı",
    "sarzim": "şarzım", "sarzi": "şarzı", "yanliz": "yanlız", "yanlizca": "yanlızca",
    "birsey": "birşey", "birseyler": "birşeyler", "bisey": "bişey",
    "biseyler": "bişeyler", "bisi": "bişi", "bise": "bişe", "bikac": "bikaç",
    "hicbi": "hiçbi", "hicbirsey": "hiçbirşey", "hersey": "herşey",
    "insallah": "inşallah", "masallah": "maşallah", "napalim": "napalım",
    "naptin": "naptın", "sagol": "sağol", "sagolun": "sağolun", "yazikki": "yazıkki",
    "hosbulduk": "hoşbulduk", "hosgeldin": "hoşgeldin", "hosgeldiniz": "hoşgeldiniz",
    "arkdaslar": "arkdaşlar", "ogretmnler": "öğretmnler", "orjinal": "orjinal",
}  # fmt: skip
_TABOO_SURFACES = frozenset([
    "sik", "siki", "sikin", "sikti", "göt", "götü", "göte", "amcık",
])  # fmt: skip


class _LexiconPriors:
    """How often each spelling of an ASCII word is seen in a corpus, for common words
    and, in the middle of a sentence, for proper nouns; words to keep in ASCII, such as
    "windows"; and how often each lemma is seen."""

    def __init__(self, reader: _Reader):
        reader.expect(0x5A4C5052, 2, "lexicon prior table")
        self.foreign_keep = _SEED_FOREIGN_KEEP | {
            reader.utf() for _ in range(reader.int())
        }
        self.confusions = self._read_confusions(reader)
        for ascii_word, surface in _SEED_UNLISTED_TURKISH.items():
            self.confusions.setdefault(ascii_word, _ConfusionSet((surface,), (0.0,)))
        self.proper_confusions = self._read_confusions(reader)
        self.lemma_counts = _WeightTable(reader)

    @staticmethod
    def _read_confusions(reader: _Reader) -> dict[str, _ConfusionSet]:
        confusions = {}
        for _ in range(reader.int()):
            key = reader.utf()
            reader.unpack(">H")
            (count,) = reader.unpack(">B")
            surfaces = []
            log_probs = []
            for _ in range(count):
                surfaces.append(reader.utf())
                log_probs.append(reader.unpack(">b")[0] / 16.0)
            confusions[key] = _ConfusionSet(tuple(surfaces), tuple(log_probs))
        return confusions

    def is_foreign_ascii_keep(self, ascii_lower: str, casing: "_Casing") -> bool:
        if ascii_lower == "yok":
            return False
        if casing == _Casing.UPPER:
            if ascii_lower in _ALLCAPS_TURKISH_ACRONYMS:
                return False
            if ascii_lower in _SEED_ALLCAPS_FOREIGN:
                return True
        return ascii_lower in self.foreign_keep

    def confusion(
        self, ascii_lower: str, casing: "_Casing", sentence_start: bool
    ) -> "_ConfusionSet | None":
        """The spellings of a word: of a proper noun first for a capitalized word in the
        middle of a sentence, and of a common word first otherwise."""
        if not sentence_start and casing == _Casing.TITLE:
            proper = self.proper_confusions.get(ascii_lower)
            return proper if proper is not None else self.confusions.get(ascii_lower)
        lower = self.confusions.get(ascii_lower)
        return lower if lower is not None else self.proper_confusions.get(ascii_lower)

    def lemma_log_count(self, candidate: "_Candidate") -> float:
        count = self.lemma_counts.get(candidate.lemma_hash)
        if count == 0.0 and candidate.base_lemma_hash != candidate.lemma_hash:
            count = self.lemma_counts.get(candidate.base_lemma_hash)
        return count


class _Model(NamedTuple):
    priors: _LexiconPriors
    letters: _WeightTable
    sentences: _WeightTable


@functools.cache
def _model() -> _Model:
    reader = _Reader(_MODEL.read_bytes())
    reader.expect(0x5A4C444D, 1, "model")
    return _Model(_LexiconPriors(reader), _WeightTable(reader), _WeightTable(reader))


_TURKISH_SPECIFIC = frozenset("çÇğĞıİöÖşŞüÜâîûÂÎÛ")
_LETTERS = frozenset(tr.all_lower + tr.all_upper)
_APOSTROPHES = frozenset("'’‘`")
# Java's `Character.isWhitespace`.
_WHITESPACE = frozenset("\t\n\x0b\x0c\r\x1c\x1d\x1e\x1f               　")


def _is_letter(c: str) -> bool:
    return c in _LETTERS


def _is_digit(c: str) -> bool:
    return c.isdecimal()


def _char_lower(c: str) -> str:
    lower = c.lower()
    return lower if len(lower) == 1 else c


def _char_upper(c: str) -> str:
    upper = c.upper()
    return upper if len(upper) == 1 else c


def _contains_pinned(word: str) -> bool:
    return any(c in _TURKISH_SPECIFIC for c in word)


def _contains_non_dotless_diacritic(word: str) -> bool:
    return any(c in _TURKISH_SPECIFIC and c != "ı" for c in word)


def _contains_circumflex(word: str) -> bool:
    return any(c in "âîûÂÎÛ" for c in word)


def _turkish_lower_char(c: str) -> str:
    if c == "I":
        return "ı"
    if c == "İ":
        return "i"
    return _char_lower(c)


def _to_turkish_lower(word: str) -> str:
    return "".join(_turkish_lower_char(c) for c in word)


def _turkish_upper_char(c: str) -> str:
    if c == "i":
        return "İ"
    if c == "ı":
        return "I"
    return _char_upper(c)


def _ascii_lower_char(c: str) -> str:
    if "a" <= c <= "z":
        return c
    ascii_letter = tr.to_ascii(c)
    if "a" <= ascii_letter <= "z":
        return ascii_letter
    if "A" <= ascii_letter <= "Z":
        return ascii_letter.lower()
    return "'" if ascii_letter in _APOSTROPHES else _char_lower(ascii_letter)


def _to_ascii_lower(word: str) -> str:
    return "".join(_ascii_lower_char(c) for c in word)


def _strip_circumflex(word: str) -> str:
    return tr.normalize_circumflex(word)


_VOWEL_INDEX = {
    "a": 0,
    "â": 0,
    "e": 1,
    "ı": 2,
    "i": 3,
    "î": 3,
    "o": 4,
    "ö": 5,
    "u": 6,
    "ü": 7,
    "û": 7,
}


def _is_vowel(c: str) -> bool:
    return c in _VOWEL_INDEX


def _is_front_vowel(c: str) -> bool:
    return c in "eiîöüû"


def _is_rounded_vowel(c: str) -> bool:
    return c in tr.vowels_rounded_set


def _high_vowel(front: bool, rounded: bool) -> str:
    if front:
        return "ü" if rounded else "i"
    return "u" if rounded else "ı"


def _has_ambiguous_ascii(ascii_lower: str) -> bool:
    return any(c in "acgiosu" for c in ascii_lower)


def _is_compatible(original: str, candidate: str, pin_dotless_i: bool = True) -> bool:
    """Whether a candidate is the word with diacritics added, and keeps each Turkish
    letter the word has. Without `pin_dotless_i`, the word's "ı" may be an "i"."""
    if len(original) != len(candidate):
        return False
    for orig, cand in zip(original, candidate, strict=True):
        if orig in _APOSTROPHES and cand in _APOSTROPHES:
            continue
        pinned = orig in _TURKISH_SPECIFIC and (pin_dotless_i or orig != "ı")
        if pinned:
            if _turkish_lower_char(orig) != cand:
                return False
        elif _ascii_lower_char(orig) != _ascii_lower_char(cand):
            return False
    return True


class _Casing(IntEnum):
    LOWER = 0
    TITLE = 1
    UPPER = 2
    MIXED = 3


class _Token(NamedTuple):
    start: int
    end: int
    original: str
    ascii_lower: str
    casing: _Casing
    apostrophe_index: int
    numeral_apostrophe: bool
    immutable: bool
    sentence_start: bool
    right_punct: str
    has_pinned_turkish: bool

    @property
    def has_apostrophe(self) -> bool:
        return 0 < self.apostrophe_index < len(self.original) - 1

    @property
    def is_plain_cacheable(self) -> bool:
        return (
            not self.immutable
            and not self.has_pinned_turkish
            and not self.numeral_apostrophe
            and self.apostrophe_index < 0
            and self.casing in (_Casing.LOWER, _Casing.TITLE)
        )

    def without_dotless_i_pin(self) -> "_Token":
        """The token with its "ı" read as an ASCII "i", for text lowercased as Turkish
        from uppercase ASCII: "ISTANBUL" as "ıstanbul"."""
        return self._replace(
            has_pinned_turkish=_contains_non_dotless_diacritic(self.original)
        )


def _apply_casing_and_pins(token: _Token, candidate: str, foreign_stem: int) -> str:
    """The candidate in the case of the token's letters, keeping the token's Turkish
    letters and the first `foreign_stem` characters."""
    original = token.original
    if (
        token.casing == _Casing.LOWER
        and not token.has_pinned_turkish
        and not foreign_stem
    ):
        return candidate
    if len(original) != len(candidate):
        return original
    out = []
    for i, (orig, cand) in enumerate(zip(original, candidate, strict=True)):
        pinned = token.has_pinned_turkish and orig in _TURKISH_SPECIFIC
        if (
            orig in _APOSTROPHES
            or not _is_letter(orig)
            or pinned
            or i < foreign_stem
            or _ascii_lower_char(orig) != _ascii_lower_char(cand)
        ):
            out.append(orig)
        else:
            out.append(_turkish_upper_char(cand) if orig.isupper() else cand)
    return "".join(out)


def _detect_casing(text: str, limit: int) -> _Casing:
    upper = lower = 0
    first_upper = None
    for c in text[:limit] if limit > 0 else text:
        if not _is_letter(c):
            continue
        is_upper = c.isupper()
        if first_upper is None:
            first_upper = is_upper
        if is_upper:
            upper += 1
        else:
            lower += 1
    if upper == 0:
        return _Casing.LOWER
    if lower == 0:
        return _Casing.UPPER
    return _Casing.TITLE if first_upper and upper == 1 else _Casing.MIXED


def _is_camel_case(word: str) -> bool:
    if len(word) < 3 or _contains_pinned(word):
        return False
    seen_lower = False
    for c in word:
        if c in _APOSTROPHES:
            break
        if c.islower():
            seen_lower = True
        elif c.isupper() and seen_lower:
            return True
    return False


_ROMAN_NUMERAL = re.compile(r"(?:X{1,3}(?:IX|IV|V?I{0,3})|IX|IV|V?I{1,3}|V)")
_DOMAIN_NAME = re.compile(
    r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\.(?:com|org|net|edu|gov|tr|io|dev|ai|co|info|biz)"
    r"(?:/[^\u0085]*)?",
    re.ASCII | re.IGNORECASE,
)


def _is_roman_numeral(word: str) -> bool:
    return (
        2 <= len(word) <= 8
        and all(c in "IVX" for c in word)
        and _ROMAN_NUMERAL.fullmatch(word) is not None
    )


def _is_immutable_chunk(text: str, start: int, end: int) -> bool:
    """Whether a run of non-space characters is a URL, an e-mail address, a mention, a
    path or a domain name, which keep their letters."""
    while start < end and text[start] in "([{\"<'“‘":
        start += 1
    while end > start and text[end - 1] in ")]}\">'”’.,;:!?":
        end -= 1
    if end - start <= 1:
        return False
    if text[start] == "@":
        return True
    chunk = text[start:end]
    if not any(c in "_@:/." for c in chunk):
        return False
    if "_" in chunk or "://" in chunk:
        return True
    lower = chunk.lower()
    if lower.startswith(("http://", "https://", "ftp://", "www.", "mailto:")):
        return True
    at = chunk.find("@")
    if 0 < at < len(chunk) - 1 and chunk.find(".", at) > at:
        return True
    if chunk.startswith(("/", "./", "../")):
        return True
    return (
        chunk.find(".") > 0
        and not chunk.endswith(".")
        and _DOMAIN_NAME.fullmatch(chunk) is not None
    )


def _scan_number(text: str, start: int, chunk_end: int) -> tuple[int, int]:
    i = start
    apostrophe = -1
    while i < chunk_end:
        c = text[i]
        if _is_digit(c) or c in ".," and i + 1 < chunk_end and _is_digit(text[i + 1]):
            i += 1
        elif (
            apostrophe < 0
            and c in _APOSTROPHES
            and i + 1 < chunk_end
            and _is_letter(text[i + 1])
        ):
            apostrophe = i - start
            i += 1
        elif apostrophe >= 0 and _is_letter(c):
            i += 1
        else:
            break
    return i, apostrophe


def _scan_word(text: str, start: int, chunk_end: int) -> tuple[int, int]:
    i = start
    apostrophe = -1
    while i < chunk_end:
        c = text[i]
        if _is_letter(c) or _is_digit(c):
            i += 1
        elif c in _APOSTROPHES and i + 1 < chunk_end and _is_letter(text[i + 1]):
            if apostrophe < 0:
                apostrophe = i - start
            i += 1
        else:
            break
    return i, apostrophe


def _right_punct(text: str, token_end: int, chunk_end: int) -> str:
    if token_end < chunk_end:
        return text[token_end]
    look = token_end
    while look < len(text) and text[look] == " ":
        look += 1
    if look < len(text) and text[look] in "?!.,;:":
        return text[look]
    return " "


def _tokenize(text: str) -> list[_Token]:
    """The words, numbers and unchangeable chunks of a text, with where each starts and
    ends, and what the deasciifier needs to know about them."""
    tokens = []
    sentence_start = True
    length = len(text)
    pos = 0
    while pos < length:
        while pos < length and text[pos] in _WHITESPACE:
            if text[pos] in "\n\r":
                sentence_start = True
            pos += 1
        if pos >= length:
            break
        chunk_start = pos
        while pos < length and text[pos] not in _WHITESPACE:
            pos += 1
        chunk_end = pos

        if _is_immutable_chunk(text, chunk_start, chunk_end):
            original = text[chunk_start:chunk_end]
            tokens.append(
                _Token(
                    chunk_start,
                    chunk_end,
                    original,
                    _to_ascii_lower(original),
                    _Casing.MIXED,
                    -1,
                    False,
                    True,
                    sentence_start,
                    " ",
                    _contains_pinned(original),
                )
            )
            sentence_start = False
            continue

        i = chunk_start
        while i < chunk_end:
            c = text[i]
            if c in ".!?…":
                sentence_start = True
                i += 1
                continue
            if not _is_letter(c) and not _is_digit(c):
                i += 1
                continue
            start = i
            starts_with_digit = _is_digit(c)
            scan = _scan_number if starts_with_digit else _scan_word
            i, apostrophe = scan(text, start, chunk_end)
            right_punct = _right_punct(text, i, chunk_end)
            token = _span_token(
                text,
                start,
                i,
                apostrophe,
                starts_with_digit,
                sentence_start,
                right_punct,
            )
            tokens.append(token)
            sentence_start = right_punct in ".!?" and not (
                right_punct == "."
                and (len(token.original) == 1 or _is_roman_numeral(token.original))
            )
    return tokens


def _span_token(
    text: str,
    start: int,
    end: int,
    apostrophe: int,
    starts_with_digit: bool,
    sentence_start: bool,
    right_punct: str,
) -> _Token:
    original = text[start:end]
    numeral_apostrophe = starts_with_digit and apostrophe > 0
    if starts_with_digit and not numeral_apostrophe:
        return _Token(
            start,
            end,
            original,
            original,
            _Casing.LOWER,
            -1,
            False,
            True,
            sentence_start,
            right_punct,
            False,
        )
    casing = _detect_casing(original, apostrophe if apostrophe > 0 else len(original))
    # Alphanumeric words without an apostrophe, such as "covid19", are names or codes.
    immutable = _is_roman_numeral(original) or (
        apostrophe < 0
        and (_is_camel_case(original) or any(_is_digit(c) for c in original))
    )
    return _Token(
        start,
        end,
        original,
        _to_ascii_lower(original),
        casing,
        apostrophe,
        numeral_apostrophe,
        immutable,
        sentence_start,
        right_punct,
        _contains_pinned(original),
    )


def _has_letter_elongation(ascii_lower: str) -> bool:
    run = 1
    for previous, c in itertools.pairwise(ascii_lower):
        if c == previous:
            run += 1
            if run >= 3:
                return True
        else:
            run = 1
    return False


def _squeeze_elongations(ascii_lower: str, max_run: int) -> tuple[str, list[range]]:
    """The word with each run of three or more of a letter shortened to `max_run`
    letters, and the characters of the word each letter of it stands for."""
    letters = []
    spans = []
    i = 0
    n = len(ascii_lower)
    while i < n:
        c = ascii_lower[i]
        j = i + 1
        if "a" <= c <= "z":
            while j < n and ascii_lower[j] == c:
                j += 1
        if j - i >= 3:
            if max_run == 2:
                letters += [c, c]
                spans += [range(i, i + 1), range(i + 1, j)]
            else:
                letters.append(c)
                spans.append(range(i, j))
        else:
            for k in range(i, j):
                letters.append(ascii_lower[k])
                spans.append(range(k, k + 1))
        i = j
    return "".join(letters), spans


def _unsqueeze(restored: str, spans: list[range]) -> str:
    if len(restored) != len(spans):
        return restored
    out = [""] * spans[-1].stop
    for c, span in zip(restored, spans, strict=True):
        for p in span:
            out[p] = c
    return "".join(out)


def _restore_numeral_apostrophe(token: _Token) -> str:
    """The suffix after a number with the vowels and "ş" of how the number is read:
    "3'uncu" is "3'üncü", "6'sar" is "6'şar"."""
    apostrophe = token.apostrophe_index
    number = token.original[:apostrophe]
    suffix_ascii = token.ascii_lower[apostrophe + 1 :]
    front, rounded = True, False
    for v in reversed(_spoken_number_stem(number)):
        if _is_vowel(v):
            front, rounded = _is_front_vowel(v), _is_rounded_vowel(v)
            break
    distributive = suffix_ascii.startswith(("sar", "ser"))
    suffix = []
    for i, c in enumerate(suffix_ascii):
        raw = token.original[apostrophe + 1 + i]
        if token.has_pinned_turkish and raw in _TURKISH_SPECIFIC:
            lower = _turkish_lower_char(raw)
            suffix.append(lower)
            if _is_vowel(lower):
                front, rounded = _is_front_vowel(lower), _is_rounded_vowel(lower)
            continue
        if i == 0 and distributive and c == "s":
            suffix.append("ş")
        elif c == "e":
            front, rounded = True, False
            suffix.append("e")
        elif c == "a":
            front, rounded = False, False
            suffix.append("a")
        elif c in "iu":
            suffix.append(_high_vowel(front, rounded))
        else:
            suffix.append(c)
    return _to_ascii_lower(number) + token.original[apostrophe] + "".join(suffix)


_ONES = ["sıfır", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
_TENS = [
    "sıfır",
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


def _spoken_number_stem(number: str) -> str:
    """The last word of how a number is read, which its suffixes harmonize with."""
    if not number:
        return "sıfır"
    last_separator = max(number.rfind("."), number.rfind(","))
    if last_separator >= 0:
        tail = number[last_separator + 1 :]
        if tail == "00":
            digits = _digits(number[:last_separator])
            if not digits.strip("0"):
                return "sıfır"
        elif len(tail) == 3 and number[last_separator] == ".":
            digits = _digits(number)
        else:
            digits = _digits(tail)
    else:
        digits = _digits(number)
    if not digits.strip("0"):
        return "sıfır"
    if digits[-1] != "0":
        return _ONES[max(0, "0123456789".find(digits[-1]))]
    zeros = len(digits) - len(digits.rstrip("0"))
    if zeros == 1 and len(digits) >= 2:
        return _TENS[max(0, "0123456789".find(digits[-2]))]
    if zeros == 2:
        return "yüz"
    if 3 <= zeros <= 5:
        return "bin"
    if 6 <= zeros <= 8:
        return "milyon"
    if 9 <= zeros <= 11:
        return "milyar"
    return "trilyon"


def _digits(text: str) -> str:
    return "".join(c for c in text if _is_digit(c))


_POS_ORDINALS = {pos: i for i, pos in enumerate(PrimaryPos)}


def _secondary_short_form(pos: "SecondaryPos | None") -> str:
    if pos is None or pos.value is None:
        return "None"
    return pos.value


def _last_vowel_harmony(word: str) -> int:
    """The class of the word's last vowel: 1 for a and ı, 2 for e, i, â and î, 3 for o
    and u, 4 for ö, ü and û, or 0 without a vowel."""
    for c in reversed(word):
        if c in "aı":
            return 1
        if c in "eiâî":
            return 2
        if c in "ou":
            return 3
        if c in "öüû":
            return 4
    return 0


class _Candidate:
    """A spelling of a token, with what its analysis says and the hashes its features
    are made of."""

    __slots__ = (
        "base_lemma_hash",
        "case",
        "case_hash",
        "content_word",
        "foreign_stem",
        "group_count",
        "informal",
        "last_group_pos",
        "lemma",
        "lemma_hash",
        "morph_tag_hash",
        "negative_or_imperative",
        "oov",
        "plural",
        "pos",
        "possessive",
        "question",
        "secondary_pos",
        "surface",
        "surface_hash",
        "vowel_harmony",
    )

    def __init__(
        self,
        surface: str,
        lemma: str,
        pos: PrimaryPos = PrimaryPos.Unknown,
        secondary_pos: "SecondaryPos | None" = SecondaryPos.NONE,
        last_group_pos: PrimaryPos = PrimaryPos.Unknown,
        case: str = "Nom",
        possessive: str = "Pnon",
        plural: bool = False,
        informal: bool = False,
        negative_or_imperative: bool = False,
        question: bool = False,
        oov: bool = True,
        foreign_stem: int = 0,
        group_count: int = 1,
    ):
        self.surface = surface
        self.lemma = lemma
        self.pos = pos
        self.secondary_pos = secondary_pos
        self.last_group_pos = last_group_pos
        self.case = case
        self.possessive = possessive
        self.plural = plural
        self.informal = informal
        self.negative_or_imperative = negative_or_imperative
        self.question = question
        self.oov = oov
        self.foreign_stem = foreign_stem
        self.group_count = group_count
        self.surface_hash = _hash_string(surface)
        self.lemma_hash = _hash_string(lemma)
        base_lemma = _strip_circumflex(lemma)
        self.base_lemma_hash = (
            self.lemma_hash if base_lemma == lemma else _hash_string(base_lemma)
        )
        self.case_hash = _hash_string(case)
        if oov:
            self.morph_tag_hash = _hash_string("OOV")
        else:
            tag = ":".join(
                [
                    pos.value,
                    _secondary_short_form(secondary_pos),
                    last_group_pos.value,
                    case,
                    possessive,
                ]
            )
            tag += (
                (":PL" if plural else "")
                + (":NEG" if negative_or_imperative else "")
                + (":Q" if question else "")
            )
            self.morph_tag_hash = _hash_string(tag)
        self.vowel_harmony = _last_vowel_harmony(surface)
        if len(surface) < 3:
            self.content_word = False
        elif oov:
            self.content_word = len(surface) >= 4
        else:
            self.content_word = pos in (
                PrimaryPos.Noun,
                PrimaryPos.Verb,
                PrimaryPos.Adjective,
                PrimaryPos.Adverb,
            )

    def with_surface(self, surface: str, informal: bool, question: bool):
        return _Candidate(
            surface,
            self.lemma,
            self.pos,
            self.secondary_pos,
            self.last_group_pos,
            self.case,
            self.possessive,
            self.plural,
            informal,
            self.negative_or_imperative,
            question,
            False,
            0,
            self.group_count,
        )

    def __repr__(self):
        return f"_Candidate({self.surface!r}, {self.lemma!r})"


_BOUNDARY = _Candidate("<s>", "<s>", group_count=0)


def _abbreviation(surface: str) -> _Candidate:
    return _Candidate(
        surface,
        surface,
        PrimaryPos.Noun,
        SecondaryPos.Abbreviation,
        PrimaryPos.Noun,
        oov=False,
    )


def _add_if_new(candidates: list[_Candidate], candidate: _Candidate) -> bool:
    if any(c.surface == candidate.surface for c in candidates):
        return False
    candidates.append(candidate)
    return True


def _is_obscure_only(candidates: list[_Candidate]) -> bool:
    """Whether every analysis is long, a reduplication or an abbreviation."""
    return not any(
        c.group_count <= 3
        and c.pos != PrimaryPos.Duplicator
        and c.secondary_pos != SecondaryPos.Abbreviation
        for c in candidates
    )


_LETTER_OPTIONS = {"c": "cç", "g": "gğ", "i": "iı", "o": "oö", "s": "sş", "u": "uü"}
_CONTEXT_RADIUS = 6


def _advance_harmony(previous: int, c: str) -> int:
    if c in "aı":
        return 1
    if c in "ou":
        return 2
    if c in "eiâî":
        return 3
    if c in "öüû":
        return 4
    return previous


def _letter_options(raw: str, ascii_lower: str, pin_turkish: bool) -> str:
    if not _is_letter(raw):
        return raw
    if pin_turkish and raw in _TURKISH_SPECIFIC:
        return _turkish_lower_char(raw)
    return _LETTER_OPTIONS.get(ascii_lower, ascii_lower)


def _symbol(c: str) -> int:
    a = _ascii_lower_char(c)
    if "a" <= a <= "z":
        return ord(a) - ord("a") + 1
    if c in _APOSTROPHES:
        return 29
    if _is_digit(c):
        return 30
    return 31


def _window_side(text: str, start: int, step: int) -> int:
    packed = 0
    p = start
    hit_space = False
    for k in range(_CONTEXT_RADIUS):
        if p < 0 or p >= len(text):
            symbol = 27
        else:
            c = text[p]
            p += step
            if c in _WHITESPACE:
                symbol = 27 if hit_space else 28
                hit_space = True
            else:
                symbol = _symbol(c)
        packed |= symbol << (k * 5)
    return packed


def _window(text: str, center: int) -> int:
    return _window_side(text, center - 1, -1) | (
        _window_side(text, center + 1, 1) << 32
    )


def _nearest_vowel(word: str, start: int, step: int) -> str:
    i = start
    while 0 <= i < len(word):
        if word[i] in "aeiou":
            return word[i]
        i += step
    return "_"


def _surrounding_vowels(word: str, pos: int) -> int:
    return (ord(_nearest_vowel(word, pos - 1, -1)) << 16) | ord(
        _nearest_vowel(word, pos + 1, 1)
    )


def _emission_features(
    window: int, prefix: int, suffix: int, vowels: int, pos: int, length: int, c: str
) -> list[int]:
    l1 = window & 0x1F
    l2 = window & 0x3FF
    l3 = window & 0x7FFF
    l5 = window & 0x1FFFFFF
    right = window >> 32
    r1 = right & 0x1F
    r2 = right & 0x3FF
    r3 = right & 0x7FFF
    r5 = right & 0x1FFFFFF
    dist_right = min(6, length - 1 - pos)
    dist_left = min(6, pos)
    ch = ord(c)
    return [
        _hash1(101, ch),
        _hash2(102, l1, ch),
        _hash2(103, l2, ch),
        _hash2(104, l3, ch),
        _hash2(105, l5, ch),
        _hash2(106, r1, ch),
        _hash2(107, r2, ch),
        _hash2(108, r3, ch),
        _hash2(109, r5, ch),
        _hash3(110, l1, r1, ch),
        _hash3(111, l2, r1, ch),
        _hash3(112, l1, r2, ch),
        _hash3(113, l2, r2, ch),
        _hash3(114, l3, r2, ch),
        _hash3(115, l2, r3, ch),
        _hash2(116, (dist_left << 4) | dist_right, ch),
        _hash3(117, suffix, dist_right, ch),
        _hash3(118, prefix, dist_left, ch),
        _hash3(119, vowels, dist_right, ch),
    ]


def _transition_features(
    previous: int, c: str, following: int, pos: int, length: int
) -> list[int]:
    features = [
        _hash2(130, previous, ord(c)),
        _hash3(131, previous, following, min(5, pos)),
    ]
    if pos == length - 1:
        features.append(_hash2(132, previous, ord(c)))
    return features


def _letter_scores(
    weights: _WeightTable, text: str, token: _Token, candidates: list[_Candidate]
) -> list[float]:
    """The letter model's score of each candidate, relative to the best one and at
    least -6, from the letters where the candidates differ."""
    k = len(candidates)
    word = token.ascii_lower
    length = len(word)
    if k <= 1 or any(len(c.surface) != length for c in candidates):
        return [0.0] * k
    harmony = [0] * k
    raw = [0.0] * k
    prefix = _hash_prefix(word, 4)
    suffix = _hash_suffix(word, 4)
    for pos in range(length):
        first = candidates[0].surface[pos]
        if all(
            c.surface[pos] == first and harmony[i] == harmony[0]
            for i, c in enumerate(candidates)
        ):
            harmony = [_advance_harmony(harmony[0], first)] * k
            continue
        window = _window(text, token.start + pos)
        vowels = _surrounding_vowels(word, pos)
        for i, candidate in enumerate(candidates):
            c = candidate.surface[pos]
            following = _advance_harmony(harmony[i], c)
            features = _emission_features(
                window, prefix, suffix, vowels, pos, length, c
            )
            features += _transition_features(harmony[i], c, following, pos, length)
            raw[i] = _f32(raw[i] + weights.sum(features))
            harmony[i] = following
    best = max(raw)
    return [min(0.0, max(-6.0, _f32(score - best))) for score in raw]


def _decode_letters(
    weights: _WeightTable, text: str, token: _Token, max_candidates: int
) -> list[tuple[str, float]]:
    """The most likely spellings of a word by the letter model, with their scores: the
    best one by Viterbi search over the vowel harmony states, then the best one with
    one letter changed."""
    original = token.original
    word = token.ascii_lower
    length = len(original)
    if length == 0:
        return [("", 0.0)]
    dp = [[_NEG_INF] * 5 for _ in range(length + 1)]
    dp[0][0] = 0.0
    back_state = [[0] * 5 for _ in range(length)]
    back_char = [[""] * 5 for _ in range(length)]
    prefix = _hash_prefix(word, 4)
    suffix = _hash_suffix(word, 4)
    options_at = []
    emissions_at = []
    for pos in range(length):
        options = _letter_options(original[pos], word[pos], token.has_pinned_turkish)
        options_at.append(options)
        emissions = [0.0] * len(options)
        if len(options) > 1:
            window = _window(text, token.start + pos)
            vowels = _surrounding_vowels(word, pos)
            for i, c in enumerate(options):
                emissions[i] = weights.sum(
                    _emission_features(window, prefix, suffix, vowels, pos, length, c)
                )
        emissions_at.append(emissions)
        for previous in range(5):
            score = dp[pos][previous]
            if score == _NEG_INF:
                continue
            for i, c in enumerate(options):
                following = _advance_harmony(previous, c)
                transition = weights.sum(
                    _transition_features(previous, c, following, pos, length)
                )
                total = _f32(_f32(score + emissions[i]) + transition)
                if total > dp[pos + 1][following]:
                    dp[pos + 1][following] = total
                    back_state[pos][following] = previous
                    back_char[pos][following] = c

    best_state = 0
    best_score = _NEG_INF
    for state in range(5):
        if dp[length][state] > best_score:
            best_score = dp[length][state]
            best_state = state
    best = [""] * length
    state = best_state
    for pos in range(length - 1, -1, -1):
        best[pos] = back_char[pos][state]
        state = back_state[pos][state]
    results = [("".join(best), best_score)]
    if max_candidates <= 1:
        return results
    for pos in range(length):
        if len(options_at[pos]) <= 1:
            continue
        for alternative in options_at[pos]:
            if alternative == best[pos]:
                continue
            path = best.copy()
            path[pos] = alternative
            surface = "".join(path)
            if any(s == surface for s, _ in results):
                continue
            score = _path_score(weights, path, options_at, emissions_at)
            results.append((surface, score))
    results.sort(key=lambda result: -result[1])
    return results[:max_candidates]


def _path_score(
    weights: _WeightTable,
    path: list[str],
    options_at: list[str],
    emissions_at: list[list[float]],
) -> float:
    total = 0.0
    previous = 0
    length = len(path)
    for pos, c in enumerate(path):
        index = options_at[pos].find(c)
        if index >= 0:
            total = _f32(total + emissions_at[pos][index])
        following = _advance_harmony(previous, c)
        total = _f32(
            total
            + weights.sum(_transition_features(previous, c, following, pos, length))
        )
        previous = following
    return total


# A regular noun for each last vowel and ending (a vowel, a voiced consonant, a voiceless
# one), whose analysis gives the suffixes after a word the lexicon doesn't have.
_PROTOTYPE_STEMS = [
    ("oda", "dal", "at"),
    ("kale", "bel", "et"),
    ("kapı", "kıl", "kış"),
    ("kedi", "dil", "iş"),
    ("koro", "kol", "not"),
    ("banliyö", "göl", "çöp"),
    ("kutu", "kul", "kuş"),
    ("ütü", "gül", "üç"),
]
_GLUED_CLITICS = [
    "misiniz", "musunuz", "miyiz", "muyuz", "miyim", "muyum", "misin", "musun", "midir",
    "mudur", "miydi", "muydu", "mi", "mu", "da", "de", "ta", "te",
]  # fmt: skip
_CASES = frozenset(["Acc", "Dat", "Loc", "Abl", "Gen", "Ins", "Equ"])
_POSSESSIVES = frozenset(["P1sg", "P2sg", "P3sg", "P1pl", "P2pl", "P3pl"])
# Prefixes of the dictionaries' proper nouns that start with a Turkish "I", such as
# "Isparta". Others that start with "ı" are English names lowercased as Turkish, such
# as "ıstanbul".
_DOTLESS_PROPER_PREFIXES = [
    "ığ", "ıhl", "ıld", "ılgaz", "ılgın", "ılı", "ırak", "ıraz", "ırg", "ırmak",
    "ısfahan", "ısparta", "ıstranca", "ıstıranca", "ışı", "ıtr",
]  # fmt: skip


def _morpheme_ids(analysis: SingleAnalysis) -> list[str]:
    return [morpheme.id_ for morpheme, _ in analysis.morphemes]


def _is_informal(analysis: SingleAnalysis) -> bool:
    return any(morpheme.informal for morpheme, _ in analysis.morphemes)


def _group_count(analysis: SingleAnalysis) -> int:
    return len(analysis.group_boundaries)


def _last_group_pos(analysis: SingleAnalysis) -> PrimaryPos:
    return analysis.pos if isinstance(analysis.pos, PrimaryPos) else PrimaryPos.Unknown


def _surface(analysis: SingleAnalysis) -> str:
    return turkish_lower(analysis.stem + analysis.suffix)


def _is_corrupted_dotless_proper_noun(item: DictionaryItem) -> bool:
    return (
        item.secondary_pos == SecondaryPos.ProperNoun
        and item.root.startswith("ı")
        and not item.root.startswith(tuple(_DOTLESS_PROPER_PREFIXES))
    )


def _is_false_friend(analysis: SingleAnalysis) -> bool:
    """Whether the analysis is a dictionary item no plain word should have: an
    abbreviation with suffixes ("tuslarla"), a proper noun made a verb ("acmış"), or an
    English proper noun with a Turkish "ı"."""
    item = analysis.dict_item
    return (
        (
            item.secondary_pos == SecondaryPos.Abbreviation
            and len(analysis.morphemes) > 1
        )
        or (
            item.secondary_pos == SecondaryPos.ProperNoun
            and _last_group_pos(analysis) == PrimaryPos.Verb
        )
        or _is_corrupted_dotless_proper_noun(item)
    )


def _is_vulgar_item(item: DictionaryItem) -> bool:
    return item.has_attribute(RootAttribute.Vulgar) or (
        item.ref_item is not None and item.ref_item.has_attribute(RootAttribute.Vulgar)
    )


def _is_lexicon_analysis(analysis: SingleAnalysis) -> bool:
    item = analysis.dict_item
    return not item.has_attribute(
        RootAttribute.Runtime
    ) and not _is_corrupted_dotless_proper_noun(item)


def _preference(analysis: SingleAnalysis, surface_has_circumflex: bool) -> int:
    item = analysis.dict_item
    score = -_group_count(analysis) * 10 + min(8, len(item.lemma)) * 2
    if _is_informal(analysis):
        score -= 8
    if item.secondary_pos == SecondaryPos.ProperNoun:
        score -= 4
    if item.secondary_pos == SecondaryPos.Abbreviation:
        score -= 6
    if item.has_attribute(RootAttribute.Ext):
        score -= 4
    lemma_has_circumflex = _contains_circumflex(turkish_lower(item.normalized_lemma))
    if surface_has_circumflex == lemma_has_circumflex:
        score += 4
    return score


def _candidate(
    surface: str, analysis: SingleAnalysis, circumflex: bool, foreign_stem: int
) -> _Candidate:
    item = analysis.dict_item
    ids = _morpheme_ids(analysis)
    case = "Nom"
    possessive = "Pnon"
    plural = negative = False
    for id_ in ids:
        if id_ in _CASES:
            case = id_
        elif id_ in _POSSESSIVES:
            possessive = id_
        elif id_ == "A3pl":
            plural = True
        elif id_ in ("Neg", "Imp", "Without"):
            negative = True
    question = item.primary_pos == PrimaryPos.Question or "Ques" in ids
    lemma = turkish_lower(item.lemma)
    if not circumflex:
        lemma = tr.normalize_circumflex(lemma)
    return _Candidate(
        surface,
        lemma,
        item.primary_pos,
        item.secondary_pos,
        _last_group_pos(analysis),
        case,
        possessive,
        plural,
        _is_informal(analysis),
        negative,
        question,
        False,
        foreign_stem,
        _group_count(analysis),
    )


class _Collector:
    """The candidates of each surface, keeping the most preferred analysis of each."""

    def __init__(self):
        self.by_surface: dict[str, tuple[_Candidate, int]] = {}

    def add(
        self,
        surface: str,
        analysis: SingleAnalysis,
        circumflex: bool,
        foreign_stem: int,
    ):
        score = _preference(analysis, circumflex)
        existing = self.by_surface.get(surface)
        if existing is not None and score < existing[1]:
            return
        self.by_surface[surface] = (
            _candidate(surface, analysis, circumflex, foreign_stem),
            score,
        )

    def candidates(self) -> list[_Candidate]:
        return [candidate for candidate, _ in self.by_surface.values()]


def _project_circumflex(surface: str, item: DictionaryItem) -> "str | None":
    """The surface with the circumflexes of the item's lemma, or `None` if that
    changes nothing."""
    lemma = turkish_lower(item.normalized_lemma)
    if not _contains_circumflex(lemma):
        return None
    chars = list(surface)
    for i in range(min(len(surface), len(lemma))):
        if lemma[i] in "âîû" and surface[i] == tr.normalize_circumflex(lemma[i]):
            chars[i] = lemma[i]
    projected = "".join(chars)
    return None if projected == surface else projected


def _word_prototype(spoken: str) -> str:
    lower = turkish_lower(spoken)
    vowel_class = -1
    for c in reversed(lower):
        vowel_class = _VOWEL_INDEX.get(c, -1)
        if vowel_class >= 0:
            break
    if vowel_class < 0:
        return "oda" if lower[-1:] == "k" else "kale"
    last = lower[-1]
    ending = 0 if _is_vowel(last) else (2 if last in "fstkçşhp" else 1)
    return _PROTOTYPE_STEMS[vowel_class][ending]


def _is_initialism(lower: str) -> bool:
    if len(lower) <= 2 or not any(_is_vowel(c) for c in lower):
        return True
    return not _is_vowel(lower[-1]) and not _is_vowel(lower[-2])


def _prototypes(spoken: str, upper_acronym: bool) -> list[str]:
    """Nouns whose suffixes a word takes: one for how the word is read and, for an
    uppercase acronym, one for how its last letter is read."""
    if not spoken:
        return ["kale"]
    digits_start = len(spoken)
    while digits_start > 0 and _is_digit(spoken[digits_start - 1]):
        digits_start -= 1
    if digits_start < len(spoken):
        return [_word_prototype(_spoken_number_stem(spoken[digits_start:]))]
    lower = turkish_lower(spoken)
    word_prototype = _word_prototype(lower)
    if not upper_acronym:
        return [word_prototype]
    letter_prototype = "oda" if lower[-1] == "k" else "kale"
    if letter_prototype == word_prototype:
        return [word_prototype]
    if _is_initialism(lower):
        return [letter_prototype, word_prototype]
    return [word_prototype, letter_prototype]


def _harmonize_clitic(clitic: str, front: bool, rounded: bool) -> str:
    if clitic in ("da", "de", "ta", "te"):
        return clitic[0] + ("e" if front else "a")
    high = _high_vowel(front, rounded)
    return "".join(high if c in "iu" else c for c in clitic)


def _last_vowel_is(word: str, test, default: bool) -> bool:
    for c in reversed(word):
        if _is_vowel(c):
            return test(c)
    return default


class _LruCache:
    """A mapping that keeps the entries used last, at most `size` of them."""

    def __init__(self, size: int):
        self._size = size
        self._entries: OrderedDict = OrderedDict()

    def get(self, key):
        value = self._entries.get(key)
        if value is not None:
            self._entries.move_to_end(key)
        return value

    def put(self, key, value) -> None:
        self._entries[key] = value
        self._entries.move_to_end(key)
        if len(self._entries) > self._size:
            self._entries.popitem(last=False)


class _Morphology:
    """The candidates of a token from its analyses, by an analyzer of informal Turkish
    that ignores diacritics."""

    def __init__(self):
        morphotactics = InformalTurkishMorphotactics(CachedLexicon())
        self.ascii_analyzer = RuleBasedAnalyzer(morphotactics, ignore_diacritics=True)
        self.analyzer = RuleBasedAnalyzer(morphotactics)
        self._vulgar_surfaces = _LruCache(_VULGAR_SURFACE_CACHE)

    def generate(self, token: _Token, priors: _LexiconPriors) -> list[_Candidate]:
        if token.immutable:
            return [
                _Candidate(
                    token.ascii_lower,
                    token.ascii_lower,
                    foreign_stem=len(token.original),
                )
            ]
        if token.numeral_apostrophe and token.apostrophe_index > 0:
            restored = _restore_numeral_apostrophe(token)
            if _is_compatible(token.original, restored, token.has_pinned_turkish):
                return [
                    _Candidate(
                        restored,
                        token.original[: token.apostrophe_index],
                        PrimaryPos.Numeral,
                        SecondaryPos.NONE,
                        PrimaryPos.Numeral,
                        oov=False,
                        foreign_stem=token.apostrophe_index,
                    )
                ]
        if token.has_apostrophe:
            return self._apostrophe_candidates(token, priors)

        out: list[_Candidate] = []
        if token.casing == _Casing.UPPER:
            acronym = _ALLCAPS_TURKISH_ACRONYMS.get(token.ascii_lower)
            if acronym is not None and _is_compatible(
                token.original, acronym, token.has_pinned_turkish
            ):
                return [_abbreviation(acronym)]
            if token.ascii_lower == "yok" and _is_compatible(
                token.original, "yök", token.has_pinned_turkish
            ):
                out.append(_abbreviation("yök"))
        if priors.is_foreign_ascii_keep(
            token.ascii_lower, token.casing
        ) and _is_compatible(
            token.original, token.ascii_lower, token.has_pinned_turkish
        ):
            out.append(
                _Candidate(
                    token.ascii_lower,
                    token.ascii_lower,
                    foreign_stem=len(token.original),
                )
            )
            if len(out) == 1:
                return out

        pins = token.original if token.has_pinned_turkish else None
        base = self.plain_with_fallbacks(token.ascii_lower, pins)
        if not token.has_pinned_turkish and not out and base:
            return base
        for candidate in base:
            if not token.has_pinned_turkish or _is_compatible(
                token.original, candidate.surface
            ):
                _add_if_new(out, candidate)
        return out

    def plain_with_fallbacks(
        self, ascii_lower: str, pins: "str | None"
    ) -> list[_Candidate]:
        """The candidates of a word without an apostrophe, or of the word with its
        elongated letters shortened, with a question or "de" clitic split off, or with
        a doubled last letter dropped."""
        base = self.plain(ascii_lower)
        if base and not all(
            c.secondary_pos in (SecondaryPos.ProperNoun, SecondaryPos.Abbreviation)
            for c in base
        ):
            return base
        out = list(base)
        if not out and _has_letter_elongation(ascii_lower):
            for max_run in (1, 2):
                if out:
                    break
                squeezed, spans = _squeeze_elongations(ascii_lower, max_run)
                for candidate in self.plain(squeezed):
                    projected = _unsqueeze(candidate.surface, spans)
                    if pins is None or _is_compatible(pins, projected):
                        _add_if_new(
                            out,
                            candidate.with_surface(
                                projected, candidate.informal, candidate.question
                            ),
                        )
        if len(ascii_lower) >= 5:
            self._add_glued_clitics(ascii_lower, pins, out)
        if (
            not out
            and len(ascii_lower) >= 5
            and ascii_lower[-1] == ascii_lower[-2]
            and ("a" <= ascii_lower[-1] <= "z")
        ):
            for candidate in self.plain(ascii_lower[:-1]):
                if candidate.group_count > 2 or candidate.informal:
                    continue
                projected = candidate.surface + candidate.surface[-1]
                if pins is None or _is_compatible(pins, projected):
                    _add_if_new(
                        out, candidate.with_surface(projected, True, candidate.question)
                    )
        return out

    def _analyze_ascii(self, word: str) -> list[SingleAnalysis]:
        if not word:
            return []
        return self.ascii_analyzer.analyze(word.replace(".", "") or word)

    def plain(self, ascii_lower: str) -> list[_Candidate]:
        """The candidates of an ASCII word from its analyses, those with the
        fewest inflectional groups and the formal ones first."""
        collector = _Collector()
        for analysis in self._analyze_ascii(ascii_lower):
            item = analysis.dict_item
            if _is_vulgar_item(item) or _is_false_friend(analysis):
                continue
            surface = _surface(analysis)
            if (
                len(surface) != len(ascii_lower)
                or _to_ascii_lower(surface) != ascii_lower
            ):
                continue
            if _is_informal(analysis) and self.is_vulgar_surface(surface):
                continue
            collector.add(surface, analysis, False, 0)
            circumflex = _project_circumflex(surface, item)
            if circumflex is not None and _to_ascii_lower(circumflex) == ascii_lower:
                collector.add(circumflex, analysis, True, 0)
        candidates = collector.candidates()
        candidates.sort(key=lambda c: (c.group_count, c.informal))
        return candidates

    def harmonize_suffix(
        self,
        stem: str,
        apostrophe: str,
        suffix_ascii: str,
        spoken: str,
        foreign_stem: int,
        original: str,
        pin_dotless_i: bool,
        upper_acronym: bool = False,
    ) -> list[_Candidate]:
        """Candidates of a word the lexicon doesn't have, followed by an apostrophe and
        a suffix, with the vowels the suffix takes after a noun that ends like it:
        "Altınkapı'nin" is "Altınkapı'nın"."""
        for prototype in _prototypes(spoken, upper_acronym):
            probe = _to_ascii_lower(prototype) + suffix_ascii
            collector = _Collector()
            for analysis in self._analyze_ascii(probe):
                if _to_ascii_lower(analysis.stem) != _to_ascii_lower(prototype):
                    continue
                surface = _surface(analysis)
                if len(surface) == len(probe) and surface.startswith(prototype):
                    full = stem + apostrophe + surface[len(prototype) :]
                    if _is_compatible(original, full, pin_dotless_i):
                        collector.add(full, analysis, False, foreign_stem)
            if collector.by_surface:
                return collector.candidates()
        return []

    def _apostrophe_candidates(
        self, token: _Token, priors: _LexiconPriors
    ) -> list[_Candidate]:
        index = token.apostrophe_index
        apostrophe = token.original[index]
        stem_original = token.original[:index]
        stem_ascii = token.ascii_lower[:index]
        suffix_ascii = token.ascii_lower[index + 1 :]
        stem_casing = _detect_casing(stem_original, len(stem_original))
        pin = token.has_pinned_turkish

        if stem_casing == _Casing.UPPER:
            acronym = _ALLCAPS_TURKISH_ACRONYMS.get(stem_ascii)
            if acronym is not None:
                found = self.harmonize_suffix(
                    acronym,
                    apostrophe,
                    suffix_ascii,
                    acronym,
                    0,
                    token.original,
                    pin,
                    True,
                )
                if found:
                    return found
        if priors.is_foreign_ascii_keep(stem_ascii, stem_casing):
            found = self.harmonize_suffix(
                stem_ascii,
                apostrophe,
                suffix_ascii,
                stem_ascii,
                len(stem_original),
                token.original,
                pin,
                stem_casing == _Casing.UPPER,
            )
            if found:
                return found

        joined = stem_ascii + suffix_ascii
        collector = _Collector()
        for analysis in self._analyze_ascii(joined):
            item = analysis.dict_item
            if _is_vulgar_item(item):
                continue
            analysis_stem = _to_ascii_lower(analysis.stem)
            if len(analysis_stem) > len(stem_ascii) or not stem_ascii.startswith(
                analysis_stem
            ):
                continue
            if len(analysis_stem) < len(stem_ascii) and "P3sg" not in _morpheme_ids(
                analysis
            ):
                continue
            if _is_corrupted_dotless_proper_noun(item):
                continue
            surface = _surface(analysis)
            if len(surface) != len(joined):
                continue
            with_apostrophe = surface[:index] + apostrophe + surface[index:]
            if _is_compatible(token.original, with_apostrophe, pin):
                collector.add(with_apostrophe, analysis, False, 0)
            circumflex = _project_circumflex(surface, item)
            if circumflex is not None:
                with_apostrophe = circumflex[:index] + apostrophe + circumflex[index:]
                if _is_compatible(token.original, with_apostrophe, pin):
                    collector.add(with_apostrophe, analysis, True, 0)
        if collector.by_surface:
            return collector.candidates()

        merged: list[_Candidate] = []
        for stem in self.plain(stem_ascii):
            for candidate in self.harmonize_suffix(
                stem.surface,
                apostrophe,
                suffix_ascii,
                stem.surface,
                0,
                token.original,
                pin,
            ):
                _add_if_new(merged, candidate)
        if merged:
            return merged
        if _is_camel_case(stem_original):
            return self.harmonize_suffix(
                stem_ascii,
                apostrophe,
                suffix_ascii,
                stem_ascii,
                len(stem_original),
                token.original,
                pin,
            )
        return []

    def _add_glued_clitics(self, ascii_lower: str, pins: "str | None", out: list):
        for clitic in _GLUED_CLITICS:
            if len(ascii_lower) <= len(clitic) + 2 or not ascii_lower.endswith(clitic):
                continue
            added = False
            for stem in self.plain(ascii_lower[: -len(clitic)]):
                prototype = _word_prototype(stem.surface)
                front = _last_vowel_is(prototype, _is_front_vowel, True)
                rounded = _last_vowel_is(prototype, _is_rounded_vowel, False)
                full = stem.surface + _harmonize_clitic(clitic, front, rounded)
                if (pins is None or _is_compatible(pins, full)) and _add_if_new(
                    out, stem.with_surface(full, True, clitic.startswith("m"))
                ):
                    added = True
            if added:
                return

    def is_vulgar_surface(self, surface: str) -> bool:
        """Whether a word is vulgar in all its formal analyses, or in its informal ones
        when it has no formal one."""
        if len(surface) < 2:
            return False
        known = self._vulgar_surfaces.get(surface)
        if known is not None:
            return known
        vulgar = self._find_vulgar_surface(surface)
        self._vulgar_surfaces.put(surface, vulgar)
        return vulgar

    def _find_vulgar_surface(self, surface: str) -> bool:
        query = turkish_lower(surface)
        query = tr.normalize_circumflex(
            normalize_apostrophes(query.replace(".", "") or query)
        ).replace("'", "")
        if not query:
            return False
        formal_vulgar = informal_vulgar = informal_clean = False
        for analysis in self.analyzer.analyze(query):
            if not _is_lexicon_analysis(analysis) or _is_false_friend(analysis):
                continue
            vulgar = _is_vulgar_item(analysis.dict_item)
            if not _is_informal(analysis):
                if not vulgar:
                    return False
                formal_vulgar = True
            elif vulgar:
                informal_vulgar = True
            else:
                informal_clean = True
        return formal_vulgar or (informal_vulgar and not informal_clean)


@functools.cache
def _morphology() -> _Morphology:
    return _Morphology()


_C075 = _f32(0.75)
_C025 = _f32(0.25)
_C014 = _f32(0.14)
_C028 = _f32(0.28)
_C160 = _f32(1.6)
_C018 = _f32(0.18)
_C035 = _f32(0.35)
_C220 = _f32(2.2)
_C125 = _f32(1.25)
_C065 = _f32(0.65)
_C045 = _f32(0.45)
_C450 = _f32(4.5)
_UNSEEN_OOV = -6.0
_UNSEEN = _f32(-4.2)


def _prior_score(
    index: int,
    tokens: list[_Token],
    sentence_capitalized: bool,
    candidate: _Candidate,
    empirical: float,
    letters: float,
    priors: _LexiconPriors,
) -> float:
    """The score of a candidate from its corpus prior, the letter model and rules about
    its analysis, before the weights of its features."""
    token = tokens[index]
    s = _f32(_f32(_C075 * empirical) + _f32(_C025 * letters))
    if not candidate.oov and empirical == 0.0 and priors.lemma_counts.size > 0:
        count = priors.lemma_log_count(candidate)
        if count > 0.0:
            s = _f32(s + _f32(_C014 * _f32(count - 4.0)))
        else:
            s = _f32(s - _C028)
    if candidate.oov:
        s = _f32(s - _C160)
    else:
        s = _f32(s - _f32(_C018 * max(0, candidate.group_count - 1)))
        if candidate.informal:
            s = _f32(s - _C035)
        if (
            candidate.secondary_pos == SecondaryPos.Abbreviation
            and token.casing != _Casing.UPPER
        ):
            s = _f32(s - _C220)
        proper = candidate.secondary_pos == SecondaryPos.ProperNoun
        if token.casing == _Casing.TITLE and token.has_apostrophe:
            s = _f32(s + (_C125 if proper else -_C035))
        elif not token.sentence_start and token.casing == _Casing.TITLE:
            if proper and candidate.case == "Nom" and candidate.possessive == "Pnon":
                s = _f32(s + _C065)
        elif token.casing == _Casing.LOWER and proper:
            penalty = (
                _C125 if sentence_capitalized and not token.sentence_start else _C045
            )
            s = _f32(s - penalty)
        if candidate.pos == PrimaryPos.Duplicator:
            ascii_lower = token.ascii_lower
            if (index > 0 and tokens[index - 1].ascii_lower == ascii_lower) or (
                index + 1 < len(tokens) and tokens[index + 1].ascii_lower == ascii_lower
            ):
                s = _f32(s + _C160)
        if (
            candidate.pos == PrimaryPos.Noun
            and candidate.last_group_pos == PrimaryPos.Verb
            and candidate.possessive != "Pnon"
            and candidate.surface.endswith(("sın", "sin", "sun", "sün"))
        ):
            s = _f32(s - _C160)
    if candidate.surface in _TABOO_SURFACES and token.original != candidate.surface:
        s = _f32(s - _C450)
    return s


def _unary_features(
    index: int,
    tokens: list[_Token],
    sentence_end: str,
    sentence_capitalized: bool,
    candidate: _Candidate,
    letters: float,
) -> list[int]:
    token = tokens[index]
    n = len(tokens)
    lemma = candidate.lemma_hash
    surface = candidate.surface_hash
    features = [_hash1(501, surface), _hash1(502, lemma)]
    if token.right_punct != " ":
        punct = ord(token.right_punct)
        features.append(_hash2(503, lemma, punct))
        features.append(_hash2(504, candidate.morph_tag_hash, punct))
    if sentence_end in "?!":
        features.append(_hash2(505, candidate.morph_tag_hash, ord(sentence_end)))
    shape = (
        (int(token.casing) << 2)
        | (2 if token.sentence_start else 0)
        | (1 if sentence_capitalized else 0)
    )
    proper = 1 if candidate.secondary_pos == SecondaryPos.ProperNoun else 0
    features.append(_hash3(506, shape, proper, _POS_ORDINALS[candidate.pos]))
    bucket = min(0, max(-6, _round(letters)))
    features.append(_hash2(507, bucket, 1 if candidate.oov else 0))

    previous_hash = 0
    if index > 0:
        previous = tokens[index - 1].ascii_lower
        previous_hash = _hash_string(previous)
        features.append(_hash2(512, previous_hash, lemma))
        features.append(_hash2(513, previous_hash, surface))
        if len(previous) >= 3:
            features.append(_hash2(514, _hash_prefix(previous, 5), lemma))
            features.append(_hash2(510, _hash_suffix(previous, 3), lemma))
    next_hash = 0
    if index + 1 < n:
        following = tokens[index + 1].ascii_lower
        next_hash = _hash_string(following)
        features.append(_hash2(515, lemma, next_hash))
        features.append(_hash2(516, surface, next_hash))
        if len(following) >= 3:
            features.append(_hash2(517, lemma, _hash_prefix(following, 5)))
            features.append(_hash2(511, lemma, _hash_suffix(following, 2)))
    if previous_hash != 0 and next_hash != 0:
        features.append(_hash3(518, previous_hash, surface, next_hash))
    # The first letters of the words two to five away, which stand for their stems:
    # the heads on the right and the topic of the sentence.
    for j in range(max(0, index - 5), min(n - 1, index + 5) + 1):
        if index - 1 <= j <= index + 1:
            continue
        context = tokens[j].ascii_lower
        if len(context) >= 4:
            features.append(_hash2(519, lemma, _hash_prefix(context, 5)))
    return features


def _trigram_features(a: _Candidate, b: _Candidate, c: _Candidate) -> list[int]:
    return [
        _hash3(524, a.lemma_hash, b.lemma_hash, c.lemma_hash),
        _hash3(525, a.morph_tag_hash, b.morph_tag_hash, c.lemma_hash),
    ]


def _transition_scores_features(
    previous2: _Candidate, previous: _Candidate, current: _Candidate
) -> list[int]:
    features = [
        _hash2(520, previous.surface_hash, current.surface_hash),
        _hash2(521, previous.lemma_hash, current.lemma_hash),
        _hash2(522, previous.morph_tag_hash, current.lemma_hash),
        _hash2(523, previous.lemma_hash, current.morph_tag_hash),
        *_trigram_features(previous2, previous, current),
        _hash2(526, previous.case_hash, current.lemma_hash),
        _hash2(527, _POS_ORDINALS[previous.last_group_pos], _POS_ORDINALS[current.pos]),
        _hash2(
            530,
            (_POS_ORDINALS[previous.pos] << 1) | previous.plural,
            (_POS_ORDINALS[current.pos] << 1) | current.plural,
        ),
        _hash2(528, previous.vowel_harmony, current.surface_hash),
    ]
    if current.question:
        features.append(_hash2(529, previous.vowel_harmony, current.surface_hash))
    return features


def _wide_context_features(
    index: int, sequence: list[_Candidate], candidate: _Candidate
) -> list[int]:
    features = []
    for j in range(max(0, index - 6), min(len(sequence) - 1, index + 6) + 1):
        distance = j - index
        if -1 <= distance <= 1:
            continue
        context = sequence[j]
        if not context.content_word:
            continue
        features.append(_hash2(541, candidate.lemma_hash, context.lemma_hash))
        if -3 <= distance <= 3:
            features.append(
                _hash3(
                    542,
                    candidate.lemma_hash,
                    context.lemma_hash,
                    -1 if distance < 0 else 1,
                )
            )
    return features


class _Column:
    """The candidates of a token, with their corpus priors, letter model scores and
    unary scores."""

    __slots__ = ("candidates", "letters", "priors", "unary")

    def __init__(self, candidates, priors, letters):
        self.candidates: list[_Candidate] = candidates
        self.priors: list[float] = priors
        self.letters: list[float] = letters
        self.unary: list[float] = []

    @property
    def ambiguous(self) -> bool:
        return len(self.candidates) >= 2


class _Hypothesis(NamedTuple):
    previous: _Candidate
    current: _Candidate
    score: float
    parent: "_Hypothesis | None"


def _to_utf16_units(text: str) -> str:
    """The text with each character outside the Basic Multilingual Plane as its two
    surrogates, so that indexes are Java's."""
    if all(ord(c) < 0xD800 or 0xE000 <= ord(c) < 0x10000 for c in text):
        return text
    # Raises UnicodeEncodeError for a lone surrogate, as zeyrek-rs does.
    data = text.encode("utf-16-le")
    return "".join(chr(data[i] | data[i + 1] << 8) for i in range(0, len(data), 2))


class LatticeDeasciifier:
    """Restores the Turkish letters of text typed without them, word by word, with
    the analyses of each word and the words around it.

    It gives the text Zemberek's `LatticeDeasciifier` gives. It's more accurate than
    `zeyrek.deasciifier.deasciify`, but slower. It runs in Rust when zeyrek-rs is
    installed, and in Python otherwise, with `pure_python=True` or with the
    environment variable `ZEYREK_PURE_PYTHON=1`. Its model and dictionaries are read
    the first time a deasciifier restores a text, and every deasciifier shares them.

    Letters that are already Turkish stay as they are, and so do URLs, e-mail
    addresses, mentions, and words with digits and no apostrophe, such as "covid19".

    >>> from zeyrek import LatticeDeasciifier
    >>> deasciifier = LatticeDeasciifier()
    >>> deasciifier.deasciify("Ruzgar sert esiyor ama hala disarida yuruyus yapan insanlar var.")
    'Rüzgar sert esiyor ama hâlâ dışarıda yürüyüş yapan insanlar var.'
    """

    def __init__(self, pure_python: bool = False):
        self._rust = None
        pure_python = pure_python or os.environ.get("ZEYREK_PURE_PYTHON") == "1"
        if zeyrek_rs is not None and not pure_python:
            self._rust = zeyrek_rs.LatticeDeasciifier()
        self._model = None
        self._morphology = None
        self._plain_tokens = _LruCache(_PLAIN_TOKEN_CACHE)

    @property
    def uses_rust(self) -> bool:
        """Whether the deasciifier runs in Rust, with zeyrek-rs."""
        return self._rust is not None

    def deasciify(
        self, text: str, circumflex: CircumflexMode = CircumflexMode.DISAMBIGUATION_ONLY
    ) -> str:
        """Restores the Turkish letters of a text.

        Words the dictionaries don't have get the spelling that the model of letters
        and vowel harmony finds most likely.

        Args:
            text: The text, typed with or without Turkish letters.
            circumflex: Which circumflexes to write.
        """
        return self._deasciify(text, True, circumflex)

    def deasciify_known_words(
        self, text: str, circumflex: CircumflexMode = CircumflexMode.DISAMBIGUATION_ONLY
    ) -> str:
        """Restores the Turkish letters of the words the dictionaries know, and leaves
        the others as they are, for a spell checker to correct their typos or to keep
        foreign names.

        >>> deasciifier = LatticeDeasciifier()
        >>> deasciifier.deasciify("gelemiyom bugun, yapcam yarin, napiyosun")
        'gelemiyom bugün, yapcam yarın, napıyosun'
        >>> deasciifier.deasciify_known_words("gelemiyom bugun, yapcam yarin, napiyosun")
        'gelemiyom bugün, yapcam yarın, napiyosun'
        """
        return self._deasciify(text, False, circumflex)

    def _deasciify(self, text: str, unknown_words: bool, mode: CircumflexMode) -> str:
        mode = CircumflexMode(mode)
        if self._rust is not None:
            if unknown_words:
                return self._rust.deasciify(text, mode.value)
            return self._rust.deasciify_known_words(text, mode.value)
        if not text:
            return text
        units = _to_utf16_units(text)
        tokens = _tokenize(units)
        if not tokens:
            return text
        if self._model is None:
            self._model = _model()
            self._morphology = _morphology()
        lattice = self._lattice(units, tokens)
        chosen = self._decode(tokens, lattice)

        out = []
        cursor = 0
        for token, candidate in zip(tokens, chosen, strict=True):
            if token.immutable or (not unknown_words and candidate.oov):
                continue
            surface = candidate.surface
            if mode == CircumflexMode.NONE or (
                mode == CircumflexMode.DISAMBIGUATION_ONLY
                and candidate.lemma not in _DISAMBIGUATING_CIRCUMFLEX_LEMMAS
            ):
                surface = _strip_circumflex(surface)
            restored = _apply_casing_and_pins(token, surface, candidate.foreign_stem)
            if restored != token.original:
                out.append(units[cursor : token.start])
                out.append(restored)
                cursor = token.end
        if not out:
            return text
        out.append(units[cursor:])
        result = "".join(out)
        if units is not text:
            result = result.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
        return result

    def _lattice(self, text: str, tokens: list[_Token]) -> list[_Column]:
        model = self._model
        if (
            not _contains_non_dotless_diacritic(text)
            and "ı" in text
            and self._has_corrupted_dotless_i(tokens)
        ):
            # Text lowercased as Turkish from uppercase ASCII ("ISTANBUL IYI MI" as
            # "ıstanbul ıyı mı") has "ı" for any "i".
            for i, token in enumerate(tokens):
                if not token.immutable and "ı" in token.original:
                    tokens[i] = token.without_dotless_i_pin()

        lattice = []
        for token in tokens:
            if token.immutable:
                keep = _Candidate(
                    token.ascii_lower,
                    token.ascii_lower,
                    foreign_stem=len(token.original),
                )
                lattice.append(_Column([keep], [0.0], [0.0]))
                continue
            if token.is_plain_cacheable:
                base, resolved, priors = self._plain_token(token.ascii_lower)
                if resolved is not None and (
                    token.casing == _Casing.LOWER or token.sentence_start
                ):
                    letters = (
                        _letter_scores(model.letters, text, token, resolved)
                        if len(resolved) >= 2
                        else [0.0]
                    )
                    lattice.append(_Column(resolved, priors, letters))
                    continue
                lattice.append(self._column(text, token, base))
                continue
            lattice.append(self._column(text, token, None))
        return lattice

    def _plain_token(self, ascii_lower: str) -> tuple:
        """The analyses of a lowercase word without Turkish letters or an apostrophe;
        and, unless it has none or only obscure ones and no corpus spellings, its
        candidates with their priors."""
        cached = self._plain_tokens.get(ascii_lower)
        if cached is not None:
            return cached
        priors = self._model.priors
        if priors.is_foreign_ascii_keep(ascii_lower, _Casing.LOWER):
            keep = [_Candidate(ascii_lower, ascii_lower, foreign_stem=len(ascii_lower))]
            result = (keep, keep, [0.0])
        else:
            base = self._morphology.plain_with_fallbacks(ascii_lower, None)
            confusion = priors.confusion(ascii_lower, _Casing.LOWER, False)
            if confusion is None and (not base or _is_obscure_only(base)):
                result = (base, None, [0.0])
            else:
                merged = list(base)
                self._merge_confusions(merged, confusion, ascii_lower, False)
                if merged:
                    result = (base, merged, _empirical_priors(merged, confusion))
                else:
                    result = (base, None, [0.0])
        if len(ascii_lower) <= 24:
            self._plain_tokens.put(ascii_lower, result)
        return result

    def _column(
        self, text: str, token: _Token, base: "list[_Candidate] | None"
    ) -> _Column:
        """The candidates of any token: its analyses, its corpus spellings, and the
        letter model's spellings when those are missing or doubtful."""
        model = self._model
        priors = model.priors
        pin = token.has_pinned_turkish
        candidates = list(
            base if base is not None else self._morphology.generate(token, priors)
        )
        confusion = priors.confusion(
            token.ascii_lower, token.casing, token.sentence_start
        )
        self._merge_confusions(candidates, confusion, token.original, pin)

        if not candidates or (
            confusion is None and self._needs_letter_model(token, candidates)
        ):
            if not candidates and not token.numeral_apostrophe and token.has_apostrophe:
                self._add_unlisted_apostrophe_candidates(text, token, candidates)
            limit = 2 if not candidates else 1
            lower = _to_turkish_lower(token.original)
            has_candidates = bool(candidates)
            for surface, _ in _decode_letters(model.letters, text, token, limit):
                if self._skip_vulgar(surface, lower, has_candidates):
                    break
                if _is_compatible(token.original, surface, pin):
                    _add_if_new(candidates, _Candidate(surface, surface))
            if (
                not token.has_apostrophe
                and (
                    (not token.sentence_start and token.casing == _Casing.TITLE)
                    or token.casing == _Casing.UPPER
                )
                and _is_compatible(token.original, token.ascii_lower, pin)
            ):
                _add_if_new(
                    candidates,
                    _Candidate(
                        token.ascii_lower,
                        token.ascii_lower,
                        foreign_stem=len(token.original),
                    ),
                )

        if not candidates:
            fallback = _to_turkish_lower(token.original) if pin else token.ascii_lower
            candidates.append(_Candidate(fallback, fallback))

        if (
            confusion is not None
            or not token.has_apostrophe
            or token.numeral_apostrophe
        ):
            token_priors = _empirical_priors(candidates, confusion)
        else:
            token_priors = _stem_priors(candidates, token, priors)
        letters = (
            _letter_scores(model.letters, text, token, candidates)
            if len(candidates) >= 2
            else [0.0]
        )
        return _Column(candidates, token_priors, letters)

    def _skip_vulgar(self, surface: str, lower: str, has_candidates: bool) -> bool:
        return (
            surface != lower or has_candidates
        ) and self._morphology.is_vulgar_surface(surface)

    def _merge_confusions(
        self,
        candidates: list[_Candidate],
        confusion: "_ConfusionSet | None",
        original: str,
        pin_dotless_i: bool,
    ):
        if confusion is None:
            return
        lower = _to_turkish_lower(original)
        has_candidates = bool(candidates)
        for surface in confusion.surfaces:
            if _is_compatible(
                original, surface, pin_dotless_i
            ) and not self._skip_vulgar(surface, lower, has_candidates):
                _add_if_new(candidates, _Candidate(surface, surface))

    def _add_unlisted_apostrophe_candidates(
        self, text: str, token: _Token, candidates: list[_Candidate]
    ):
        """Candidates of a word with an apostrophe whose stem nobody knows: the letter
        model's spellings of the stem, with the suffix harmonized after each."""
        index = token.apostrophe_index
        stem_original = token.original[:index]
        stem_token = _Token(
            token.start,
            token.start + index,
            stem_original,
            token.ascii_lower[:index],
            token.casing,
            -1,
            False,
            False,
            token.sentence_start,
            "'",
            token.has_pinned_turkish and _contains_pinned(stem_original),
        )
        apostrophe = token.original[index]
        suffix_ascii = token.ascii_lower[index + 1 :]
        for stem, _ in _decode_letters(self._model.letters, text, stem_token, 2):
            for candidate in self._morphology.harmonize_suffix(
                stem,
                apostrophe,
                suffix_ascii,
                stem,
                0,
                token.original,
                token.has_pinned_turkish,
            ):
                _add_if_new(candidates, candidate)

    def _needs_letter_model(self, token: _Token, candidates: list[_Candidate]) -> bool:
        if (
            token.casing == _Casing.UPPER
            and token.ascii_lower in _ALLCAPS_TURKISH_ACRONYMS
        ):
            return False
        if _is_obscure_only(candidates):
            return True
        if (
            not token.sentence_start
            and token.casing == _Casing.TITLE
            and not token.has_apostrophe
        ):
            return not any(
                c.secondary_pos == SecondaryPos.ProperNoun for c in candidates
            )
        return False

    def _has_corrupted_dotless_i(self, tokens: list[_Token]) -> bool:
        priors = self._model.priors
        for token in tokens:
            if token.immutable or "ı" not in token.original:
                continue
            pinned = self._morphology.generate(token, priors)
            if not pinned or _is_obscure_only(pinned):
                unpinned = self._morphology.generate(
                    token.without_dotless_i_pin(), priors
                )
                if unpinned and not _is_obscure_only(unpinned):
                    return True
        return False

    def _decode(self, tokens: list[_Token], lattice: list[_Column]) -> list[_Candidate]:
        if not any(column.ambiguous for column in lattice):
            return [column.candidates[0] for column in lattice]
        self._unary_scores(tokens, lattice)
        chosen = self._beam_search(lattice)
        self._refine(lattice, chosen)
        return chosen

    def _unary_scores(self, tokens: list[_Token], lattice: list[_Column]):
        model = self._model
        sentence_end = tokens[-1].right_punct
        capitalized = tokens[0].casing == _Casing.TITLE
        for i, column in enumerate(lattice):
            if not column.ambiguous:
                continue
            column.unary = [
                _f32(
                    _prior_score(
                        i,
                        tokens,
                        capitalized,
                        candidate,
                        column.priors[ci],
                        column.letters[ci],
                        model.priors,
                    )
                    + model.sentences.sum(
                        _unary_features(
                            i,
                            tokens,
                            sentence_end,
                            capitalized,
                            candidate,
                            column.letters[ci],
                        )
                    )
                )
                for ci, candidate in enumerate(column.candidates)
            ]

    def _beam_search(self, lattice: list[_Column]) -> list[_Candidate]:
        """Chooses the candidates from left to right, keeping the best few sequences
        by their candidates' scores and the pairs and trigrams they make."""
        weights = self._model.sentences
        beam = [_Hypothesis(_BOUNDARY, _BOUNDARY, 0.0, None)]
        for i, column in enumerate(lattice):
            candidates = column.candidates
            if len(candidates) == 1 and len(beam) == 1:
                only = beam[0]
                beam = [_Hypothesis(only.current, candidates[0], only.score, only)]
                continue
            if len(candidates) == 1 and i >= 1 and not lattice[i - 1].ambiguous:
                beam = [_collapse(beam, candidates[0], weights)]
                continue
            next_beam: list[_Hypothesis] = []
            for hypothesis in beam:
                for ci, candidate in enumerate(candidates):
                    unary = column.unary[ci] if len(candidates) > 1 else 0.0
                    transition = weights.sum(
                        _transition_scores_features(
                            hypothesis.previous, hypothesis.current, candidate
                        )
                    )
                    score = _f32(_f32(hypothesis.score + unary) + transition)
                    _insert(
                        next_beam,
                        _Hypothesis(hypothesis.current, candidate, score, hypothesis),
                    )
            beam = next_beam
        chosen = [_BOUNDARY] * len(lattice)
        hypothesis = beam[0]
        for i in range(len(lattice) - 1, -1, -1):
            chosen[i] = hypothesis.current
            hypothesis = hypothesis.parent
        return chosen

    def _refine(self, lattice: list[_Column], chosen: list[_Candidate]):
        """Changes ambiguous tokens' candidates by the candidates on both sides and the
        content words further away: from right to left, where Turkish has its verbs and
        heads, then from left to right if anything changed."""
        weights = self._model.sentences
        n = len(lattice)
        for order in (range(n - 1, -1, -1), range(n)):
            changed = False
            for i in order:
                column = lattice[i]
                if not column.ambiguous:
                    continue
                best = chosen[i]
                best_score = _NEG_INF
                for ci, candidate in enumerate(column.candidates):
                    score = _score_in_sequence(
                        i, chosen, candidate, column.unary[ci], weights
                    )
                    if score > best_score:
                        best_score = score
                        best = candidate
                if best is not chosen[i]:
                    chosen[i] = best
                    changed = True
            if not changed:
                break


def _collapse(
    beam: list[_Hypothesis], candidate: _Candidate, weights: _WeightTable
) -> _Hypothesis:
    """The one hypothesis kept at an unambiguous token after another unambiguous one."""
    best_parent = beam[0]
    best_score = _NEG_INF
    for hypothesis in beam:
        score = _f32(
            hypothesis.score
            + weights.sum(
                _trigram_features(hypothesis.previous, hypothesis.current, candidate)
            )
        )
        if score > best_score:
            best_score = score
            best_parent = hypothesis
    return _Hypothesis(best_parent.current, candidate, best_score, best_parent)


def _insert(beam: list[_Hypothesis], hypothesis: _Hypothesis):
    if len(beam) == _BEAM_WIDTH and hypothesis.score <= beam[-1].score:
        return
    pos = len(beam)
    while pos > 0 and hypothesis.score > beam[pos - 1].score:
        pos -= 1
    beam.insert(pos, hypothesis)
    del beam[_BEAM_WIDTH:]


def _score_in_sequence(
    index: int,
    sequence: list[_Candidate],
    candidate: _Candidate,
    unary: float,
    weights: _WeightTable,
) -> float:
    n = len(sequence)
    previous2 = sequence[index - 2] if index >= 2 else _BOUNDARY
    previous = sequence[index - 1] if index >= 1 else _BOUNDARY
    score = _f32(
        unary + weights.sum(_transition_scores_features(previous2, previous, candidate))
    )
    if index + 1 < n:
        following = sequence[index + 1]
        score = _f32(
            score
            + weights.sum(_transition_scores_features(previous, candidate, following))
        )
        if index + 2 < n:
            score = _f32(
                score
                + weights.sum(
                    _trigram_features(candidate, following, sequence[index + 2])
                )
            )
    return _f32(score + weights.sum(_wide_context_features(index, sequence, candidate)))


def _empirical_priors(
    candidates: list[_Candidate], confusion: "_ConfusionSet | None"
) -> list[float]:
    if confusion is None:
        return [0.0] * len(candidates)
    return [
        confusion.log_prob(c.surface, _UNSEEN_OOV if c.oov else _UNSEEN)
        for c in candidates
    ]


def _stem_priors(
    candidates: list[_Candidate], token: _Token, priors: _LexiconPriors
) -> list[float]:
    """The corpus priors of the stems before the apostrophe of the candidates."""
    index = token.apostrophe_index
    confusion = priors.confusion(
        token.ascii_lower[:index], token.casing, token.sentence_start
    )
    if confusion is None:
        return [0.0] * len(candidates)
    scores = []
    for c in candidates:
        if len(c.surface) > index and c.surface[index] in _APOSTROPHES:
            scores.append(
                confusion.log_prob(c.surface[:index], _UNSEEN_OOV if c.oov else _UNSEEN)
            )
        else:
            scores.append(0.0)
    return scores
