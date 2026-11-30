"""
Morphotactics of informal Turkish, ported from Zemberek's InformalTurkishMorphotactics.

It adds the suffixes of spoken Turkish to the formal graph: "geliyom" for "geliyorum",
"yapcam" for "yapacağım", "yazak" for "yazalım". Each informal morpheme maps to the formal
morpheme it stands for.
"""

from zeyrek.attributes import PhoneticAttribute
from zeyrek.conditions import (
    HasTail,
    PreviousMorphemeIs,
    RootSurfaceIsAny,
    has,
    not_have,
)
from zeyrek.morphotactics import (
    MorphemeState,
    TurkishMorphotactics,
    a1pl,
    a1sg,
    add_morpheme,
    adj,
    fut,
    futPart,
    neg,
    opt,
    prog1,
    ques,
    unable,
)

a1plInformal = add_morpheme("A1pl_Informal", "A1pl_Informal", None, False, True, a1pl)
a1sgInformal = add_morpheme("A1sg_Informal", "A1sg_Informal", None, False, True, a1sg)
prog1Informal = add_morpheme(
    "Prog1_Informal", "Prog1_Informal", None, False, True, prog1
)
futInformal = add_morpheme("Fut_Informal", "Fut_Informal", None, False, True, fut)
# Not used yet, as in Zemberek.
quesSuffixInformal = add_morpheme(
    "QuesSuffix_Informal", "QuesSuffix_Informal", None, False, True, ques
)
negInformal = add_morpheme("Neg_Informal", "Neg_Informal", None, False, True, neg)
unableInformal = add_morpheme(
    "Unable_Informal", "Unable_Informal", None, False, True, unable
)
optInformal = add_morpheme("Opt_Informal", "Opt_Informal", None, False, True, opt)
futPartInformal = add_morpheme(
    "FutPart_Informal", "FutPart_Informal", None, True, True, futPart
)


class InformalTurkishMorphotactics(TurkishMorphotactics):
    def make_states(self):
        super().make_states()
        self.vA1pl_ST_Inf = MorphemeState("vA1pl_ST_Inf", a1plInformal, True)
        self.vA1sg_ST_Inf = MorphemeState("vA1sg_ST_Inf", a1sgInformal, True)
        self.vProgYor_S_Inf = MorphemeState("vProgYor_S_Inf", prog1Informal)
        self.vProgYor_S_Inf2 = MorphemeState("vProgYor_S_Inf2", prog1Informal)

        self.vFut_S_Inf = MorphemeState("vFut_S_Inf", futInformal)
        self.vFut_S_Inf2 = MorphemeState("vFut_S_Inf2", futInformal)
        self.vFut_S_Inf3 = MorphemeState("vFut_S_Inf3", futInformal)

        self.vFutPart_S_Inf = MorphemeState(
            "vFutPart_S_Inf", futPartInformal, derivative=True
        )
        self.adjAfterVerb_S_Inf = MorphemeState(
            "adjAfterVerb_S_Inf", adj, pos_root=True
        )

        self.vQues_S_Inf = MorphemeState("vQues_S_Inf", quesSuffixInformal)

        self.vNeg_S_Inf = MorphemeState("vNeg_S_Inf", negInformal)
        self.vUnable_S_Inf = MorphemeState("vUnable_S_Inf", unableInformal)

        self.vOpt_S_Inf = MorphemeState("vOpt_S_Inf", optInformal)
        self.vOpt_S_Empty_Inf = MorphemeState("vOpt_S_Empty_Inf", optInformal)
        self.vOpt_S_Empty_Inf2 = MorphemeState("vOpt_S_Empty_Inf2", optInformal)

    def make_graph(self):
        super().make_graph()
        self.connect_informal_progressive()
        self.connect_informal_optative()
        self.connect_informal_future()
        self.connect_informal_future_participle()
        self.connect_informal_optative_a1sg()

    def connect_informal_progressive(self):
        # yap-ıyo, yap-ıo, yap-ıor
        self.verbRoot_S.add_all(
            [
                (
                    self.vProgYor_S_Inf,
                    "Iyo",
                    not_have(PhoneticAttribute.LastLetterVowel),
                ),
                (
                    self.vProgYor_S_Inf,
                    "Io",
                    not_have(PhoneticAttribute.LastLetterVowel),
                ),
                (
                    self.vProgYor_S_Inf2,
                    "Ior",
                    not_have(PhoneticAttribute.LastLetterVowel),
                ),
            ]
        )
        # ar-ıyo, yaz-mıyo, yaz-amıyo
        for state in (
            self.verbRoot_VowelDrop_S,
            self.vNegProg1_S,
            self.vUnableProg1_S,
        ):
            state.add_all(
                [
                    (self.vProgYor_S_Inf, "Iyo"),
                    (self.vProgYor_S_Inf, "Io"),
                    (self.vProgYor_S_Inf2, "Ior"),
                ]
            )

        # di-yo, di-o, di-or
        di_yi_condition = RootSurfaceIsAny("di", "yi")
        self.vDeYeRoot_S.add_all(
            [
                (self.vProgYor_S_Inf, "yo", di_yi_condition),
                (self.vProgYor_S_Inf, "o", di_yi_condition),
                (self.vProgYor_S_Inf2, "or", di_yi_condition),
            ]
        )

        self.vProgYor_S_Inf.add_all(
            [
                (self.vA1sg_ST, "m"),
                (self.vA2sg_ST, "sun"),
                (self.vA2sg_ST, "n"),
            ]
        )
        self.vProgYor_S_Inf.add_empty(self.vA3sg_ST)
        self.vProgYor_S_Inf.add_all(
            [
                (self.vA1pl_ST, "z"),
                (self.vA2pl_ST, "sunuz"),
                (self.vA2pl_ST, "nuz"),
                (self.vA3pl_ST, "lar"),
                (self.vCond_S, "sa"),
                (self.vPastAfterTense_S, "du"),
                (self.vNarrAfterTense_S, "muş"),
                (self.vCopBeforeA3pl_S, "dur"),
                (self.vWhile_S, "ken"),
            ]
        )

        self.vProgYor_S_Inf2.add_all(
            [
                (self.vA1sg_ST, "um"),
                (self.vA2sg_ST, "sun"),
            ]
        )
        self.vProgYor_S_Inf2.add_empty(self.vA3sg_ST)
        self.vProgYor_S_Inf2.add_all(
            [
                (self.vA1pl_ST, "uz"),
                (self.vA2pl_ST, "sunuz"),
                (self.vA3pl_ST, "lar"),
                (self.vCond_S, "sa"),
                (self.vPastAfterTense_S, "du"),
                (self.vNarrAfterTense_S, "muş"),
                (self.vCopBeforeA3pl_S, "dur"),
                (self.vWhile_S, "ken"),
            ]
        )

    def connect_informal_optative(self):
        # yap-a-k
        self.vOpt_S.add(self.vA1pl_ST_Inf, "k")

    def connect_informal_future(self):
        # Future tense deformation: yap-ıca-m yap-aca-m yap-ca-m
        back_rounded = has(PhoneticAttribute.LastVowelBack).and_(
            has(PhoneticAttribute.LastVowelRounded)
        )
        front_rounded = has(PhoneticAttribute.LastVowelFrontal).and_(
            has(PhoneticAttribute.LastVowelRounded)
        )

        self.verbRoot_S.add_all(
            [
                (self.vNeg_S_Inf, "mI"),
                (self.vNeg_S_Inf, "mı", back_rounded),  # ol-mı-cak / ol-mi-cak
                (self.vNeg_S_Inf, "mi", front_rounded),  # gör-mi-cek
            ]
        )
        self.verbRoot_S.add(self.vUnable_S_Inf, "+yAmI")

        self.verbRoot_S.add_all(
            [
                (self.vFut_S_Inf, "+ycA~k"),  # yap-cak-sın oku-ycak
                (self.vFut_S_Inf, "+ycA!ğ"),  # yap-cağ-ım
                (self.vFut_S_Inf, "+yIcA~k"),  # gör-ücek-sin ol-ucak
                (self.vFut_S_Inf, "+yIcA!ğ"),  # gid-iceğ-im
                (self.vFut_S_Inf2, "+ycA"),  # yap-ca-m oku-yca-m
                (self.vFut_S_Inf2, "+yIcA"),  # yap-ıca-m oku-yuca-m
                (self.vFut_S_Inf2, "+yAcA"),  # yap-aca-m oku-yaca-m
            ]
        )

        self.verbRoot_VowelDrop_S.add_all(
            [
                (self.vFut_S_Inf, "IycA~k"),
                (self.vFut_S_Inf, "IycA!ğ"),
                (self.vFut_S_Inf, "IcA~k"),  # izl-icek ar-ıcak
                (self.vFut_S_Inf, "IcA!ğ"),
                (self.vFut_S_Inf2, "IycA"),
                (self.vFut_S_Inf2, "IcA"),  # bekl-ice-m anl-ıca-m
            ]
        )

        # yap-mı-yacak-sın yap-mı-ycak-sın ol-mu-cak yap-mı-ca-m, and the same
        # after "yap-amı".
        for state in (self.vNeg_S_Inf, self.vUnable_S_Inf):
            state.add_all(
                [
                    (self.vFut_S, "yAcA~k"),
                    (self.vFut_S, "yAcA!ğ"),
                    (self.vFut_S_Inf, "ycA~k"),
                    (self.vFut_S_Inf, "ycA!ğ"),
                    (self.vFut_S_Inf, "cA~k"),
                    (self.vFut_S_Inf, "cA!ğ"),
                    (self.vFut_S_Inf2, "ycA"),
                    (self.vFut_S_Inf2, "cA"),
                ]
            )

        # yap-ma-yaca-m yap-ma-yacak, yap-ama-yaca-m yap-ama-yacak
        for state in (self.vNeg_S, self.vUnable_S):
            state.add_all([(self.vFut_S_Inf, "yAcA"), (self.vFut_S_Inf, "yAcAk")])

        self.vFut_S_Inf.add_all(
            [
                (self.vA1sg_ST, "+Im"),
                (self.vA2sg_ST, "sIn"),
            ]
        )
        self.vFut_S_Inf.add_empty(self.vA3sg_ST)
        self.vFut_S_Inf.add_all(
            [
                (self.vA1pl_ST, "Iz"),
                (self.vA2pl_ST, "sInIz"),
                (self.vA3pl_ST, "lAr"),
            ]
        )

        self.vFut_S_Inf2.add_all(
            [
                (self.vA1sg_ST, "m"),  # yap-ca-m
                (self.vA2sg_ST, "n"),  # yap-ca-n
                (self.vA1pl_ST, "z"),  # yap-ca-z
                (self.vA2pl_ST, "nIz"),  # yap-ca-nız
            ]
        )

        self.vFut_S_Inf.add_all(
            [
                (self.vCond_S, "sA"),
                (self.vPastAfterTense_S, "tI"),
                (self.vNarrAfterTense_S, "mIş"),
                (self.vCopBeforeA3pl_S, "tIr"),
                (self.vWhile_S, "ken"),
            ]
        )

    def connect_informal_future_participle(self):
        # Future participle deformation: kalk-cağ-ı-nı, gid-iceğ-im, yap-mı-ycağ-ı-nı,
        # di-yceğ-i
        self.verbRoot_S.add_all(
            [
                (self.vFutPart_S_Inf, "+ycA~k"),
                (self.vFutPart_S_Inf, "+ycA!ğ"),
                (
                    self.vFutPart_S_Inf,
                    "+yIcA~k",
                    not_have(PhoneticAttribute.LastLetterVowel),
                ),
                (
                    self.vFutPart_S_Inf,
                    "+yIcA!ğ",
                    not_have(PhoneticAttribute.LastLetterVowel),
                ),
            ]
        )

        self.verbRoot_VowelDrop_S.add_all(
            [
                (self.vFutPart_S_Inf, "IycA~k"),
                (self.vFutPart_S_Inf, "IycA!ğ"),
                (self.vFutPart_S_Inf, "IcA~k"),
                (self.vFutPart_S_Inf, "IcA!ğ"),
            ]
        )

        for state in (self.vNeg_S_Inf, self.vUnable_S_Inf):
            state.add_all(
                [
                    (self.vFutPart_S_Inf, "ycA~k"),
                    (self.vFutPart_S_Inf, "ycA!ğ"),
                    (self.vFutPart_S_Inf, "cA~k"),
                    (self.vFutPart_S_Inf, "cA!ğ"),
                    (self.vFutPart_S_Inf, "yAcA~k"),
                    (self.vFutPart_S_Inf, "yAcA!ğ"),
                ]
            )

        for state in (self.vNeg_S, self.vUnable_S):
            state.add_all(
                [(self.vFutPart_S_Inf, "ycA~k"), (self.vFutPart_S_Inf, "ycA!ğ")]
            )

        di_yi_condition = RootSurfaceIsAny("di", "yi")
        self.vDeYeRoot_S.add_all(
            [
                (self.vFutPart_S_Inf, "yce~k", di_yi_condition),
                (self.vFutPart_S_Inf, "yce!ğ", di_yi_condition),
            ]
        )

        self.vFutPart_S_Inf.add_empty(self.noun_S, HasTail())
        self.vFutPart_S_Inf.add_empty(self.adjAfterVerb_S_Inf)

        after_fut_part = PreviousMorphemeIs(futPartInformal)
        self.adjAfterVerb_S_Inf.add_empty(self.aPnon_ST, after_fut_part)
        self.adjAfterVerb_S_Inf.add_all(
            [
                (self.aP1sg_ST, "Im", after_fut_part),
                (self.aP2sg_ST, "In", after_fut_part),
                (self.aP3sg_ST, "I", after_fut_part),
                (self.aP1pl_ST, "ImIz", after_fut_part),
                (self.aP2pl_ST, "InIz", after_fut_part),
                (self.aP3pl_ST, "lArI", after_fut_part),
            ]
        )

    def connect_informal_optative_a1sg(self):
        # yapıyim, okuyim, bakıyim. Zemberek notes this isn't finished yet.
        self.verbRoot_S.add(
            self.vOpt_S_Inf, "I", has(PhoneticAttribute.LastLetterConsonant)
        )
        # arıyim, okuyim
        self.verbRoot_VowelDrop_S.add(self.vOpt_S_Inf, "I")
        self.verbRoot_S.add_empty(
            self.vOpt_S_Empty_Inf, has(PhoneticAttribute.LastLetterVowel)
        )

        self.vOpt_S_Inf.add_all(
            [(self.vA1sg_ST_Inf, "+yIm"), (self.vA1sg_ST_Inf, "+yim")]
        )
        self.vOpt_S_Empty_Inf.add(self.vA1sg_ST_Inf, "+yim")
