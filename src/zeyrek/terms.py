"""
Names of Zemberek's morphemes in three grammar traditions, for `ReadableFormatter`.

- Leipzig: the abbreviations of the Leipzig Glossing Rules. Where the rules have none,
  an abbreviation common in glossed Turkish and Turkic examples, from the list of
  glossing abbreviations on Wikipedia: AOR, EVID, ABIL, NEC, OPT, EQU, DIM, PROP,
  PRIV, SIM, AGT, VBLZ, CEL, CONT, APRX.
- Turkish: the terms of Turkish school grammar and the Türk Dil Kurumu (TDK).
- Russian: the terms of Russian Turkology, after A. N. Kononov, «Грамматика
  современного турецкого литературного языка», and I. V. Shcheka,
  «Практическая грамматика турецкого языка».

Some morphemes are named by the context they are in; see `ReadableFormatter`.
"""

from typing import NamedTuple


class Term(NamedTuple):
    leipzig: str
    turkish: str
    russian: str


TERMS: dict[str, Term] = {
    # Parts of speech. Leipzig glosses the stem with the lemma instead, except for
    # the question particle, glossed Q.
    "Root": Term("ROOT", "kök", "корень"),
    "Noun": Term("N", "isim", "сущ."),
    "Adj": Term("ADJ", "sıfat", "прил."),
    "Verb": Term("V", "fiil", "гл."),
    "Pron": Term("PRO", "zamir", "мест."),
    "Adv": Term("ADV", "zarf", "нареч."),
    "Conj": Term("CONJ", "bağlaç", "союз"),
    "Punc": Term("PUNCT", "noktalama işareti", "знак препинания"),
    "Ques": Term("Q", "soru eki", "вопр. частица"),
    "Postp": Term("POST", "edat", "послелог"),
    "Det": Term("DET", "belirtme sıfatı", "определитель"),
    "Num": Term("NUM", "sayı", "числ."),
    "Dup": Term("DUP", "ikileme", "парное слово"),
    "Interj": Term("INTJ", "ünlem", "межд."),
    # Person and number. On a noun, the plural; see NUMBER_TERMS. In Russian, the
    # predicative affix, or the personal affix after -dı, -sa and the imperative.
    "A1sg": Term("1SG", "1. tekil kişi eki", "аффикс сказуемости 1 л. ед. ч."),
    "A2sg": Term("2SG", "2. tekil kişi eki", "аффикс сказуемости 2 л. ед. ч."),
    "A3sg": Term("3SG", "3. tekil kişi eki", "аффикс сказуемости 3 л. ед. ч."),
    "A1pl": Term("1PL", "1. çoğul kişi eki", "аффикс сказуемости 1 л. мн. ч."),
    "A2pl": Term("2PL", "2. çoğul kişi eki", "аффикс сказуемости 2 л. мн. ч."),
    "A3pl": Term("3PL", "3. çoğul kişi eki", "аффикс сказуемости 3 л. мн. ч."),
    # Possession.
    "Pnon": Term("NPOSS", "iyelik eki yok", "без аффикса принадлежности"),
    "P1sg": Term(
        "1SG.POSS", "1. tekil kişi iyelik eki", "аффикс принадлежности 1 л. ед. ч."
    ),
    "P2sg": Term(
        "2SG.POSS", "2. tekil kişi iyelik eki", "аффикс принадлежности 2 л. ед. ч."
    ),
    "P3sg": Term(
        "3SG.POSS", "3. tekil kişi iyelik eki", "аффикс принадлежности 3 л. ед. ч."
    ),
    "P1pl": Term(
        "1PL.POSS", "1. çoğul kişi iyelik eki", "аффикс принадлежности 1 л. мн. ч."
    ),
    "P2pl": Term(
        "2PL.POSS", "2. çoğul kişi iyelik eki", "аффикс принадлежности 2 л. мн. ч."
    ),
    "P3pl": Term(
        "3PL.POSS", "3. çoğul kişi iyelik eki", "аффикс принадлежности 3 л. мн. ч."
    ),
    # Cases.
    "Nom": Term("NOM", "yalın hâl", "основной падеж"),
    "Dat": Term("DAT", "yönelme hâli eki", "дательный падеж"),
    "Acc": Term("ACC", "belirtme hâli eki", "винительный падеж"),
    "Abl": Term("ABL", "ayrılma hâli eki", "исходный падеж"),
    "Loc": Term("LOC", "bulunma hâli eki", "местный падеж"),
    "Ins": Term("INS", "vasıta hâli eki", "аффиксальная форма послелога ile"),
    "Gen": Term("GEN", "ilgi hâli eki", "родительный падеж"),
    "Equ": Term("EQU", "eşitlik hâli eki", "аффикс -ca (экватив)"),
    # Derivation from nouns and adjectives.
    "Dim": Term("DIM", "küçültme eki", "уменьшительный аффикс"),
    "Ness": Term("NMLZ", "isimden isim yapım eki", "словообразовательный аффикс"),
    "With": Term("PROP", "isimden sıfat yapım eki", "аффикс обладания"),
    "Without": Term("PRIV", "isimden sıfat yapım eki", "аффикс лишённости"),
    "Related": Term("ADJ", "isimden sıfat yapım eki", "словообразовательный аффикс"),
    "JustLike": Term("SIM", "benzerlik eki", "аффикс уподобления"),
    "Rel": Term("REL", "aitlik eki", "аффикс отношения"),
    "Agt": Term("AGT", "isimden isim yapım eki", "аффикс имени деятеля"),
    "Become": Term("VBLZ", "isimden fiil yapım eki", "словообразовательный аффикс"),
    "Acquire": Term("VBLZ", "isimden fiil yapım eki", "словообразовательный аффикс"),
    "Ly": Term("ADV", "isimden zarf yapım eki", "словообразовательный аффикс"),
    # Voice and the compound verbs.
    "Caus": Term("CAUS", "ettirgen çatı eki", "понудительный залог"),
    "Recip": Term("RECP", "işteş çatı eki", "взаимно-совместный залог"),
    "Reflex": Term("REFL", "dönüşlü çatı eki", "возвратный залог"),
    "Pass": Term("PASS", "edilgen çatı eki", "страдательный залог"),
    "Able": Term("ABIL", "yeterlilik fiili", "форма возможности"),
    "Unable": Term("NEG.ABIL", "yeterlilik fiilinin olumsuzu", "форма невозможности"),
    "Hastily": Term("CEL", "tezlik fiili", "форма быстроты действия"),
    "EverSince": Term("CONT", "sürerlik fiili", "форма длительности действия"),
    "Repeat": Term("CONT", "sürerlik fiili", "форма длительности действия"),
    "Stay": Term("CONT", "sürerlik fiili", "форма длительности действия"),
    "Start": Term("CONT", "sürerlik fiili", "форма длительности действия"),
    "Almost": Term("APRX", "yaklaşma fiili", "форма близости действия"),
    # Verbal nouns.
    "Inf1": Term("INF", "isim-fiil eki", "инфинитив"),
    "Inf2": Term("NMLZ", "isim-fiil eki", "имя действия"),
    "Inf3": Term("NMLZ", "isim-fiil eki", "имя действия"),
    "ActOf": Term("NMLZ", "fiilden isim yapım eki", "словообразовательный аффикс"),
    "NotState": Term(
        "NEG.NMLZ", "fiilden isim yapım eki", "словообразовательный аффикс"
    ),
    # Participles.
    "PresPart": Term("PTCP", "sıfat-fiil eki", "причастие"),
    "PastPart": Term("PST.PTCP", "sıfat-fiil eki", "причастие"),
    "NarrPart": Term("PRF.PTCP", "sıfat-fiil eki", "причастие"),
    "FutPart": Term("FUT.PTCP", "sıfat-fiil eki", "причастие"),
    "AorPart": Term("AOR.PTCP", "sıfat-fiil eki", "причастие"),
    "FeelLike": Term("DES.PTCP", "sıfat-fiil eki", "причастие"),
    # Converbs.
    "AsIf": Term("CVB", "zarf-fiil eki", "деепричастие"),
    "While": Term("CVB", "zarf-fiil eki", "деепричастие"),
    "When": Term("CVB", "zarf-fiil eki", "деепричастие"),
    "SinceDoingSo": Term("CVB", "zarf-fiil eki", "деепричастие"),
    "AsLongAs": Term("CVB", "zarf-fiil eki", "деепричастие"),
    "ByDoingSo": Term("CVB", "zarf-fiil eki", "деепричастие"),
    "Adamantly": Term("CVB", "zarf-fiil eki", "деепричастие"),
    "AfterDoingSo": Term("CVB", "zarf-fiil eki", "деепричастие"),
    "WithoutHavingDoneSo": Term("NEG.CVB", "zarf-fiil eki", "деепричастие"),
    "WithoutBeingAbleToHaveDoneSo": Term(
        "NEG.ABIL.CVB", "zarf-fiil eki", "деепричастие"
    ),
    # A change of the part of speech without a suffix. Turkish and Russian write it
    # as an arrow to the new part of speech, or as the copula; Leipzig leaves it out.
    "Zero": Term("ZERO", "eksiz türetme", "безаффиксное словообразование"),
    # Tense, mood and the copula.
    "Cop": Term("COP", "ek-fiilin geniş zamanı", "аффикс сказуемости 3 л."),
    "Neg": Term("NEG", "olumsuzluk eki", "аффикс отрицания"),
    "Pres": Term("PRS", "geniş zaman", "настоящее время"),
    "Past": Term("PST", "görülen geçmiş zaman eki", "прошедшее категорическое время"),
    "Narr": Term("EVID", "öğrenilen geçmiş zaman eki", "прошедшее время на -mış"),
    "Cond": Term("COND", "şart birleşik zamanı", "связка ise"),
    "Prog1": Term("PROG", "şimdiki zaman eki", "настоящее время на -yor"),
    "Prog2": Term("PROG", "şimdiki zaman eki", "настоящее время на -makta"),
    "Aor": Term("AOR", "geniş zaman eki", "настояще-будущее время"),
    "Fut": Term("FUT", "gelecek zaman eki", "будущее категорическое время"),
    "Imp": Term("IMP", "emir kipi eki", "повелительное наклонение"),
    "Opt": Term("OPT", "istek kipi eki", "желательное наклонение"),
    "Desr": Term("COND", "dilek-şart kipi eki", "условное наклонение"),
    "Neces": Term("NEC", "gereklilik kipi eki", "долженствовательное наклонение"),
}

# The plural on a noun, a pronoun or an adjective: "kitap-lar".
NUMBER_TERMS = Term("PL", "çokluk eki", "аффикс мн. ч.")

# The past, the evidential and the conditional of the copula, after a noun
# ("güzel-di") or after another tense ("gel-miş-ti", "gel-iyor-sa").
COPULA_AFTER_NOUN = {
    "Past": Term("PST", "ek-fiilin görülen geçmiş zamanı", "связка idi"),
    "Narr": Term("EVID", "ek-fiilin öğrenilen geçmiş zamanı", "связка imiş"),
    "Cond": Term("COND", "ek-fiilin şartı", "связка ise"),
}
COPULA_AFTER_TENSE = {
    "Past": Term("PST", "hikâye birleşik zamanı", "связка idi"),
    "Narr": Term("EVID", "rivayet birleşik zamanı", "связка imiş"),
    "Cond": Term("COND", "şart birleşik zamanı", "связка ise"),
}

# Proper nouns are named in Turkish and Russian.
PROPER_NOUN = Term("N", "özel isim", "имя собств.")
COPULA = Term("COP", "ek-fiil", "связка")
