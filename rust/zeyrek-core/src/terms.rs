//! Names of morphemes in three grammar traditions, for the readable formatter.
//!
//! [`TERMS`] has the [`Term`] of each morpheme id. [`COPULA_AFTER_TENSE`] and
//! [`COPULA_AFTER_NOUN`] have the terms of the copula's suffixes after a tense and
//! after a noun that becomes a verb. [`NUMBER_TERMS`] names an agreement suffix after
//! a noun, [`PROPER_NOUN`] names the part of speech of a proper noun, and [`COPULA`]
//! names the copula. [`find`] returns the term of an id in one of the tables.
//!
//! The terms are the same as in `zeyrek/terms.py`. The formatter parity tests
//! compare the strings both write.

/// A morpheme's name in the Leipzig Glossing Rules, Turkish school grammar and
/// Russian Turkology.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Term {
    pub leipzig: &'static str,
    pub turkish: &'static str,
    pub russian: &'static str,
}

/// The term of each morpheme id.
pub const TERMS: [(&str, Term); 94] = [
    (
        "Root",
        Term {
            leipzig: "ROOT",
            turkish: "kök",
            russian: "корень",
        },
    ),
    (
        "Noun",
        Term {
            leipzig: "N",
            turkish: "isim",
            russian: "сущ.",
        },
    ),
    (
        "Adj",
        Term {
            leipzig: "ADJ",
            turkish: "sıfat",
            russian: "прил.",
        },
    ),
    (
        "Verb",
        Term {
            leipzig: "V",
            turkish: "fiil",
            russian: "гл.",
        },
    ),
    (
        "Pron",
        Term {
            leipzig: "PRO",
            turkish: "zamir",
            russian: "мест.",
        },
    ),
    (
        "Adv",
        Term {
            leipzig: "ADV",
            turkish: "zarf",
            russian: "нареч.",
        },
    ),
    (
        "Conj",
        Term {
            leipzig: "CONJ",
            turkish: "bağlaç",
            russian: "союз",
        },
    ),
    (
        "Punc",
        Term {
            leipzig: "PUNCT",
            turkish: "noktalama işareti",
            russian: "знак препинания",
        },
    ),
    (
        "Ques",
        Term {
            leipzig: "Q",
            turkish: "soru eki",
            russian: "вопр. частица",
        },
    ),
    (
        "Postp",
        Term {
            leipzig: "POST",
            turkish: "edat",
            russian: "послелог",
        },
    ),
    (
        "Det",
        Term {
            leipzig: "DET",
            turkish: "belirtme sıfatı",
            russian: "определитель",
        },
    ),
    (
        "Num",
        Term {
            leipzig: "NUM",
            turkish: "sayı",
            russian: "числ.",
        },
    ),
    (
        "Dup",
        Term {
            leipzig: "DUP",
            turkish: "ikileme",
            russian: "парное слово",
        },
    ),
    (
        "Interj",
        Term {
            leipzig: "INTJ",
            turkish: "ünlem",
            russian: "межд.",
        },
    ),
    (
        "A1sg",
        Term {
            leipzig: "1SG",
            turkish: "1. tekil kişi eki",
            russian: "аффикс сказуемости 1 л. ед. ч.",
        },
    ),
    (
        "A2sg",
        Term {
            leipzig: "2SG",
            turkish: "2. tekil kişi eki",
            russian: "аффикс сказуемости 2 л. ед. ч.",
        },
    ),
    (
        "A3sg",
        Term {
            leipzig: "3SG",
            turkish: "3. tekil kişi eki",
            russian: "аффикс сказуемости 3 л. ед. ч.",
        },
    ),
    (
        "A1pl",
        Term {
            leipzig: "1PL",
            turkish: "1. çoğul kişi eki",
            russian: "аффикс сказуемости 1 л. мн. ч.",
        },
    ),
    (
        "A2pl",
        Term {
            leipzig: "2PL",
            turkish: "2. çoğul kişi eki",
            russian: "аффикс сказуемости 2 л. мн. ч.",
        },
    ),
    (
        "A3pl",
        Term {
            leipzig: "3PL",
            turkish: "3. çoğul kişi eki",
            russian: "аффикс сказуемости 3 л. мн. ч.",
        },
    ),
    (
        "Pnon",
        Term {
            leipzig: "NPOSS",
            turkish: "iyelik eki yok",
            russian: "без аффикса принадлежности",
        },
    ),
    (
        "P1sg",
        Term {
            leipzig: "1SG.POSS",
            turkish: "1. tekil kişi iyelik eki",
            russian: "аффикс принадлежности 1 л. ед. ч.",
        },
    ),
    (
        "P2sg",
        Term {
            leipzig: "2SG.POSS",
            turkish: "2. tekil kişi iyelik eki",
            russian: "аффикс принадлежности 2 л. ед. ч.",
        },
    ),
    (
        "P3sg",
        Term {
            leipzig: "3SG.POSS",
            turkish: "3. tekil kişi iyelik eki",
            russian: "аффикс принадлежности 3 л. ед. ч.",
        },
    ),
    (
        "P1pl",
        Term {
            leipzig: "1PL.POSS",
            turkish: "1. çoğul kişi iyelik eki",
            russian: "аффикс принадлежности 1 л. мн. ч.",
        },
    ),
    (
        "P2pl",
        Term {
            leipzig: "2PL.POSS",
            turkish: "2. çoğul kişi iyelik eki",
            russian: "аффикс принадлежности 2 л. мн. ч.",
        },
    ),
    (
        "P3pl",
        Term {
            leipzig: "3PL.POSS",
            turkish: "3. çoğul kişi iyelik eki",
            russian: "аффикс принадлежности 3 л. мн. ч.",
        },
    ),
    (
        "Nom",
        Term {
            leipzig: "NOM",
            turkish: "yalın hâl",
            russian: "основной падеж",
        },
    ),
    (
        "Dat",
        Term {
            leipzig: "DAT",
            turkish: "yönelme hâli eki",
            russian: "дательный падеж",
        },
    ),
    (
        "Acc",
        Term {
            leipzig: "ACC",
            turkish: "belirtme hâli eki",
            russian: "винительный падеж",
        },
    ),
    (
        "Abl",
        Term {
            leipzig: "ABL",
            turkish: "ayrılma hâli eki",
            russian: "исходный падеж",
        },
    ),
    (
        "Loc",
        Term {
            leipzig: "LOC",
            turkish: "bulunma hâli eki",
            russian: "местный падеж",
        },
    ),
    (
        "Ins",
        Term {
            leipzig: "INS",
            turkish: "vasıta hâli eki",
            russian: "аффиксальная форма послелога ile",
        },
    ),
    (
        "Gen",
        Term {
            leipzig: "GEN",
            turkish: "ilgi hâli eki",
            russian: "родительный падеж",
        },
    ),
    (
        "Equ",
        Term {
            leipzig: "EQU",
            turkish: "eşitlik hâli eki",
            russian: "аффикс -ca (экватив)",
        },
    ),
    (
        "Dim",
        Term {
            leipzig: "DIM",
            turkish: "küçültme eki",
            russian: "уменьшительный аффикс",
        },
    ),
    (
        "Ness",
        Term {
            leipzig: "NMLZ",
            turkish: "isimden isim yapım eki",
            russian: "словообразовательный аффикс",
        },
    ),
    (
        "With",
        Term {
            leipzig: "PROP",
            turkish: "isimden sıfat yapım eki",
            russian: "аффикс обладания",
        },
    ),
    (
        "Without",
        Term {
            leipzig: "PRIV",
            turkish: "isimden sıfat yapım eki",
            russian: "аффикс лишённости",
        },
    ),
    (
        "Related",
        Term {
            leipzig: "ADJ",
            turkish: "isimden sıfat yapım eki",
            russian: "словообразовательный аффикс",
        },
    ),
    (
        "JustLike",
        Term {
            leipzig: "SIM",
            turkish: "benzerlik eki",
            russian: "аффикс уподобления",
        },
    ),
    (
        "Rel",
        Term {
            leipzig: "REL",
            turkish: "aitlik eki",
            russian: "аффикс отношения",
        },
    ),
    (
        "Agt",
        Term {
            leipzig: "AGT",
            turkish: "isimden isim yapım eki",
            russian: "аффикс имени деятеля",
        },
    ),
    (
        "Become",
        Term {
            leipzig: "VBLZ",
            turkish: "isimden fiil yapım eki",
            russian: "словообразовательный аффикс",
        },
    ),
    (
        "Acquire",
        Term {
            leipzig: "VBLZ",
            turkish: "isimden fiil yapım eki",
            russian: "словообразовательный аффикс",
        },
    ),
    (
        "Ly",
        Term {
            leipzig: "ADV",
            turkish: "isimden zarf yapım eki",
            russian: "словообразовательный аффикс",
        },
    ),
    (
        "Caus",
        Term {
            leipzig: "CAUS",
            turkish: "ettirgen çatı eki",
            russian: "понудительный залог",
        },
    ),
    (
        "Recip",
        Term {
            leipzig: "RECP",
            turkish: "işteş çatı eki",
            russian: "взаимно-совместный залог",
        },
    ),
    (
        "Reflex",
        Term {
            leipzig: "REFL",
            turkish: "dönüşlü çatı eki",
            russian: "возвратный залог",
        },
    ),
    (
        "Pass",
        Term {
            leipzig: "PASS",
            turkish: "edilgen çatı eki",
            russian: "страдательный залог",
        },
    ),
    (
        "Able",
        Term {
            leipzig: "ABIL",
            turkish: "yeterlilik fiili",
            russian: "форма возможности",
        },
    ),
    (
        "Unable",
        Term {
            leipzig: "NEG.ABIL",
            turkish: "yeterlilik fiilinin olumsuzu",
            russian: "форма невозможности",
        },
    ),
    (
        "Hastily",
        Term {
            leipzig: "CEL",
            turkish: "tezlik fiili",
            russian: "форма быстроты действия",
        },
    ),
    (
        "EverSince",
        Term {
            leipzig: "CONT",
            turkish: "sürerlik fiili",
            russian: "форма длительности действия",
        },
    ),
    (
        "Repeat",
        Term {
            leipzig: "CONT",
            turkish: "sürerlik fiili",
            russian: "форма длительности действия",
        },
    ),
    (
        "Stay",
        Term {
            leipzig: "CONT",
            turkish: "sürerlik fiili",
            russian: "форма длительности действия",
        },
    ),
    (
        "Start",
        Term {
            leipzig: "CONT",
            turkish: "sürerlik fiili",
            russian: "форма длительности действия",
        },
    ),
    (
        "Almost",
        Term {
            leipzig: "APRX",
            turkish: "yaklaşma fiili",
            russian: "форма близости действия",
        },
    ),
    (
        "Inf1",
        Term {
            leipzig: "INF",
            turkish: "isim-fiil eki",
            russian: "инфинитив",
        },
    ),
    (
        "Inf2",
        Term {
            leipzig: "NMLZ",
            turkish: "isim-fiil eki",
            russian: "имя действия",
        },
    ),
    (
        "Inf3",
        Term {
            leipzig: "NMLZ",
            turkish: "isim-fiil eki",
            russian: "имя действия",
        },
    ),
    (
        "ActOf",
        Term {
            leipzig: "NMLZ",
            turkish: "fiilden isim yapım eki",
            russian: "словообразовательный аффикс",
        },
    ),
    (
        "NotState",
        Term {
            leipzig: "NEG.NMLZ",
            turkish: "fiilden isim yapım eki",
            russian: "словообразовательный аффикс",
        },
    ),
    (
        "PresPart",
        Term {
            leipzig: "PTCP",
            turkish: "sıfat-fiil eki",
            russian: "причастие",
        },
    ),
    (
        "PastPart",
        Term {
            leipzig: "PST.PTCP",
            turkish: "sıfat-fiil eki",
            russian: "причастие",
        },
    ),
    (
        "NarrPart",
        Term {
            leipzig: "PRF.PTCP",
            turkish: "sıfat-fiil eki",
            russian: "причастие",
        },
    ),
    (
        "FutPart",
        Term {
            leipzig: "FUT.PTCP",
            turkish: "sıfat-fiil eki",
            russian: "причастие",
        },
    ),
    (
        "AorPart",
        Term {
            leipzig: "AOR.PTCP",
            turkish: "sıfat-fiil eki",
            russian: "причастие",
        },
    ),
    (
        "FeelLike",
        Term {
            leipzig: "DES.PTCP",
            turkish: "sıfat-fiil eki",
            russian: "причастие",
        },
    ),
    (
        "AsIf",
        Term {
            leipzig: "CVB",
            turkish: "zarf-fiil eki",
            russian: "деепричастие",
        },
    ),
    (
        "While",
        Term {
            leipzig: "CVB",
            turkish: "zarf-fiil eki",
            russian: "деепричастие",
        },
    ),
    (
        "When",
        Term {
            leipzig: "CVB",
            turkish: "zarf-fiil eki",
            russian: "деепричастие",
        },
    ),
    (
        "SinceDoingSo",
        Term {
            leipzig: "CVB",
            turkish: "zarf-fiil eki",
            russian: "деепричастие",
        },
    ),
    (
        "AsLongAs",
        Term {
            leipzig: "CVB",
            turkish: "zarf-fiil eki",
            russian: "деепричастие",
        },
    ),
    (
        "ByDoingSo",
        Term {
            leipzig: "CVB",
            turkish: "zarf-fiil eki",
            russian: "деепричастие",
        },
    ),
    (
        "Adamantly",
        Term {
            leipzig: "CVB",
            turkish: "zarf-fiil eki",
            russian: "деепричастие",
        },
    ),
    (
        "AfterDoingSo",
        Term {
            leipzig: "CVB",
            turkish: "zarf-fiil eki",
            russian: "деепричастие",
        },
    ),
    (
        "WithoutHavingDoneSo",
        Term {
            leipzig: "NEG.CVB",
            turkish: "zarf-fiil eki",
            russian: "деепричастие",
        },
    ),
    (
        "WithoutBeingAbleToHaveDoneSo",
        Term {
            leipzig: "NEG.ABIL.CVB",
            turkish: "zarf-fiil eki",
            russian: "деепричастие",
        },
    ),
    (
        "Zero",
        Term {
            leipzig: "ZERO",
            turkish: "eksiz türetme",
            russian: "безаффиксное словообразование",
        },
    ),
    (
        "Cop",
        Term {
            leipzig: "COP",
            turkish: "ek-fiilin geniş zamanı",
            russian: "аффикс сказуемости 3 л.",
        },
    ),
    (
        "Neg",
        Term {
            leipzig: "NEG",
            turkish: "olumsuzluk eki",
            russian: "аффикс отрицания",
        },
    ),
    (
        "Pres",
        Term {
            leipzig: "PRS",
            turkish: "geniş zaman",
            russian: "настоящее время",
        },
    ),
    (
        "Past",
        Term {
            leipzig: "PST",
            turkish: "görülen geçmiş zaman eki",
            russian: "прошедшее категорическое время",
        },
    ),
    (
        "Narr",
        Term {
            leipzig: "EVID",
            turkish: "öğrenilen geçmiş zaman eki",
            russian: "прошедшее время на -mış",
        },
    ),
    (
        "Cond",
        Term {
            leipzig: "COND",
            turkish: "şart birleşik zamanı",
            russian: "связка ise",
        },
    ),
    (
        "Prog1",
        Term {
            leipzig: "PROG",
            turkish: "şimdiki zaman eki",
            russian: "настоящее время на -yor",
        },
    ),
    (
        "Prog2",
        Term {
            leipzig: "PROG",
            turkish: "şimdiki zaman eki",
            russian: "настоящее время на -makta",
        },
    ),
    (
        "Aor",
        Term {
            leipzig: "AOR",
            turkish: "geniş zaman eki",
            russian: "настояще-будущее время",
        },
    ),
    (
        "Fut",
        Term {
            leipzig: "FUT",
            turkish: "gelecek zaman eki",
            russian: "будущее категорическое время",
        },
    ),
    (
        "Imp",
        Term {
            leipzig: "IMP",
            turkish: "emir kipi eki",
            russian: "повелительное наклонение",
        },
    ),
    (
        "Opt",
        Term {
            leipzig: "OPT",
            turkish: "istek kipi eki",
            russian: "желательное наклонение",
        },
    ),
    (
        "Desr",
        Term {
            leipzig: "COND",
            turkish: "dilek-şart kipi eki",
            russian: "условное наклонение",
        },
    ),
    (
        "Neces",
        Term {
            leipzig: "NEC",
            turkish: "gereklilik kipi eki",
            russian: "долженствовательное наклонение",
        },
    ),
];

pub const COPULA_AFTER_NOUN: [(&str, Term); 3] = [
    (
        "Past",
        Term {
            leipzig: "PST",
            turkish: "ek-fiilin görülen geçmiş zamanı",
            russian: "связка idi",
        },
    ),
    (
        "Narr",
        Term {
            leipzig: "EVID",
            turkish: "ek-fiilin öğrenilen geçmiş zamanı",
            russian: "связка imiş",
        },
    ),
    (
        "Cond",
        Term {
            leipzig: "COND",
            turkish: "ek-fiilin şartı",
            russian: "связка ise",
        },
    ),
];

pub const COPULA_AFTER_TENSE: [(&str, Term); 3] = [
    (
        "Past",
        Term {
            leipzig: "PST",
            turkish: "hikâye birleşik zamanı",
            russian: "связка idi",
        },
    ),
    (
        "Narr",
        Term {
            leipzig: "EVID",
            turkish: "rivayet birleşik zamanı",
            russian: "связка imiş",
        },
    ),
    (
        "Cond",
        Term {
            leipzig: "COND",
            turkish: "şart birleşik zamanı",
            russian: "связка ise",
        },
    ),
];

pub const NUMBER_TERMS: Term = Term {
    leipzig: "PL",
    turkish: "çokluk eki",
    russian: "аффикс мн. ч.",
};

pub const PROPER_NOUN: Term = Term {
    leipzig: "N",
    turkish: "özel isim",
    russian: "имя собств.",
};

pub const COPULA: Term = Term {
    leipzig: "COP",
    turkish: "ek-fiil",
    russian: "связка",
};

/// The term of a morpheme id in a table.
pub fn find(table: &[(&str, Term)], id: &str) -> Option<Term> {
    table
        .iter()
        .find(|(key, _)| *key == id)
        .map(|&(_, term)| term)
}
