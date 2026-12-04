"""
Candidates for chat shorthands: curated ones ("slm" for "selam", "tsk" for
"teşekkür"), shorthand stems with suffixes ("arkdşlr" for "arkadaşlar") and words
written without their vowels, found by their consonant skeleton. Rust:
`normalization/shorthand.rs`. Zemberek: `ShorthandExpander`.
"""

from typing import TYPE_CHECKING

from zeyrek.binary import f32

# The normalization modules import each other, as the Rust ones do, so their names are
# looked up when called rather than when this module is imported.
from zeyrek.normalization import generator, rewrite
from zeyrek.normalization import morph as _morph
from zeyrek.normalization.types import (
    SRC_CLITIC_SPLIT,
    SRC_ELONGATION,
    SRC_FORMAL_MORPH,
    SRC_SHORTHAND,
    is_upper,
    to_ascii,
    tr_capitalize,
    tr_lower,
    tr_upper,
)
from zeyrek.tr import is_vowel

if TYPE_CHECKING:
    from zeyrek.normalization.generator import Generator, SlotDraftBuilder
    from zeyrek.normalization.knowledge import Knowledge
    from zeyrek.normalization.morph import MorphSupport

# Curated chat shorthands and their expansions, lowercase keys.
_CURATED_CHAT_SHORTHANDS = {
    # Greetings and farewells
    "slm": "selam",
    "slmlar": "selamlar",
    "slmlr": "selamlar",
    "mrb": "merhaba",
    "mrhb": "merhaba",
    "mrblar": "merhabalar",
    "mrblr": "merhabalar",
    "mrhblr": "merhabalar",
    "nbr": "ne haber",
    "hg": "hoş geldin",
    "hb": "hoş bulduk",
    "kib": "kendine iyi bak",
    "aeo": "Allah'a emanet ol",
    "grsrz": "görüşürüz",
    "grşrz": "görüşürüz",
    "grşz": "görüşürüz",
    "grsz": "görüşürüz",
    "görşrz": "görüşürüz",
    # Thanks, politeness and wishes
    "tsk": "teşekkür",
    "tşk": "teşekkür",
    "tskr": "teşekkür",
    "tşkr": "teşekkür",
    "tskler": "teşekkürler",
    "tşkler": "teşekkürler",
    "tsklr": "teşekkürler",
    "tşklr": "teşekkürler",
    "tskrler": "teşekkürler",
    "tşkrler": "teşekkürler",
    "tskrlr": "teşekkürler",
    "tşkrlr": "teşekkürler",
    "ltfn": "lütfen",
    "ltn": "lütfen",
    "lütfn": "lütfen",
    "lutfn": "lütfen",
    "saol": "sağ ol",
    "sagol": "sağ ol",
    "saolun": "sağ olun",
    "sagolun": "sağ olun",
    "saolasın": "sağ olasın",
    "sagolasin": "sağ olasın",
    "eyw": "eyvallah",
    "eyv": "eyvallah",
    "eyvlh": "eyvallah",
    "eywllh": "eyvallah",
    "inş": "inşallah",
    "ins": "inşallah",
    "inşllh": "inşallah",
    "insllh": "inşallah",
    "mşllh": "maşallah",
    "msllh": "maşallah",
    "tbrk": "tebrik",
    "tbrkler": "tebrikler",
    "tbrklr": "tebrikler",
    "syglr": "saygılar",
    "svglr": "sevgiler",
    "svgler": "sevgiler",
    # Conversational questions and answers
    "nsl": "nasıl",
    "nslsn": "nasılsın",
    "nslsın": "nasılsın",
    "naslsn": "nasılsın",
    "nslsnz": "nasılsınız",
    "naslsnz": "nasılsınız",
    "tmm": "tamam",
    "tmmdır": "tamamdır",
    "tmmdir": "tamamdır",
    "tmmdr": "tamamdır",
    "evt": "evet",
    "hyr": "hayır",
    "hyrls": "hayırlısı",
    # Address terms and nouns
    "cnm": "canım",
    "cnmsın": "canımsın",
    "cnmsin": "canımsın",
    "knk": "kanka",
    "knka": "kanka",
    "knkm": "kankam",
    "krdş": "kardeş",
    "krds": "kardeş",
    "krdşm": "kardeşim",
    "krdsm": "kardeşim",
    "krdşler": "kardeşler",
    "krdslr": "kardeşler",
    "arkdş": "arkadaş",
    "arkds": "arkadaş",
    "arkdşm": "arkadaşım",
    "arkdsm": "arkadaşım",
    "arkdslr": "arkadaşlar",
    "arkdşlr": "arkadaşlar",
    "arkadaslr": "arkadaşlar",
    "arkadaşlr": "arkadaşlar",
    "msj": "mesaj",
    "msjlar": "mesajlar",
    "msjlr": "mesajlar",
    "cvp": "cevap",
    "cvplar": "cevaplar",
    "cvplr": "cevaplar",
    "tlf": "telefon",
    "tlfn": "telefon",
    "yrdm": "yardım",
    # Frequent verbs, adverbs and pronouns
    "blmyrm": "bilmiyorum",
    "bilmyrm": "bilmiyorum",
    "blmyrsn": "bilmiyorsun",
    "svyrm": "seviyorum",
    "sevyrm": "seviyorum",
    "svmyrm": "sevmiyorum",
    "istyrm": "istiyorum",
    "istym": "istiyorum",
    "istmyrm": "istemiyorum",
    "glyrm": "geliyorum",
    "gdyrm": "gidiyorum",
    "bklm": "bakalım",
    "bakalm": "bakalım",
    "glcm": "geleceğim",
    "glcem": "geleceğim",
    "glmycm": "gelmeyeceğim",
    "knşlm": "konuşalım",
    "knslm": "konuşalım",
    "ozldm": "özledim",
    "özldm": "özledim",
    "anlmdm": "anlamadım",
    "anlmyrm": "anlamıyorum",
    "unttm": "unuttum",
    "dşnyrm": "düşünüyorum",
    "dsnyrm": "düşünüyorum",
    "yrn": "yarın",
    "zmn": "zaman",
    "gzl": "güzel",
    "kdr": "kadar",
    "ztn": "zaten",
    "glb": "galiba",
    "hrlde": "herhalde",
    "heralde": "herhalde",
    "fln": "falan",
    "felan": "falan",
    "deil": "değil",
    "deıl": "değil",
    "dgl": "değil",
    "dğl": "değil",
    "dglm": "değilim",
    "dğlm": "değilim",
    "deilim": "değilim",
    "ii": "iyi",
    "çk": "çok",
    "bi": "bir",
    "bı": "bir",
    "bn": "ben",
    "bnm": "benim",
    "snn": "senin",
    "bna": "bana",
    "sna": "sana",
    "bni": "beni",
    "sni": "seni",
    "bnde": "ben de",
    "snde": "sen de",
}

# Shorthand stems that take suffixes, and the words they stand for. Tried in this
# order, so a longer stem ("tskr") comes before its prefix ("tsk").
_COMPOSITIONAL_SHORTHAND_STEMS = (
    ("tskr", ("teşekkür",)),
    ("tşkr", ("teşekkür",)),
    ("tsk", ("teşekkür",)),
    ("tşk", ("teşekkür",)),
    ("slm", ("selam",)),
    ("mrhb", ("merhaba",)),
    ("mrb", ("merhaba",)),
    ("msj", ("mesaj",)),
    ("cvp", ("cevap", "cevab")),
    ("tmm", ("tamam",)),
    ("knka", ("kanka",)),
    ("knk", ("kanka",)),
    ("cnm", ("canım",)),
    ("krdş", ("kardeş",)),
    ("krds", ("kardeş",)),
    ("arkdş", ("arkadaş",)),
    ("arkds", ("arkadaş",)),
    ("tlfn", ("telefon",)),
    ("tlf", ("telefon",)),
    ("tbrk", ("tebrik",)),
    ("prblm", ("problem",)),
    ("prgrm", ("program",)),
    ("kmpny", ("kampanya",)),
    ("blm", ("bölüm",)),
    ("fyt", ("fiyat",)),
    ("rsm", ("resim", "resm")),
    ("yrdm", ("yardım",)),
    ("zmn", ("zaman",)),
    ("insn", ("insan",)),
)

# Suffixes written without vowels, and the suffixes they may stand for, in the order
# they are tried.
_VOWELLESS_SUFFIX_EXPANSIONS = {
    "lr": ("ler", "lar"),
    "lrd": ("lerde", "larda"),
    "lrdn": ("lerden", "lardan"),
    "lrm": ("lerim", "larım"),
    "lrmz": ("lerimiz", "larımız"),
    "lrn": ("lerin", "ların", "lerini", "larını"),
    "m": ("im", "ım", "um", "üm", "m"),
    "mz": ("imiz", "ımız", "umuz", "ümüz", "miz", "mız"),
    "n": ("in", "ın", "un", "ün", "n"),
    "nz": ("iniz", "ınız", "unuz", "ünüz", "niz", "nız"),
    "dr": ("dir", "dır", "dur", "dür", "tir", "tır", "tur", "tür"),
    "dn": ("den", "dan", "ten", "tan"),
    "d": ("de", "da", "te", "ta"),
    "sn": ("sin", "sın", "sun", "sün"),
}

# Suffixes with vowels that a shorthand stem takes as written.
_VOWELED_SHORTHAND_SUFFIXES = frozenset(
    (
        "ler", "lar", "lerde", "larda", "lerden", "lardan", "leri", "ları", "lerin",
        "ların", "lerim", "larım", "lerimiz", "larımız", "im", "ım", "um", "üm", "imiz",
        "ımız", "umuz", "ümüz", "in", "ın", "un", "ün", "iniz", "ınız", "unuz", "ünüz",
        "dir", "dır", "dur", "dür", "tir", "tır", "tur", "tür", "da", "de", "ta", "te",
        "dan", "den", "tan", "ten", "a", "e", "ya", "ye", "ı", "i", "u", "ü", "yı", "yi",
        "yu", "yü", "la", "le", "yla", "yle", "sın", "sin", "sun", "sün",
    )
)  # fmt: skip

# The most words a consonant skeleton keeps.
_SKELETON_BUCKET_SIZE = 4


class ShorthandExpander:
    def __init__(self, knowledge: "Knowledge", morph: "MorphSupport"):
        # The shorthand words by their consonant skeletons, in the order of
        # `Knowledge.shorthand_words`.
        self._consonant_skeleton_index = _build_consonant_skeleton_index(
            knowledge, morph
        )

    def add_candidates(self, g: "Generator", slot: "SlotDraftBuilder") -> None:
        low = slot.tok.lower
        n = len(low)
        if not 2 <= n <= 16 or "'" in low:
            return
        sq_trail = rewrite.squeeze_trailing_run(low)
        sq_all = rewrite.squeeze_runs(low, 1)
        lookup_keys = _distinct_lookup_keys(low, sq_trail, sq_all)
        base_query = sq_trail if len(sq_trail) >= 3 else low

        _add_exact_shorthands(slot, low, lookup_keys)
        _add_compositional_shorthands(g, slot, base_query)
        self._add_consonant_skeleton_matches(g, slot, low, base_query)

    def _add_consonant_skeleton_matches(
        self, g: "Generator", slot: "SlotDraftBuilder", low: str, base_query: str
    ) -> None:
        """Adds the words of the index that a vowelless word may stand for, at most
        three."""
        n = len(base_query)
        if (
            not self._consonant_skeleton_index
            or not _is_pure_turkish_alpha(base_query)
            or not 5 <= n <= 14
            or g.knowledge.is_known_acronym_stem(low)
            or g.morph.is_known_strict_abbreviation(low)
            or not _is_eligible_for_skeleton_lookup(base_query)
        ):
            return
        q_skel = _ascii_consonant_skeleton(base_query, False)
        if len(q_skel) < 4:
            return
        q_skel_collapsed = rewrite.squeeze_runs(q_skel, 1)
        if q_skel_collapsed == q_skel or len(q_skel_collapsed) < 4:
            skel_keys = (q_skel,)
        else:
            skel_keys = (q_skel, q_skel_collapsed)
        q_ascii = to_ascii(base_query)
        q_first_ascii = q_ascii[0]
        emitted = 0
        for sk in skel_keys:
            cands = self._consonant_skeleton_index.get(sk)
            if cands is None:
                continue
            for cand in cands:
                if _is_valid_skeleton_candidate(
                    low, base_query, q_ascii, q_first_ascii, cand
                ):
                    _emit_shorthand(
                        slot, cand, SRC_SHORTHAND | SRC_FORMAL_MORPH, f32(0.80)
                    )
                    emitted += 1
                    if emitted >= 3:
                        return


def is_curated_shorthand(lower: str) -> bool:
    """Whether a lowercase word is a curated chat shorthand."""
    return lower in _CURATED_CHAT_SHORTHANDS


def _distinct_lookup_keys(low: str, sq_trail: str, sq_all: str) -> tuple[str, ...]:
    if sq_trail == low:
        return (low,)
    if sq_all == sq_trail:
        return (low, sq_trail)
    return (low, sq_trail, sq_all)


def _add_exact_shorthands(
    slot: "SlotDraftBuilder", low: str, lookup_keys: tuple[str, ...]
) -> None:
    """The curated expansions of the token, as written and with its repeated letters
    squeezed."""
    for key in lookup_keys:
        target = _CURATED_CHAT_SHORTHANDS.get(key)
        if target is None or target == low:
            continue
        morph_or_split = SRC_CLITIC_SPLIT if " " in target else SRC_FORMAL_MORPH
        elongation = SRC_ELONGATION if key != low else 0
        _emit_shorthand(
            slot, target, SRC_SHORTHAND | morph_or_split | elongation, f32(0.94)
        )


def _add_compositional_shorthands(
    g: "Generator", slot: "SlotDraftBuilder", base_query: str
) -> None:
    """A shorthand stem followed by a suffix, written with or without its vowels."""
    for short_stem, expanded_stems in _COMPOSITIONAL_SHORTHAND_STEMS:
        if len(base_query) <= len(short_stem) or not base_query.startswith(short_stem):
            continue
        raw_tail = base_query[len(short_stem) :]
        cand_tails = _resolve_suffix_expansions(raw_tail)
        if cand_tails is None:
            continue
        for expanded_stem in expanded_stems:
            _emit_expanded_stem_with_tails(
                g, slot, short_stem, expanded_stem, cand_tails
            )


def _resolve_suffix_expansions(raw_tail: str) -> tuple[str, ...] | None:
    """The suffixes a raw tail may stand for: itself if it has vowels, else its
    vowelless expansions."""
    n = len(raw_tail)
    if n > 10:
        return None
    productive_voweled_chain = (
        n >= 2
        and _is_pure_turkish_alpha(raw_tail)
        and len(_ascii_consonant_skeleton(raw_tail, False)) < n
    )
    if raw_tail in _VOWELED_SHORTHAND_SUFFIXES or productive_voweled_chain:
        return (raw_tail,)
    return _VOWELLESS_SUFFIX_EXPANSIONS.get(raw_tail)


def _emit_expanded_stem_with_tails(
    g: "Generator",
    slot: "SlotDraftBuilder",
    short_stem: str,
    expanded_stem: str,
    cand_tails: tuple[str, ...],
) -> None:
    stem_len = len(expanded_stem)
    stem_prefix = expanded_stem[: stem_len - 1] if stem_len > 2 else expanded_stem
    for v_tail in cand_tails:
        if expanded_stem == "merhaba" and v_tail in ("lar", "ler"):
            realized = "merhabalar"
        else:
            realized = g.morph.realize_valid_word(expanded_stem + v_tail)
        if realized is None:
            continue
        if (
            realized.startswith(stem_prefix)
            and (
                realized == "merhabalar"
                or g.morph.has_regular_strict_analysis(realized)
            )
            and not _morph.strips_explicit_stem_diacritic(short_stem, realized)
        ):
            _emit_shorthand(slot, realized, SRC_SHORTHAND | SRC_FORMAL_MORPH, f32(0.90))


def _is_eligible_for_skeleton_lookup(word: str) -> bool:
    """Whether a word looks like one written without its vowels."""
    vowels = 0
    consonants = 0
    max_cons_cluster = 0
    cur_cons_cluster = 0
    for c in word:
        if is_vowel(c):
            vowels += 1
            cur_cons_cluster = 0
        else:
            consonants += 1
            cur_cons_cluster += 1
            max_cons_cluster = max(max_cons_cluster, cur_cons_cluster)
    starts_with_vowel = is_vowel(word[0])
    return (
        (vowels == 0 and consonants >= 5)
        or (starts_with_vowel and vowels == 1 and consonants >= 4)
        or (vowels <= 2 and consonants >= 5 and max_cons_cluster >= 4)
        or (
            not starts_with_vowel
            and vowels == 1
            and consonants >= 5
            and max_cons_cluster >= 3
        )
    )


def _is_valid_skeleton_candidate(
    raw_low: str, base_query: str, q_ascii: str, q_first_ascii: str, cand: str
) -> bool:
    n, q = len(cand), len(base_query)
    if cand == raw_low or n < q + 1 or n > q + 6:
        return False
    c_ascii = to_ascii(cand)
    return (
        c_ascii[0] == q_first_ascii
        and _is_ordered_subsequence(q_ascii, c_ascii)
        and not _contradicts_explicit_consonant_diacritic(base_query, cand)
    )


def _emit_shorthand(
    slot: "SlotDraftBuilder", target: str, sources: int, precision: float
) -> None:
    """Adds a lowercase or cased target, truecased for the token unless it has several
    words."""
    norm_low = tr_lower(target)
    if " " in target:
        surface = _format_multi_word_shorthand(slot, target)
    else:
        surface = slot.truecase(norm_low)
    raw_low = slot.tok.lower
    edit_cost = generator.weighted_edit_cost(raw_low, norm_low)
    diacritic_diffs = generator.count_diacritic_diffs(raw_low, norm_low)
    slot.add_rule(surface, norm_low, sources, precision, edit_cost, diacritic_diffs)


def _format_multi_word_shorthand(slot: "SlotDraftBuilder", target: str) -> str:
    if slot.sentence_all_caps:
        return tr_upper(target)
    if is_upper(target[0]) or not slot.cap_here:
        return target
    return tr_capitalize(target)


def _build_consonant_skeleton_index(
    knowledge: "Knowledge", morph: "MorphSupport"
) -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}
    for w in knowledge.shorthand_words:
        if morph.is_vulgar_only(w):
            continue
        sk_exact = _ascii_consonant_skeleton(w, False)
        sk_no_soft_g = _ascii_consonant_skeleton(w, True)
        sk_collapsed = rewrite.squeeze_runs(sk_exact, 1)
        for key in (sk_exact, sk_no_soft_g, sk_collapsed):
            if len(key) >= 4:
                bucket = index.setdefault(key, [])
                if len(bucket) < _SKELETON_BUCKET_SIZE and w not in bucket:
                    bucket.append(w)
    return index


def _is_pure_turkish_alpha(s: str) -> bool:
    """Whether a word is nonempty and has only lowercase Turkish letters."""
    return bool(s) and all(
        ("a" <= c <= "z" and c not in "qwx") or c in "çğıöşü" for c in s
    )


def _ascii_consonant_skeleton(lower: str, drop_soft_g: bool) -> str:
    """The consonants of a lowercase word in ASCII, leaving out "ğ" if asked to."""
    return "".join(
        a
        for a in (
            to_ascii(c)
            for c in lower
            if not is_vowel(c) and not (drop_soft_g and c == "ğ")
        )
        if "a" <= a <= "z"
    )


def _is_ordered_subsequence(sub: str, full: str) -> bool:
    """Whether the letters of `sub` appear in `full` in the same order."""
    it = iter(full)
    return all(any(f == c for f in it) for c in sub)


def _contradicts_explicit_consonant_diacritic(raw_low: str, cand_low: str) -> bool:
    """Whether the raw word has a "ç", "ğ" or "ş" that the candidate lacks."""
    return any(c in "çğş" and c not in cand_low for c in raw_low)
