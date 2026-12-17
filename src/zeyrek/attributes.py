import functools
from enum import Enum, auto
from typing import NamedTuple

from zeyrek import tr


class PrimaryPos(Enum):
    Noun = "Noun"
    Adjective = "Adj"
    Adverb = "Adv"
    Conjunction = "Conj"
    Interjection = "Interj"
    Verb = "Verb"
    Pronoun = "Pron"
    Numeral = "Num"
    Determiner = "Det"
    PostPositive = "Postp"
    Question = "Ques"
    Duplicator = "Dup"
    Punctuation = "Punc"
    Unknown = "Unk"


primary_pos_set = {pos.value for pos in list(PrimaryPos)}


class SecondaryPos(Enum):
    UnknownSec = "Unk"
    DemonstrativePron = "Demons"
    Time = "Time"
    QuantitivePron = "Quant"
    QuestionPron = "Ques"
    ProperNoun = "Prop"
    PersonalPron = "Pers"
    ReflexivePron = "Reflex"
    NONE = None
    Ordinal = "Ord"
    Cardinal = "Card"
    Percentage = "Percent"
    Ratio = "Ratio"
    Range = "Range"
    Real = "Real"
    Distribution = "Dist"
    Clock = "Clock"
    Date = "Date"
    Email = "Email"
    Url = "Url"
    Mention = "Mention"
    HashTag = "HashTag"
    Emoticon = "Emoticon"
    RomanNumeral = "RomanNumeral"
    RegularAbbreviation = "RegAbbrv"
    Abbreviation = "Abbrv"

    # Below POS information is for Oflazer compatibility.
    # They indicate that words before Post positive words should end with certain suffixes.
    PCDat = "PCDat"
    PCAcc = "PCAcc"
    PCIns = "PCIns"
    PCNom = "PCNom"
    PCGen = "PCGen"
    PCAbl = "PCAbl"


secondary_pos_set = {
    "Unk",
    "Demons",
    "Time",
    "Quant",
    "Ques",
    "Prop",
    "Pers",
    "Reflex",
    "None",
    "Ord",
    "Card",
    "Percent",
    "Ratio",
    "Range",
    "Real",
    "Dist",
    "Clock",
    "Date",
    "Email",
    "Url",
    "Mention",
    "HashTag",
    "Emoticon",
    "RomanNumeral",
    "RegAbbrv",
    "Abbrv",
    "PCDat",
    "PCAcc",
    "PCIns",
    "PCNom",
    "PCGen",
    "PCAbl",
}


class PosInfo(NamedTuple):
    primary_pos: PrimaryPos
    secondary_pos: SecondaryPos = SecondaryPos.NONE


class RootAttribute(Enum):
    """This represents attributes of roots."""

    # Generally Present tense (Aorist) suffix has the form [Ir]; such as gel-ir, bul-ur, kapat-ır.
    # But for most verbs with single syllable and compound verbs it forms as [Ar].
    # Such as yap-ar, yet-er, hapsed-er. There are exceptions for this case, such as "var-ır".
    # Below two represents the attributes for clearing the ambiguity. These attributes do not
    # modify the root form.
    Aorist_I = auto()
    Aorist_A = auto()

    # If a verb ends with a vowel and Progressive suffix [Iyor] appended, last vowel of the root
    # form drops. Such as "ara → ar-ıyor" "ye → y-iyor".
    # This also applies to suffixes, such as Negative "mA" suffix. "yap-ma → yap-m-ıyor".
    # But suffix case is handled during graph generation.

    # This attribute is added automatically.
    # TODO: This may be combined with LastVowelDrop or changed as LastLetterDrop.
    ProgressiveVowelDrop = auto()

    # For verbs that ends with a vowel or letter "l" Passive voice suffix fors as [+In] and [+InIl].
    # ara-n, ara-nıl and "sarıl-ın-an".
    # For other verbs [+nIl] is used. Such as ser-il, yap-ıl, otur-ul.

    # This attribute is added automatically.
    # TODO: [+nIl] may be changed to [+Il]
    Passive_In = auto()

    # For verbs that has more than one syllable and end with a vowel or letters "l" or "r",
    # Causative suffix form as [t]. Such as: ara-t, oku-t, getir-t, doğrul-t, bağır-t
    # Otherwise it forms as [tIr]. Such as: ye-dir, sat-tır, dol-dur, seyret-tir

    # This attribute is added automatically.
    Causative_t = auto()

    # If last letter of a word or suffix is a stop consonant (tr: süreksiz sert sessiz), and a
    # suffix that starts with a vowel is appended to that word, last letter changes.
    # This is called voicing. Changes are p-b, ç-c, k-ğ, t-d, g-ğ.
    # Such as kitap → kitab-a, pabuç → pabuc-u, cocuk → cocuğ-a, hasat → hasad-ı

    # It also applies to some verbs: et→ed-ecek. But for verb roots, only ‘t’ endings are voiced.
    # And most suffixes: elma-cık→elma-cığ-ı, yap-acak→yap-acağ-ım.

    # When a word ends with ‘nk‘, then ‘k’ changes to ‘g’ instead of ‘ğ’.
    # Such as cenk → ceng-e, çelenk → çeleng-i

    # For some loan words, g-ğ change occurs. psikolog → psikoloğ-a

    # Usually if the word has only one syllable, rule does not apply.
    # Such as turp → turp-u, kat → kat-a, kek → kek-e, küp → küp-üm.
    # But this rule has some exceptions as well: harp → harb-e

    # Some multi syllable words also do not obey this rule.
    # Such as taksirat → taksirat-ı, kapat → kapat-ın
    Voicing = auto()

    # NoVoicing attribute is only used for explicitly marking a word in the dictionary
    # that should not have automatic Voicing attribute. So after a DictionaryItem is created
    # only checking Voicing attribute is enough.
    NoVoicing = auto()

    # For some loan words, suffix vowel harmony rules does not apply. This usually happens in some
    # loan words. Such as saat-ler and alkol-ü
    InverseHarmony = auto()

    # When a suffix that starts with a vowel is added to some words, last letter is doubled.
    # Such as hat → hat-tı

    # If last letter is also changed by the appended suffix, transformed letter is repeated.
    # Such as ret → red-di
    Doubling = auto()

    # Last vowel before the last consonant drops in some words when a suffix starting with a vowel
    # is appended.
    # ağız → ağz-a, burun → burn-um, zehir → zehr-e.

    # Some words have this property optionally. Both omuz → omuz-a, omz-a are valid. Sometimes
    # different meaning of the words effect the outcome such as oğul-u and oğl-u. In first case
    # "oğul" means "group of bees", second means "son".

    # Some verbs obeys this rule. kavur → kavr-ul. But it only happens for passive suffix.
    # It does not apply to other suffixes. Such as kavur→kavur-acak, not kavur-kavracak

    # In spoken conversation, some vowels are dropped too but those are grammatically incorrect.
    # Such as içeri → içeri-de (not ‘içerde’), dışarı → dışarı-da (not ‘dışarda’)

    # When a vowel is dropped, the form of the suffix to be appended is determined by the original
    # form of the word, not the form after vowel is dropped.
    # Such as nakit → nakd-e, lütuf → lütf-un.

    # If we were to apply the vowel harmony rule after the vowel is dropped,
    # it would be nakit → nakd-a and lütuf → lütf-ün, which are not correct.
    LastVowelDrop = auto()

    # This is for marking compound words that ends with third person possesive  suffix P3sg [+sI].
    # Such as aşevi, balkabağı, zeytinyağı.

    # These compound words already contains a suffix so their handling is different than other
    # words. For example some suffixes changes the for of the root.
    # Such as zeytinyağı → zeytinyağ-lar-ı atkuyruğu → atkuyruklu
    CompoundP3sg = auto()

    # No suffix can be appended to this.
    # TODO: this is not yet used. But some words are marked in dictionary.
    NoSuffix = auto()

    # Some Compound words adds `n` instead of `y` when used with some suffixes. Such as `Boğaziçi-ne` not `Boğaziçi-ye`
    # TODO: this is not yet used. But some words are marked in dictionary.
    NounConsInsert_n = auto()

    # This attribute is used for formatting a word. If this is used, when a suffix is added to a Proper noun, no single
    # quote is used as a separator. Such as "Türkçenin" not "Türkçe'nin"
    NoQuote = auto()

    # Some compound nouns cannot be used in root form. For example zeytinyağı -> zeytinyağ. For preventing
    # false positives this attribute is added to the zeytinyağ form of the word. So that representing state cannot
    # be terminal.
    # This is added automatically.
    CompoundP3sgRoot = auto()

    # This is for marking reflexive verbs. Reflexive suffix [+In] can only be added to some verbs.
    # TODO: This is defined but not used in morphotactics.
    Reflexive = auto()

    # This is for marking reflexive verbs. Reciprocal suffix [+Iş, +yIş] can only be added to some
    # verbs.
    # TODO: Reciprocal suffix is commented out in morphotactics and reciprocal verbs are added with suffixes.
    # Such as boğuşmak [A:Reciprocal]
    Reciprocal = auto()
    # if a verb cannot be reciprocal.
    NonReciprocal = auto()

    # for items that are not in official TDK dictionary
    Ext = auto()

    # for items that are added to system during runtime
    Runtime = auto()

    # For dummy items. Those are created when processing compound items.
    Dummy = auto()

    # -------------- Experimental attributes.
    ImplicitDative = auto()

    # It contains plural meaning implicitly so adding an external plural suffix is erroneous.
    # This usually applies to arabic loan words. Such as ulema, hayvanat et.
    ImplicitPlural = auto()
    ImplicitP1sg = auto()
    ImplicitP2sg = auto()
    FamilyMember = auto()  # annemler etc.
    PronunciationGuessed = auto()

    # This means word is only used in informal language.
    # Some applications may want to analyze them with a given informal dictionary.
    # Examples: kanka, beyfendi, mütahit, antreman, bilimum, gaste, aliminyum, tırt, tweet
    Informal = auto()

    # The word is lowercased with English rules, so "AIDS" has the root "aids", not
    # "aıds". Its stems also accept the Turkish spellings, "aıds".
    LocaleEn = auto()

    # Vulgar, profane or obscene words and severe slurs. They are analyzed and pass
    # the spell check, but aren't suggested as corrections.
    Vulgar = auto()

    # A word from Arabic that ended in ʿayn, whose P3sg can also be [I], the older
    # spelling: cami → camii, sanayi → sanayii. TDK now writes camisi, sanayisi.
    P3sgWithoutS = auto()

    # This is used for temporary DictionaryItems created for words that cannot be analyzed.
    Unknown = 0


RootAttribute_set = {x.name: x for x in list(RootAttribute)}


class PhoneticAttribute(Enum):
    # Turkish vowels are: [a, e, ı, i, o, ö, u, ü]
    # Turkish consonants are: [b, c, ç, d, f, g, ğ, h, j, k, l, m, n, p, r, s, ş, t, v, y, z]
    HasVowel = auto()
    HasNoVowel = auto()
    LastLetterVowel = auto()
    LastLetterConsonant = auto()

    # Turkish Frontal vowels are: [e, i, ö, ü]
    LastVowelFrontal = auto()
    # Back vowels are: [a, ı, o, u]
    LastVowelBack = auto()
    # Rounded vowels are: [o, u, ö, ü]
    LastVowelRounded = auto()
    # Unrounded vowels are: [a, e, ı, i]
    LastVowelUnrounded = auto()
    # Turkish voiceless consonants are [ç, f, h, k, p, s, ş, t]
    LastLetterVoiceless = auto()
    # Turkish voiced consonants are [b, c, d, g, ğ, h, j, l, m, n, r, v, y, z]
    LastLetterVoiced = auto()

    # Turkish Voiceless stop consonants are: [ç, k, p, t]. Voiced stop consonants are [b, c, d, g, ğ]
    LastLetterVoicelessStop = auto()
    LastLetterVoicedStop = auto()
    FirstLetterVowel = auto()
    FirstLetterConsonant = auto()

    # ---- experimental -----
    ExpectsVowel = auto()
    ExpectsConsonant = auto()
    ModifiedPronoun = auto()  # ben,sen -> ban, san form.
    UnModifiedPronoun = auto()  # ben,sen -> ben, sen form.
    # for verbs that and with a vowel and to connect `iyor` progressive tense suffix.
    LastLetterDropped = auto()
    CannotTerminate = auto()


no_vowel_attrs = [
    PhoneticAttribute.LastLetterConsonant,
    PhoneticAttribute.FirstLetterConsonant,
    PhoneticAttribute.HasNoVowel,
]

# What a surface without vowels, such as "-m", doesn't take from the one before it.
not_inherited_attrs = {
    PhoneticAttribute.LastLetterVowel,
    PhoneticAttribute.FirstLetterVowel,
    PhoneticAttribute.LastLetterVoiceless,
    PhoneticAttribute.LastLetterVoicelessStop,
    PhoneticAttribute.ExpectsConsonant,
    PhoneticAttribute.ExpectsVowel,
}


def calculate_phonetic_attributes(
    word: str, predecessor_attrs: "tuple[PhoneticAttribute] | None" = None
) -> set[PhoneticAttribute]:
    # Callers modify the returned set, so each one gets its own copy of the cached value.
    return set(_cached_phonetic_attributes(word, predecessor_attrs))


@functools.lru_cache(maxsize=128, typed=False)
def _cached_phonetic_attributes(
    word: str, predecessor_attrs: "tuple[PhoneticAttribute] | None" = None
) -> frozenset[PhoneticAttribute]:
    p_attrs = set() if predecessor_attrs is None else set(predecessor_attrs)
    # the word should be in lower case
    if len(word) == 0:
        return frozenset(p_attrs)
    result = set()
    last_letter = word[-1]
    if last_letter in tr.vowels_lower_set:
        result.add(PhoneticAttribute.LastLetterVowel)
        last_vowel = last_letter
    else:
        result.add(PhoneticAttribute.LastLetterConsonant)
        if last_letter in tr.consonants_voiceless_set:
            result.add(PhoneticAttribute.LastLetterConsonant)
            result.add(PhoneticAttribute.LastLetterVoiceless)
            if last_letter in tr.consonants_voiceless_stop_set:
                result.add(PhoneticAttribute.LastLetterVoicelessStop)
        last_vowel = tr.get_last_vowel(word)
    if last_vowel is not None:
        if last_vowel in tr.vowels_back_set:
            result.add(PhoneticAttribute.LastVowelBack)
        else:
            result.add(PhoneticAttribute.LastVowelFrontal)
        if last_vowel in tr.vowels_rounded_set:
            result.add(PhoneticAttribute.LastVowelRounded)
        else:
            result.add(PhoneticAttribute.LastVowelUnrounded)
    if word[0] in tr.vowels_lower_set:
        result.add(PhoneticAttribute.FirstLetterVowel)
    else:
        result.add(PhoneticAttribute.FirstLetterConsonant)
    if last_vowel is None:
        result.update(p_attrs - not_inherited_attrs)
        result.update(no_vowel_attrs)

    return frozenset(result)


def parse_attr_data(data: str) -> set[RootAttribute]:
    attrs = set()
    tokens = [_.strip() for _ in data.split(",")]
    for s in tokens:
        if s not in RootAttribute_set:
            raise ValueError(f"Unrecognized attribute data {s} in data chunk:{data}")
        root_attribute = RootAttribute_set.get(s)
        attrs.add(root_attribute)
    return attrs


COMPOUND_VERBS = {
    *("başvur", "dışavur", "usavur"),
    *("elver", "sözver", "yerver", "boşver", "koyver", "koyuver", "salıver", "deyiver"),
    *("devral", "feyzal", "satınal", "yeral", "yapadur"),
}


def is_compound_verb(stem: str) -> bool:
    """
    Whether a verb stem is a compound with a verb of one syllable, such as "başvur". Its
    causative is the one of that verb, "başvurdur", not "başvurt".
    """
    return stem.endswith(("ol", "gel", "kal", "gör", "bul")) or stem in COMPOUND_VERBS


def infer_morphemic_attributes(
    word: str,
    pos_data,
    attrs: "set[RootAttribute] | None" = None,
    root: str | None = None,
) -> set[RootAttribute]:
    """Adds the attributes that the pronunciation `word` implies to `attrs`. `root` is
    the word as it's written, if that differs."""
    result = attrs if attrs is not None else set()
    written_last = (root or word)[-1]
    # "antique" is read "antik", but has no written letter to soften.
    can_soften = tr.voice(written_last) != written_last
    last = word[-1]
    last_char_is_vowel = tr.is_vowel(last)
    vowel_count = tr.vowel_count(word)
    if pos_data.primary_pos == PrimaryPos.Verb:
        #  if a verb ends with a wovel, and -Iyor suffix is appended, last vowel drops.
        if last_char_is_vowel:
            result.add(RootAttribute.ProgressiveVowelDrop)
            result.add(RootAttribute.Passive_In)
        # if verb has more than 1 syllable and there is no Aorist_A label, add Aorist_I.
        if vowel_count > 1 and RootAttribute.Aorist_A not in result:
            result.add(RootAttribute.Aorist_I)
        # if verb has 1 syllable and there is no Aorist_I label, add Aorist_A
        if vowel_count == 1 and RootAttribute.Aorist_I not in result:
            result.add(RootAttribute.Aorist_A)
        if last == "l":
            result.add(RootAttribute.Passive_In)
        if last_char_is_vowel or (
            last in ["l", "r"] and vowel_count > 1 and not is_compound_verb(word)
        ):
            result.add(RootAttribute.Causative_t)
    elif pos_data.primary_pos in (
        PrimaryPos.Noun,
        PrimaryPos.Adjective,
        PrimaryPos.Duplicator,
        PrimaryPos.Numeral,
    ):
        # if a noun, adjective or numeral has more than one syllable and last letter is a stop consonant, add voicing.
        if (
            vowel_count > 1
            and can_soften
            and tr.is_voiceless_stop_consonant(last)
            and pos_data.secondary_pos
            not in [SecondaryPos.ProperNoun, SecondaryPos.Abbreviation]
            and RootAttribute.NoVoicing not in result
            and RootAttribute.InverseHarmony not in result
        ):
            result.add(RootAttribute.Voicing)
        if word.endswith("nk") or (word.endswith("og") and vowel_count > 1):
            if (
                can_soften
                and RootAttribute.NoVoicing not in result
                and pos_data.secondary_pos
                not in [
                    SecondaryPos.ProperNoun,
                    SecondaryPos.Abbreviation,
                ]
            ):
                result.add(RootAttribute.Voicing)
        elif vowel_count < 2 and RootAttribute.Voicing not in result:
            result.add(RootAttribute.NoVoicing)
    return result
