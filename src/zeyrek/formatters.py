from abc import ABC
from typing import ClassVar, NamedTuple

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
        # Informal morphemes, as in "geliyom", get the features of the formal
        # morphemes they stand for.
        analysis = analysis._replace(
            morphemes=[
                (morpheme.mapped_morpheme or morpheme, surface)
                for morpheme, surface in analysis.morphemes
            ]
        )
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
    """Writes an analysis in the style of Kemal Oflazer's analyzer, as Zemberek does.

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

    For example, `kitab-ımdaki` for "kitabımdaki" and `kitap-` for "kitap", as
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
        # Informal morphemes, as in "geliyom", get the terms of the formal
        # morphemes they stand for.
        analysis = analysis._replace(
            morphemes=[
                (morpheme.mapped_morpheme or morpheme, surface)
                for morpheme, surface in analysis.morphemes
            ]
        )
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
