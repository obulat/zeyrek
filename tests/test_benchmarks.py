"""Tests of the corpus readers and the scoring of the benchmarks in `benchmarks/`."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "benchmarks"))

from datasets import GoldToken, read_conllu, read_trmor
from score import (
    analysis_key,
    inflection_key,
    normalize_lemma,
    notation_lemma,
    print_speed,
    same_reading,
    score_file,
)

TRMOR2016 = """﻿<DOC> <DOC>+BDTag\r
<S> <S>+BSTag\r
Orhan Orhan+Noun+Prop+A3sg+Pnon+Nom\r
yeni yeni+Adj yen+Noun+A3sg+Pnon+Acc\r
- -+Punc\r
</S> </S>+ESTag\r
<S> <S>+BSTag\r
Ulus ?\r
</S> </S>+ESTag\r
"""

TRMOR2018 = """<DATA>
<CORPUS id="0" path="Test">
<S id="0.1.1">
Hazine\thazine+Noun+A3sg+Pnon+Nom\tHazine+Noun+Prop+A3sg+Pnon+Nom
rahatlattı\trahatla+Verb^DB+Verb+Caus+Pos+Past+A3sg
</S>
"""

CONLLU = """# sent_id = 1
1\tİki\tiki\tNUM\tANum\tNumType=Card\t3\tnummod\t_\t_
2-3\tağlayacaktı\t_\t_\t_\t_\t_\t_\t_\t_
2\tağlayacak\tağla\tVERB\tPtcp\t_\t0\troot\t_\t_
3\ttı\ty\tAUX\tZero\t_\t2\tcop\t_\t_
4\t.\t.\tPUNCT\tStop\t_\t2\tpunct\t_\t_

"""


def test_read_trmor_with_spaces(tmp_path):
    path = tmp_path / "trmor2016.test"
    path.write_text(TRMOR2016, encoding="utf-8")
    assert list(read_trmor(path)) == [
        [
            GoldToken("Orhan", "Orhan", "Orhan+Noun+Prop+A3sg+Pnon+Nom"),
            GoldToken("yeni", "yeni", "yeni+Adj"),
            GoldToken("-", "-", "-+Punc", punctuation=True),
        ],
        [GoldToken("Ulus", None)],
    ]


def test_read_trmor_with_tabs(tmp_path):
    path = tmp_path / "trmor2018.train"
    path.write_text(TRMOR2018, encoding="utf-8")
    assert [[t.word for t in s] for s in read_trmor(path)] == [["Hazine", "rahatlattı"]]


def test_trmor_gold_is_refused(tmp_path):
    path = tmp_path / "handtagged" / "trmor2018.gold"
    path.parent.mkdir()
    path.write_text(TRMOR2018, encoding="utf-8")
    with pytest.raises(ValueError):
        list(read_trmor(path))


def test_read_conllu_multiword_token(tmp_path):
    path = tmp_path / "test.conllu"
    path.write_text(CONLLU, encoding="utf-8")
    assert list(read_conllu(path)) == [
        [
            GoldToken("İki", "iki"),
            GoldToken("ağlayacaktı", "ağla"),
            GoldToken(".", ".", punctuation=True),
        ]
    ]


@pytest.mark.parametrize(
    ("oflazer", "zemberek"),
    [
        # Pnon, Nom and Pos aren't marked in Zemberek.
        ("kitap+Noun+A3sg+Pnon+Nom", "kitap+Noun+A3sg"),
        # The proper noun tag stands elsewhere, and abbreviations are proper nouns.
        ("Merkez+Noun+A3sg+Pnon+Prop+Acc", "merkez+Noun+Prop+A3sg+Acc"),
        ("Abd+Noun+Prop+A3sg+Pnon+Dat", "abd+Noun+Abbrv+A3sg+Dat"),
        ("an+Noun+A3sg+Pnon+Loc", "an+Noun+Time+A3sg+Loc"),
        ("geç+Verb+Pos^DB+Adverb+ByDoingSo", "geç+Verb^DB+Adv+ByDoingSo"),
        ("gel+Verb+Pos+Fut+Cop+A3sg", "gel+Verb+Fut+A3sg+Cop"),
        (
            "gir+Verb^DB+Verb+Able+Neg^DB+Noun+FutPart+A3sg+P3sg+Nom",
            "gir+Verb+Unable^DB+Noun+FutPart+A3sg+P3sg",
        ),
        (
            "düşün+Verb+Pos^DB+Adj+PresPart^DB+Noun+Zero+A3pl+Pnon+Dat",
            "düşün+Verb^DB+Noun+PresPart+A3pl+Dat",
        ),
        ("o+Pron+PersP+A3sg+Pnon+Nom", "o+Pron+Pers+A3sg"),
        ("1+Num+Ord", "1.+Num+Ord"),
    ],
)
def test_analysis_key(oflazer, zemberek):
    assert analysis_key(oflazer) == analysis_key(zemberek)


def test_analysis_key_tells_analyses_apart():
    assert analysis_key("kitap+Noun+A3sg+Pnon+Acc") != analysis_key(
        "kitap+Noun+A3sg+P3sg"
    )


def test_inflection_key_ignores_lexicalized_derivations():
    assert inflection_key("çık+Verb^DB+Verb+Caus+Pos+Past+A3sg") == inflection_key(
        "çıkar+Verb+Past+A3sg"
    )


@pytest.mark.parametrize(
    ("oflazer", "zemberek"),
    [
        ("yürü+Verb^DB+Verb+Caus+Pos+Past+A3sg", "yürüt+Verb+Past+A3sg"),
        ("ilgi+Noun+A3sg+Pnon+Nom^DB+Adj+With", "ilgili+Adj"),
        ("oyuncu+Noun+A3pl+P3sg+Gen", "oyun+Noun+A3sg^DB+Noun+Agt+A3pl+P3sg+Gen"),
        ("Cumhurbaşkan+Noun+Prop+A3sg+P3sg+Gen", "cumhurbaşkanı+Noun+A3sg+Gen"),
        ("darağac+Noun+A3sg+P3sg+Nom", "darağacı+Noun+A3sg"),
        ("Kaya+Noun+Prop+A3sg+Pnon+Nom", "kaya+Noun+A3sg"),
        ("i+Verb+Pos+Cond+A3sg", "ise+Conj"),
        ("karşı+Adj^DB+Noun+Zero+A3sg+P3sg+Loc", "karşı+Noun+A3sg+P3sg+Loc"),
        (
            "seç+Verb^DB+Verb+Pass+Pos+Narr^DB+Adj+Zero",
            "seç+Verb^DB+Verb+Pass^DB+Adj+NarrPart",
        ),
    ],
)
def test_same_reading_in_other_notation(oflazer, zemberek):
    assert same_reading(oflazer, zemberek)


@pytest.mark.parametrize(
    ("oflazer", "zemberek"),
    [
        # "sorumluluğu" with a possessive is not the accusative.
        (
            "sorumlu+Noun+A3sg+Pnon+Nom^DB+Noun+Ness+A3sg+P3sg+Nom",
            "sorumluluk+Noun+A3sg+Acc",
        ),
        # "tanı" is the possessed "tan", "dawn", or a word, "diagnosis", of its own.
        ("tan+Noun+A3sg+P3sg+Nom", "tanı+Noun+A3sg"),
        ("gösteri+Noun+A3sg+Pnon+Nom^DB+Noun+Agt+A3sg", "göster+Verb^DB+Adj+Agt"),
        ("seç+Verb+Pos+Narr+A3sg", "seç+Verb^DB+Adj+NarrPart"),
    ],
)
def test_same_reading_tells_readings_apart(oflazer, zemberek):
    assert not same_reading(oflazer, zemberek)


def test_notation_lemma():
    assert notation_lemma("mı") == notation_lemma("Mü") == "mi"


def test_normalize_lemma():
    assert normalize_lemma("Işık") == "ışık"
    assert normalize_lemma("İstanbul") == "istanbul"
    assert normalize_lemma("kâr") == "kar"


def test_score_file(tmp_path):
    gold = [
        [
            GoldToken("kitabı", "kitap", "kitap+Noun+A3sg+Pnon+Acc"),
            GoldToken(".", ".", ".+Punc", punctuation=True),
        ]
    ]
    predicted = [
        {
            "root": "kitap",
            "lemmas": ["kitap"],
            "analysis": "kitap+Noun+A3sg+P3sg",
            "candidates": ["kitap+Noun+A3sg+Acc", "kitap+Noun+A3sg+P3sg"],
            "candidate_lemmas": ["kitap"],
        },
        {
            "root": ".",
            "lemmas": ["."],
            "analysis": ".+Punc",
            "candidates": [".+Punc"],
            "candidate_lemmas": ["."],
        },
    ]
    path = tmp_path / "predictions.jsonl"
    path.write_text(json.dumps(predicted) + "\n", encoding="utf-8")
    score = score_file(gold, path)
    assert score.totals["lemma"] == 1
    assert score.rate("lemma") == "100.0%"
    assert score.rate("analysis") == "0.0%"
    assert score.rate("analysis_possible") == "100.0%"
    assert score.rate("analysis_ambiguous") == "0.0%"


def test_print_speed(tmp_path, capsys):
    stats = {
        "system": "zeyrek",
        "startup_seconds": 1.25,
        "words": 3000,
        "seconds": 1.5,
        "pass_seconds": [1.5, 0.75],
        "peak_memory_mb": 120.4,
        "text_seconds": 0.5,
    }
    (tmp_path / "zeyrek.stats.json").write_text(json.dumps(stats), encoding="utf-8")
    print_speed({"zeyrek": str(tmp_path / "zeyrek.jsonl")})
    output = capsys.readouterr().out
    assert "| Words per second, whole text | 6,000 |" in output
    assert "| Startup (s) | 1.2 |" in output
    assert "| Words per second, sentence by sentence | 2,000 |" in output
    assert "| Words per second, sentence by sentence, warmed up | 4,000 |" in output
    assert "| Peak memory (MB) | 120 |" in output


def test_print_speed_without_whole_text(tmp_path, capsys):
    stats = {"system": "zeyrek 0.2.0", "startup_seconds": 0.5, "words": 3000}
    stats |= {"seconds": 1.5, "pass_seconds": [1.5], "peak_memory_mb": 100.0}
    (tmp_path / "zeyrek.stats.json").write_text(json.dumps(stats), encoding="utf-8")
    print_speed({"zeyrek": str(tmp_path / "zeyrek.jsonl")})
    assert "| Words per second, whole text | – |" in capsys.readouterr().out


def test_print_speed_without_stats(tmp_path, capsys):
    print_speed({"zeyrek": str(tmp_path / "zeyrek.jsonl")})
    assert capsys.readouterr().out == ""
