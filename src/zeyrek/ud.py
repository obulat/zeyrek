"""
The Universal Dependencies words of a sentence, made from zeyrek's analyses of its
words, as Zemberek's `ConlluFormatter.bounDefault()` makes them for its dependency
parser. Each word gets the lemma, UPOS, XPOS and features of UD_Turkish-BOUN.

A word with a copula or "-ki" at its end is two UD words, which CoNLL-U writes as a
multiword token: "İstanbul'daydı" is "İstanbul'da" and "ydı", "evdeki" is "evde"
and "ki", "başlıyorlarmış" is "başlıyorlar" and "mış".
"""

from typing import NamedTuple

from zeyrek.formatters import PUNCTUATION_XPOS
from zeyrek.morphotactics import morphemes as MORPHEMES
from zeyrek.spelling import APOSTROPHES, _lower

LEXICAL_DERIVATIONS = {
    "Dim",
    "Ness",
    "With",
    "Without",
    "Related",
    "JustLike",
    "Agt",
    "Become",
    "Acquire",
    "Ly",
}
PARTICIPLES = {"PresPart", "PastPart", "NarrPart", "FutPart", "AorPart", "FeelLike"}
VERBAL_NOUNS = {"Inf1", "Inf2", "Inf3", "ActOf", "NotState"}
CONVERBS = {
    "ByDoingSo",
    "While",
    "When",
    "SinceDoingSo",
    "AsLongAs",
    "AfterDoingSo",
    "Adamantly",
    "AsIf",
    "WithoutHavingDoneSo",
    "WithoutBeingAbleToHaveDoneSo",
}
SUBORDINATING_CONJUNCTIONS = {
    "ki",
    "eğer",
    "çünkü",
    "şayet",
    "madem",
    "mademki",
    "diye",
    "halbuki",
    "oysaki",
}
LOCATIVE_PRONOUNS = {"bura", "şura", "ora"}
NEGATIVE_PRONOUNS = {"hiçbiri", "kimse"}
DEMONSTRATIVE_DETERMINERS = {"bu", "şu", "o", "her", "tüm", "bütün"}
PRIMARY_TENSES = {
    "Pres",
    "Past",
    "Narr",
    "Cond",
    "Prog1",
    "Prog2",
    "Aor",
    "Fut",
    "Imp",
    "Opt",
    "Desr",
    "Neces",
}
COPULA_TENSES = {"Past", "Narr", "Cond"}

AGREEMENT = {
    "A1sg": ("Sing", "1"),
    "A2sg": ("Sing", "2"),
    "A3sg": ("Sing", "3"),
    "A1pl": ("Plur", "1"),
    "A2pl": ("Plur", "2"),
    "A3pl": ("Plur", "3"),
}
POSSESSIVE = {
    "P1sg": ("Sing", "1"),
    "P2sg": ("Sing", "2"),
    "P3sg": ("Sing", "3"),
    "P1pl": ("Plur", "1"),
    "P2pl": ("Plur", "2"),
    "P3pl": ("Plur", "3"),
}
CASES = {"Nom", "Acc", "Dat", "Loc", "Abl", "Gen", "Ins", "Equ"}
VOICES = {"Caus": "Cau", "Pass": "Pass", "Reflex": "Rfl", "Recip": "Rcp"}
MOODS = {"Able": "Pot", "Opt": "Opt", "Desr": "Des", "Cond": "Cnd", "Cop": "Gen"}
LEXICAL_ASPECTS = {
    "Hastily": "Rapid",
    "Stay": "Dur",
    "EverSince": "Dur",
    "Repeat": "Dur",
    "Almost": "Prosp",
}
UPOS = {
    "Noun": "NOUN",
    "Verb": "VERB",
    "Adj": "ADJ",
    "Adv": "ADV",
    "Dup": "ADV",
    "Pron": "PRON",
    "Det": "DET",
    "Num": "NUM",
    "Postp": "ADP",
    "Interj": "INTJ",
    "Ques": "AUX",
    "Punc": "PUNCT",
}

Morphemes = list[tuple[str, str]]


class Analysis(NamedTuple):
    """
    The parts of an analysis that the UD words are made from, from either of
    zeyrek's analyzers.

    Attributes:
        lemma: The lemma of the dictionary item, such as "okumak".
        root: The root of the dictionary item, such as "oku".
        primary_pos: The short name of the item's part of speech, such as "Noun".
        secondary_pos: The short name of its secondary part of speech, such as
            "Prop", or "".
        morphemes: Each morpheme id with the letters it adds, starting with the
            root's.
        groups: The morphemes of each inflectional group.
    """

    lemma: str
    root: str
    primary_pos: str
    secondary_pos: str
    morphemes: Morphemes
    groups: list[Morphemes]

    @classmethod
    def of(
        cls,
        lemma: str,
        root: str,
        primary_pos: str,
        secondary_pos: str | None,
        morphemes: Morphemes,
        group_boundaries: list[int],
    ) -> "Analysis":
        ends = [*group_boundaries[1:], len(morphemes)]
        groups = [
            morphemes[start:end]
            for start, end in zip(group_boundaries, ends, strict=True)
        ]
        return cls(lemma, root, primary_pos, secondary_pos or "", morphemes, groups)

    @property
    def stem(self) -> str:
        return self.morphemes[0][1]

    @property
    def surface(self) -> str:
        return surface(self.morphemes)


class Word(NamedTuple):
    """A UD word's columns, before it has a head."""

    form: str
    lemma: str
    upos: str
    xpos: str
    feats: str
    misc: str


class Projected(NamedTuple):
    lemma: str
    upos: str
    xpos: str
    feats: str
    derived_from: str | None = None


def surface(morphemes: Morphemes) -> str:
    return "".join(letters for _, letters in morphemes)


def morpheme_pos(morpheme_id: str) -> str | None:
    morpheme = MORPHEMES.get(morpheme_id)
    if morpheme is None or morpheme.pos is None or morpheme.pos.value == "Unk":
        return None
    return morpheme.pos.value


def group_pos(group: Morphemes) -> str:
    """The part of speech of the first morpheme of the group that has one, as
    Zemberek's `MorphemeGroup.getPos`."""
    for morpheme_id, _ in group:
        pos = morpheme_pos(morpheme_id)
        if pos is not None:
            return pos
    return "Unk"


def format_feats(feats: dict[str, str]) -> str:
    """Features in CoNLL-U's order: by name, ignoring case, with `Number[psor]`
    right after `Number` and `Person[psor]` right after `Person`."""
    if not feats:
        return "_"

    def order(key: str) -> tuple[str, str]:
        return key.replace("[", "").replace("]", "").lower(), key.lower()

    return "|".join(f"{key}={feats[key]}" for key in sorted(feats, key=order))


def project_unknown(form: str) -> Projected:
    if form and not any(c.isalpha() or c.isdecimal() for c in form):
        return Projected(form, "PUNCT", PUNCTUATION_XPOS.get(form, "Punc"), "_")
    if form and form[0].isupper():
        return Projected(form, "PROPN", "_", "Case=Nom|Number=Sing|Person=3")
    return Projected(_lower(form), "X", "_", "_")


def inflectional_feats(
    morphemes: Morphemes,
    feats: dict[str, str],
    voices: list[str],
    moods: set[str],
    question_particle: bool = False,
):
    """Adds the features of the morphemes to `feats`, `voices` and `moods`."""
    seen_past = False
    seen_narr = False
    for morpheme_id, _ in morphemes:
        if morpheme_id in LEXICAL_DERIVATIONS or morpheme_id == "Rel":
            # The suffix makes a new word, which has its own case and agreement.
            for key in ("Case", "Number", "Person", "Number[psor]", "Person[psor]"):
                feats.pop(key, None)
            voices.clear()
            moods.clear()
            continue
        if morpheme_id in AGREEMENT:
            feats["Number"], feats["Person"] = AGREEMENT[morpheme_id]
        elif morpheme_id in POSSESSIVE:
            feats["Number[psor]"], feats["Person[psor]"] = POSSESSIVE[morpheme_id]
        elif morpheme_id in CASES:
            feats["Case"] = morpheme_id
        elif morpheme_id in VOICES:
            voices.append(VOICES[morpheme_id])
        elif morpheme_id == "Neg":
            feats["Polarity"] = "Neg"
        elif morpheme_id in MOODS:
            moods.add(MOODS[morpheme_id])
        elif morpheme_id == "Unable":
            moods.add("Pot")
            feats["Polarity"] = "Neg"
        elif morpheme_id in LEXICAL_ASPECTS:
            feats["Aspect"] = LEXICAL_ASPECTS[morpheme_id]
        elif morpheme_id == "Past":
            feats.setdefault("Aspect", "Perf")
            if seen_narr:
                feats["Tense"] = "Pqp"
                feats.pop("Evident", None)
            else:
                feats["Evident"] = "Fh"
                feats["Tense"] = "Past"
            seen_past = True
        elif morpheme_id == "Narr":
            if seen_past:
                feats["Tense"] = "Pqp"
                feats.setdefault("Aspect", "Perf")
            else:
                feats["Evident"] = "Nfh"
                feats["Tense"] = "Past"
            seen_narr = True
        elif morpheme_id in ("Prog1", "Prog2"):
            feats["Aspect"] = "Prog"
            feats["Tense"] = "Pres"
        elif morpheme_id == "Aor":
            feats["Aspect"] = "Hab"
            feats["Tense"] = "Pres"
        elif morpheme_id == "Fut":
            feats["Aspect"] = "Imp"
            feats["Tense"] = "Fut"
        elif morpheme_id == "Pres":
            if not question_particle:
                feats.setdefault("Tense", "Pres")
        elif morpheme_id == "Imp":
            moods.add("Imp")
        elif morpheme_id == "Neces":
            moods.add("Nec")
            feats.setdefault("Tense", "Pres")
        elif morpheme_id in PARTICIPLES:
            participle_feats(morpheme_id, feats, moods)
        elif morpheme_id in VERBAL_NOUNS:
            feats["VerbForm"] = "Vnoun"
            if morpheme_id == "NotState":
                feats["Polarity"] = "Neg"
            clear_agreement(feats)
        elif morpheme_id in CONVERBS:
            feats["VerbForm"] = "Conv"
            if morpheme_id == "ByDoingSo":
                feats.setdefault("Aspect", "Imp")
            elif morpheme_id == "When":
                feats.setdefault("Aspect", "Perf")
            if morpheme_id == "WithoutHavingDoneSo":
                feats["Polarity"] = "Neg"
            elif morpheme_id == "WithoutBeingAbleToHaveDoneSo":
                moods.add("Pot")
                feats["Polarity"] = "Neg"
            # -ken attaches to a finite stem ("okur-ken", "otururlar-ken"), so the word
            # keeps its subject's agreement.
            if morpheme_id != "While":
                clear_agreement(feats)


def participle_feats(morpheme_id: str, feats: dict[str, str], moods: set[str]):
    feats["VerbForm"] = "Part"
    if morpheme_id == "PresPart":
        feats["Tense"] = "Pres"
    elif morpheme_id == "PastPart":
        feats["Aspect"] = "Perf"
        feats["Tense"] = "Past"
    elif morpheme_id == "NarrPart":
        feats["Aspect"] = "Perf"
        feats["Evident"] = "Nfh"
        feats["Tense"] = "Past"
    elif morpheme_id == "FutPart":
        feats["Aspect"] = "Imp"
        feats["Tense"] = "Fut"
    elif morpheme_id == "AorPart":
        feats["Aspect"] = "Hab"
        feats["Tense"] = "Pres"
        return
    else:
        moods.add("Des")
        return
    clear_agreement(feats)


def clear_agreement(feats: dict[str, str]):
    feats.pop("Number", None)
    feats.pop("Person", None)


def add_moods(feats: dict[str, str], moods: set[str]):
    if moods:
        feats["Mood"] = "".join(sorted(moods))


def project_bound_copula(morphemes: Morphemes) -> Projected:
    feats: dict[str, str] = {}
    moods: set[str] = set()
    inflectional_feats(morphemes, feats, [], moods)
    add_moods(feats, moods)
    if "VerbForm" not in feats:
        for key, value in (
            ("Number", "Sing"),
            ("Person", "3"),
            ("Tense", "Pres"),
        ):
            feats.setdefault(key, value)
    return Projected("i", "AUX", "Zero", format_feats(feats))


def project_bound_ki(morphemes: Morphemes, pronominal: bool) -> Projected:
    if not pronominal:
        return Projected("ki", "PART", "Attr", "_")
    feats: dict[str, str] = {}
    inflectional_feats(morphemes, feats, [], set())
    feats.setdefault("Case", "Nom")
    feats.setdefault("Number", "Sing")
    feats.setdefault("Person", "3")
    return Projected("ki", "PRON", "Rel", format_feats(feats))


def project_question_particle(morphemes: Morphemes) -> Projected:
    feats: dict[str, str] = {}
    moods: set[str] = set()
    inflectional_feats(morphemes, feats, [], moods, question_particle=True)
    feats.setdefault("Number", "Sing")
    feats.setdefault("Person", "3")
    feats.setdefault("Tense", "Pres")
    if feats["Tense"] == "Pres":
        feats.setdefault("Aspect", "Imp")
    add_moods(feats, moods)
    return Projected("mi", "AUX", "Ques", format_feats(feats))


def project_overt_auxiliary(analysis: Analysis, morphemes: Morphemes) -> Projected:
    negative = analysis.root == "değil"
    feats: dict[str, str] = {}
    moods: set[str] = set()
    inflectional_feats(morphemes, feats, [], moods)
    add_moods(feats, moods)
    if "VerbForm" not in feats:
        feats.setdefault("Number", "Sing")
        feats.setdefault("Person", "3")
        feats.setdefault("Tense", "Pres")
    feats["Polarity"] = "Neg" if negative else "Pos"
    lemma = "değil" if negative else "i"
    return Projected(lemma, "AUX", "Overt", format_feats(feats))


def project_existential(analysis: Analysis, morphemes: Morphemes) -> Projected:
    feats: dict[str, str] = {}
    inflectional_feats(morphemes, feats, [], set())
    feats.setdefault("Number", "Sing")
    feats.setdefault("Person", "3")
    feats["Polarity"] = "Neg" if analysis.root == "yok" else "Pos"
    return Projected(analysis.root, "NOUN", "Exist", format_feats(feats))


def base_lemma(analysis: Analysis) -> str:
    if analysis.primary_pos == "Verb":
        return analysis.root
    if analysis.secondary_pos in ("Prop", "Abbrv", "RegAbbrv"):
        return analysis.lemma
    if analysis.primary_pos == "Num" and any(c.isdigit() for c in analysis.stem):
        return analysis.stem
    return analysis.lemma


def derived_lemma(stem: str, suffix: str, morpheme_id: str) -> str:
    """The lemma of a word derived with a suffix: the stem and the suffix's letters,
    with a final "ğ" of -lIk or -cIk back to "k" ("çocukluğ" is "çocukluk")."""
    if not suffix:
        return stem
    lemma = stem + suffix
    if morpheme_id in ("Ness", "Dim") and lemma.endswith("ğ"):
        return lemma[:-1] + "k"
    return lemma


def upos_of(
    analysis: Analysis, pos: str, verbal: bool, form: str, derived: bool
) -> str:
    if verbal:
        return "VERB"
    proper = analysis.secondary_pos == "Prop" or (
        analysis.secondary_pos == "Abbrv" and form[:1].isupper()
    )
    if not derived and analysis.primary_pos == "Noun" and proper:
        return "PROPN"
    if pos == "Conj":
        word = _lower(form)
        if word in ("da", "de"):
            return "PART"
        if word in SUBORDINATING_CONJUNCTIONS:
            return "SCONJ"
        return "CCONJ"
    return UPOS.get(pos, "X")


def xpos_of(
    analysis: Analysis,
    upos: str,
    participle: bool,
    verbal_noun: bool,
    converb: bool,
    nominal_numeral: bool,
) -> str:
    if upos == "PART" and analysis.primary_pos == "Conj":
        return "Emph"
    if upos == "NUM":
        return "NNum" if nominal_numeral else "ANum"
    if upos == "VERB":
        if participle:
            return "Ptcp"
        if verbal_noun:
            return "Vnoun"
        if converb:
            return "Conv"
        return "_"
    if analysis.secondary_pos not in ("", "Unk") and analysis.primary_pos in (
        "Postp",
        "Pron",
    ):
        return "Recip" if analysis.root == "birbiri" else analysis.secondary_pos
    if upos == "DET":
        return "Indef" if analysis.root == "bir" else "Det"
    return {"ADJ": "Adj", "CCONJ": "Conj"}.get(upos, "_")


def lexical_feats(analysis: Analysis, upos: str, feats: dict[str, str]):
    """The features of the dictionary item, for a word that isn't derived from it."""
    if analysis.secondary_pos in ("Abbrv", "RegAbbrv"):
        feats["Abbr"] = "Yes"
    if analysis.primary_pos == "Dup":
        feats["Echo"] = "Rdp"
    root = analysis.root
    if upos == "NUM":
        feats["NumType"] = {"Ord": "Ord", "Dist": "Dist"}.get(
            analysis.secondary_pos, "Card"
        )
    elif upos == "DET":
        if root in DEMONSTRATIVE_DETERMINERS:
            feats["PronType"] = "Dem"
        elif root == "hiçbir":
            feats["PronType"] = "Neg"
        elif root in ("hangi", "kaç"):
            feats["PronType"] = "Int"
        else:
            feats["PronType"] = "Ind"
    elif upos == "PRON":
        if root == "birbiri":
            feats["PronType"] = "Rcp"
        elif root in NEGATIVE_PRONOUNS:
            feats["PronType"] = "Neg"
        elif root in LOCATIVE_PRONOUNS:
            feats["PronType"] = "Loc"
        else:
            pron_type = {
                "Pers": "Prs",
                "Demons": "Dem",
                "Ques": "Int",
                "Reflex": "Prs",
                "Quant": "Ind",
            }.get(analysis.secondary_pos)
            if pron_type is not None:
                feats["PronType"] = pron_type


def default_feats(
    upos: str,
    participle: bool,
    nominal_participle: bool,
    verbal_noun: bool,
    infinitive: bool,
    converb: bool,
    nominal_numeral: bool,
    feats: dict[str, str],
):
    """The features a word of its part of speech has when no morpheme gives them."""
    if upos in ("NOUN", "PROPN", "PRON") or nominal_numeral:
        feats.setdefault("Case", "Nom")
        feats.setdefault("Number", "Sing")
        feats.setdefault("Person", "3")
        return
    if upos != "VERB":
        return
    feats.setdefault("Polarity", "Pos")
    if verbal_noun:
        feats.setdefault("Case", "Nom")
        if infinitive:
            clear_agreement(feats)
        else:
            feats.setdefault("Number", "Sing")
            feats.setdefault("Person", "3")
    elif participle:
        if nominal_participle or "Case" in feats or feats.get("Number") == "Plur":
            feats.setdefault("Case", "Nom")
            feats.setdefault("Number", "Sing")
            feats.setdefault("Person", "3")
        else:
            clear_agreement(feats)
    elif not converb:
        feats.setdefault("Number", "Sing")
        feats.setdefault("Person", "3")


def project(
    analysis: Analysis | None,
    form: str,
    end_group: int | None = None,
    morphemes: Morphemes | None = None,
) -> Projected:
    """
    The UD columns of the word made of the first groups of an analysis, up to and
    including `end_group`, or of the whole analysis. `morphemes` are the morphemes
    whose suffixes give the features, the morphemes of those groups by default.
    """
    if analysis is None:
        return project_unknown(form)
    groups = analysis.groups
    whole = end_group is None
    if end_group is None:
        end_group = len(groups) - 1
    if morphemes is None:
        morphemes = (
            analysis.morphemes
            if whole
            else [m for group in groups[: end_group + 1] for m in group]
        )
    if analysis.primary_pos == "Punc":
        form = analysis.surface
        return Projected(form, "PUNCT", PUNCTUATION_XPOS.get(form, "Punc"), "_")
    if analysis.primary_pos == "Ques":
        return project_question_particle(morphemes)
    if analysis.lemma == "imek" or (
        analysis.primary_pos == "Verb" and analysis.root == "değil"
    ):
        return project_overt_auxiliary(analysis, morphemes)
    if (
        analysis.primary_pos in ("Adj", "Noun")
        and analysis.root in ("var", "yok")
        and end_group == 0
    ):
        return project_existential(analysis, morphemes)

    root_lemma = base_lemma(analysis)
    lemma = root_lemma
    derived_from = None
    pos = analysis.primary_pos
    stem = surface(groups[0])
    participle = verbal_noun = infinitive = converb = False
    nominal_numeral = nominal_participle = False
    for group in groups[1 : end_group + 1]:
        if not group:
            continue
        morpheme_id, letters = group[0]
        pos_of_group = group_pos(group)
        if morpheme_id in LEXICAL_DERIVATIONS:
            lemma = derived_lemma(stem, letters, morpheme_id)
            derived_from = derived_from or root_lemma
            if pos_of_group != "Unk":
                pos = pos_of_group
            participle = verbal_noun = infinitive = converb = False
            nominal_numeral = nominal_participle = False
        elif morpheme_id in PARTICIPLES:
            participle = True
            nominal_participle = pos_of_group == "Noun"
        elif morpheme_id in VERBAL_NOUNS:
            verbal_noun = True
            infinitive = infinitive or morpheme_id == "Inf1"
        elif morpheme_id in CONVERBS:
            converb = True
        elif pos_of_group != "Unk" and morpheme_id != "Zero":
            pos = pos_of_group
        elif morpheme_id == "Zero" and pos_of_group == "Noun" and not verbal_noun:
            if participle:
                nominal_participle = True
            elif pos == "Num":
                # "1990'da" and "ikisi" stay numerals.
                nominal_numeral = True
            else:
                pos = "Noun"
        stem += surface(group)

    for morpheme_id, _ in morphemes:
        if morpheme_id in PARTICIPLES:
            participle = True
        elif morpheme_id in VERBAL_NOUNS:
            verbal_noun = True
            infinitive = infinitive or morpheme_id == "Inf1"
        elif morpheme_id in CONVERBS:
            converb = True

    derived = derived_from is not None
    verbal = participle or verbal_noun or converb
    upos = upos_of(analysis, pos, verbal, form, derived)
    xpos = xpos_of(analysis, upos, participle, verbal_noun, converb, nominal_numeral)

    feats: dict[str, str] = {}
    voices: list[str] = []
    moods: set[str] = set()
    if not derived:
        lexical_feats(analysis, upos, feats)
    inflectional_feats(morphemes, feats, voices, moods)
    if voices:
        feats["Voice"] = "".join(voices)
    add_moods(feats, moods)
    default_feats(
        upos,
        participle,
        nominal_participle,
        verbal_noun,
        infinitive,
        converb,
        nominal_numeral,
        feats,
    )
    return Projected(lemma, upos, xpos, format_feats(feats), derived_from)


class Split(NamedTuple):
    """A word split into a host and its copula or "-ki"."""

    host_form: str
    host: Projected
    tail_form: str
    tail: Projected
    derived_from: str | None


def slice_tail(form: str, tail: str) -> tuple[str, str] | None:
    """The word split before its tail, without the apostrophe between them: "Ali'ydi"
    is "Ali" and "ydi". Not split inside a suffix that follows an apostrophe, nor when
    nothing is left before the tail. Java: `canSliceTail` and `sliceHostForm`."""
    cut = len(form) - len(tail)
    host = form[:cut].rstrip(APOSTROPHES) if tail and cut > 0 else ""
    if not host or any(c in APOSTROPHES for c in form[cut:]):
        return None
    return host, form[cut:]


def split_word(form: str, analysis: Analysis) -> Split | None:
    """Splits a word that ends in a copula or "-ki" into two UD words, or gives
    `None` if it doesn't end in one."""
    groups = analysis.groups
    count = len(groups)
    if count >= 2:
        if count >= 3:
            split = split_copular_converb(form, analysis)
            if split is not None:
                return split
        last = groups[-1]
        if (
            len(last) >= 2
            and last[0][0] == "Zero"
            and morpheme_pos(last[1][0]) == "Verb"
            and not any(m in ("While", "AsIf") for m, _ in last)
        ):
            # A noun made a verb: "İstanbul'daydı", "vardı", "evdeyim".
            parts = slice_tail(form, surface(last))
            if parts is not None:
                host_form, tail_form = parts
                return Split(
                    host_form,
                    project(analysis, host_form, count - 2),
                    tail_form,
                    project_bound_copula(last[2:]),
                    project(analysis, analysis.surface, count - 2).derived_from,
                )
        split = split_bound_ki(form, analysis)
        if split is not None:
            return split
    return split_compound_tense(form, analysis)


def split_copular_converb(form: str, analysis: Analysis) -> Split | None:
    """Splits a noun with "-ken": "varken", "toplantıdayken"."""
    groups = analysis.groups
    previous, last = groups[-2], groups[-1]
    if not (
        len(previous) >= 2
        and previous[0][0] == "Zero"
        and morpheme_pos(previous[1][0]) == "Verb"
        and last
        and last[0][0] == "While"
    ):
        return None
    parts = slice_tail(form, surface(previous) + surface(last))
    if parts is None:
        return None
    host_form, tail_form = parts
    end_group = len(groups) - 3
    return Split(
        host_form,
        project(analysis, host_form, end_group),
        tail_form,
        project_bound_copula([*previous[2:], *last]),
        project(analysis, analysis.surface, end_group).derived_from,
    )


def split_bound_ki(form: str, analysis: Analysis) -> Split | None:
    """Splits "-ki" and what follows it: "evdeki", "evdekiler", "seninkiyle"."""
    groups = analysis.groups
    rel_group = -1
    for index, group in enumerate(groups[1:], 1):
        morpheme_id = group[0][0]
        if morpheme_id == "Rel":
            rel_group = index
        elif rel_group >= 0 and morpheme_id in LEXICAL_DERIVATIONS:
            return None
    if rel_group < 0:
        return None
    tail_morphemes = [m for group in groups[rel_group:] for m in group]
    parts = slice_tail(form, surface(tail_morphemes))
    if parts is None:
        return None
    host_form, tail_form = parts
    pronominal = rel_group < len(groups) - 1 or group_pos(groups[rel_group]) == "Pron"
    host = project(analysis, host_form, rel_group - 1)
    return Split(
        host_form,
        host,
        tail_form,
        project_bound_ki(tail_morphemes[1:], pronominal),
        host.derived_from,
    )


def copula_index(morphemes: Morphemes) -> int:
    """Where the copula's tense starts in a verb with two tenses, as "-mış" in
    "başlıyorlarmış", or -1."""
    seen_primary = False
    for index, (morpheme_id, _) in enumerate(morphemes):
        if not seen_primary:
            seen_primary = morpheme_id in PRIMARY_TENSES
        elif morpheme_id in COPULA_TENSES:
            if any(m in ("While", "AsIf") for m, _ in morphemes[index + 1 :]):
                return -1
            return index
    return -1


def split_compound_tense(form: str, analysis: Analysis) -> Split | None:
    """Splits a verb with two tenses: "başlıyorlarmış", "ağlayacaktı"."""
    last = analysis.groups[-1]
    if (
        group_pos(last) != "Verb"
        or analysis.root == "değil"
        or analysis.lemma == "imek"
    ):
        return None
    index = copula_index(last)
    if index <= 0:
        return None
    parts = slice_tail(form, surface(last[index:]))
    if parts is None:
        return None
    host_form, tail_form = parts
    host_morphemes = [m for group in analysis.groups[:-1] for m in group]
    host_morphemes += last[:index]
    host = project(
        analysis, host_form, len(analysis.groups) - 1, morphemes=host_morphemes
    )
    return Split(
        host_form,
        host,
        tail_form,
        project_bound_copula(last[index:]),
        host.derived_from,
    )


def no_space_after(sentence: str, forms: list[str]) -> list[bool]:
    """Whether each word is followed by the next one without a space."""
    starts = []
    ends = []
    cursor = 0
    for form in forms:
        index = sentence.find(form, cursor) if form else -1
        # The forms have straight apostrophes, and the sentence may have "’".
        if index < 0 and "'" in form:
            index = sentence.find(form.replace("'", "’"), cursor)
        starts.append(index)
        ends.append(index + len(form) if index >= 0 else -1)
        if index >= 0:
            cursor = ends[-1]
    return [
        end >= 0 and start == end for end, start in zip(ends, starts[1:], strict=False)
    ] + [False] * bool(forms)


def misc(derived_from: str | None, no_space: bool) -> str:
    items = []
    if derived_from:
        items.append("DerivedFrom=" + derived_from.replace("|", "^DB"))
    if no_space:
        items.append("SpaceAfter=No")
    return "|".join(items) or "_"


def project_sentence(
    sentence: str, forms: list[str], analyses: list[Analysis | None]
) -> tuple[list[Word], list[tuple[int, int, str, str]]]:
    """
    The UD words of a sentence, from its words and their best analyses, and the
    multiword tokens: the first and last id of the UD words of each, its form and
    its MISC column.
    """
    words: list[Word] = []
    multiword: list[tuple[int, int, str, str]] = []
    spaces = no_space_after(sentence, forms)
    for form, analysis, no_space in zip(forms, analyses, spaces, strict=True):
        split = split_word(form, analysis) if analysis is not None else None
        if split is None:
            p = project(analysis, form)
            words.append(
                Word(
                    form,
                    p.lemma,
                    p.upos,
                    p.xpos,
                    p.feats,
                    misc(p.derived_from, no_space),
                )
            )
            continue
        start = len(words) + 1
        multiword.append((start, start + 1, form, misc(split.derived_from, no_space)))
        for part_form, p in (
            (split.host_form, split.host),
            (split.tail_form, split.tail),
        ):
            words.append(Word(part_form, p.lemma, p.upos, p.xpos, p.feats, "_"))
    return words, multiword
