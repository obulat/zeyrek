import logging
from pathlib import Path
from typing import ClassVar, NamedTuple

from zeyrek import graph_source, tr
from zeyrek.attributes import (
    PhoneticAttribute,
    PrimaryPos,
    RootAttribute,
    SecondaryPos,
    _cached_phonetic_attributes,
    calculate_phonetic_attributes,
)
from zeyrek.binary import java_spread_hash, java_table_size
from zeyrek.conditions import (
    Condition,
    not_have,
)
from zeyrek.lexicon import DictionaryItem, RootLexicon

logger = logging.getLogger(__name__)


class Morpheme(NamedTuple):
    """A morpheme, such as `Morpheme(name="Ablative", id_="Abl", pos=None)`.

    Attributes:
        name: The morpheme's full name, such as `"Ablative"`.
        id_: The morpheme's short name in analyses, such as `"Abl"`.
        pos: The part of speech of a root morpheme, or `None`.
        derivational: Whether the morpheme starts a new inflectional group.
        informal: Whether the morpheme is only used in informal Turkish.
    """

    name: str
    id_: str
    pos: "PrimaryPos | None"
    derivational: bool = False
    informal: bool = False
    # The formal morpheme that an informal morpheme stands for.
    mapped_morpheme: "Morpheme | None" = None

    def __eq__(self, other):
        return self.id_ == other.id_

    @property
    def formal(self) -> "Morpheme":
        """The formal morpheme that an informal morpheme stands for, such as `Prog1`
        for `Prog1_Informal`, or the morpheme itself."""
        return self.mapped_morpheme or self


class MorphemeState:
    def __init__(
        self,
        id_: str,
        morpheme: Morpheme,
        terminal=False,
        derivative=False,
        pos_root=False,
    ):
        self.id_ = id_
        self.morpheme = morpheme
        self.terminal = terminal
        self.derivative = derivative
        self.pos_root = pos_root
        self.outgoing: list[MorphemeTransition] = []
        self.incoming: list[SuffixTransition] = []

    def __str__(self):
        return f"[{self.id_}:{self.morpheme.id_}]"

    def __repr__(self):
        return f"MorphemeState({self.id_}, {self.morpheme.id_})"

    def add_outgoing(
        self, *suffix_transitions: "SuffixTransition | list[SuffixTransition]"
    ):
        self.outgoing.extend(suffix_transitions)
        return self

    def add_incoming(self, suffix_transitions: list["SuffixTransition"]):
        for transition in suffix_transitions:
            if transition in self.incoming:
                logger.warning(
                    "Incoming transition %s already exists in %s", transition, self
                )
                continue
            self.incoming.append(transition)
        return self

    def add(
        self, to_: "MorphemeState", template: str, condition: "Condition | None" = None
    ):
        transition = SuffixTransition(self, to_, template, condition)
        self.add_outgoing(transition)
        return self

    def add_all(
        self,
        transitions: list[
            "tuple[MorphemeState, str, Condition] | tuple[MorphemeState, str]"
        ],
    ):
        for transition in transitions:
            self.add(*transition)

    def add_empty(self, to_, condition=None):
        transition = SuffixTransition(self, to_, "", condition)
        self.add_outgoing(transition)
        return self

    def copy_outgoing_transitions_from(self, state: "MorphemeState"):
        for transition in state.outgoing:
            if not isinstance(transition, SuffixTransition):
                continue
            copy = transition.get_copy()
            copy.from_ = self
            self.add_outgoing(copy)

    def remove_transitions_to(self, morpheme: Morpheme):
        transitions = [
            transition
            for transition in self.outgoing
            if transition.to_.morpheme == morpheme
        ]

        for transition in transitions:
            self.outgoing.remove(transition)


morphemes: dict[str, Morpheme] = {}


def add_morpheme(*data):
    morpheme = Morpheme(*data)
    morphemes[morpheme.id_] = morpheme
    return morpheme


root = add_morpheme("Root", "Root", None, False, False)

noun = add_morpheme("Noun", "Noun", PrimaryPos.Noun, False, False)
adj = add_morpheme("Adjective", "Adj", PrimaryPos.Adjective, False, False)
verb = add_morpheme("Verb", "Verb", PrimaryPos.Verb, False, False)
pron = add_morpheme("Pronoun", "Pron", PrimaryPos.Pronoun, False, False)
adv = add_morpheme("Adverb", "Adv", PrimaryPos.Adverb, False, False)
conj = add_morpheme("Conjunction", "Conj", PrimaryPos.Conjunction, False, False)
punc = add_morpheme("Punctuation", "Punc", PrimaryPos.Punctuation, False, False)
ques = add_morpheme("Question", "Ques", PrimaryPos.Question, False, False)
postp = add_morpheme("PostPositive", "Postp", PrimaryPos.PostPositive, False, False)
det = add_morpheme("Determiner", "Det", PrimaryPos.Determiner, False, False)
num = add_morpheme("Numeral", "Num", PrimaryPos.Numeral, False, False)
dup = add_morpheme("Duplicator", "Dup", PrimaryPos.Duplicator, False, False)
interj = add_morpheme("Interjection", "Interj", PrimaryPos.Interjection, False, False)

# Number-Person agreement.

a1sg = add_morpheme("FirstPersonSingular", "A1sg", None, False, False)
a2sg = add_morpheme("SecondPersonSingular", "A2sg", None, False, False)
a3sg = add_morpheme("ThirdPersonSingular", "A3sg", None, False, False)
a1pl = add_morpheme("FirstPersonPlural", "A1pl", None, False, False)
a2pl = add_morpheme("SecondPersonPlural", "A2pl", None, False, False)
a3pl = add_morpheme("ThirdPersonPlural", "A3pl", None, False, False)

# Possessive

# No possession suffix. This is not a real Morpheme but adds information to analysis. "elma = apple"
pnon = add_morpheme("NoPosession", "Pnon", None, False, False)

# First person singular possession suffix.  "elma-m = my apple"
p1sg = add_morpheme("FirstPersonSingularPossessive", "P1sg", None, False, False)

p2sg = add_morpheme("SecondPersonSingularPossessive", "P2sg", None, False, False)

# Third person singular possession suffix. "elma-sı = his/her apple"
p3sg = add_morpheme("ThirdPersonSingularPossessive", "P3sg", None, False, False)

# First person plural possession suffix.
p1pl = add_morpheme("FirstPersonPluralPossessive", "P1pl", None, False, False)

p2pl = add_morpheme("SecondPersonPluralPossessive", "P2pl", None, False, False)

p3pl = add_morpheme("ThirdPersonPluralPossessive", "P3pl", None, False, False)

# Case suffixes

# elma
nom = add_morpheme("Nominal", "Nom", None, False, False)
# elmaya
dat = add_morpheme("Dative", "Dat", None, False, False)
# elmayı
acc = add_morpheme("Accusative", "Acc", None, False, False)
# elmadan
abl = add_morpheme("Ablative", "Abl", None, False, False)
# elmada
loc = add_morpheme("Locative", "Loc", None, False, False)
# elmayla
ins = add_morpheme("Instrumental", "Ins", None, False, False)
# elmanın
gen = add_morpheme("Genitive", "Gen", None, False, False)
# elmaca
equ = add_morpheme("Equ", "Equ", None, False, False)

# Derivation suffixes

# elmacık (Noun)
dim = add_morpheme("Diminutive", "Dim", None, True, False)
# elmalık (Noun) TODO: Find better name.
ness = add_morpheme("Ness", "Ness", None, True, False)
# elmalı (Adj)
with_ = add_morpheme("With", "With", None, True, False)
# elmasız (Adj)
without = add_morpheme("Without", "Without", None, True, False)
# elmasal (Adj)
related = add_morpheme("Related", "Related", None, True, False)
# tahtamsı (Adj)
justLike = add_morpheme("JustLike", "JustLike", None, True, False)
# tahtadaki (Adj)
rel = add_morpheme("Relation", "Rel", None, True, False)
# elmacı (Noun)
agt = add_morpheme("Agentive", "Agt", None, True, False)
# tahtalaş (Verb)
become = add_morpheme("Become", "Become", None, True, False)
# tahtalan (Verb)
acquire = add_morpheme("Acquire", "Acquire", None, True, False)

# yeşilce (Adj->Adv)
ly = add_morpheme("Ly", "Ly", None, True, False)
# oku-t oku-t-tur (Verb)
caus = add_morpheme("Causative", "Caus", None, True, False)
# konuş-uş (Verb)
recip = add_morpheme("Reciprocal", "Recip", None, True, False)
# kaşınmak (Verb) For now Reflexive suffixes are only implicit. Meaning that
# dictionary contains "kaşınmak" with Reflexive attribute.
reflex = add_morpheme("Reflexive", "Reflex", None, True, False)
# oku-yabil (Verb)
able = add_morpheme("Ability", "Able", None, True, False)
# oku-n, oku-nul (Verb)
pass_ = add_morpheme("Passive", "Pass", None, True, False)
# okumak (Noun)
inf1 = add_morpheme("Infinitive1", "Inf1", None, True, False)
# okuma (Noun)
inf2 = add_morpheme("Infinitive2", "Inf2", None, True, False)
# okuyuş (Noun)
inf3 = add_morpheme("Infinitive3", "Inf3", None, True, False)
# okumaca (Noun)
actOf = add_morpheme("ActOf", "ActOf", None, True, False)
# okuduğum kitap (Adj, Noun)
pastPart = add_morpheme("PastParticiple", "PastPart", None, True, False)
# okumuşlarımız (Adj, Noun)
narrPart = add_morpheme("NarrativeParticiple", "NarrPart", None, True, False)
# okuyacağım kitap (Adj, Noun)
futPart = add_morpheme("FutureParticiple", "FutPart", None, True, False)
# okuyan (Adj, Noun)
presPart = add_morpheme("PresentParticiple", "PresPart", None, True, False)
# okurluk (Noun)
aorPart = add_morpheme("AoristParticiple", "AorPart", None, True, False)
# okumazlık - okumamazlık (Noun)
notState = add_morpheme("NotState", "NotState", None, True, False)
# okuyan (Adj, Noun)
feelLike = add_morpheme("FeelLike", "FeelLike", None, True, False)
# okuyagel (Verb)
everSince = add_morpheme("EverSince", "EverSince", None, True, False)
# okuyadur, okuyagör (Verb)
repeat = add_morpheme("Repeat", "Repeat", None, True, False)
# okuyayaz (Verb)
almost = add_morpheme("Almost", "Almost", None, True, False)
# okuyuver (Verb)
hastily = add_morpheme("Hastily", "Hastily", None, True, False)
# okuyakal (Verb)
stay = add_morpheme("Stay", "Stay", None, True, False)
# okuyakoy (Verb)
start = add_morpheme("Start", "Start", None, True, False)
# okurcasına (Adv,Adj)
asIf = add_morpheme("AsIf", "AsIf", None, True, False)
# okurken (Adv)
while_ = add_morpheme("While", "While", None, True, False)
# okuyunca (Adv)
when = add_morpheme("When", "When", None, True, False)
# okuyalı (Adv)
sinceDoingSo = add_morpheme("SinceDoingSo", "SinceDoingSo", None, True, False)
# okudukça (Adv)
asLongAs = add_morpheme("AsLongAs", "AsLongAs", None, True, False)
# okuyarak (Adv)
byDoingSo = add_morpheme("ByDoingSo", "ByDoingSo", None, True, False)
# okuyasıya (Adv)
adamantly = add_morpheme("Adamantly", "Adamantly", None, True, False)
# okuyup (Adv)
afterDoingSo = add_morpheme("AfterDoingSo", "AfterDoingSo", None, True, False)
# okumadan, okumaksızın (Adv)

withoutHavingDoneSo = add_morpheme(
    "WithoutHavingDoneSo", "WithoutHavingDoneSo", None, True, False
)
# okuyamadan (Adv)

withoutBeingAbleToHaveDoneSo = add_morpheme(
    "WithoutBeingAbleToHaveDoneSo", "WithoutBeingAbleToHaveDoneSo", None, True, False
)

# Zero derivation
zero = add_morpheme("Zero", "Zero", None, True, False)

# Verb specific
cop = add_morpheme("Copula", "Cop", None, False, False)

# Negative Verb
neg = add_morpheme("Negative", "Neg", None, False, False)
# Unable (Negative - Ability such as "okuyamıyorum - I cannot read, I am unable to read.")
unable = add_morpheme("Unable", "Unable", None, False, False)

# Tense
pres = add_morpheme("PresentTense", "Pres", None, False, False)
past = add_morpheme("PastTense", "Past", None, False, False)
narr = add_morpheme("NarrativeTense", "Narr", None, False, False)
cond = add_morpheme("Condition", "Cond", None, False, False)
# oku-yor
prog1 = add_morpheme("Progressive1", "Prog1", None, False, False)
# oku-makta
prog2 = add_morpheme("Progressive2", "Prog2", None, False, False)
# oku-r
aor = add_morpheme("Aorist", "Aor", None, False, False)
# oku-yacak
fut = add_morpheme("Future", "Fut", None, False, False)

# gel, gel-sin
imp = add_morpheme("Imparative", "Imp", None, False, False)
# oku-ya
opt = add_morpheme("Optative", "Opt", None, False, False)
# oku-sa
desr = add_morpheme("Desire", "Desr", None, False, False)
# oku-malı
neces = add_morpheme("Necessity", "Neces", None, False, False)

# -------------- States ----------------------------
# _ST = Terminal state _S = Non Terminal State.
# A terminal state means that a walk in the graph can end there.

# The root of the graph. Stem transitions start here and nothing connects to it,
# so all analyzers can share it.
root_S = MorphemeState("root_S", root, False, False, False)


def stem_table_size(lexicon_size: int) -> int:
    """The table size of Zemberek's map of all stems, made with capacity twice the
    lexicon's items (at least 64)."""
    return java_table_size(0, max(64, lexicon_size * 2))


def java_hash_set_order(surfaces: list[str], lexicon_size: int) -> list[str]:
    """Stem surfaces in the order Zemberek's `StemTransitionsMapBased` gives the
    stems with the same ASCII spelling: the order of a `HashSet` made with capacity
    2 that they were added to, in the order of the map of all stems, made with
    capacity twice the lexicon's items (at least 64)."""
    small = java_table_size(len(surfaces), 2) - 1
    big = stem_table_size(lexicon_size) - 1

    def key(surface):
        h = java_spread_hash(surface)
        return h & small, h & big, surface

    return sorted(surfaces, key=key)


class StemTransitionsMapBased:
    """
    Generates StemTransition objects from the dictionary item.
    Most of the time a single StemNode is generated.
    """

    modifiers: ClassVar[set[RootAttribute]] = {
        RootAttribute.Doubling,
        RootAttribute.LastVowelDrop,
        RootAttribute.ProgressiveVowelDrop,
        RootAttribute.InverseHarmony,
        RootAttribute.Voicing,
        RootAttribute.CompoundP3sg,
        RootAttribute.CompoundP3sgRoot,
    }
    special_roots: ClassVar[set[str]] = {
        "içeri_Noun",
        "içeri_Adj",
        "şura_Noun",
        "bura_Noun",
        "ora_Noun",
        "dışarı_Noun",
        "yukarı_Noun",
        "yukarı_Adj",
        "ileri_Noun",
        "ben_Pron_Pers",
        "sen_Pron_Pers",
        "demek_Verb",
        "yemek_Verb",
        "imek_Verb",
        "birbiri_Pron_Quant",
        "çoğu_Pron_Quant",
        "birçoğu_Pron_Quant",
    }

    def __init__(self, morphotactics: "TurkishMorphotactics"):
        self.lexicon: RootLexicon = morphotactics.lexicon
        self.morphotactics = morphotactics
        self.multi_stems: dict[str, list[StemTransition]] = {}
        self.single_stems: dict[str, StemTransition] = {}
        self.different_stem_items: dict[DictionaryItem, list[StemTransition]] = {}
        # Stem surfaces by their spelling without diacritics: "cocuk" gives "çocuk"
        # and "çoçuk". Built on the first analysis that ignores diacritics.
        self.ascii_keys: dict[str, dict[str, None]] | None = None
        self.ascii_table_size = 0
        self.add_lexicon_items(self.lexicon.items)

    def add_lexicon_items(self, items: list[DictionaryItem]):
        if self.ascii_keys is not None:
            self.reorder_ascii_keys()
        for dict_item in items:
            if dict_item is not None:
                self.add_dict_item(dict_item)

    def generate_transitions(self, dict_item: DictionaryItem) -> list["StemTransition"]:

        def has_modifier_attribute(item: DictionaryItem):
            return any(
                attr in StemTransitionsMapBased.modifiers for attr in item.attributes
            )

        if dict_item.id_ in StemTransitionsMapBased.special_roots:
            return self.handle_special_roots(dict_item)
        if has_modifier_attribute(dict_item):
            transitions = self.generate_modified_root_nodes(dict_item)
        else:
            attrs = calculate_phonetic_attributes(dict_item.pronunciation)
            if self.is_unmodified_last_vowel_drop_variant(dict_item):
                attrs = {
                    *attrs,
                    PhoneticAttribute.ExpectsVowel,
                    PhoneticAttribute.CannotTerminate,
                }
            transitions = [
                StemTransition(
                    dict_item, self.morphotactics.get_root_state(dict_item), attrs
                )
            ]
        return self.add_spelling_variants(dict_item, transitions)

    @staticmethod
    def is_unmodified_last_vowel_drop_variant(dict_item: DictionaryItem) -> bool:
        """
        Whether this is the form without the dropped vowel of a word that drops it,
        such as "keşif [Index:1; Ref:keşif_Noun]" for "keşfi" and "keşifi". Its stem
        then needs a suffix that starts with a vowel, so that "keşif" alone isn't
        analyzed twice.
        """
        ref = dict_item.ref_item
        return (
            ref is not None
            and ref.has_attribute(RootAttribute.LastVowelDrop)
            and not dict_item.has_attribute(RootAttribute.LastVowelDrop)
            and dict_item.root == ref.root
        )

    def add_spelling_variants(
        self, dict_item: DictionaryItem, transitions: list["StemTransition"]
    ) -> list["StemTransition"]:
        """
        Adds stems for the other pronunciations of the word, which take their own
        suffixes, as "AI'ya" and "AI'ye", and for the Turkish spellings of a LocaleEn
        word, such as "aıds" for "AIDS".
        """
        english = dict_item.has_attribute(RootAttribute.LocaleEn)
        if not dict_item.alternative_pronunciations and not english:
            return transitions
        result = dict.fromkeys(transitions)
        for pronunciation in dict_item.alternative_pronunciations:
            attrs = {
                *calculate_phonetic_attributes(pronunciation),
                PhoneticAttribute.CannotTerminate,
            }
            state = self.morphotactics.get_root_state(dict_item, attrs)
            result[StemTransition(dict_item, state, attrs)] = None
        if english:
            turkish = tr.normalize_circumflex(tr.lower(dict_item.lemma))
            turkish = turkish.replace("'", "").replace(".", "")
            for transition in list(result):
                surfaces = {transition.surface.replace("i", "ı")}
                if len(turkish) == len(transition.surface):
                    surfaces.add(turkish)
                for surface in sorted(surfaces - {transition.surface}):
                    variant = StemTransition(
                        dict_item, transition.to_, transition.attrs, surface
                    )
                    result[variant] = None
        return list(result)

    def generate_modified_root_nodes(
        self, dict_item: DictionaryItem
    ) -> list["StemTransition"]:
        # The stem changes as it's written, and its sounds as it's read: "tweetle" is
        # "tweetl" in "tweetliyor", with the vowels of "tvitl".
        result = list(dict_item.root)
        original_attrs = calculate_phonetic_attributes(dict_item.pronunciation)
        modified_attrs = original_attrs.copy()
        modified_root_state_value: MorphemeState | None = None
        unmodified_root_state = None
        for attr in sorted(dict_item.attributes, key=lambda attribute: attribute.value):
            if attr == RootAttribute.Voicing:
                last = dict_item.root[-1]
                voiced = tr.voice(last)
                if last == voiced:
                    raise ValueError(
                        f"Voicing letter is not proper in {dict_item}: {last} - {voiced}"
                    )
                if dict_item.lemma.endswith("nk"):
                    voiced = "g"
                result[-1] = voiced
                if PhoneticAttribute.LastLetterVoicelessStop in modified_attrs:
                    modified_attrs.discard(PhoneticAttribute.LastLetterVoicelessStop)
                # A name keeps its last letter before an apostrophe: "Kürdü", "Kürt'ü".
                if dict_item.secondary_pos != SecondaryPos.ProperNoun:
                    original_attrs.add(PhoneticAttribute.ExpectsConsonant)
                modified_attrs.add(PhoneticAttribute.ExpectsVowel)
                modified_attrs.add(PhoneticAttribute.CannotTerminate)
            elif attr == RootAttribute.Doubling:
                result.append(result[-1])
                original_attrs.add(PhoneticAttribute.ExpectsConsonant)
                modified_attrs.add(PhoneticAttribute.ExpectsVowel)
                modified_attrs.add(PhoneticAttribute.CannotTerminate)
            elif attr == RootAttribute.LastVowelDrop:
                last_letter = result[-1]
                if tr.is_vowel(last_letter):
                    result.pop()
                    modified_attrs.add(PhoneticAttribute.ExpectsConsonant)
                    modified_attrs.add(PhoneticAttribute.CannotTerminate)
                else:
                    result.pop(-2)
                    if dict_item.primary_pos != PrimaryPos.Verb:
                        original_attrs.add(PhoneticAttribute.ExpectsConsonant)
                    else:
                        unmodified_root_state = (
                            self.morphotactics.verbLastVowelDropUnmodRoot_S
                        )
                        modified_root_state_value = (
                            self.morphotactics.verbLastVowelDropModRoot_S
                        )
                modified_attrs.add(PhoneticAttribute.ExpectsVowel)
                modified_attrs.add(PhoneticAttribute.CannotTerminate)
            elif attr == RootAttribute.InverseHarmony:
                original_attrs.add(PhoneticAttribute.LastVowelFrontal)
                if PhoneticAttribute.LastVowelBack in original_attrs:
                    original_attrs.discard(PhoneticAttribute.LastVowelBack)
                modified_attrs.add(PhoneticAttribute.LastVowelFrontal)
                if PhoneticAttribute.LastVowelBack in modified_attrs:
                    modified_attrs.discard(PhoneticAttribute.LastVowelBack)
            elif attr == RootAttribute.ProgressiveVowelDrop:
                if len(result) > 1:
                    result.pop()
                    shortened = dict_item.pronunciation[:-1]
                    if tr.contains_vowel(shortened):
                        modified_attrs = calculate_phonetic_attributes(shortened)
                    else:
                        modified_attrs.discard(PhoneticAttribute.LastLetterVowel)
                        modified_attrs.add(PhoneticAttribute.LastLetterConsonant)
                    modified_attrs.add(PhoneticAttribute.LastLetterDropped)
            else:
                continue
        if unmodified_root_state is None:
            unmodified_root_state = self.morphotactics.get_root_state(
                dict_item, original_attrs
            )
        original = StemTransition(dict_item, unmodified_root_state, original_attrs)
        modified_root_state: MorphemeState = (
            modified_root_state_value
            or self.morphotactics.get_root_state(dict_item, modified_attrs)
        )
        modified = StemTransition(
            dict_item, modified_root_state, modified_attrs, surface="".join(result)
        )

        if original == modified:
            return [original]
        # The variant "avuç [Index:1; Ref:avuç_Noun]" keeps only its voiced stem
        # "avuc": "avuç" is already a stem of avuç_Noun.
        if self.is_unmodified_last_vowel_drop_variant(
            dict_item
        ) and dict_item.has_attribute(RootAttribute.Voicing):
            return [modified]
        return [original, modified]

    def handle_special_roots(self, dict_item: DictionaryItem) -> list["StemTransition"]:
        special_item_dict = {
            "birbiri_Pron_Quant": "birbir",
            "çoğu_Pron_Quant": "çok",
            "birçoğu_Pron_Quant": "birçok",
        }
        item_id = dict_item.id_
        original_attrs = calculate_phonetic_attributes(dict_item.pronunciation)
        unmodified_root_state = self.morphotactics.get_root_state(
            dict_item, original_attrs
        )

        if item_id in [
            "içeri_Noun",
            "içeri_Adj",
            "dışarı_Noun",
            "yukarı_Noun",
            "ileri_Noun",
            "yukarı_Adj",
            "şura_Noun",
            "bura_Noun",
            "ora_Noun",
        ]:
            original = StemTransition(dict_item, unmodified_root_state, original_attrs)
            # TODO: check postpositive case. Maybe it is not required.
            root_for_modified = {
                PrimaryPos.Noun: self.morphotactics.nounLastVowelDropRoot_S,
                PrimaryPos.Adjective: self.morphotactics.adjLastVowelDropRoot_S,
                PrimaryPos.PostPositive: self.morphotactics.adjLastVowelDropRoot_S,
            }.get(dict_item.primary_pos)
            if root_for_modified is None:
                raise ValueError(f"No root morpheme state found for {dict_item}")

            m = dict_item.root[:-1]
            modified = StemTransition(
                dict_item,
                root_for_modified,
                calculate_phonetic_attributes(m),
                surface=m,
            )
            modified.attrs.add(PhoneticAttribute.ExpectsConsonant)
            modified.attrs.add(PhoneticAttribute.CannotTerminate)
            return [original, modified]
        elif item_id in ["ben_Pron_Pers", "sen_Pron_Pers"]:
            original = StemTransition(dict_item, unmodified_root_state, original_attrs)
            if dict_item.lemma == "ben":
                modified = StemTransition(
                    dict_item,
                    self.morphotactics.pronPers_Mod_S,
                    calculate_phonetic_attributes("ban"),
                    surface="ban",
                )
            else:
                modified = StemTransition(
                    dict_item,
                    self.morphotactics.pronPers_Mod_S,
                    calculate_phonetic_attributes("san"),
                    surface="san",
                )
            original.attrs.add(PhoneticAttribute.UnModifiedPronoun)
            modified.attrs.add(PhoneticAttribute.ModifiedPronoun)
            return [original, modified]
        elif item_id in ["demek_Verb", "yemek_Verb"]:
            original = StemTransition(
                dict_item, self.morphotactics.vDeYeRoot_S, original_attrs
            )
            if dict_item.lemma == "demek":
                modified = StemTransition(
                    dict_item,
                    self.morphotactics.vDeYeRoot_S,
                    calculate_phonetic_attributes("di"),
                    surface="di",
                )
            else:
                modified = StemTransition(
                    dict_item,
                    self.morphotactics.vDeYeRoot_S,
                    calculate_phonetic_attributes("yi"),
                    surface="yi",
                )
            return [original, modified]
        elif item_id == "imek_Verb":
            original = StemTransition(
                dict_item, self.morphotactics.imekRoot_S, original_attrs
            )
            return [original]
        elif item_id in special_item_dict:
            original = StemTransition(
                dict_item, self.morphotactics.pronQuant_S, original_attrs
            )
            modified_root = special_item_dict[item_id]
            modified = StemTransition(
                dict_item,
                self.morphotactics.pronQuantModified_S,
                calculate_phonetic_attributes(modified_root),
                surface=modified_root,
            )
            original.attrs.add(PhoneticAttribute.UnModifiedPronoun)
            modified.attrs.add(PhoneticAttribute.ModifiedPronoun)
            return [original, modified]
        else:
            raise ValueError(
                f"Lexicon Item with special stem change cannot be handled: {dict_item}"
            )

    def add_stem_transition(self, stem_transition: "StemTransition"):
        surface_form = stem_transition.surface
        if surface_form in self.multi_stems:
            self.multi_stems[surface_form].append(stem_transition)
        elif surface_form in self.single_stems:
            existing_form = self.single_stems.get(surface_form)
            self.multi_stems[surface_form] = [existing_form, stem_transition]
            self.single_stems.pop(surface_form)
        else:
            self.single_stems[surface_form] = stem_transition
        if self.ascii_keys is not None:
            self.add_ascii_key(surface_form)

    def surfaces(self) -> list[str]:
        """The surface of every stem, such as "kitap" and "kitab"."""
        return [*self.single_stems, *self.multi_stems]

    def surfaces_with_pos(self) -> list[tuple[str, PrimaryPos, SecondaryPos]]:
        """The surface of every stem, with the parts of speech of its item."""
        transitions = [*self.single_stems.values()]
        for stems in self.multi_stems.values():
            transitions.extend(stems)
        return [
            (t.surface, t.dict_item.primary_pos, t.dict_item.secondary_pos)
            for t in transitions
        ]

    def generate_ascii_keys(self):
        self.ascii_keys = {}
        self.ascii_table_size = stem_table_size(len(self.lexicon))
        for surface_form in self.surfaces():
            self.add_ascii_key(surface_form)

    def reorder_ascii_keys(self):
        """Sorts each entry of the ASCII keys again once the lexicon has grown into a
        bigger table of Zemberek's stem map, so that they give the order of an
        analyzer made with all the items."""
        table_size = stem_table_size(len(self.lexicon))
        if table_size != self.ascii_table_size:
            self.ascii_table_size = table_size
            lexicon_size = len(self.lexicon)
            for ascii_form, similar in self.ascii_keys.items():
                ordered = java_hash_set_order(list(similar), lexicon_size)
                self.ascii_keys[ascii_form] = dict.fromkeys(ordered)

    def add_ascii_key(self, surface_form: str):
        if tr.contains_ascii_related(surface_form):
            ascii_form = tr.to_ascii(surface_form)
            similar = self.ascii_keys.setdefault(ascii_form, {})
            if surface_form not in similar:
                similar[surface_form] = None
                ordered = java_hash_set_order(list(similar), len(self.lexicon))
                self.ascii_keys[ascii_form] = dict.fromkeys(ordered)

    def remove_stem_node(self, stem_transition: "StemTransition"):
        surface_form = stem_transition.surface
        if surface_form in self.multi_stems:
            stems = self.multi_stems[surface_form]
            if stem_transition in stems:
                stems.remove(stem_transition)
            if not stems:
                self.multi_stems.pop(surface_form)
        elif (
            surface_form in self.single_stems
            and self.single_stems[surface_form].dict_item == stem_transition.dict_item
        ):
            self.single_stems.pop(surface_form)

        # if (!differentStemItems.containsEntry(stemTransition.item, stemTransition)) {
        #   differentStemItems.remove(stemTransition.item, stemTransition)

    def transitions_from_stem(self, stem: str) -> list["StemTransition"]:
        if stem in self.single_stems:
            return [self.single_stems.get(stem)]
        elif stem in self.multi_stems:
            return self.multi_stems.get(stem)
        else:
            return []

    def prefix_matches(
        self, prefix: str, ignore_diacritics: bool = False
    ) -> list["StemTransition"]:
        """The stems the word starts with, with or without diacritics if `ignore_diacritics`."""
        if not ignore_diacritics:
            matches = []
            current_string = ""
            for letter in prefix:
                current_string += letter
                matches.extend(self.transitions_from_stem(current_string))
            return matches
        if self.ascii_keys is None:
            self.generate_ascii_keys()
        ascii_prefix = tr.to_ascii(prefix)
        matches = []
        for i in range(1, len(prefix) + 1):
            stem = prefix[:i]
            ascii_stems = self.ascii_keys.get(ascii_prefix[:i])
            if ascii_stems is None:
                matches.extend(self.transitions_from_stem(stem))
                continue
            seen = dict.fromkeys(self.transitions_from_stem(stem))
            for ascii_stem in ascii_stems:
                seen.update(dict.fromkeys(self.transitions_from_stem(ascii_stem)))
            matches.extend(seen)
        return matches

    def transitions_from_item(
        self, dict_item: DictionaryItem
    ) -> list["StemTransition"]:
        if dict_item in self.different_stem_items:
            return self.different_stem_items.get(dict_item)
        transitions = self.transitions_from_stem(dict_item.root)
        return [
            transition
            for transition in transitions
            if transition.dict_item == dict_item
        ]

    def add_dict_item(self, dict_item: DictionaryItem):
        transitions = self.generate_transitions(dict_item)
        if transitions is None:
            logger.warning("Cannot generate stem transitions for %s", dict_item)
            return
        for transition in transitions:
            self.add_stem_transition(transition)
        if len(transitions) > 1 or (
            len(transitions) == 1 and dict_item.root != transitions[0].surface
        ):
            self.different_stem_items[dict_item] = transitions

    def remove_dict_item(self, dict_item: DictionaryItem):
        transitions = self.generate_transitions(dict_item)
        for transition in transitions:
            self.remove_stem_node(transition)
        if dict_item in self.different_stem_items:
            self.different_stem_items.pop(dict_item)


class TurkishMorphotactics:
    def __init__(self, lexicon: RootLexicon):
        self.lexicon = lexicon
        self.make_states()
        self.make_graph()
        self.item_root_states = {
            "değil_Verb": self.nVerbDegil_S,
            "imek_Verb": self.imekRoot_S,
            "su_Noun": self.nounSuRoot_S,
            "akarsu_Noun": self.nounSuRoot_S,
            "aksu_Noun": self.nounSuRoot_S,
            "karasu_Noun": self.nounSuRoot_S,
            "tatlısu_Noun": self.nounSuRoot_S,
            "özsu_Noun": self.nounSuRoot_S,
            "atıksu_Noun": self.nounSuRoot_S,
            "pissu_Noun": self.nounSuRoot_S,
            "bengisu_Noun": self.nounSuRoot_S,
            "öyle_Adv": self.advForVerbDeriv_ST,
            "böyle_Adv": self.advForVerbDeriv_ST,
            "şöyle_Adv": self.advForVerbDeriv_ST,
        }
        # Imported here because lexicon_cache builds on this module.
        from zeyrek.lexicon_cache import CachedLexicon, CachedStemTransitions

        if isinstance(lexicon, CachedLexicon):
            self.stem_transitions = CachedStemTransitions(self)
        else:
            self.stem_transitions = StemTransitionsMapBased(self)

    graph_files: ClassVar[tuple[Path, ...]] = (graph_source.GRAPH_PATH,)

    def make_states(self):
        """Creates the states of the graph files. Each analyzer has its own states, so
        the transitions that one analyzer adds don't change the others."""
        for path in self.graph_files:
            for statement in graph_source.read(path):
                if isinstance(statement, graph_source.State):
                    with graph_source.located(path, statement.line):
                        state = MorphemeState(
                            statement.id_,
                            self.morpheme(statement.morpheme),
                            statement.terminal,
                            statement.derivative,
                            statement.pos_root,
                        )
                    setattr(self, statement.name, state)

    def make_graph(self):
        """Adds the transitions of the graph files, in order."""
        for path in self.graph_files:
            conditions = graph_source.ConditionBuilder(
                state=self.state,
                morpheme=self.morpheme,
                item=self.lexicon.get_item_by_id,
            )
            for statement in graph_source.read(path):
                if isinstance(statement, graph_source.Transitions):
                    for source in statement.sources:
                        for transition in statement.transitions:
                            with graph_source.located(path, transition.line):
                                self.add_transition(source, transition, conditions)
                    continue
                with graph_source.located(path, statement.line):
                    if isinstance(statement, graph_source.Condition):
                        conditions.define(statement.name, statement.expression)
                    elif isinstance(statement, graph_source.Copy):
                        target = self.state(statement.target)
                        target.copy_outgoing_transitions_from(
                            self.state(statement.source)
                        )
                    elif isinstance(statement, graph_source.Remove):
                        source = self.state(statement.source)
                        source.remove_transitions_to(self.morpheme(statement.morpheme))

    def add_transition(
        self,
        source: str,
        transition: "graph_source.Transition",
        conditions: "graph_source.ConditionBuilder",
    ):
        condition = None
        if transition.condition is not None:
            condition = conditions.build(transition.condition)
        self.state(source).add(
            self.state(transition.target), transition.template, condition
        )

    def state(self, name: str) -> "MorphemeState":
        """The state of the graph with the name `name` in the graph files."""
        state = getattr(self, name, None)
        if not isinstance(state, MorphemeState):
            raise graph_source.SourceError(f"unknown state {name!r}")
        return state

    def states(self) -> list["MorphemeState"]:
        """Every state of the graph."""
        return [s for s in vars(self).values() if isinstance(s, MorphemeState)]

    @staticmethod
    def morpheme(id_: str) -> Morpheme:
        if id_ not in morphemes:
            raise graph_source.SourceError(f"unknown morpheme {id_!r}")
        return morphemes[id_]

    def get_root_state(
        self, dict_item: DictionaryItem, attrs: "set[PhoneticAttribute] | None" = None
    ):
        root_ = self.item_root_states.get(dict_item.id_)
        attrs = (
            attrs.copy()
            if attrs is not None
            else calculate_phonetic_attributes(dict_item.pronunciation)
        )
        if root_ is not None:
            return root_
        # Verbs like "aramak" drops their last vowel when  connected to "Iyor" Progressive suffix.
        # those modified roots are connected to a separate root state called self.verbRoot_VowelDrop_S.
        if PhoneticAttribute.LastLetterDropped in attrs:
            return self.verbRoot_VowelDrop_S
        if dict_item.has_attribute(RootAttribute.Reciprocal):
            return self.vImplicitRecipRoot_S
        if dict_item.has_attribute(RootAttribute.Reflexive):
            return self.vImplicitReflexRoot_S
        if dict_item.has_attribute(RootAttribute.CompoundP3sgRoot):
            return self.nounCompoundRoot_S
        if dict_item.primary_pos == PrimaryPos.Noun:
            if dict_item.secondary_pos == SecondaryPos.ProperNoun:
                return self.nounProper_S
            elif dict_item.secondary_pos == SecondaryPos.Abbreviation:
                return self.nounAbbrv_S
            elif dict_item.secondary_pos in [
                SecondaryPos.Email,
                SecondaryPos.Url,
                SecondaryPos.HashTag,
                SecondaryPos.Mention,
            ]:
                return self.nounProper_S
            elif dict_item.secondary_pos in [
                SecondaryPos.Emoticon,
                SecondaryPos.RomanNumeral,
            ]:
                return self.nounNoSuffix_S
            return self.noun_S
        elif dict_item.primary_pos == PrimaryPos.Adjective:
            return self.adjectiveRoot_ST
        elif dict_item.primary_pos == PrimaryPos.Pronoun:
            if dict_item.secondary_pos == SecondaryPos.PersonalPron:
                return self.pronPers_S
            if dict_item.secondary_pos == SecondaryPos.DemonstrativePron:
                return self.pronDemons_S
            elif dict_item.secondary_pos == SecondaryPos.QuantitivePron:
                return self.pronQuant_S
            elif dict_item.secondary_pos == SecondaryPos.QuestionPron:
                return self.pronQues_S
            elif dict_item.secondary_pos == SecondaryPos.ReflexivePron:
                return self.pronReflex_S
            else:
                return self.pronQuant_S
        elif dict_item.primary_pos == PrimaryPos.Adverb:
            return self.advRoot_ST
        elif dict_item.primary_pos == PrimaryPos.Conjunction:
            return self.conjRoot_ST
        elif dict_item.primary_pos == PrimaryPos.Question:
            return self.questionRoot_S
        elif dict_item.primary_pos == PrimaryPos.Interjection:
            return self.interjRoot_ST
        elif dict_item.primary_pos == PrimaryPos.Verb:
            return self.verbRoot_S
        elif dict_item.primary_pos == PrimaryPos.Punctuation:
            return self.puncRoot_ST
        elif dict_item.primary_pos == PrimaryPos.Determiner:
            return self.detRoot_ST
        elif dict_item.primary_pos == PrimaryPos.PostPositive:
            return self.postpRoot_ST
        elif dict_item.primary_pos == PrimaryPos.Numeral:
            return self.numeralRoot_ST
        elif dict_item.primary_pos == PrimaryPos.Duplicator:
            return self.dupRoot_ST
        else:
            return self.noun_S


class MorphemeTransition:
    """
    Represents a transition in morphotactics graph.
    :param condition: Defines the condition(s) to allow or block a graph visitor (SearchPath).
    A condition can be a single or a group of objects that has Condition interface.
    For example, if condition is HasPhoneticAttribute(LastLetterVowel), and SearchPath's last
    letter is a consonant, it cannot pass this transition.
    """

    def __init__(
        self,
        from_: MorphemeState,
        to_: MorphemeState,
        condition: "Condition | None" = None,
    ):
        self.from_ = from_
        self.to_ = to_
        self.condition = condition

    def __repr__(self):
        return f"MorphemeTransition ({self.from_.id_})-({self.to_.id_})({self.condition if self.condition else ''})"

    @property
    def condition_count(self):
        if self.condition is None:
            return 0
        else:
            return len(self.condition)


class StemTransition(MorphemeTransition):
    def __init__(
        self,
        dict_item: DictionaryItem,
        to_: MorphemeState,
        attrs: "set[PhoneticAttribute] | None" = None,
        surface: "str | None" = None,
    ):
        super().__init__(root_S, to_, None)
        if surface:
            if tr.is_upper(surface[0]):
                logger.warning(
                    "Stem transition with a capitalized surface: %s", surface
                )
        else:
            if tr.is_upper(dict_item.root[0]):
                logger.warning(
                    "Stem transition with a capitalized root: %s", dict_item.root
                )
        self.surface = surface if surface is not None else dict_item.root
        self.dict_item = dict_item
        self.attrs = (
            calculate_phonetic_attributes(dict_item.pronunciation)
            if attrs is None
            else attrs.copy()
        )

    def __str__(self):
        return f"<(Dict: {self.dict_item}):{self.surface} → {self.to_}>"

    def __repr__(self):
        return f"StemTransition({self.dict_item.id_}): {self.surface}→{self.to_.id_}"

    def __eq__(self, other):
        return (
            self.surface == other.surface
            and self.attrs == other.attrs
            and self.dict_item == other.dict_item
        )

    def __hash__(self):
        return hash((self.surface, self.dict_item, frozenset(self.attrs)))


class SuffixTransition(MorphemeTransition):
    """
    :param surface_template: this string represents the possible surface forms for this transition.
    """

    def __init__(
        self,
        from_: MorphemeState,
        to_: MorphemeState,
        surface_template: str = "",
        condition: "Condition | None" = None,
    ):
        if from_ is None or to_ is None:
            raise ValueError("Suffix transition cannot have empty from and to points")
        super().__init__(from_, to_, condition)
        self.surface_template = surface_template
        self.condition = condition
        self.parse_conditions_from_template()
        self.token_list = list(SuffixTemplateTokenizer(self.surface_template))

    def __str__(self):
        template_str = f":{self.surface_template}" if self.surface_template else ""
        return f"<{self.from_.id_}→{self.to_.id_}{template_str}>"

    def __repr__(self):
        return f"SuffixTransition({self.from_.id_}, {self.to_.id_}, '{self.surface_template}', {self.condition})"

    def __eq__(self, other):
        return (
            self.to_.id_ == other.to_.id_
            and self.surface_template == other.surface_template
            and self.from_.id_ == other.from_.id_
        )

    def __hash__(self):
        return hash((self.from_.id_, self.to_.id_, self.surface_template))

    def can_pass(self, path: "SearchPath") -> bool:
        return self.condition is None or self.condition.accept(path)

    def connect(self):
        self.from_.add_outgoing([self])
        self.to_.add_incoming([self])

    # adds vowel-consonant expectation related automatically.
    # TODO: consider moving this to morphotactics somehow.
    def parse_conditions_from_template(self):
        if not self.surface_template:
            return
        lower = tr.lower(self.surface_template)
        c = None
        first_char_is_vowel = tr.is_vowel(lower[0])
        if lower.startswith(">") or not first_char_is_vowel:
            c = not_have(PhoneticAttribute.ExpectsVowel)

        if (
            lower.startswith("+") and any(tr.is_vowel(letter) for letter in lower[1:3])
        ) or first_char_is_vowel:
            c = not_have(PhoneticAttribute.ExpectsConsonant)

        if c is not None:
            if self.condition is None:
                self.condition = c
            else:
                self.condition = c.and_(self.condition)

    def get_copy(self):
        copy = SuffixTransition(self.from_, self.to_, self.surface_template)
        copy.condition = self.condition
        return copy

    @property
    def has_surface_form(self):
        return len(self.token_list) > 0

    @property
    def last_template_token(self):
        if len(self.token_list) == 0:
            return None
        else:
            return self.token_list[-1]


class SurfaceTransition:
    def __init__(self, surface: str, lexical_transition):
        self.surface = surface
        self.lexical_transition = lexical_transition

    @property
    def is_derivative(self):
        return self.lexical_transition.to_.derivative

    @property
    def state(self):
        return self.lexical_transition.to_

    @property
    def morpheme(self):
        return self.lexical_transition.to_.morpheme

    @property
    def is_derivational_or_root(self):
        return self.state.derivative or self.state.pos_root

    def __str__(self):
        return f"{self.surface_string}{self.state.id_}"

    def to_morpheme_str(self):
        return f"{self.surface_string}{self.state.morpheme.id_}"

    @property
    def surface_string(self):
        return f"{self.surface}:" if self.surface else ""

    def __repr__(self):
        return str(self)


def generate_surface(
    transition: SuffixTransition, phonetic_attributes: set[PhoneticAttribute]
) -> str:
    root_attributes = phonetic_attributes
    root_attributes_key = None
    suffix_has_vowel = False
    result = []
    for index, token in enumerate(transition.token_list):
        if suffix_has_vowel and token.type_ in ("A_VOWEL", "I_VOWEL"):
            root_attributes_key = root_attributes_key or frozenset(root_attributes)
            phonetic_attributes = _cached_phonetic_attributes(
                "".join(result), root_attributes_key
            )
        if token.type_ == "LETTER":
            result.append(token.letter)
        elif token.type_ == "A_VOWEL":
            if index == 0 and PhoneticAttribute.LastLetterVowel in phonetic_attributes:
                continue
            if PhoneticAttribute.LastVowelBack in phonetic_attributes:
                result.append("a")
            elif PhoneticAttribute.LastVowelFrontal in phonetic_attributes:
                result.append("e")
            else:
                raise ValueError(f"Cannot generate A form from {phonetic_attributes}")
        elif token.type_ == "I_VOWEL":
            if index == 0 and PhoneticAttribute.LastLetterVowel in phonetic_attributes:
                continue
            elif PhoneticAttribute.LastVowelFrontal in phonetic_attributes:
                if PhoneticAttribute.LastVowelUnrounded in phonetic_attributes:
                    result.append("i")
                else:
                    result.append("ü")
            elif PhoneticAttribute.LastVowelBack in phonetic_attributes:
                if PhoneticAttribute.LastVowelUnrounded in phonetic_attributes:
                    result.append("ı")
                else:
                    result.append("u")
            else:
                raise ValueError(f"Cannot generate I form from {phonetic_attributes}")
        elif token.type_ == "APPEND":
            if PhoneticAttribute.LastLetterVowel in phonetic_attributes:
                result.append(token.letter)
        elif token.type_ == "DEVOICE_FIRST":
            ld = token.letter
            if PhoneticAttribute.LastLetterVoiceless in phonetic_attributes:
                ld = tr.devoice(ld)
            result.append(ld)
        elif token.type_ in ["LAST_VOICED", "LAST_NOT_VOICED"]:
            ld = token.letter
            result.append(ld)
        suffix_has_vowel = suffix_has_vowel or (
            bool(result) and result[-1] in tr.vowels_lower_set
        )
    return "".join(result)


class SuffixTemplateToken:
    def __init__(self, type_: str, letter: str, append=False):
        self.type_ = type_
        self.letter = letter
        self.append = append

    def __str__(self):
        return f"({self.type_}:{self.letter})"

    def __repr__(self):
        return str(self)


class SuffixTemplateTokenizer:
    def __init__(self, word: str):
        self.word = word
        self.pointer = 0

    def __iter__(self):
        return self

    def __next__(self):
        if self.word is None or self.pointer >= len(self.word):
            raise StopIteration
        c = self.word[self.pointer]
        c_next = 0
        self.pointer += 1
        if self.pointer < len(self.word):
            c_next = self.word[self.pointer]
        undefined = chr(0)
        if c == "+":
            self.pointer += 1
            if c_next == "I":
                return SuffixTemplateToken("I_VOWEL", undefined, True)
            elif c_next == "A":
                return SuffixTemplateToken("A_VOWEL", undefined, True)
            else:
                return SuffixTemplateToken("APPEND", c_next)
        elif c == ">":
            self.pointer += 1
            return SuffixTemplateToken("DEVOICE_FIRST", c_next)
        elif c == "~":
            self.pointer += 1
            return SuffixTemplateToken("LAST_VOICED", c_next)
        elif c == "!":
            self.pointer += 1
            return SuffixTemplateToken("LAST_NOT_VOICED", c_next)
        elif c == "I":
            return SuffixTemplateToken("I_VOWEL", undefined)
        elif c == "A":
            return SuffixTemplateToken("A_VOWEL", undefined)
        else:
            return SuffixTemplateToken("LETTER", c)


class SearchPath:
    """
    This class represents a path in morphotactics graph. During analysis many SearchPaths are created
    and surviving paths are used for generating analysis results.
    :param tail: letters left to parse
    """

    def __init__(
        self,
        tail: str,
        current_state: MorphemeState,
        transitions: list[SurfaceTransition],
        phonetic_attributes: set[PhoneticAttribute],
        terminal: bool,
    ):
        self.tail = tail
        self.current_state = current_state
        self.transitions = transitions
        self.phonetic_attributes = phonetic_attributes
        self.terminal = terminal
        self.contains_derivation = False
        self.contains_suffix_with_surface = False

    @classmethod
    def initial(cls, stem_transition: StemTransition, tail: str) -> "SearchPath":
        morphemes_ = []
        root_ = SurfaceTransition(stem_transition.surface, stem_transition)
        morphemes_.append(root_)
        return cls(
            tail,
            stem_transition.to_,
            morphemes_,
            set(stem_transition.attrs),
            stem_transition.to_.terminal,
        )

    def __str__(self):
        st = self.stem_transition
        morpheme_str = " + ".join([str(tran) for tran in self.transitions])
        return f"<({st.dict_item.id_})(-{self.tail})({morpheme_str})>"

    def __repr__(self):
        return f"SearchPath({self.dict_item.id_}) (-{self.tail})({self.transitions})"

    def copy(
        self,
        surface_node: SurfaceTransition,
        pa: "set[PhoneticAttribute] | None" = None,
        consume_tail: bool = True,
    ) -> "SearchPath":
        """The path after one more suffix. Unless `consume_tail` is false, as when
        generating a word, the suffix's letters are taken off the tail."""
        phonetic_attributes = (
            calculate_phonetic_attributes(
                surface_node.surface, tuple(self.phonetic_attributes)
            )
            if pa is None
            else pa
        )
        is_terminal = surface_node.state.terminal
        hist = self.transitions[:]
        hist.append(surface_node)
        new_tail = self.tail[len(surface_node.surface) :] if consume_tail else self.tail
        path = SearchPath(
            new_tail, surface_node.state, hist, phonetic_attributes.copy(), is_terminal
        )
        path.contains_suffix_with_surface = (
            self.contains_suffix_with_surface or len(surface_node.surface) > 0
        )
        path.contains_derivation = (
            self.contains_derivation or surface_node.state.derivative
        )
        return path

    @property
    def stem_transition(self) -> StemTransition:
        return self.transitions[0].lexical_transition

    @property
    def previous_state(self) -> "MorphemeState | None":
        if len(self.transitions) < 2:
            return None
        return self.transitions[-2].state

    @property
    def is_terminal(self) -> bool:
        return self.terminal

    def has_dictionary_item(self, dict_item: DictionaryItem) -> bool:
        return self.stem_transition.dict_item == dict_item

    @property
    def last_transition(self) -> SurfaceTransition:
        return self.transitions[-1]

    @property
    def dict_item(self) -> DictionaryItem:
        return self.stem_transition.dict_item
