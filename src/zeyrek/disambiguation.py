"""
Morphological disambiguation: choosing the analysis of each word of a sentence from
its context.

This is a port of Zemberek's `FastPerceptronAmbiguityResolver`. It uses Zemberek's
trained model, `resources/tr/ambiguity/model_15k_v25.bin`. The model gives a weight
to each feature of three consecutive analyses, such as the lemma of the previous word
and the morphemes of this one, and the Viterbi search picks the analyses of the
sentence with the highest total weight.
"""

import functools
import itertools
import re
import struct
from pathlib import Path
from typing import NamedTuple

from zeyrek.attributes import PrimaryPos, SecondaryPos
from zeyrek.binary import Mphf, Reader, java_hash, utf16_units
from zeyrek.rulebasedanalyzer import SingleAnalysis

MODEL_PATH = (
    Path(__file__).parent / "resources" / "tr" / "ambiguity" / "model_15k_v25.bin"
)

_MAGIC = 0xCAFEBEEF


class Weights:
    """
    The feature weights of Zemberek's `LossyIntLookup`: a minimal perfect hash
    gives the index of a feature, and a fingerprint of the feature at that index
    tells whether the model has it. Features the model doesn't have weigh 0.
    """

    def __init__(self, path: Path = MODEL_PATH):
        reader = Reader(Path(path).read_bytes(), "model file")
        if reader.int() & 0xFFFFFFFF != _MAGIC:
            raise ValueError(f"{path} is not a Zemberek model file.")
        self._data = reader.array("i", reader.count())
        self._mphf = Mphf(reader)
        self.get = functools.lru_cache(maxsize=1_000_000)(self._get)

    def __len__(self):
        return len(self._data) // 2

    def _get(self, feature: str) -> float:
        units = utf16_units(feature)
        fingerprint = java_hash(units) & 0x7FFFFFF
        index = self._mphf.find(units)
        if index is None:
            return 0.0
        index *= 2
        if self._data[index] != fingerprint:
            return 0.0
        return struct.unpack(">f", struct.pack(">i", self._data[index + 1]))[0]


class _Word(NamedTuple):
    """The parts of an analysis the features are made of."""

    lemma: str
    groups: tuple[str, ...]
    lemma_and_groups: str
    is_verb: bool
    ends_sentence: bool
    proper_noun: bool

    @property
    def last_group(self) -> str:
        return self.groups[-1]


def _boundary(token: str) -> _Word:
    return _Word(token, (token,), f"{token}+{token}", False, False, False)


SENTENCE_BEGIN = _boundary("<s>")
SENTENCE_END = _boundary("</s>")._replace(ends_sentence=True)


def _word(analysis: SingleAnalysis) -> _Word:
    item = analysis.dict_item
    boundaries = [*analysis.group_boundaries, len(analysis.morphemes)]
    groups = [
        "".join(morpheme.id_ for morpheme, _ in analysis.morphemes[start:end])
        for start, end in itertools.pairwise(boundaries)
    ]
    if item.secondary_pos != SecondaryPos.NONE:
        groups[0] = item.secondary_pos.name + groups[0]
    surface = "".join(surface for _, surface in analysis.morphemes)
    return _Word(
        item.lemma,
        tuple(groups),
        f"{item.lemma}+{'+'.join(groups)}",
        item.primary_pos == PrimaryPos.Verb,
        surface == ".",
        item.secondary_pos == SecondaryPos.ProperNoun,
    )


def _unknown(token: str) -> _Word:
    """Zemberek's `SingleAnalysis.unknown`, for a word without analyses."""
    return _Word(
        "UNK", ("UnknownSecUnknown",), "UNK+UnknownSecUnknown", *[False] * 3
    )._replace(ends_sentence=token == ".")


class Disambiguator:
    def __init__(self, weights: "Weights | None" = None):
        self.weights = weights or default_weights()
        self._words = functools.lru_cache(maxsize=100_000)(_word)

    def _word(self, analysis: SingleAnalysis) -> _Word:
        try:
            return self._words(analysis)
        except TypeError:
            # An analysis made with lists instead of tuples can't be hashed.
            return _word(analysis)

    def _unigram(self, word: _Word, token: str, sentence_initial: bool) -> float:
        get = self.weights.get
        score = (
            get(f"4:{word.lemma_and_groups}")
            + get(f"10:{word.lemma}")
            + get(f"22:{len(word.groups)}")
        )
        score += sum(get(f"20:{k}-{group}") for k, group in enumerate(word.groups))
        if word.proper_noun and token[:1].isupper():
            if sentence_initial:
                score += get(f"P:INIT_PROPER:{word.lemma}")
            else:
                score += get("P:PROPER") + get(f"P:PROPER:{word.lemma}")
        elif word.proper_noun and token[:1].islower():
            score += get("P:LOWER_PROPER")
        return score

    def _bigram(self, previous: _Word, word: _Word) -> float:
        get = self.weights.get
        score = (
            get(f"3:{previous.lemma_and_groups}-{word.lemma_and_groups}")
            + get(f"9:{previous.lemma}-{word.lemma}")
            + get(f"10b:{previous.lemma}")
        )
        score += sum(get(f"17:{previous.last_group}-{group}") for group in word.groups)
        if word.ends_sentence and previous.is_verb:
            score += get("P:ENDSVERB")
        return score

    def _trigrams(
        self, first: _Word, previous: _Word, candidates: list[_Word]
    ) -> list[float]:
        """The score of each candidate after `first` and `previous`."""
        get = self.weights.get
        first_score = get(f"10c:{first.lemma}")
        lemmas = f"2:{first.lemma_and_groups}-"
        groups = f"15:{first.last_group}-{previous.last_group}-"
        return [
            get(lemmas + word.lemma_and_groups)
            + first_score
            + sum(get(groups + group) for group in word.groups)
            for word in candidates
        ]

    def best_analyses(
        self, tokens: list[str], analyses: list[list[SingleAnalysis]]
    ) -> "list[SingleAnalysis | None]":
        """
        The analysis with the highest score in its sentence for each token, or None
        for tokens without analyses.

        The model only sees two words back, so a few rules correct it where Turkish
        needs more context: see `drop_lowercase_proper_nouns` and `agreement_rules`.
        """
        analyses = drop_lowercase_proper_nouns(tokens, analyses)
        best = self._search(tokens, analyses)
        corrected = agreement_rules(tokens, analyses, best)
        return best if corrected is None else self._search(tokens, corrected)

    def _search(
        self, tokens: list[str], analyses: list[list[SingleAnalysis]]
    ) -> "list[SingleAnalysis | None]":
        """
        A Viterbi search over pairs of consecutive analyses, as the features look at
        three words at a time.
        """
        path = self._best_path(
            [
                [self._word(a) for a in word_analyses] or [_unknown(token)]
                for token, word_analyses in zip(tokens, analyses, strict=True)
            ],
            tokens,
        )
        return [
            word_analyses[k] if word_analyses else None
            for word_analyses, k in zip(analyses, path, strict=True)
        ]

    def _best_path(self, sentence: list[list[_Word]], tokens: list[str]) -> list[int]:
        """
        The index of the best candidate of each word of the sentence. `tokens` are the
        words as they are written, as the model looks at the case of proper nouns.
        """
        words = [[SENTENCE_BEGIN], [SENTENCE_BEGIN], *sentence, [SENTENCE_END]]
        tokens = ["", "", *tokens, ""]
        # A state is the indexes of the analyses of the last two words, with the
        # score of the best path to it and that path.
        states = {(0, 0): (0.0, ())}
        for position in range(2, len(words)):
            sentence_initial = position == 2
            firsts, previous_words, candidates = words[position - 2 : position + 1]
            unigrams = [
                self._unigram(word, tokens[position], sentence_initial)
                for word in candidates
            ]
            bigrams = {}
            next_states = {}
            for (i, j), (score, path) in states.items():
                first, previous = firsts[i], previous_words[j]
                if j not in bigrams:
                    bigrams[j] = [self._bigram(previous, word) for word in candidates]
                trigrams = self._trigrams(first, previous, candidates)
                for k in range(len(candidates)):
                    total = score + unigrams[k] + bigrams[j][k] + trigrams[k]
                    if (j, k) not in next_states or total > next_states[j, k][0]:
                        next_states[j, k] = (total, (*path, k))
            states = next_states
        _, path = max(states.values(), key=lambda state: state[0])
        return list(path[:-1])


# Zemberek doesn't have these rules; zeyrek adds them on top of its model.
def drop_lowercase_proper_nouns(
    tokens: list[str], analyses: list[list[SingleAnalysis]]
) -> list[list[SingleAnalysis]]:
    """
    Drops the proper-noun analyses of a word written in lowercase, such as `Er` for
    "piyade er", when it has others.

    The model already penalizes a proper noun written in lowercase, so the rule only
    makes certain that its other features don't outweigh that. The rule is only used
    when the sentence has capital letters, as in all-lowercase text the case of a word
    says nothing.
    """
    if not any(char.isupper() for token in tokens for char in token):
        return analyses
    result = []
    for token, word_analyses in zip(tokens, analyses, strict=True):
        if token[:1].islower():
            common = [
                a
                for a in word_analyses
                if a.dict_item.secondary_pos != SecondaryPos.ProperNoun
            ]
            word_analyses = common or word_analyses
        result.append(word_analyses)
    return result


_NOMINALIZERS = {"PastPart", "FutPart", "Inf2", "Inf3", "NotState"}
_THIRD_PERSON_POSSESSIVES = {"P3sg", "P3pl"}
_THIRD_PERSON_NUMBERS = {"A3sg", "A3pl"}
_FIRST_AND_SECOND_PERSONS = {"A1sg", "A2sg", "A1pl", "A2pl"}
_UNKNOWN_GENITIVE = re.compile(r"['’]n?[ıiuü]n$")
_PLURAL_GENITIVE = re.compile(r"l[ae]r[ıi]n$")
_CLAUSE_PUNCTUATION = {".", ",", ";", ":", "!", "?", "(", ")", '"'}
_PARTICLES = {"da", "de"}
# Words that can come between a genitive and the word that takes it, at most three
# of them: "her" in "vaktinin her dakikasını", "en önemli" in "Türkiye'nin en önemli
# şehri".
_MODIFIERS = {PrimaryPos.Adjective, PrimaryPos.Determiner, PrimaryPos.Adverb}
_MAX_MODIFIERS = 3
_CONJUNCTIONS = {"ve", "veya", "veyahut", "yahut", "ile"}
# Verbs that take no object: "olmak", to be, and "bulunmak", to exist.
_WITHOUT_OBJECT = {"olmak", "bulunmak"}


def _ids(analysis: SingleAnalysis) -> list[str]:
    return [morpheme.id_ for morpheme, _ in analysis.morphemes]


def _is_genitive(token: str, analysis: "SingleAnalysis | None") -> bool:
    """
    A third-person genitive, such as "memurumuzun" or "Hareketinin", or an unknown
    word with a genitive after an apostrophe, such as "H.T.'nin".
    """
    if analysis is None:
        return _UNKNOWN_GENITIVE.search(token) is not None
    ids = _ids(analysis)
    return ids[-1] == "Gen" and not _FIRST_AND_SECOND_PERSONS & set(ids)


def _is_possessed_clause(analysis: "SingleAnalysis | None") -> bool:
    """A verb made a noun, with a possessive, such as "durdurduğu" or "olması"."""
    if analysis is None:
        return False
    ids = set(_ids(analysis))
    return bool(_NOMINALIZERS & ids and _THIRD_PERSON_POSSESSIVES & ids)


def _ends_clause(token: str, analysis: "SingleAnalysis | None") -> bool:
    """Punctuation or a finite verb."""
    if token in _CLAUSE_PUNCTUATION:
        return True
    return analysis is not None and analysis.pos == PrimaryPos.Verb


def _acc_or_p3sg(analysis: SingleAnalysis, other: SingleAnalysis) -> bool:
    """Whether the analyses differ only in a last -I being Acc or P3sg."""
    a, b = _ids(analysis), _ids(other)
    return (
        analysis.dict_item == other.dict_item
        and a[:-1] == b[:-1]
        and {a[-1], b[-1]} == {"Acc", "P3sg"}
    )


def _has_free_genitive(
    tokens: list[str], best: "list[SingleAnalysis | None]", i: int
) -> bool:
    """
    Whether the clause before the word at `i` has a third-person genitive that no
    word has taken. A possessive word takes the genitive before it, as "yardımı" in
    "vatandaşların yardımı", also across adjectives and determiners, as "dakikasını"
    in "vaktinin her dakikasını". A verb made a noun with a possessive, such as
    "durdurduğu" or "olduğu", takes one too. A possessive genitive takes the one
    before it and is free itself, so "futbolcunun sözleşmesinin" counts once, and two
    genitives joined by "ve" or "veya" share a head, as in "programın veya komut
    dosyasının adını".

    A verb made a noun later in the clause can take the genitive as its subject: in
    "Öğrencilerin bu kitabı okumaları", "Öğrencilerin" is the subject of "okumaları",
    and "kitabı" is its object. When the genitive comes right before the word, or
    only modifiers come between them, it's the word's own.
    """
    start = i
    while start > 0 and not _ends_clause(tokens[start - 1], best[start - 1]):
        start -= 1
    free = 0
    for j in range(start, i):
        k = _before_modifiers(tokens, best, j, start)
        takes = free and (
            _is_possessed_clause(best[j])
            or (_is_genitive(tokens[k], best[k]) and _is_possessive(best[j]))
        )
        if _is_genitive(tokens[j], best[j]):
            if not takes and not (free and _joined_genitive(tokens, best, j, start)):
                free += 1
        elif takes:
            free -= 1
    k = _before_modifiers(tokens, best, i, start)
    later = (
        0
        if k >= start and _is_genitive(tokens[k], best[k])
        else _later_subjects(tokens, best, i)
    )
    return free - max(later, _object_of_next_clause(best, i)) > 0


def _before_modifiers(
    tokens: list[str], best: "list[SingleAnalysis | None]", j: int, start: int
) -> int:
    """
    The index of the word before `j`, past "da" and "de", as in "bankacıların da
    önerisiyle", and past up to three modifiers.
    """
    k = j - 1
    skipped = 0
    while k > start and (
        tokens[k] in _PARTICLES or (skipped < _MAX_MODIFIERS and _is_modifier(best[k]))
    ):
        skipped += tokens[k] not in _PARTICLES
        k -= 1
    return k


def _is_modifier(analysis: "SingleAnalysis | None") -> bool:
    """
    An adjective, determiner or adverb without a possessive. A noun doesn't count:
    "şeklinde" in "sayıların metin şeklinde temsilleri" is the head of "metin" and
    takes no genitive.
    """
    return (
        analysis is not None
        and analysis.pos in _MODIFIERS
        and not _is_possessive(analysis)
    )


def _joined_genitive(
    tokens: list[str], best: "list[SingleAnalysis | None]", j: int, start: int
) -> bool:
    """
    Whether the genitive at `j` is joined to a genitive before it by "ve", "veya",
    "ile" or "ya da", with up to two words before it in its own phrase, as "komut" in
    "programın veya komut dosyasının".
    """
    m = j - 1
    while m > start and j - m <= 2 and _is_compound_part(best[m]):
        m -= 1
    if tokens[m].lower() == "da" and m > start and tokens[m - 1].lower() == "ya":
        m -= 2
    elif tokens[m].lower() in _CONJUNCTIONS:
        m -= 1
    else:
        return False
    return m >= start and _is_genitive(tokens[m], best[m])


def _is_compound_part(analysis: "SingleAnalysis | None") -> bool:
    """A modifier, a numeral or a noun without suffixes, such as "komut"."""
    return analysis is not None and (
        _is_modifier(analysis)
        or analysis.pos == PrimaryPos.Numeral
        or _ids(analysis) == ["Noun", "A3sg"]
    )


def _later_subjects(
    tokens: list[str], best: "list[SingleAnalysis | None]", i: int
) -> int:
    """
    The verbs made nouns with a possessive after the word at `i`, to the end of its
    clause, as "hedeflediği" in "TUI'nin bu yıl bu rakamı … çekmeyi hedeflediği".
    Each can have a genitive before the word as its subject. Participles used as
    adjectives, such as "verdiği", don't count, as they modify a noun after them.
    """
    count = 0
    for j in range(i + 1, len(best)):
        if _ends_clause(tokens[j], best[j]):
            break
        analysis = best[j]
        count += (
            _is_possessed_clause(analysis)
            and analysis.pos == PrimaryPos.Noun
            and analysis.dict_item.lemma not in _WITHOUT_OBJECT
        )
    return count


def _object_of_next_clause(best: "list[SingleAnalysis | None]", i: int) -> bool:
    """
    Whether the word at `i` can be the object of a verb made a noun with a
    possessive right after it, as "kitabı" in "kitabı okumaları", or after a noun
    with "etmek", as "üyeleri" in "üyeleri dahil etmesi".
    """
    following = best[i + 1 : i + 3]
    if (
        len(following) == 2
        and following[0] is not None
        and following[0].pos == PrimaryPos.Noun
        and following[1] is not None
        and following[1].dict_item.lemma == "etmek"
    ):
        following = following[1:]
    return (
        bool(following)
        and _is_possessed_clause(following[0])
        and following[0].dict_item.lemma not in _WITHOUT_OBJECT
    )


def _is_possessive(analysis: "SingleAnalysis | None") -> bool:
    return analysis is not None and bool(
        _THIRD_PERSON_POSSESSIVES & set(_ids(analysis))
    )


def agreement_rules(
    tokens: list[str],
    analyses: list[list[SingleAnalysis]],
    best: "list[SingleAnalysis | None]",
) -> "list[list[SingleAnalysis]] | None":
    """
    Corrects choices that depend on words further away than the model sees. Returns
    the analyses for a second search, with the corrected words limited to their
    right readings and the others to their choices, or None if nothing changes. The
    second search then picks among the corrected readings without changing the
    words around them.

    - Accusative or possessive -I: a third-person genitive in the clause needs a
      possessed word, so when the clause has a genitive no other word has taken, -I
      is possessive, as `kalbi` in "polis memurumuzun olay yerinde kalbi durdu". A
      name with -I after an apostrophe, such as "İsrail'i", stays accusative. The
      words are corrected from the last to the first, as a verb made a noun that
      becomes possessive takes the genitive from its object: "okumaları" from
      "kitabı" in "Öğrencilerin bu kitabı okumaları".
    - "Their book" or "his books": "kitaplarını" is either. After a singular
      genitive it's "his books", as "eserlerini" in "Zeki Müren'in unutulmaz
      eserlerini". The genitive can be the subject of "olmak" after the word
      instead, as "gücün" in "gücün ellerinde olduğunu", "that the power is in
      their hands", and then the word stays as it is.
    - A participle used as an adjective modifies the noun after it. When a verb
      comes after it instead, it's a noun, the object or subject of that verb:
      "dolandırıcılık yaptıkları iddia edilen", "olduğu görüldü".
    """
    result = [
        word if choice is None else [choice]
        for word, choice in zip(analyses, best, strict=True)
    ]
    best = list(best)
    changed = False
    for i in reversed(range(len(best))):
        choice = best[i]
        if choice is None:
            continue
        ids = _ids(choice)
        # A verb made a noun, as in "yapılmadığı için", has its own subject.
        if (
            ids[-1] == "Acc"
            and not _is_possessed_clause(choice)
            and not _is_name_after_apostrophe(tokens[i], choice)
            and _has_free_genitive(tokens, best, i)
        ):
            possessive = [a for a in analyses[i] if _acc_or_p3sg(choice, a)]
            if possessive:
                result[i] = possessive
                best[i] = possessive[0]
                changed = True
        if "P3pl" in ids and _after_singular_genitive(tokens, best, i):
            singular = [a for a in analyses[i] if _plural_of_singular(choice, a)]
            if singular:
                result[i] = singular
                changed = True
        if (
            {"PastPart", "FutPart"} & set(ids)
            and choice.pos == PrimaryPos.Adjective
            and _verb_follows(analyses, best, i)
        ):
            nouns = [a for a in analyses[i] if _same_participle_noun(choice, a)]
            if nouns:
                result[i] = nouns
                changed = True
    return result if changed else None


def _after_singular_genitive(
    tokens: list[str], best: "list[SingleAnalysis | None]", i: int
) -> bool:
    """
    Whether the word at `i` comes after a singular genitive, past modifiers, and the
    genitive isn't the subject of "olmak" right after the word.
    """
    start = i
    while start > 0 and not _ends_clause(tokens[start - 1], best[start - 1]):
        start -= 1
    k = _before_modifiers(tokens, best, i, start)
    if k < start or not _is_genitive(tokens[k], best[k]):
        return False
    genitive = best[k]
    if genitive is None:
        if _PLURAL_GENITIVE.search(tokens[k]):
            return False
    elif _number(genitive) != "A3sg":
        return False
    following = best[i + 1] if i + 1 < len(best) else None
    return not (
        _ids(best[i])[-1] == "Loc"
        and _is_possessed_clause(following)
        and following.dict_item.lemma == "olmak"
    )


def _number(analysis: SingleAnalysis) -> str:
    """The number of the word's last noun: "A3sg" or "A3pl"."""
    numbers = [m for m in _ids(analysis) if m in _THIRD_PERSON_NUMBERS]
    return numbers[-1] if numbers else "A3sg"


def _plural_of_singular(analysis: SingleAnalysis, other: SingleAnalysis) -> bool:
    """
    Whether `other` is the "his books" reading of "their book" `analysis`: the same
    item and suffixes, but A3pl and P3sg in place of A3sg and P3pl.
    """
    ignored = _THIRD_PERSON_NUMBERS | _THIRD_PERSON_POSSESSIVES
    ids = _ids(other)
    return (
        analysis.dict_item == other.dict_item
        and analysis.pos == other.pos
        and [m for m in _ids(analysis) if m not in ignored]
        == [m for m in ids if m not in ignored]
        and _number(other) == "A3pl"
        and [m for m in ids if m in _THIRD_PERSON_POSSESSIVES][-1:] == ["P3sg"]
    )


def _is_name_after_apostrophe(token: str, analysis: SingleAnalysis) -> bool:
    return (
        "'" in token or "’" in token
    ) and analysis.dict_item.secondary_pos == SecondaryPos.ProperNoun


def _verb_follows(
    analyses: list[list[SingleAnalysis]], best: "list[SingleAnalysis | None]", i: int
) -> bool:
    """
    Whether a verb comes after the word at `i`: a verb, a participle or a converb,
    not a noun made from a verb, or a noun with "etmek", as in "iddia edilen". A
    word that can also be something else doesn't count, as "alan", field, in
    "seçtiğiniz alan", and neither does a participle that modifies the next noun, as
    "varolan" in "istediğiniz varolan konsolu".
    """

    def is_verb(analysis: "SingleAnalysis | None") -> bool:
        return (
            analysis is not None
            and analysis.dict_item.primary_pos == PrimaryPos.Verb
            and analysis.pos != PrimaryPos.Noun
        )

    following = best[i + 1 : i + 3]
    if (
        following
        and is_verb(following[0])
        and following[0].pos != PrimaryPos.Adjective
        and all(a.dict_item.primary_pos == PrimaryPos.Verb for a in analyses[i + 1])
    ):
        return True
    return (
        len(following) == 2
        and following[0] is not None
        and following[0].pos == PrimaryPos.Noun
        and is_verb(following[1])
        and following[1].dict_item.lemma == "etmek"
    )


def _same_participle_noun(adjective: SingleAnalysis, other: SingleAnalysis) -> bool:
    """
    Whether `other` is the noun reading of the participle `adjective`, with the same
    possessive: "yap|tık→Noun+A3sg+ları:P3pl" for "yap|tık→Adj+ları:P3pl".
    """
    a, b = _ids(adjective), _ids(other)
    return (
        other.dict_item == adjective.dict_item
        and other.pos == PrimaryPos.Noun
        and a[-1] == b[-1]
        and [m for m in a if m != "Adj"] == [m for m in b if m not in {"Noun", "A3sg"}]
    )


@functools.cache
def default_weights() -> Weights:
    return Weights(MODEL_PATH)
