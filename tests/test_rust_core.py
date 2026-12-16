"""Checks that the analyzer in Rust gives each word the analyses the analyzer in
Python gives it, with the formal and the informal graph and ignoring diacritics, and
that both disambiguators, with their rules, choose the same analyses in a sentence.

Runs when zeyrek-rs is installed, as `uv sync` installs it.
"""

import random
from pathlib import Path

import pytest

import zeyrek
from zeyrek import lexicon_cache, tr
from zeyrek.morphology import _normalize

FIRST_10K = Path(zeyrek.__file__).parent / "resources" / "tr" / "first-10K"
SUFFIXES = (
    "lar ler ları leri dan den ten tan ımız imizden laşacak leştirilemeyecek sız "
    "siz cı ci lık lik dı di tı ti mış miş yor ıyor iyor acak ecek abil ebil ma me "
    "sı si ki ken casına dır dir yla yle nın nin da de"
)
INFORMAL_SUFFIXES = (
    "ıyom iyom uyom üyom ıyo iyo uyo ıyoz iyonuz ıor iyor cam cem ıcam icem acam "
    "ecem mıcam micem mıycak ıyim yim ak ek cak cek ıcak icek cağını ceğini ıcaz"
)

zeyrek_rs = pytest.importorskip("zeyrek_rs")


def generated_words(
    count: int, suffixes: str, seed: int, pos: "str | None" = None
) -> list[str]:
    """Stems with random suffixes, most of which aren't words. With `pos`, only the
    stems of items with that primary part of speech."""
    cache = lexicon_cache.bundled_cache()
    item_pos = cache.columns["item_primary_pos"]
    stem_items = cache.columns["stem_item"]
    stems = [
        surface
        for surface, rows in cache.stem_rows.items()
        if pos is None or any(item_pos[stem_items[row]] == pos for row in rows)
    ]
    endings = suffixes.split()
    rng = random.Random(seed)
    words = set()
    while len(words) < count:
        word = rng.choice(stems)
        for _ in range(rng.choice([0, 1, 1, 2, 2, 3])):
            word += rng.choice(endings)
        words.add(word)
    return sorted(words)


def first_10k() -> list[str]:
    words = [line.split()[0] for line in FIRST_10K.read_text("utf8").splitlines()]
    return [w for w in (tr.normalize_circumflex(_normalize(w)) for w in words) if w]


def without_diacritics() -> list[str]:
    """Words as they're written without Turkish letters, with some letters left."""
    words = first_10k() + generated_words(10_000, SUFFIXES, seed=9)
    rng = random.Random(9)
    return [
        "".join(tr.to_ascii(c) if rng.random() < 0.8 else c for c in word)
        for word in words
    ]


@pytest.mark.parametrize(
    ("options", "words"),
    [
        ({}, lambda: first_10k() + generated_words(20_000, SUFFIXES, seed=7)),
        (
            {"informal": True},
            lambda: generated_words(10_000, INFORMAL_SUFFIXES, seed=8, pos="Verb"),
        ),
        ({"ignore_diacritics": True}, without_diacritics),
    ],
    ids=["formal", "informal", "ignore_diacritics"],
)
def test_rust_finds_the_same_analyses(options, words):
    python = zeyrek.MorphAnalyzer(cache_size=0, pure_python=True, **options)
    rust = zeyrek.MorphAnalyzer(cache_size=0, **options)
    assert rust.uses_rust
    for word in words():
        assert rust.analyze_word(word) == python.analyze_word(word), word


# Sentences where zeyrek's disambiguation rules change the model's choices.
RULE_SENTENCES = [
    "Polis memurumuzun olay yerinde kalbi durdu .",
    "Vatandaşların yardımı ile olay yerinde kalbi durdu .",
    "Dolandırıcılık yaptıkları iddia edilen kişiler yakalandı .",
    "Onun orada olduğu görüldü .",
    "Piyade er ile Er geldi .",
    "H.T.'nin evi yandı .",
    "Hareketinin sonucunu gördü .",
    "Öğrencilerin bu kitabı okumaları gerekiyor .",
    "Dün Umut geldi , umut geldi .",
    "Sezon sonunda futbolcunun sözleşmesinin bitecek olması yönetimi düşündürdü .",
    "Bu yana Filistin'i tanıyan devletlerin sayısı arttı .",
    "Kopyalamak üzere seçtiğiniz alan gizlenmiş hücreler içeriyor .",
    "Sirkin esas numaraları yine kirli olacak .",
    "Hükümet de bankacıların da önerisiyle dövize talebi önledi .",
    "Kullanmak istediğiniz varolan konsolu açın .",
    "Yılın ilk yarısındaki satışları dönem satışlarıyla karşılaştırın .",
    "Bir listenin veya veritabanının bir sütununda belirttiğiniz koşulları sayar .",
    "Programın ya da komut dosyasının adını yazın .",
    "Arama işleminin devre dışı hesapları içerip içermeyeceğini belirtir .",
    "Maçın tek güzel tarafı taraftarlarının olay çıkarmaması oldu .",
    "Ali'nin evdeki kitaplarını okudum .",
    "Kadın adamın söylediklerini yazdı .",
    "Kimileri dünyadaki gücün ellerinde olduğunu bilir .",
    "Ülkenin yönetiminin ellerinde olduğunu söylediler .",
    "Çocukların kitaplarını okudum .",
]


def test_rust_rules_choose_the_same_analyses():
    """The disambiguator in Rust, with the rules applied before and after its
    search, chooses the same analyses as the one in Python. The sentences are
    `RULE_SENTENCES` and random sentences of common words, some capitalized."""
    python = zeyrek.MorphAnalyzer(pure_python=True)
    rust = zeyrek_rs.MorphAnalyzer()
    words = [line.split()[0] for line in FIRST_10K.read_text("utf8").splitlines()]
    rng = random.Random(11)
    sentences = [sentence.split() for sentence in RULE_SENTENCES]
    for _ in range(3000):
        sentences.append(
            [
                word.capitalize() if rng.random() < 0.1 else word
                for word in rng.choices(words, k=rng.randint(1, 25))
            ]
        )
    for words in sentences:
        expected = [
            python._to_parse(word, analysis) if analysis else None
            for word, analysis in zip(words, python._best_analyses(words), strict=True)
        ]
        assert rust._best_analyses(words) == expected, words
