import itertools
from abc import ABC
from typing import ClassVar, NamedTuple

from zeyrek import tr
from zeyrek.attributes import PrimaryPos, SecondaryPos
from zeyrek.morphotactics import Morpheme
from zeyrek.rulebasedanalyzer import SingleAnalysis
from zeyrek.terms import (
    COPULA,
    COPULA_AFTER_NOUN,
    COPULA_AFTER_TENSE,
    NUMBER_TERMS,
    PROPER_NOUN,
    TERMS,
    Term,
)

cases = ["Nom", "Dat", "Acc", "Abl", "Loc", "Ins", "Gen", "Equ"]


def format_dict_item(lemma, ppos, spos) -> str:
    """Formats information about analysis dictionary item."""
    spos_string = "" if spos is None else f",{spos}"
    return f"[{lemma}:{ppos}{spos_string}] "


def formal(analysis: SingleAnalysis) -> SingleAnalysis:
    """The analysis with each informal morpheme, as in "geliyom", replaced by the
    formal morpheme it stands for, so that it gets that morpheme's features."""
    return analysis._replace(
        morphemes=tuple(
            (morpheme.formal, surface) for morpheme, surface in analysis.morphemes
        )
    )


def is_new_word(morpheme: Morpheme) -> bool:
    """
    A derivational suffix, such as "-ki" in "evdekiler", starts a new word, which
    has its own case and agreement. The copula "Zero" keeps them: "evdeyim" is still
    in the locative.
    """
    return morpheme.derivational and morpheme.id_ != "Zero"


class Formatter:
    """The base class of formatters.

    A formatter writes the `formatted` field of each `zeyrek.Parse`.
    Subclasses implement `format`.
    """

    def format(self, analysis: SingleAnalysis) -> str:
        """Writes an analysis as a string.

        Args:
            analysis: The analysis to write.

        Returns:
            The analysis as a string.
        """
        raise NotImplementedError

    def format_all(self, analyses: list[SingleAnalysis]) -> str:
        raise NotImplementedError


class UDFormatter(Formatter, ABC):
    """Writes the Universal Dependencies features of an analysis.

    Nouns, adjectives, verbs, pronouns and numerals get the features of the part of
    speech the word ends in, such as `Case=Abl|Number=Plur|Person=3`. Other parts of
    speech are written in the default format.

    Args:
        add_surface: Whether the default format includes the letters that each
            morpheme adds to the word.
    """

    possessives: ClassVar[dict[str, tuple[str, str]]] = {
        "P1sg": ("|Number[psor]=Sing", "|Person[psor]=1"),
        "P1pl": ("|Number[psor]=Plur", "|Person[psor]=1"),
        "P2sg": ("|Number[psor]=Sing", "|Person[psor]=2"),
        "P2pl": ("|Number[psor]=Plur", "|Person[psor]=2"),
        "P3sg": ("|Number[psor]=Sing", "|Person[psor]=3"),
        "P3pl": ("|Number[psor]=Plur", "|Person[psor]=3"),
    }

    agreement_values: ClassVar[dict[str, tuple[str, str]]] = {
        "A1sg": ("Sing", "1"),
        "A1pl": ("Plur", "1"),
        "A2sg": ("Sing", "2"),
        "A2pl": ("Plur", "2"),
        "A3sg": ("Sing", "3"),
        "A3pl": ("Plur", "3"),
    }

    def __init__(self, add_surface=True):
        self.add_surface = add_surface

    def format_nominal(self, analysis: SingleAnalysis) -> str:
        """UD features of a noun or an adjective, after its derivations.

        A noun or an adjective can become a verb, as ``güzeldi``
        (Adj+Zero+Verb+Past+A3sg) or ``evdeyim`` (Noun+A3sg+Loc+Zero+Verb+Pres+A1sg),
        and then gets the features of a verb. An adjective has no features in UD,
        and an adjective that becomes a noun, as ``kırmızıya``, gets the features of
        a noun.
        """
        if analysis.pos == PrimaryPos.Verb:
            return self.format_verb(analysis)
        if analysis.pos == PrimaryPos.Noun:
            return self.format_noun(analysis)
        return "_"

    @staticmethod
    def format_noun(analysis: SingleAnalysis) -> str:
        noun_str = "{}Case={}|Number={}{}|Person={}{}"
        case = ""
        number = ""
        person = ""
        number_psor = ""
        person_psor = ""
        for m in analysis.morphemes:
            morph = m[0]
            if is_new_word(morph):
                case = number = person = number_psor = person_psor = ""
            if morph.id_ in cases:
                case = morph.id_
            possessive_value = UDFormatter.possessives.get(morph.id_)
            agreement_value = UDFormatter.agreement_values.get(morph.id_)
            if possessive_value is not None:
                number_psor, person_psor = possessive_value
            if agreement_value is not None:
                number, person = agreement_value

        if case == "":
            case = "Nom"
        if analysis.dict_item.secondary_pos == SecondaryPos.Abbreviation:
            abbr = "Abbr=Yes|"
        else:
            abbr = ""
        return noun_str.format(abbr, case, number, number_psor, person, person_psor)

    @staticmethod
    def format_num(analysis: SingleAnalysis) -> str:
        return f"NumType={analysis.dict_item.secondary_pos.value}"

    @staticmethod
    def format_pron(analysis: SingleAnalysis) -> str:
        prontypestr = analysis.dict_item.secondary_pos.value

        if prontypestr == "Demons":
            prontype = "|PronType=Dem"
        elif prontypestr == "Pers":
            prontype = "|PronType=Prs"
        elif prontypestr == "Ques":
            prontype = ""
        elif prontypestr == "Reflex":
            prontype = "|Reflex=Yes"
        else:
            prontype = f"|PronType={prontypestr}"
        person = ""
        number = ""
        case = ""
        number_psor = ""
        person_psor = ""
        for m in analysis.morphemes:
            morph = m[0]
            agreement_value = UDFormatter.agreement_values.get(morph.id_)
            if agreement_value is not None:
                number, person = agreement_value
            if prontypestr in ["Reflex", "Quant"]:
                psor = UDFormatter.possessives.get(morph.id_)
                if psor is not None:
                    number_psor, person_psor = psor
            if morph.id_ in cases:
                case = morph.id_
        if case == "":
            case = "Nom"
        pron_str = "Case={case}|Number={number}{number_psor}|Person={person}{person_psor}{prontype}"

        return pron_str.format(
            case=case,
            number=number,
            number_psor=number_psor,
            person_psor=person_psor,
            person=person,
            prontype=prontype,
        )

    @staticmethod
    def format_verb(analysis: SingleAnalysis) -> str:
        aspect = ""
        mood = ""
        number = ""
        person = ""
        polarity = ""
        tense = ""
        case = ""
        verb_form = ""
        number_psor = ""
        person_psor = ""
        evident = ""
        voice = ""
        register = ""

        last_part = ""
        morph_ids = [_[0].id_ for _ in analysis.morphemes]

        for k, m in enumerate(analysis.morphemes):
            morph = m[0]
            if is_new_word(morph):
                case = ""
            if morph.id_ in cases:
                case = f"|Case={morph.id_}"

            agreement_value = UDFormatter.agreement_values.get(morph.id_)
            if agreement_value is not None and k == len(analysis.morphemes) - 1:
                number, person = agreement_value
            possessive_value = UDFormatter.possessives.get(morph.id_)
            if possessive_value is not None:
                number_psor, person_psor = possessive_value
            if morph.id_ == "Prog1":
                register = "|Polite=Infm"
            elif morph.id_ == "Prog2":
                register = "|Polite=Form"
            if morph.id_ in ["Past", "Pres", "Fut"]:
                if tense == "Past" and morph.id_ == "Past":
                    tense = "Pqp"

                elif tense == "":
                    tense = morph.id_
                # if verb_form == 'Part':
                #     tense = 'Pqp'
            if morph.id_ == "PastPart":
                tense = "Past"
            elif morph.id_ == "FutPart":
                tense = "Fut"
                verb_form = "Part"
            if morph.id_ == "Aor":
                aspect = "Hab"
            elif morph.id_ == "AorPart":
                aspect = "Hab"
                verb_form = "Part"
            elif morph.id_ == "NarrPart":
                tense = "Past"
                verb_form = "Part"
                evident = "|Evident=Nfh"
            if morph.id_ == "Caus":
                voice = "|Voice=Cau"
            elif morph.id_ == "Narr":
                if "Past" not in morph_ids:
                    evident = "|Evident=Nfh"
                # "okuyacakmış" stays in the future tense.
                if tense == "":
                    tense = "Past"
            elif morph.id_ == "Pass":
                voice = "|Voice=Pass"
            if morph.id_ in ["PresPart", "PastPart"]:
                verb_form = "Part"
            if morph.id_ == "Noun" and verb_form == "" and k > 0:
                verb_form = "Vnoun"
            if morph.id_ == "Opt":
                mood = "Opt"
            elif morph.id_ in ["Desr", "Cond"]:
                mood = "Cnd"
            elif morph.id_ in ["Unable", "Able"]:
                mood = "Pot"
            elif morph.id_ == "Imp":
                mood = "Imp"
            if morph.id_ in ["Neg", "Unable"]:
                polarity = "Neg"
            if morph.id_ in ["Prog1", "Prog2"]:
                aspect = "Prog"
            if morph.id_ == "Adv":
                verb_form = "Conv"
        if polarity.strip() == "":
            polarity = "Pos"
        if tense.strip() == "":
            tense = "Pres"
        if mood.strip() == "":
            mood = "Ind"
        if aspect.strip() == "":
            aspect = "Perf"

        if verb_form != "":
            last_part += f"|VerbForm={verb_form}"
            if verb_form == "Vnoun" and case == "":
                case = "|Case=Nom"
        if number != "":
            number = "|Number=" + number if verb_form == "" else ""
        if person != "":
            person = "|Person=" + person if verb_form == "" else ""
        # A noun root that becomes a verb, as "evdeyim", is not a verbal noun.
        if "Noun" in morph_ids[1:]:
            noun_deriv = morph_ids.index("Noun", 1)
            for id_ in morph_ids[noun_deriv:]:
                if id_ in cases:
                    case = f"|Case={id_}"
                if case == "":
                    case = "|Case=Nom"
        if "Fut" in morph_ids and "Past" in morph_ids:
            tense = "Fut,Past"
        return (
            f"Aspect={aspect}{evident}{case}|Mood={mood}"
            f"{number_psor}{number}{person_psor}{person}"
            f"|Polarity={polarity}{register}|Tense={tense}{last_part}{voice}"
        )

    def format(self, analysis: SingleAnalysis) -> str:
        analysis = formal(analysis)
        pos = analysis.dict_item.primary_pos.value
        if pos in ("Noun", "Adj"):
            return self.format_nominal(analysis)
        elif pos == "Verb":
            return self.format_verb(analysis)
        elif pos == "Pron":
            return self.format_pron(analysis)
        elif pos == "Num":
            return self.format_num(analysis)

        return DefaultFormatter(self.add_surface).format(analysis)


class MorphemesFormatter(Formatter):
    """Writes the morphemes of an analysis without its dictionary item.

    For example, `kitap:Noun+lar:A3pl+ım:P1sg+dan:Abl`, or `Noun+A3pl+P1sg+Abl`
    with `add_surface=False`.

    Args:
        add_surface: Whether to include the letters that each morpheme adds to the
            word, such as `lar:` in `lar:A3pl`.
    """

    def __init__(self, add_surface=True):
        self.add_surface = add_surface

    def format(self, analysis: SingleAnalysis) -> str:
        return self.format_morphemes(stem=analysis.stem, surfaces=analysis.morphemes)

    def format_morphemes(self, stem: str, surfaces: list[tuple[Morpheme, str]]) -> str:
        result = []
        if self.add_surface:
            result.append(f"{stem}:")
        result.append(surfaces[0][0].id_)
        if len(surfaces) > 1 and not surfaces[1][0].derivational:
            result.append("+")
        for i, sf in enumerate(surfaces):
            if i == 0:
                continue
            m, surface = sf
            if m.derivational:
                result.append("|")
            if self.add_surface and len(surface) > 0:
                result.append(f"{surface}:")
            result.append(m.id_)
            if m.derivational:
                result.append("→")
            elif i < len(surfaces) - 1 and not surfaces[i + 1][0].derivational:
                result.append("+")
        return "".join(result)


class DefaultFormatter(MorphemesFormatter):
    """Writes an analysis as Zemberek does.

    For example, `[kitap:Noun] kitap:Noun+lar:A3pl+ım:P1sg+dan:Abl`.

    Args:
        add_surface: Whether to include the letters that each morpheme adds to the
            word, such as `lar:` in `lar:A3pl`.
    """

    def format(self, analysis: SingleAnalysis) -> str:
        item = format_dict_item(
            analysis.dict_item.lemma,
            analysis.dict_item.primary_pos.value,
            analysis.dict_item.secondary_pos.value,
        )
        return item + super().format(analysis)


class OflazerFormatter(Formatter):
    """Writes an analysis in the style of Kemal Oflazer's analyzer.

    For example, `kitap+Noun+A3sg^DB+Adj+Without` for "kitapsız". `^DB` marks a
    derivation, and the new part of speech comes before the morpheme that derives
    it. The morphemes are Zemberek's, so the output is not the same as Oflazer's: it
    has no `Pnon` or `Nom`.

    Args:
        use_root: Whether to start with the root of the dictionary item, such as
            `kitap` in "kitabı", instead of the stem as it is written in the word.
    """

    def __init__(self, use_root=False):
        self.use_root = use_root

    def format(self, analysis: SingleAnalysis) -> str:
        item = analysis.dict_item
        morphemes = analysis.morphemes
        stem = item.root if self.use_root else analysis.stem
        pos = (
            "Adverb"
            if item.primary_pos == PrimaryPos.Adverb
            else item.primary_pos.value
        )
        result = [stem, "+", pos]
        if item.secondary_pos not in (SecondaryPos.NONE, SecondaryPos.UnknownSec):
            result.append(f"+{item.secondary_pos.value}")
        if len(morphemes) > 1 and not morphemes[1][0].derivational:
            result.append("+")
        i = 1
        while i < len(morphemes):
            morpheme = morphemes[i][0]
            if morpheme.derivational:
                result.append("^DB+")
                if i + 1 < len(morphemes):
                    result.append(f"{morphemes[i + 1][0].id_}+")
                    i += 1
            result.append(morpheme.id_)
            if i < len(morphemes) - 1 and not morphemes[i + 1][0].derivational:
                result.append("+")
            i += 1
        return "".join(result)


class SequenceFormatter(Formatter):
    """Writes the morphemes of an analysis one after another.

    With both arguments, `kitab:Noun + A3sg + a:Dat` for "kitaba". With only
    `add_morphemes`, `Noun + A3sg + Dat`. With only `add_surface`, the letters of each
    morpheme separated by spaces: `kitab a`.

    Args:
        add_surface: Whether to include the letters that each morpheme adds to the
            word.
        add_morphemes: Whether to include the morpheme ids.
    """

    def __init__(self, add_surface=True, add_morphemes=True):
        if not (add_surface or add_morphemes):
            raise ValueError("A SequenceFormatter needs surfaces, morphemes or both")
        self.add_surface = add_surface
        self.add_morphemes = add_morphemes

    def format(self, analysis: SingleAnalysis) -> str:
        if not self.add_morphemes:
            return " ".join(surface for _, surface in analysis.morphemes if surface)
        if not self.add_surface:
            return " + ".join(morpheme.id_ for morpheme, _ in analysis.morphemes)
        return " + ".join(
            f"{surface}:{morpheme.id_}" if surface else morpheme.id_
            for morpheme, surface in analysis.morphemes
        )


class StemEndingFormatter(Formatter):
    """Writes the stem and the ending of a word, separated by a hyphen.

    For example, `kitab-ımdaki` for "kitabımdaki" and `kitap-` for "kitap". This is
    Zemberek's `getStemAndEnding`.
    """

    def format(self, analysis: SingleAnalysis) -> str:
        return f"{analysis.stem}-{analysis.suffix}"


AGREEMENT = {"A1sg", "A2sg", "A3sg", "A1pl", "A2pl", "A3pl"}
NOMINAL_POS = {"Noun", "Pron", "Adj", "Num", "Det"}
TENSES = {
    "Pres", "Past", "Narr", "Cond", "Prog1", "Prog2", "Aor", "Fut",
    "Imp", "Opt", "Desr", "Neces",
}  # fmt: skip
COPULA_MARKERS = {"Past", "Narr", "Cond", "Cop"}
# In Russian Turkology, the person after -dı, -sa, the imperative and the optative is
# a personal affix; after the other tenses and nouns, it is a predicative affix.
PERSONAL_AFFIX_AFTER = {"Past", "Cond", "Desr", "Imp", "Opt"}
STYLES = ("leipzig", "turkish", "russian")


class _Step(NamedTuple):
    kind: str
    """'suffix', 'pos' for a new part of speech, or 'copula' for a noun made a verb."""
    id_: str
    surface: str
    term: Term
    group: int


class ReadableFormatter(Formatter):
    """
    Writes an analysis in the terms of a grammar tradition, chosen by `style`:

    - `"leipzig"`: the Leipzig Glossing Rules, the word split into morphemes over
      their glosses: `kitap-lar-ım-dan` and `kitap-PL-1SG.POSS-ABL`, on two lines.
    - `"turkish"`: Turkish school grammar: `kitap (isim) + -lar çokluk eki + ...`.
    - `"russian"`: Russian Turkology: `kitap (сущ.) + -lar аффикс мн. ч. + ...`.

    Morphemes with no letters that the tradition leaves out, such as the third person
    singular, are not written.
    """

    def __init__(self, style: str = "leipzig"):
        if style not in STYLES:
            raise ValueError(f"Unknown style {style!r}, expected one of {STYLES}")
        self.style = style

    def format(self, analysis: SingleAnalysis) -> str:
        analysis = formal(analysis)
        steps = self._steps(analysis)
        if self.style == "leipzig":
            return self._format_leipzig(analysis, steps)
        return self._format_described(analysis, steps)

    @staticmethod
    def _steps(analysis: SingleAnalysis) -> list[_Step]:
        morphemes = analysis.morphemes
        steps = []
        pos = morphemes[0][0].id_
        group = 0
        noun_as_verb = False
        tense = None
        i = 1
        while i < len(morphemes):
            morpheme, surface = morphemes[i]
            id_ = morpheme.id_
            if morpheme.derivational:
                new_pos = pos
                if i + 1 < len(morphemes) and morphemes[i + 1][0].pos is not None:
                    new_pos = morphemes[i + 1][0].id_
                    i += 1
                group += 1
                if id_ == "Zero" and new_pos == "Verb" and pos != "Verb":
                    steps.append(_Step("copula", id_, "", COPULA, group))
                    noun_as_verb = True
                else:
                    if id_ != "Zero":
                        steps.append(_Step("suffix", id_, surface, TERMS[id_], group))
                    if new_pos != pos:
                        steps.append(_Step("pos", new_pos, "", TERMS[new_pos], group))
                    noun_as_verb = False
                pos = new_pos
                tense = None
            elif not surface and (id_ in AGREEMENT or id_ == "Pres"):
                pass
            else:
                term = TERMS[id_]
                if id_ in AGREEMENT:
                    if pos in NOMINAL_POS:
                        term = NUMBER_TERMS
                    elif tense in PERSONAL_AFFIX_AFTER:
                        russian = term.russian.replace(
                            "аффикс сказуемости", "личный аффикс"
                        )
                        term = term._replace(russian=russian)
                elif id_ in COPULA_AFTER_TENSE:
                    if tense is not None:
                        term = COPULA_AFTER_TENSE[id_]
                    elif noun_as_verb:
                        term = COPULA_AFTER_NOUN[id_]
                steps.append(_Step("suffix", id_, surface, term, group))
            if id_ in TENSES:
                tense = id_
            i += 1
        return steps

    @staticmethod
    def _format_leipzig(analysis: SingleAnalysis, steps: list[_Step]) -> str:
        item = analysis.dict_item
        if item.primary_pos == PrimaryPos.Question:
            gloss = TERMS["Ques"].leipzig
        elif item.primary_pos == PrimaryPos.Verb:
            gloss = item.root
        else:
            gloss = item.lemma
        segments = [analysis.morphemes[0][1]]
        glosses = [gloss]
        for step in steps:
            if step.kind != "suffix":
                continue
            if step.surface:
                segments.append(step.surface)
                glosses.append(step.term.leipzig)
            else:
                # A morpheme with no letters joins the gloss before it: "gel.IMP".
                glosses[-1] += f".{step.term.leipzig}"
        return f"{'-'.join(segments)}\n{'-'.join(glosses)}"

    def _format_described(self, analysis: SingleAnalysis, steps: list[_Step]) -> str:
        item = analysis.dict_item
        stem = analysis.morphemes[0][1]
        pos_term = TERMS[analysis.morphemes[0][0].id_]
        if item.secondary_pos == SecondaryPos.ProperNoun:
            pos_term = PROPER_NOUN
        pos = getattr(pos_term, self.style)
        head = (
            f"{stem} ({pos})" if item.lemma == stem else f"{stem} ({item.lemma}, {pos})"
        )
        overt_copula = {
            step.group for step in steps if step.id_ in COPULA_MARKERS and step.surface
        }
        parts = [head]
        for step in steps:
            term = getattr(step.term, self.style)
            if step.kind == "pos":
                parts[-1] += f" → {term}"
            elif step.kind == "copula":
                # Turkish grammar names the copula, ek-fiil, unless one of its suffixes
                # does; Russian names only the predicative affix.
                if self.style == "turkish" and step.group not in overt_copula:
                    parts.append(term)
            elif step.surface:
                parts.append(f"-{step.surface} {term}")
            else:
                parts.append(term.removesuffix(" eki"))
        return " + ".join(parts)


# Derivations that make a new word with its own lemma, such as "-lik" in "güzellik".
# Other derivations, such as participles, make another form of the same word.
LEXICAL_DERIVATIONS = {
    "Dim", "Ness", "With", "Without", "Related", "JustLike", "Agt", "Become",
    "Acquire", "Ly",
}  # fmt: skip
PARTICIPLES = {"PresPart", "PastPart", "NarrPart", "FutPart", "AorPart", "FeelLike"}
VERBAL_NOUNS = {"Inf1", "Inf2", "Inf3", "ActOf", "NotState"}
CONVERBS = {
    "ByDoingSo", "While", "When", "SinceDoingSo", "AsLongAs", "AfterDoingSo",
    "Adamantly", "AsIf", "WithoutHavingDoneSo", "WithoutBeingAbleToHaveDoneSo",
}  # fmt: skip
SUBORDINATING_CONJUNCTIONS = {
    "ki", "eğer", "çünkü", "şayet", "madem", "mademki", "diye", "halbuki", "oysaki",
}  # fmt: skip
ABBREVIATIONS = (SecondaryPos.Abbreviation, SecondaryPos.RegularAbbreviation)
CONLLU_DIALECTS = ("boun", "imst")


def _groups(analysis: SingleAnalysis) -> list[tuple[tuple[Morpheme, str], ...]]:
    boundaries = [*analysis.group_boundaries, len(analysis.morphemes)]
    return [
        analysis.morphemes[start:end] for start, end in itertools.pairwise(boundaries)
    ]


def _group_pos(group: tuple[tuple[Morpheme, str], ...]) -> "PrimaryPos | None":
    """The part of speech of an inflectional group, or `None` if no morpheme in it
    has one."""
    return next((m.pos for m, _ in group if m.pos is not None), None)


def _surface(morphemes: tuple[tuple[Morpheme, str], ...]) -> str:
    return "".join(surface for _, surface in morphemes)


def _root_lemma(analysis: SingleAnalysis) -> str:
    """The lemma that the CoNLL-U and Apertium formats write: a verb without its
    infinitive suffix, and a number written in digits as the word has it, such as
    `1990` in "1990'da"."""
    item = analysis.dict_item
    if item.primary_pos == PrimaryPos.Verb:
        return item.root
    if item.secondary_pos in (SecondaryPos.ProperNoun, *ABBREVIATIONS):
        return item.lemma
    if item.primary_pos == PrimaryPos.Numeral and any(
        c.isdigit() for c in analysis.stem
    ):
        return analysis.stem
    return item.normalized_lemma


def _derived_lemma(stem: str, derivation: str) -> str:
    """The lemma that a lexical derivation makes. Only "-lik" and "-cik" end in "k"
    when the word has "ğ" there: "çocukluğu" is "çocukluk"."""
    if derivation in ("Ness", "Dim") and stem.endswith("ğ"):
        return stem[:-1] + "k"
    return stem


def _number_and_person(id_: str) -> "tuple[str, str] | None":
    """The number and person of an agreement or possessive morpheme, such as
    `("Sing", "1")` for `A1sg` or `P1sg`."""
    if id_ in UDFormatter.possessives:
        id_ = "A" + id_[1:]
    return UDFormatter.agreement_values.get(id_)


class ConlluFormatter(Formatter):
    """Writes the LEMMA, UPOS, XPOS and FEATS columns of the
    [CoNLL-U](https://universaldependencies.org/format.html) format, separated by tabs.

    For example, for "gidiyor":
    `git\\tVERB\\t_\\tAspect=Prog|Number=Sing|Person=3|Polarity=Pos|Tense=Pres`.

    The features follow the annotation of a Turkish UD treebank, chosen with
    `dialect`, so that they can be compared with the treebank's. `UDFormatter`
    writes features that follow no treebank.

    Args:
        dialect: `"boun"` for UD Turkish BOUN and the UD Turkic harmonization, or
            `"imst"` for UD Turkish IMST, which has `Mood=Ind` on every verb
            without another mood, participles and verbal nouns included, `ADJ` for
            `var` and `yok`, and `Aspect=Perf|Tense=Pres` on verbal nouns and
            converbs.
    """

    def __init__(self, dialect: str = "boun"):
        if dialect not in CONLLU_DIALECTS:
            raise ValueError(
                f"Unknown dialect {dialect!r}, expected one of {CONLLU_DIALECTS}"
            )
        self.dialect = dialect

    def format(self, analysis: SingleAnalysis) -> str:
        return "\t".join(_conllu_token(formal(analysis), self.dialect == "imst"))


def _conllu_features(feats: dict[str, str]) -> str:
    """The features in CoNLL-U order: alphabetical, ignoring case, with
    `Number[psor]` right after `Number`."""

    def key(name: str) -> tuple[str, str]:
        return name.replace("[", "").replace("]", "").lower(), name.lower()

    return "|".join(f"{name}={feats[name]}" for name in sorted(feats, key=key)) or "_"


def _inflectional_features(
    ids: list[str], imst: bool
) -> tuple[dict[str, str], list[str], set[str]]:
    """The UD features of the morphemes, without `Voice` and `Mood`, then the voices
    and the moods. A word can have more than one of each: `Voice=CauPass`."""
    feats: dict[str, str] = {}
    voices: list[str] = []
    moods: set[str] = set()
    seen_past = seen_narr = False
    future_aspect = "Perf" if imst else "Imp"

    def clear_agreement():
        feats.pop("Number", None)
        feats.pop("Person", None)

    for id_ in ids:
        if id_ in LEXICAL_DERIVATIONS or id_ == "Rel":
            for name in ("Case", "Number", "Person", "Number[psor]", "Person[psor]"):
                feats.pop(name, None)
            voices.clear()
            moods.clear()
        elif id_ in UDFormatter.agreement_values:
            feats["Number"], feats["Person"] = UDFormatter.agreement_values[id_]
        elif id_ in UDFormatter.possessives:
            feats["Number[psor]"], feats["Person[psor]"] = _number_and_person(id_)
        elif id_ in cases:
            feats["Case"] = id_
        elif id_ in ("Caus", "Pass", "Reflex", "Recip"):
            voices.append(
                {"Caus": "Cau", "Reflex": "Rfl", "Recip": "Rcp"}.get(id_, id_)
            )
        elif id_ == "Neg":
            feats["Polarity"] = "Neg"
        elif id_ == "Able":
            moods.add("Pot")
        elif id_ == "Unable":
            moods.add("Pot")
            feats["Polarity"] = "Neg"
        elif id_ == "Hastily":
            feats["Aspect"] = "Rapid"
        elif id_ in ("Stay", "EverSince", "Repeat"):
            feats["Aspect"] = "Dur"
        elif id_ == "Almost":
            feats["Aspect"] = "Prosp"
        elif id_ == "Past":
            feats.setdefault("Aspect", "Perf")
            if seen_narr:
                feats["Tense"] = "Pqp"
                feats.pop("Evident", None)
            else:
                if not imst:
                    feats["Evident"] = "Fh"
                feats["Tense"] = "Past"
            seen_past = True
        elif id_ == "Narr":
            if seen_past:
                feats["Tense"] = "Pqp"
                feats.setdefault("Aspect", "Perf")
            else:
                if imst:
                    feats.setdefault("Aspect", "Perf")
                feats["Evident"] = "Nfh"
                feats["Tense"] = "Past"
            seen_narr = True
        elif id_ in ("Prog1", "Prog2"):
            feats["Aspect"], feats["Tense"] = "Prog", "Pres"
        elif id_ == "Aor":
            feats["Aspect"], feats["Tense"] = "Hab", "Pres"
        elif id_ == "Fut":
            feats["Aspect"], feats["Tense"] = future_aspect, "Fut"
        elif id_ == "Pres":
            feats.setdefault("Tense", "Pres")
        elif id_ == "Imp":
            moods.add("Imp")
            if imst:
                feats.setdefault("Aspect", "Perf")
                feats.setdefault("Tense", "Pres")
        elif id_ in ("Opt", "Desr", "Cond", "Cop"):
            moods.add({"Desr": "Des", "Cond": "Cnd", "Cop": "Gen"}.get(id_, id_))
        elif id_ == "Neces":
            moods.add("Nec")
            feats.setdefault("Tense", "Pres")
        elif id_ == "PresPart":
            feats["VerbForm"] = "Part"
            if imst:
                feats.setdefault("Aspect", "Perf")
            feats["Tense"] = "Pres"
            clear_agreement()
        elif id_ in ("PastPart", "NarrPart"):
            feats["VerbForm"], feats["Aspect"], feats["Tense"] = "Part", "Perf", "Past"
            if id_ == "NarrPart":
                feats["Evident"] = "Nfh"
            clear_agreement()
        elif id_ == "FutPart":
            feats["VerbForm"], feats["Aspect"] = "Part", future_aspect
            feats["Tense"] = "Fut"
            clear_agreement()
        elif id_ == "AorPart":
            feats["VerbForm"], feats["Aspect"], feats["Tense"] = "Part", "Hab", "Pres"
        elif id_ == "FeelLike":
            feats["VerbForm"] = "Part"
            moods.add("Des")
        elif id_ in VERBAL_NOUNS:
            feats["VerbForm"] = "Vnoun"
            if id_ == "NotState":
                feats["Polarity"] = "Neg"
            if imst:
                feats.setdefault("Aspect", "Perf")
                feats.setdefault("Tense", "Pres")
            clear_agreement()
        elif id_ in CONVERBS:
            feats["VerbForm"] = "Conv"
            if imst:
                feats.setdefault("Aspect", "Perf")
                feats.setdefault("Tense", "Pres")
            elif id_ == "ByDoingSo":
                feats.setdefault("Aspect", "Imp")
            elif id_ == "When":
                feats.setdefault("Aspect", "Perf")
            if id_ == "WithoutHavingDoneSo":
                feats["Polarity"] = "Neg"
            elif id_ == "WithoutBeingAbleToHaveDoneSo":
                moods.add("Pot")
                feats["Polarity"] = "Neg"
            # A verb before "-ken" keeps its subject's person: "otururlarken".
            if id_ != "While":
                clear_agreement()
    return feats, voices, moods


def _conllu_token(analysis: SingleAnalysis, imst: bool) -> tuple[str, str, str, str]:
    """The lemma, UPOS, XPOS and features of an analysis."""
    item = analysis.dict_item
    ids = [m.id_ for m, _ in analysis.morphemes]
    surface = analysis.stem + analysis.suffix
    groups = _groups(analysis)

    if item.primary_pos == PrimaryPos.Punctuation:
        xpos = "Punc" if imst else PUNCTUATION_XPOS.get(surface, "Punc")
        return surface, "PUNCT", xpos, "_"

    if item.primary_pos == PrimaryPos.Question:
        feats, _, moods = _inflectional_features(ids, imst)
        feats.setdefault("Number", "Sing")
        feats.setdefault("Person", "3")
        feats.setdefault("Tense", "Pres")
        if feats["Tense"] == "Pres":
            feats.setdefault("Aspect", "Perf" if imst else "Imp")
        if moods or imst:
            feats["Mood"] = "".join(sorted(moods)) or "Ind"
        return "mi", "AUX", "Ques", _conllu_features(feats)

    # The copula and "değil" are auxiliaries, in the third person singular present
    # unless their morphemes say otherwise.
    negative = item.primary_pos == PrimaryPos.Verb and item.root == "değil"
    if item.lemma == "imek" or negative:
        feats, _, moods = _inflectional_features(ids, imst)
        if moods or (imst and "VerbForm" not in feats):
            feats["Mood"] = "".join(sorted(moods)) or "Ind"
        if "VerbForm" not in feats:
            feats.setdefault("Number", "Sing")
            feats.setdefault("Person", "3")
            feats.setdefault("Tense", "Pres")
            if negative and imst and feats["Tense"] == "Pres":
                feats.setdefault("Aspect", "Perf")
        feats["Polarity"] = "Neg" if negative else "Pos"
        xpos = "Neg" if negative and imst else "Overt"
        return "değil" if negative else "i", "AUX", xpos, _conllu_features(feats)

    # BOUN tags the existentials "var" and "yok" as nouns with `XPOS=Exist`, and IMST
    # as adjectives.
    if (
        item.primary_pos in (PrimaryPos.Adjective, PrimaryPos.Noun)
        and item.root in ("var", "yok")
        and len(groups) == 1
    ):
        if imst:
            return item.root, "ADJ", "Adj", "_"
        feats, _, _ = _inflectional_features(ids, imst)
        feats.setdefault("Number", "Sing")
        feats.setdefault("Person", "3")
        feats["Polarity"] = "Neg" if item.root == "yok" else "Pos"
        return item.root, "NOUN", "Exist", _conllu_features(feats)

    lemma = _root_lemma(analysis)
    derived = False
    pos = item.primary_pos
    stem = _surface(groups[0])
    participle = verbal_noun = infinitive = converb = False
    adjective_as_noun = number_as_noun = participle_as_noun = False
    for group in groups[1:]:
        derivation, derivation_surface = group[0]
        id_ = derivation.id_
        group_pos = _group_pos(group)
        if id_ in LEXICAL_DERIVATIONS:
            if derivation_surface:
                lemma = _derived_lemma(stem + derivation_surface, id_)
            else:
                lemma = stem
            derived = True
            if group_pos is not None:
                pos = group_pos
            participle = verbal_noun = infinitive = converb = False
            adjective_as_noun = number_as_noun = participle_as_noun = False
        elif id_ in PARTICIPLES:
            participle = True
            participle_as_noun = group_pos == PrimaryPos.Noun
        elif id_ in VERBAL_NOUNS:
            verbal_noun = True
            infinitive = infinitive or id_ == "Inf1"
        elif id_ in CONVERBS:
            converb = True
        elif group_pos is not None and id_ != "Zero":
            pos = group_pos
        elif id_ == "Zero" and group_pos == PrimaryPos.Noun and not verbal_noun:
            # A number with suffixes, as in "1990'da", stays a number. IMST keeps an
            # adjective used as a noun an adjective.
            if participle:
                participle_as_noun = True
            elif pos == PrimaryPos.Numeral:
                number_as_noun = True
            elif pos == PrimaryPos.Adjective and imst:
                adjective_as_noun = True
            else:
                pos = PrimaryPos.Noun
        stem += _surface(group)
    # A participle, verbal noun or converb anywhere in the word makes it a verb, even
    # one before a lexical derivation.
    participle = participle or any(id_ in PARTICIPLES for id_ in ids)
    verbal_noun = verbal_noun or any(id_ in VERBAL_NOUNS for id_ in ids)
    infinitive = infinitive or "Inf1" in ids
    converb = converb or any(id_ in CONVERBS for id_ in ids)

    upos = _upos(
        item, pos, participle or verbal_noun or converb, surface, derived, imst
    )
    xpos = _xpos(
        item, upos, participle, verbal_noun, converb, adjective_as_noun,
        number_as_noun, imst,
    )  # fmt: skip
    root_feats = {} if derived else _root_features(item, upos, imst)
    feats, voices, moods = _inflectional_features(ids, imst)
    feats = {**root_feats, **feats}
    if voices:
        feats["Voice"] = "".join(voices)
    if moods or (imst and upos == "VERB"):
        feats["Mood"] = "".join(sorted(moods)) or "Ind"

    if upos in ("NOUN", "PROPN", "PRON") or adjective_as_noun or number_as_noun:
        feats.setdefault("Case", "Nom")
        feats.setdefault("Number", "Sing")
        feats.setdefault("Person", "3")
    elif upos == "VERB":
        feats.setdefault("Polarity", "Pos")
        plural = feats.get("Number") == "Plur"
        # Whether the verb has a person, or `None` to keep what its morphemes give.
        if verbal_noun:
            feats.setdefault("Case", "Nom")
            has_person = plural if imst else not infinitive
        elif participle:
            # In IMST, only a case or a plural shows that a participle is a noun.
            if "Case" in feats or plural or (participle_as_noun and not imst):
                feats.setdefault("Case", "Nom")
                has_person = plural or not imst
            else:
                has_person = False
        else:
            has_person = None if converb else True
        if has_person:
            feats.setdefault("Number", "Sing")
            feats.setdefault("Person", "3")
        elif has_person is False:
            feats.pop("Number", None)
            feats.pop("Person", None)
    return lemma, upos, xpos, _conllu_features(feats)


UPOS = {
    PrimaryPos.Noun: "NOUN",
    PrimaryPos.Verb: "VERB",
    PrimaryPos.Adjective: "ADJ",
    PrimaryPos.Adverb: "ADV",
    PrimaryPos.Duplicator: "ADV",
    PrimaryPos.Pronoun: "PRON",
    PrimaryPos.Determiner: "DET",
    PrimaryPos.Numeral: "NUM",
    PrimaryPos.PostPositive: "ADP",
    PrimaryPos.Interjection: "INTJ",
    PrimaryPos.Question: "AUX",
    PrimaryPos.Punctuation: "PUNCT",
}
# The XPOS of punctuation in UD Turkish BOUN. The other marks are `Punc`.
PUNCTUATION_XPOS = {
    ".": "Stop",
    ",": "Comma",
    "...": "TDots",
    "?": "Ques",
    "!": "Excl",
}


def _upos(item, pos, verbal: bool, surface: str, derived: bool, imst: bool) -> str:
    if verbal:
        return "VERB"
    if (
        not derived
        and item.primary_pos == PrimaryPos.Noun
        and (
            item.secondary_pos == SecondaryPos.ProperNoun
            or (
                item.secondary_pos == SecondaryPos.Abbreviation and surface[0].isupper()
            )
        )
    ):
        return "PROPN"
    if pos == PrimaryPos.Conjunction:
        if not imst:
            word = tr.lower(surface)
            if word in ("da", "de"):
                return "PART"
            if word in SUBORDINATING_CONJUNCTIONS:
                return "SCONJ"
        return "CCONJ"
    return UPOS.get(pos, "X")


def _xpos(
    item, upos, participle, verbal_noun, converb, adjective_as_noun,
    number_as_noun, imst,
) -> str:  # fmt: skip
    if upos == "PART" and item.primary_pos == PrimaryPos.Conjunction:
        return "Emph"
    if upos == "NUM":
        return "NNum" if number_as_noun else "ANum"
    if upos == "ADJ" and adjective_as_noun:
        return "NAdj"
    if upos == "VERB":
        if imst:
            return "Verb"
        if participle:
            return "Ptcp"
        if verbal_noun:
            return "Vnoun"
        return "Conv" if converb else "_"
    if item.secondary_pos not in (SecondaryPos.NONE, SecondaryPos.UnknownSec):
        if item.primary_pos in (PrimaryPos.PostPositive, PrimaryPos.Pronoun):
            return "Recip" if item.root == "birbiri" else item.secondary_pos.value
        if item.secondary_pos == SecondaryPos.ProperNoun and imst:
            return "Prop"
    if imst:
        return {
            "NOUN": "Noun",
            "ADJ": "Adj",
            "ADV": "Adverb",
            "DET": "Det",
            "CCONJ": "Conj",
            "SCONJ": "Conj",
        }.get(upos, "_")
    if upos == "DET":
        return "Indef" if item.root == "bir" else "Det"
    return {"ADJ": "Adj", "CCONJ": "Conj"}.get(upos, "_")


def _root_features(item, upos: str, imst: bool) -> dict[str, str]:
    """The features that the dictionary item gives a word that isn't derived."""
    feats = {}
    if item.secondary_pos in ABBREVIATIONS:
        feats["Abbr"] = "Yes"
    if item.primary_pos == PrimaryPos.Duplicator:
        feats["Echo"] = "Rdp"
    if upos == "NUM":
        feats["NumType"] = {
            SecondaryPos.Ordinal: "Ord",
            SecondaryPos.Distribution: "Dist",
        }.get(item.secondary_pos, "Card")
    elif upos == "DET":
        if item.root in ("bu", "şu", "o", "her", "tüm", "bütün"):
            feats["PronType"] = "Dem"
        elif item.root == "hiçbir":
            feats["PronType"] = "Neg"
        elif item.root in ("hangi", "kaç"):
            feats["PronType"] = "Int"
        else:
            feats["PronType"] = "Ind"
    elif upos == "PRON":
        if item.root == "birbiri":
            feats["PronType"] = "Rcp"
        elif item.root in ("hiçbiri", "kimse"):
            feats["PronType"] = "Neg"
        elif item.root in ("bura", "şura", "ora"):
            feats["PronType"] = "Loc"
        elif item.secondary_pos == SecondaryPos.ReflexivePron:
            feats["PronType"] = "Prs"
            if imst:
                feats["Reflex"] = "Yes"
        else:
            pron_type = {
                SecondaryPos.PersonalPron: "Prs",
                SecondaryPos.DemonstrativePron: "Dem",
                SecondaryPos.QuestionPron: "Int",
                SecondaryPos.QuantitivePron: "Ind",
            }.get(item.secondary_pos)
            if pron_type is not None:
                feats["PronType"] = pron_type
    return feats


APERTIUM_DERIVATIONS = {
    "Ness": "<abstr><n>",
    "With": "<with><adj>",
    "Without": "<without><adj>",
    "Dim": "<dim><n>",
    "Related": "<rel><adj>",
    "JustLike": "<sim><adj>",
    "Ly": "<advl>",
    "Become": "<der_become><v>",
    "Acquire": "<der_acquire><v>",
    "Caus": "<caus>",
    "Pass": "<pass>",
    "Reflex": "<ref>",
    "Recip": "<coop>",
    "Able": "<abil>",
    "Hastily": "<iver>",
    "Almost": "<eyaz>",
    "Inf1": "<inf>",
    "Inf2": "<ger>",
    "ActOf": "<ger>",
    "Inf3": "<ger_abst>",
    "NotState": "<neg><ger_abst>",
    "AorPart": "<gpr_aor>",
    "FeelLike": "<gpr_pot>",
    "AfterDoingSo": "<gna_perf>",
    "ByDoingSo": "<gna_impf>",
    "When": "<gna_when>",
    "While": "<gna_ken>",
    "AsLongAs": "<gna_cond>",
    "WithoutHavingDoneSo": "<gna_neg>",
    "WithoutBeingAbleToHaveDoneSo": "<abil><gna_neg>",
}
# The derivations whose tag depends on the part of speech they make: the tag for a
# noun, then for anything else.
APERTIUM_DERIVATIONS_BY_POS = {
    "PresPart": ("<gpr_rsub><subst>", "<gpr_rsub>"),
    "PastPart": ("<ger_past>", "<gpr_past>"),
    "NarrPart": ("<ger_past>", "<gpr_past>"),
    "FutPart": ("<ger_fut>", "<gpr_fut>"),
}
APERTIUM_PUNCTUATION = {
    **dict.fromkeys([".", "!", "?", "...", ":", ";"], "<sent>"),
    ",": "<cm>",
    **dict.fromkeys(["-", "–", "—"], "<guio>"),
    **dict.fromkeys(["(", "[", "{"], "<lpar>"),
    **dict.fromkeys([")", "]", "}"], "<rpar>"),
    **dict.fromkeys(['"', "'", "«", "»"], "<quot>"),
}
APERTIUM_TENSES = {
    "Past": "<ifi>",
    "Prog1": "<prog>",
    "Prog2": "<prog>",
    "Aor": "<aor>",
    "Fut": "<fut>",
    "Neces": "<nec>",
    "Opt": "<opt>",
    "Cond": "<cond>",
    # The desiderative "-sa" of "gelse" is the conditional suffix, which Apertium
    # tags `<cond>`.
    "Desr": "<cond>",
    "Imp": "<imp>",
}


class ApertiumFormatter(Formatter):
    """Writes an analysis with the tags of Apertium's Turkic analyzers, such as
    apertium-tur and apertium-kaz.

    For example, `kitap<n><pl><px1pl><abl>` for "kitaplarımızdan" and
    `git<v><prog><p3><sg>` for "gidiyor". Verbs are `<v>`, without apertium-tur's
    `<tv>` or `<iv>`, since the dictionaries don't say whether a verb is transitive.
    """

    def format(self, analysis: SingleAnalysis) -> str:
        analysis = formal(analysis)
        item = analysis.dict_item
        if item.primary_pos == PrimaryPos.Punctuation:
            surface = analysis.stem + analysis.suffix
            return surface + APERTIUM_PUNCTUATION.get(surface, "<sym>")
        if item.primary_pos == PrimaryPos.Question:
            if not analysis.suffix:
                return "mi<qst>"
            ids = [m.id_ for m, _ in analysis.morphemes[1:]]
            return "mi<qst><cop>" + _apertium_verb(ids, copula=True)

        lemma = "i" if item.lemma == "imek" else _root_lemma(analysis)
        parts = [lemma, _apertium_root(item)]
        for g, group in enumerate(_groups(analysis)):
            pos = item.primary_pos
            start = 1
            copula = False
            if g > 0:
                derivation = group[0][0].id_
                target = group[1][0].pos if len(group) > 1 else None
                if target is not None:
                    start = 2
                    pos = target
                copula = derivation == "Zero" and pos == PrimaryPos.Verb
                parts.append(_apertium_derivation(derivation, target))
            ids = [m.id_ for m, _ in group[start:]]
            if pos == PrimaryPos.Verb:
                parts.append(_apertium_verb(ids, copula))
            else:
                parts.append(_apertium_nominal(ids, pos == PrimaryPos.Pronoun))
        return "".join(parts)


def _apertium_root(item) -> str:
    if item.lemma == "imek":
        return "<cop>"
    pos = item.primary_pos
    secondary = item.secondary_pos
    if pos == PrimaryPos.Verb:
        return "<vaux><neg>" if item.root == "değil" else "<v>"
    if pos == PrimaryPos.Noun:
        if secondary == SecondaryPos.ProperNoun:
            return "<np><al>"
        return "<n><abbr>" if secondary in ABBREVIATIONS else "<n>"
    if pos == PrimaryPos.Pronoun:
        if item.root == "birbiri":
            return "<prn><recip>"
        return "<prn>" + {
            SecondaryPos.PersonalPron: "<pers>",
            SecondaryPos.DemonstrativePron: "<dem>",
            SecondaryPos.QuestionPron: "<itg>",
            SecondaryPos.ReflexivePron: "<ref>",
            SecondaryPos.QuantitivePron: "<qnt>",
        }.get(secondary, "")
    if pos == PrimaryPos.Determiner:
        return "<det><dem>" if item.root in ("bu", "şu", "o") else "<det><ind>"
    if pos == PrimaryPos.Numeral:
        return {
            SecondaryPos.Ordinal: "<num><ord>",
            SecondaryPos.Distribution: "<num><dist>",
            SecondaryPos.Percentage: "<num><percent>",
        }.get(secondary, "<num>")
    if pos == PrimaryPos.Conjunction:
        subordinating = tr.lower(item.lemma) in SUBORDINATING_CONJUNCTIONS
        return "<cnjsub>" if subordinating else "<cnjcoo>"
    return {
        PrimaryPos.Adjective: "<adj>",
        PrimaryPos.Adverb: "<adv>",
        PrimaryPos.Duplicator: "<adv>",
        PrimaryPos.PostPositive: "<post>",
        PrimaryPos.Interjection: "<ij>",
    }.get(pos, "")


def _apertium_derivation(id_: str, target: "PrimaryPos | None") -> str:
    if id_ == "Zero":
        return {PrimaryPos.Noun: "<subst>", PrimaryPos.Verb: "<cop>"}.get(target, "")
    if id_ == "Agt":
        return "<agt><adj>" if target == PrimaryPos.Adjective else "<agt><n>"
    if id_ == "Rel":
        return "<rel><prn>" if target == PrimaryPos.Pronoun else "<rel><adj>"
    if id_ in APERTIUM_DERIVATIONS_BY_POS:
        noun, other = APERTIUM_DERIVATIONS_BY_POS[id_]
        return noun if target == PrimaryPos.Noun else other
    return APERTIUM_DERIVATIONS.get(id_, f"<{id_.lower()}>")


def _apertium_person(id_: str) -> str:
    number, person = UDFormatter.agreement_values[id_]
    return f"<p{person}><{'sg' if number == 'Sing' else 'pl'}>"


def _apertium_nominal(ids: list[str], pronoun: bool) -> str:
    tags = []
    has_case = has_agreement = False
    for id_ in ids:
        if id_ in UDFormatter.agreement_values:
            has_agreement = True
            # A noun's third person is left out, and its plural is just `<pl>`.
            if pronoun or id_[1] != "3":
                tags.append(_apertium_person(id_))
            elif id_ == "A3pl":
                tags.append("<pl>")
        elif id_ in UDFormatter.possessives:
            tags.append("<px3sp>" if id_ == "P3sg" else f"<px{id_[1:]}>")
        elif id_ in cases:
            has_case = True
            tags.append("<sim>" if id_ == "Equ" else f"<{id_.lower()}>")
    if has_agreement and not has_case:
        tags.append("<nom>")
    return "".join(tags)


def _apertium_verb(ids: list[str], copula: bool) -> str:
    tags = []
    has_tense = False
    for id_ in ids:
        if id_ == "Neg":
            if not copula:
                tags.append("<neg>")
        elif id_ == "Unable":
            tags.append("<abil><neg>")
        elif id_ == "Narr":
            # "-miş" after a tense, or after a noun, is the evidential copula.
            tags.append("<evid>" if has_tense or copula else "<past>")
            has_tense = True
        elif id_ in APERTIUM_TENSES:
            tags.append(APERTIUM_TENSES[id_])
            has_tense = True
        elif id_ == "Cop":
            tags.append("<gm>")
        elif id_ in UDFormatter.agreement_values:
            tags.append(_apertium_person(id_))
    return "".join(tags)


class UniMorphFormatter(Formatter):
    """Writes an analysis in the [UniMorph](https://unimorph.github.io) schema, as
    the Turkish tables of UniMorph do: the lemma, the word and its features,
    separated by tabs.

    For example, `kitap\\tkitaplarımızdan\\tN;ABL;PL;PSS1P` for "kitaplarımızdan" and
    `gitmek\\tgidiyor\\tV;IND;PRS;PROG;3;SG;POS;DECL` for "gidiyor".

    Args:
        add_lemma_and_surface: Whether to write the lemma and the word before the
            features. Without them, the format is `N;ABL;PL;PSS1P`.
    """

    def __init__(self, add_lemma_and_surface=True):
        self.add_lemma_and_surface = add_lemma_and_surface

    def format(self, analysis: SingleAnalysis) -> str:
        analysis = formal(analysis)
        features = _unimorph_features(analysis)
        if not self.add_lemma_and_surface:
            return features
        surface = analysis.stem + analysis.suffix
        return f"{_unimorph_lemma(analysis)}\t{surface}\t{features}"


def _last_lexical_derivation(
    analysis: SingleAnalysis,
) -> "tuple[int, PrimaryPos, str | None]":
    """The group where the last lexical derivation of the word starts, the part of
    speech it makes, and the lemma it makes; or the first group, the root's part of
    speech and `None` if the word has no lexical derivation."""
    groups = _groups(analysis)
    stem = _surface(groups[0])
    last, pos, lemma = 0, analysis.dict_item.primary_pos, None
    for g, group in enumerate(groups[1:], 1):
        derivation, surface = group[0]
        if derivation.id_ in LEXICAL_DERIVATIONS:
            last = g
            lemma = _derived_lemma(stem + surface, derivation.id_)
            pos = _group_pos(group) or pos
        stem += _surface(group)
    return last, pos, lemma


def _unimorph_lemma(analysis: SingleAnalysis) -> str:
    """The dictionary item's lemma, or the lemma that the last lexical derivation
    makes, with the infinitive suffix if it makes a verb."""
    _, pos, lemma = _last_lexical_derivation(analysis)
    if lemma is None:
        return analysis.dict_item.lemma
    if pos != PrimaryPos.Verb:
        return lemma
    last_vowel = tr.get_last_vowel(lemma)
    back = last_vowel is None or last_vowel in tr.vowels_back_set
    return lemma + ("mak" if back else "mek")


UNIMORPH_POS = {
    PrimaryPos.Adjective: "ADJ",
    PrimaryPos.Adverb: "ADV",
    PrimaryPos.Duplicator: "ADV",
    PrimaryPos.Numeral: "NUM",
    PrimaryPos.Determiner: "DET",
    PrimaryPos.PostPositive: "ADP",
    PrimaryPos.Conjunction: "CONJ",
    PrimaryPos.Interjection: "INTJ",
    PrimaryPos.Question: "PART;INTR",
    PrimaryPos.Punctuation: "PUNCT",
}


def _unimorph_features(analysis: SingleAnalysis) -> str:
    item = analysis.dict_item
    if item.primary_pos == PrimaryPos.Punctuation:
        return "PUNCT"
    groups = _groups(analysis)
    # The features are those of the word that the last lexical derivation makes.
    last_lexical, pos, _ = _last_lexical_derivation(analysis)
    ids: list[str] = []
    # The morphemes of a noun or adjective made a verb, as in "evdeyim".
    copula: list[str] | None = None
    for g in range(last_lexical, len(groups)):
        group = groups[g]
        group_ids = [m.id_ for m, _ in group]
        start = 2 if g > 0 and len(group) > 1 and group[1][0].pos is not None else 1
        derived = g > last_lexical
        if derived and group_ids[0] == "Zero" and _group_pos(group) == PrimaryPos.Verb:
            copula = group_ids[start:]
            continue
        if derived and group_ids[0] not in LEXICAL_DERIVATIONS:
            ids.append(group_ids[0])
        ids += group_ids[start:]

    if pos == PrimaryPos.Verb:
        nominal = analysis.pos in (PrimaryPos.Noun, PrimaryPos.Pronoun)
        return _unimorph_verb(item, ids + (copula or []), nominal)
    if pos in (PrimaryPos.Noun, PrimaryPos.Pronoun):
        return _unimorph_nominal(
            "PRO" if pos == PrimaryPos.Pronoun else "N", ids, copula
        )
    if pos == PrimaryPos.Adjective and copula is not None:
        tense, person, number = "PRS", "3", "SG"
        for id_ in copula:
            if id_ in UDFormatter.agreement_values:
                person, number = _unimorph_person(id_)
            elif id_ in ("Past", "Narr"):
                tense = UNIMORPH_COPULA_TENSES[id_]
        return f"ADJ;LGSPEC1;{tense};{person};{number};POS;DECL"
    return UNIMORPH_POS.get(pos, "X")


# UniMorph leaves the `LGSPEC` tags to each language. An adjective used as a
# predicate is `LGSPEC1`, and the "-miş" of a noun or adjective used as a
# predicate, as in "güzelmiş", is `LGSPEC2`.
UNIMORPH_COPULA_TENSES = {"Past": "PST", "Narr": "LGSPEC2", "Cond": "COND"}


def _unimorph_person(id_: str) -> tuple[str, str]:
    """The person and number of an agreement or possessive morpheme, such as
    `("1", "SG")` for `A1sg`."""
    number, person = _number_and_person(id_)
    return person, "SG" if number == "Sing" else "PL"


def _unimorph_possessive(id_: str) -> str:
    person, number = _unimorph_person(id_)
    return f"PSS{person}{number[0]}"


def _unimorph_nominal(pos: str, ids: list[str], copula: "list[str] | None") -> str:
    case, number, possessive = "NOM", "SG", None
    for id_ in ids:
        if id_ in ("A1pl", "A2pl", "A3pl"):
            number = "PL"
        elif id_ in UDFormatter.possessives:
            possessive = _unimorph_possessive(id_)
        elif id_ in cases and id_ != "Nom":
            case = "EQTV" if id_ == "Equ" else id_.upper()
    if copula is not None:
        # The subject is the noun's third person unless the copula has another.
        argument = f"ARGNO3{number[0]}"
        tense = "PRS"
        for id_ in copula:
            if id_ in UDFormatter.agreement_values and id_ != "A3sg":
                person, subject_number = _unimorph_person(id_)
                argument = f"ARGNO{person}{subject_number[0]}"
            elif id_ in UNIMORPH_COPULA_TENSES:
                tense = UNIMORPH_COPULA_TENSES[id_]
        return f"{pos};{argument};{number};{tense}"
    return ";".join([pos, case, number, *([possessive] if possessive else [])])


def _unimorph_verb(item, ids: list[str], nominal: bool) -> str:
    voices = []
    potential = False
    polarity = "NEG" if item.root == "değil" else "POS"
    non_finite = evidential = tense = aspect = case = possessive = None
    mood = "IND"
    person, number = "3", "SG"
    has_tense = False
    for id_ in ids:
        if id_ in ("Caus", "Pass", "Reflex", "Recip"):
            voices.append({"Reflex": "REFL", "Recip": "RECP"}.get(id_, id_.upper()))
        elif id_ in ("Able", "Unable"):
            potential = True
            if id_ == "Unable":
                polarity = "NEG"
        elif id_ == "Neg":
            polarity = "NEG"
        elif id_ in PARTICIPLES and id_ != "FeelLike":
            non_finite = "V.PTCP"
            if id_ == "AorPart":
                aspect = "HAB"
            else:
                tense = {"PresPart": "PRS", "FutPart": "FUT"}.get(id_, "PST")
        elif id_ in VERBAL_NOUNS:
            non_finite = "V.MSDR"
            if id_ == "NotState":
                polarity = "NEG"
        elif id_ in CONVERBS:
            non_finite = "V.CVB"
            if id_ == "WithoutBeingAbleToHaveDoneSo":
                potential = True
            if id_.startswith("Without"):
                polarity = "NEG"
        elif id_ in ("Prog1", "Prog2", "Aor"):
            tense, aspect = "PRS", "HAB" if id_ == "Aor" else "PROG"
            has_tense = True
        elif id_ == "Fut":
            tense = "FUT"
            has_tense = True
        elif id_ == "Past":
            if has_tense:
                aspect = {"FUT": "PROSP", "PST": "PFV"}.get(tense, aspect)
            tense = "PST"
            has_tense = True
        elif id_ == "Narr":
            evidential = "INFR"
            if not has_tense:
                tense = "PST"
            has_tense = True
        elif id_ == "Neces":
            mood = "OBLIG"
            tense = tense or "PRS"
            has_tense = True
        elif id_ in ("Imp", "Opt", "Desr", "Cond"):
            mood = {"Imp": "IMP", "Opt": "OPT"}.get(id_, "COND")
        elif id_ in UDFormatter.agreement_values:
            person, number = _unimorph_person(id_)
        elif id_ in UDFormatter.possessives:
            possessive = _unimorph_possessive(id_)
        elif id_ in cases and id_ not in ("Nom", "Equ"):
            case = id_.upper()

    tags = [non_finite or "V", *voices]
    if potential:
        tags.append("POT")
    if non_finite is not None:
        if nominal and case is None:
            case = "NOM"
        optional = [tense, aspect, polarity, case, "PL" if number == "PL" else None]
        tags += [tag for tag in [*optional, possessive] if tag is not None]
        return ";".join(tags)
    if mood == "IMP":
        return ";".join([*tags, "IMP", person, number, polarity, "DECL"])
    # The evidential comes before the mood, except after the necessitative.
    if mood == "OBLIG" or evidential is None:
        tags.append(mood)
        if mood == "OBLIG" and evidential is not None:
            tags.append(evidential)
    else:
        tags.append(evidential)
        if mood != "IND":
            tags.append(mood)
    tags += [tag for tag in (tense, aspect) if tag is not None]
    return ";".join([*tags, person, number, polarity, "DECL"])


OFLAZER_DIALECTS = ("metu_sabanci", "oflazer94", "sak2008", "starlang")
POSSESSIVES = {"Pnon", "P1sg", "P2sg", "P3sg", "P1pl", "P2pl", "P3pl"}
# Derivations that keep building the verb stem, so the verb before them has no
# polarity of its own: "yaptırmadı" is negative once, after the causative.
VERB_STEM_DERIVATIONS = {
    "Pass", "Caus", "Reflex", "Recip", "Able", "EverSince", "Repeat", "Almost",
    "Hastily", "Stay", "Start",
}  # fmt: skip
SECOND_TENSES = {"Past", "Narr", "Cond"}
OFLAZER_SECONDARY_POS = {
    SecondaryPos.DemonstrativePron: "DemonsP",
    SecondaryPos.PersonalPron: "PersP",
    SecondaryPos.QuestionPron: "QuesP",
    SecondaryPos.ReflexivePron: "ReflexP",
    SecondaryPos.QuantitivePron: "QuantP",
    SecondaryPos.Distribution: "Distrib",
    SecondaryPos.RomanNumeral: "Card",
}
# The kinds of token that only Starlang tags.
STARLANG_SECONDARY_POS = {
    SecondaryPos.Email, SecondaryPos.Url, SecondaryPos.Mention, SecondaryPos.HashTag,
    SecondaryPos.Emoticon, SecondaryPos.Clock, SecondaryPos.Date,
}  # fmt: skip


class StrictOflazerFormatter(Formatter):
    """Writes an analysis as Kemal Oflazer's analyzer and the treebanks that use its
    tags do, as Zemberek's `OflazerFormatter` does.

    For example, `kitap+Noun+A3pl+P1pl+Abl` for "kitaplarımızdan" and
    `git+Verb+Pos+Prog1+A3sg` for "gidiyor". Unlike `OflazerFormatter`, it starts
    with the lemma, writes `Pnon` and `Nom` on nouns without a possessive or a case
    suffix and `Pos` on verbs that aren't negative, and writes `Unable` as
    `^DB+Verb+Able+Neg`.

    Args:
        dialect: The tagset to write:

            - `"metu_sabanci"`: the METU-Sabancı treebank.
            - `"oflazer94"`: Oflazer's analyzer of 1994, with `Adverb` for `Adv`,
              `PastPart` for `NarrPart` and `PresPart` for `AorPart`.
            - `"sak2008"`: Haşim Sak's analyzer, which starts with the root as the
              dictionary has it and doesn't split a second tense off the verb.
            - `"starlang"`: Starlang and KeNet, with the tags in capital letters,
              as in `kitap+NOUN+A3PL+P1PL+ABL`.

            The first two put a second tense, such as the past in "geliyordu", in a
            group of its own: `gel+Verb+Pos+Prog1^DB+Verb+Zero+Past+A3sg`.
    """

    def __init__(self, dialect: str = "metu_sabanci"):
        if dialect not in OFLAZER_DIALECTS:
            raise ValueError(
                f"Unknown dialect {dialect!r}, expected one of {OFLAZER_DIALECTS}"
            )
        self.dialect = dialect

    def format(self, analysis: SingleAnalysis) -> str:
        analysis = formal(analysis)
        item = analysis.dict_item
        if item.primary_pos == PrimaryPos.Punctuation:
            return f"{analysis.stem}{analysis.suffix}+{self._tag('Punc')}"
        parts = [item.root if self.dialect == "sak2008" else _root_lemma(analysis)]
        groups = _groups(analysis)
        for g, group in enumerate(groups):
            next_derivation = groups[g + 1][0][0].id_ if g + 1 < len(groups) else None
            self._add_group(parts, item, g, group, next_derivation)
        return "".join(parts)

    def _tag(self, tag: str) -> str:
        return tag.upper() if self.dialect == "starlang" else tag

    def _tags(self, *tags: str) -> str:
        return "".join(f"+{self._tag(tag)}" for tag in tags)

    def _pos_name(self, pos: PrimaryPos) -> str:
        if pos == PrimaryPos.Adverb and self.dialect == "oflazer94":
            return "Adverb"
        return pos.value

    def _treebank(self) -> bool:
        """Whether the dialect is one of the two that split inflectional groups as
        the METU-Sabancı treebank does."""
        return self.dialect in ("oflazer94", "metu_sabanci")

    def _secondary_pos(self, item) -> "str | None":
        secondary = item.secondary_pos
        if secondary in (SecondaryPos.NONE, SecondaryPos.UnknownSec):
            return None
        if secondary == SecondaryPos.PersonalPron and self.dialect == "starlang":
            return "Pers"
        if secondary in OFLAZER_SECONDARY_POS:
            return OFLAZER_SECONDARY_POS[secondary]
        if secondary in ABBREVIATIONS:
            return "Prop" if item.primary_pos == PrimaryPos.Noun else None
        if secondary == SecondaryPos.Time and self.dialect != "oflazer94":
            return None
        if secondary in STARLANG_SECONDARY_POS and self.dialect != "starlang":
            return None
        return secondary.value

    def _derivation(self, id_: str) -> str:
        if self.dialect == "oflazer94":
            return {"NarrPart": "PastPart", "AorPart": "PresPart"}.get(id_, id_)
        if self.dialect == "starlang" and id_ == "NotState":
            return "NotAbleState"
        return id_

    def _add_group(
        self,
        parts: list[str],
        item,
        index: int,
        group: tuple[tuple[Morpheme, str], ...],
        next_derivation: "str | None",
    ) -> None:
        derivation = None
        if index == 0:
            pos = item.primary_pos
            ids = [m.id_ for m, _ in group[1:]]
            parts.append(self._tags(self._pos_name(pos)))
            secondary = self._secondary_pos(item)
            if secondary is not None:
                parts.append(self._tags(secondary))
        else:
            derivation = group[0][0].id_
            pos = group[1][0].pos if len(group) > 1 else None
            ids = [m.id_ for m, _ in group[1 if pos is None else 2 :]]
            if (
                derivation == "WithoutBeingAbleToHaveDoneSo"
                and self.dialect != "starlang"
            ):
                adverb = self._pos_name(PrimaryPos.Adverb)
                parts.append(
                    f"^DB{self._tags('Verb', 'Able', 'Neg')}"
                    f"^DB{self._tags(adverb, 'WithoutHavingDoneSo')}"
                )
                return
            pos = self._add_derivation(parts, derivation, pos)

        if pos in (PrimaryPos.Noun, PrimaryPos.Pronoun):
            self._add_nominal(parts, ids)
        elif pos == PrimaryPos.Verb:
            self._add_verbal(parts, item, index, derivation, ids, next_derivation)
        else:
            parts.append(self._tags(*ids))

    def _add_derivation(
        self, parts: list[str], derivation: str, pos: "PrimaryPos | None"
    ) -> "PrimaryPos | None":
        """Writes the start of a derived group, and returns the part of speech
        whose suffixes the rest of the group has."""
        name = self._derivation(derivation)
        if self._treebank():
            # A participle used as a noun, as in "gelenler", is an adjective first.
            if pos == PrimaryPos.Noun and derivation in ("PresPart", "NarrPart"):
                parts.append(
                    f"^DB{self._tags('Adj', name)}^DB{self._tags('Noun', 'Zero')}"
                )
                return pos
            # "-ki" makes a noun, as in "evdekiler", not a pronoun.
            if pos == PrimaryPos.Pronoun and derivation == "Rel":
                parts.append(f"^DB{self._tags('Noun', 'Rel')}")
                return PrimaryPos.Noun
        if pos is None:
            parts.append(f"^DB{self._tags(name)}")
        else:
            parts.append(f"^DB{self._tags(self._pos_name(pos), name)}")
        return pos

    def _add_nominal(self, parts: list[str], ids: list[str]) -> None:
        """Writes the agreement, possessive and case of a noun, with `Pnon` and
        `Nom` for the ones the word has no suffix for."""
        agreement = next((i for i, id_ in enumerate(ids) if id_ in AGREEMENT), None)
        if agreement is None:
            parts.append(self._tags(*ids))
            return
        i = agreement + 1
        tags = ids[:i]
        for slot, missing in ((POSSESSIVES, "Pnon"), (cases, "Nom")):
            if i < len(ids) and ids[i] in slot:
                tags.append(ids[i])
                i += 1
            else:
                tags.append(missing)
        parts.append(self._tags(*tags, *ids[i:]))

    def _add_verbal(
        self,
        parts: list[str],
        item,
        index: int,
        derivation: "str | None",
        ids: list[str],
        next_derivation: "str | None",
    ) -> None:
        """Writes the polarity, tenses and person of a verb."""
        negative_verb = index == 0 and item.root == "değil"
        copula = index == 0 and item.lemma == "imek"
        if ids and ids[0] == "Unable":
            parts.append(f"^DB{self._tags('Verb', 'Able', 'Neg')}")
            ids = ids[1:]
        elif ids and ids[0] == "Neg":
            # "değil" is negative without a suffix, which only Starlang writes.
            if not negative_verb or self.dialect == "starlang":
                parts.append(self._tags("Neg"))
            ids = ids[1:]
        elif not (negative_verb or copula or derivation == "Zero"):
            continues_stem = next_derivation in VERB_STEM_DERIVATIONS or (
                next_derivation == "WithoutBeingAbleToHaveDoneSo"
                and self.dialect != "starlang"
            )
            if not continues_stem:
                parts.append(self._tags("Pos"))

        if self._treebank():
            split = self._second_tense(ids)
            if split > 0:
                second = ids[split:]
                if not AGREEMENT.intersection(second):
                    second.append("A3sg")
                parts.append(
                    f"{self._verb_tags(ids[:split])}"
                    f"^DB{self._tags('Verb', 'Zero')}{self._verb_tags(second)}"
                )
                return
        parts.append(self._verb_tags(ids))

    @staticmethod
    def _second_tense(ids: list[str]) -> int:
        """The index of the tense that follows another one, such as the past in
        "geliyordu", or -1 if there is none."""
        has_tense = False
        for i, id_ in enumerate(ids):
            if not has_tense:
                has_tense = id_ in TENSES
            elif id_ in SECOND_TENSES:
                return i
        return -1

    def _verb_tags(self, ids: list[str]) -> str:
        """The tags of a verb's suffixes, with "-dir" before the third person it
        follows: `Cop+A3sg`."""
        tags = []
        i = 0
        while i < len(ids):
            if ids[i] == "A3sg" and i + 1 < len(ids) and ids[i + 1] == "Cop":
                tags += ["Cop", "A3sg"]
                i += 2
            else:
                tags.append(ids[i])
                i += 1
        return self._tags(*tags)


class SegmentedFormatter(Formatter):
    """Writes the lemma and the letters of each suffix, as Zemberek's
    `SegmentedSurfaceFormatter` does.

    For example, `kitap ımız dan` for "kitabımızdan" and `git iyor` for "gidiyor".
    The root is written as its lemma has it, without the sound changes of the word,
    so that every form of a word starts with the same letters. `SequenceFormatter`
    writes the root as it is in the word: `kitab ımız dan`.

    Args:
        separator: What to write between the parts: `" "` or `" + "`.
    """

    separators = (" ", " + ")

    def __init__(self, separator: str = " "):
        if separator not in self.separators:
            raise ValueError(
                f"Unknown separator {separator!r}, expected one of {self.separators}"
            )
        self.separator = separator

    def format(self, analysis: SingleAnalysis) -> str:
        if analysis.dict_item.primary_pos == PrimaryPos.Punctuation:
            lemma = analysis.stem + analysis.suffix
        else:
            lemma = _root_lemma(analysis)
        suffixes = [surface for _, surface in analysis.morphemes[1:] if surface]
        return self.separator.join([lemma, *suffixes])
