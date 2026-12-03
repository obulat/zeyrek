"""Parity tests for `zeyrek_rs.MorphAnalyzer.add_dictionary`.

After both analyzers add the same dictionary, `zeyrek_rs.MorphAnalyzer` must analyze,
disambiguate and lemmatize its words the same as `zeyrek.MorphAnalyzer`. The
dictionaries have attributes, references, compound roots and pronunciations.

Runs when zeyrek-rs is installed, as `uv sync` installs it.
"""

import random
from importlib import resources

import pytest

import zeyrek
from tests.test_rust_api import made_sentences

zeyrek_rs = pytest.importorskip("zeyrek_rs")

TR = resources.files("zeyrek") / "resources" / "tr"

# Words the lexicon doesn't have, with each kind of metadata a dictionary line can
# have. Some words, such as "kitap", are already in the lexicon and aren't added.
MADE_UP = """
zıpzıplamak
Zıpırgül
blorgat
şömbet [A:Doubling]
kıvırak [P:Adj; A:LastVowelDrop]
ağazık [A:LastVowelDrop]
tıvırmak [A:LastVowelDrop]
fırfırlamak [P:Verb]
gıdıklamak [P:Verb; A:Aorist_A]
WWF [P:Noun,Abbrv]
KRZ [P:Noun,Abbrv]
ZPT [P:Noun,Abbrv; Pr:zipit]
Blorgson [P:Noun,Prop; A:LocaleEn]
Zİ [P:Noun,Abbrv; Pr:zi,zay]
pıtırcık [P:Adj; Index:2]
pıtırcık [P:Adj; A:Voicing]
blorg [P:Noun; A:InverseHarmony]
şarkuk [A:NoVoicing]
tümbek [P:Adj]
dağkuşu [A:CompoundP3sg; Roots:dağ-kuş]
gölyağı [A:CompoundP3sg; Roots:göl-yağ]
zırzırotu [A:CompoundP3sg; Roots:zırzırot]
kıpçık [Ref:kıpçak]
kıpçak
fışkırak [P:Adj; Ref:fışkır_Verb]
pırpır [P:Dup]
hoppala [P:Interj]
gürültüce [P:Adv]
anca [P:Conj]
3G [P:Noun,Abbrv]
kitap
ağaç [P:Noun; A:Voicing]
## a comment, which is left out
"""


def dictionary_words(text: str, count: int, seed: int) -> list[str]:
    """Up to `count` entries of a dictionary, each as it is, in lowercase, and with
    suffixes. The suffixes are added whether they fit the word or not."""
    nouns = ["", "lar", "ler", "ı", "i", "u", "ü", "a", "e", "da", "de", "dan", "den"]
    nouns += ["ım", "im", "ları", "leri", "ya", "ye", "nın", "nin", "'nin", "'da"]
    nouns += ["'ya", "lık", "cı", "sı", "si", "ğı", "ği", "ca", "ce", "ken"]
    verbs = ["mak", "mek", "dı", "di", "yor", "ıyor", "iyor", "acak", "ecek", "ar"]
    verbs += ["er", "ır", "ir", "ma", "me", "an", "en", "ıl", "il", "dır", "t"]
    lines = [line.split(" ")[0] for line in text.split("\n") if line.strip()]
    rng = random.Random(seed)
    words = []
    for word in rng.sample(lines, min(count, len(lines))):
        words += [word, word.lower()]
        if word.endswith(("mak", "mek")):
            words += [word[:-3] + suffix for suffix in verbs]
        words += [word + suffix for suffix in nouns]
        words += [word.lower() + suffix for suffix in rng.sample(nouns, 5)]
    return words


def added(tmp_path, text: str, options: dict, before: list[str] = ()):
    """A Python and a Rust analyzer with `options` that have added the dictionary
    `text`. Both analyze the words of `before` first and must agree on them."""
    path = tmp_path / "words.dict"
    path.write_text(text, encoding="utf8")
    python = zeyrek.MorphAnalyzer(pure_python=True, **options)
    rust = zeyrek.MorphAnalyzer(**options)
    for word in before:
        assert rust.analyze_word(word) == python.analyze_word(word)
    python.add_dictionary(str(path))
    rust.add_dictionary(path)
    return python, rust


def compare(python, rust, words: list[str], seed: int):
    for word in words:
        assert rust.analyze_word(word) == python.analyze_word(word), repr(word)
        assert rust.derived_lemmas(word) == python.derived_lemmas(word), repr(word)
    for text in made_sentences(100, seed, words):
        assert rust.analyze(text) == python.analyze(text), repr(text)
        assert rust.disambiguate(text) == python.disambiguate(text), repr(text)
        assert rust.lemmatize(text) == python.lemmatize(text), repr(text)


def dictionaries() -> dict[str, str]:
    # The obsolete dictionary starts with a note marked with one "#", which the reader
    # doesn't skip. The other lines dropped here have the attribute `Plural`, which
    # zeyrek doesn't have.
    lines = (TR / "tdk-obsolete.dict").read_text("utf8").split("\n")[1:]
    obsolete = "\n".join(line for line in lines if " Plural" not in line)
    return {
        "made-up": MADE_UP,
        "informal": (TR / "informal.dict").read_text("utf8"),
        "obsolete": obsolete,
        "locations": (TR / "locations-tr.dict").read_text("utf8"),
    }


@pytest.mark.parametrize("name", dictionaries())
def test_rust_adds_dictionaries_as_python(tmp_path, name):
    text = dictionaries()[name]
    python, rust = added(tmp_path, text, {})
    compare(python, rust, dictionary_words(text, 400, seed=23), seed=23)


@pytest.mark.parametrize(
    "options",
    [{"informal": True}, {"ignore_diacritics": True}, {"cache_size": 0}],
    ids=str,
)
def test_rust_adds_dictionaries_as_python_with_its_options(tmp_path, options):
    text = MADE_UP + dictionaries()["informal"]
    words = dictionary_words(text, 500, seed=24)
    # Analyzing words first fills the cache and the index of stems without
    # diacritics. The dictionary's stems are then added to a filled index.
    python, rust = added(tmp_path, text, options, before=["cocuk", *words[:200]])
    compare(python, rust, words, seed=24)


def test_rust_adds_one_dictionary_after_another_as_python(tmp_path):
    python, rust = added(tmp_path, MADE_UP, {})
    path = tmp_path / "more.dict"
    path.write_text("kıpçık [P:Adj]\nzıpzıplamak\nhopçuk [A:Voicing]\n", "utf8")
    python.add_dictionary(str(path))
    rust.add_dictionary(path)
    compare(python, rust, dictionary_words(MADE_UP + "hopçuk", 100, seed=25), seed=25)


@pytest.mark.parametrize(
    "line", ["kelime [P:Noun", "kelime [P Noun]", "kelime [P:Yok]", "kelime [A:Yok]"]
)
def test_rust_rejects_malformed_lines_as_python(tmp_path, line):
    path = tmp_path / "bad.dict"
    path.write_text(f"pırtıbık\n{line}\n", encoding="utf8")
    with pytest.raises(ValueError):
        zeyrek.MorphAnalyzer(pure_python=True).add_dictionary(str(path))
    with pytest.raises(ValueError):
        zeyrek.MorphAnalyzer().add_dictionary(str(path))
