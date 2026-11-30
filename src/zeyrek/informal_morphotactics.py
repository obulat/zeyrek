"""
Morphotactics of informal Turkish, ported from Zemberek's InformalTurkishMorphotactics.

It adds the suffixes of spoken Turkish to the formal graph: "geliyom" for "geliyorum",
"yapcam" for "yapacağım", "yazak" for "yazalım". The states and suffixes are in
`resources/tr/morphotactics-informal.txt`, and this module has the informal morphemes.
Each one maps to the formal morpheme it stands for.
"""

from zeyrek import graph_source
from zeyrek.morphotactics import (
    TurkishMorphotactics,
    a1pl,
    a1sg,
    add_morpheme,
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
    """The formal graph, and the states and suffixes of informal Turkish."""

    graph_files = (graph_source.GRAPH_PATH, graph_source.INFORMAL_GRAPH_PATH)
