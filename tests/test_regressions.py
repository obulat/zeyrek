import os
import subprocess
import sys
from pathlib import Path

import pytest

import zeyrek
from tests.pyodide import needs_processes
from zeyrek import unknown_tokens
from zeyrek.attributes import PhoneticAttribute, calculate_phonetic_attributes
from zeyrek.lexicon import RootLexicon
from zeyrek.morphology import MorphAnalyzer
from zeyrek.morphotactics import SuffixTransition, generate_surface

FIRST_10K = Path(zeyrek.__file__).parent / "resources" / "tr" / "first-10K"


@pytest.fixture(scope="module")
def analyzer():
    return MorphAnalyzer()


def lemmas(analyzer, word):
    return sorted(
        {parse.lemma for result in analyzer.analyze(word) for parse in result}
    )


def morphemes(analyzer, word):
    return [parse.formatted for result in analyzer.analyze(word) for parse in result]


def test_cached_phonetic_attributes_are_not_shared():
    first = calculate_phonetic_attributes("ev")
    first.add(PhoneticAttribute.ExpectsConsonant)
    assert PhoneticAttribute.ExpectsConsonant not in calculate_phonetic_attributes("ev")


def test_analysis_does_not_change_after_many_words():
    analyzer = MorphAnalyzer()
    probes = ["gelip", "gerekiyor", "kazanarak", "söylendi"]
    before = {word: morphemes(analyzer, word) for word in probes}
    for line in FIRST_10K.read_text(encoding="utf8").splitlines():
        if line.strip():
            analyzer.analyze(line.split()[0])
    assert {word: morphemes(analyzer, word) for word in probes} == before


@needs_processes
@pytest.mark.parametrize("seed", ["0", "1", "2", "3"])
def test_voicing_and_doubling_do_not_depend_on_hash_seed(seed):
    code = "from zeyrek import MorphAnalyzer; print(sorted({p.lemma for r in MorphAnalyzer().analyze('reddi') for p in r}))"
    output = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONHASHSEED": seed},
    ).stdout
    assert "'ret'" in output


@pytest.mark.parametrize(
    "word, morpheme",
    [
        ("olmalı", "Neces"),
        ("gülmeli", "Neces"),
        ("okumalıyız", "Neces"),
        ("olmaksızın", "WithoutHavingDoneSo"),
        ("okumaksızın", "WithoutHavingDoneSo"),
        ("olurcasına", "AsIf"),
        ("koşarcasına", "AsIf"),
    ],
)
def test_suffix_vowels_follow_the_vowel_before_them(analyzer, word, morpheme):
    assert any(f":{morpheme}" in formatted for formatted in morphemes(analyzer, word))


@pytest.mark.parametrize("word", ["olmalu", "gülmelü", "okumaksuzun"])
def test_wrong_vowel_harmony_is_rejected(analyzer, word):
    assert lemmas(analyzer, word) == ["Unk"]


@pytest.mark.parametrize(
    "word, lemma",
    [
        ("beraatı", "beraat"),
        ("beraata", "beraat"),
        ("beraati", "beraat"),
        ("emlakı", "emlak"),
        ("istirahatı", "istirahat"),
    ],
)
def test_everyday_spelling_without_voicing(analyzer, word, lemma):
    assert lemma in lemmas(analyzer, word)


@needs_processes
def test_zeyrek_works_without_nltk():
    code = (
        "import sys; sys.modules['nltk'] = None; from zeyrek import MorphAnalyzer; analyzer = MorphAnalyzer(); "
        "print(analyzer.analyze('Ali geldi.')); "
        "print(sorted({p.lemma for p in analyzer.analyze_word('davacının')}), "
        "[p.lemma for p in analyzer.analyze_word('xqzt')])"
    )
    output = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout
    assert "'dava'" in output and "['Unk']" in output


@pytest.mark.parametrize("word", ["Ankara'da", "Ankara’da"])
def test_analyze_word_drops_apostrophes(analyzer, word):
    assert "Ankara" in {parse.lemma for parse in analyzer.analyze_word(word)}


@pytest.mark.parametrize(
    "word, formatted",
    [
        # https://github.com/obulat/zeyrek/issues/9
        ("Melik'in", "[Melik:Noun,Prop] melik:Noun+A3sg+in:Gen"),
        ("Melikşah’ın", "[Melikşah:Noun,Prop] melikşah:Noun+A3sg+ın:Gen"),
        ("Ali'nin", "[Ali:Noun,Prop] ali:Noun+A3sg+nin:Gen"),
        # As in Zemberek, an unknown stem is a proper noun unless it has dots.
        ("XYZ'de", "[Xyz:Noun,Prop] xyz:Noun+A3sg+de:Loc"),
        # https://github.com/obulat/zeyrek/issues/15
        ("3", "[3:Num,Card] 3:Num"),
        ("3'te", "[3:Num,Card] 3:Num|Zero→Noun+A3sg+te:Loc"),
        ("1990'larda", "[1990:Num,Card] 1990:Num|Zero→Noun+lar:A3pl+da:Loc"),
        ("1.000'den", "[1.000:Num,Card] 1.000:Num|Zero→Noun+A3sg+den:Abl"),
        ("3,5'ten", "[3,5:Num,Real] 3,5:Num|Zero→Noun+A3sg+ten:Abl"),
    ],
)
def test_words_missing_from_the_lexicon(analyzer, word, formatted):
    assert formatted in [parse.formatted for parse in analyzer.analyze_word(word)]


def test_apostrophe_keeps_the_root_from_the_lexicon(analyzer):
    assert {parse.lemma for parse in analyzer.analyze_word("istanbul'daki")} == {
        "İstanbul"
    }


def test_analyze_keeps_apostrophes_for_the_analyzer(analyzer):
    words = analyzer.analyze("3'te Melik’in evindeydim.")
    assert [result[0].lemma for result in words] == ["3", "Melik", "ev", "."]


@pytest.mark.parametrize(
    "word", ["olacak", "gelecek", "okuyacak", "yapacak", "edilecek"]
)
def test_future_tense_survives_a_suffix_that_ends_the_word(analyzer, word):
    assert any("Fut+A3sg" in parse.formatted for parse in analyzer.analyze_word(word))


def test_unknown_word_gives_one_entry(analyzer):
    assert len(analyzer.analyze("xqzt ev")) == 2


@pytest.mark.parametrize(
    "word, lemma",
    [
        ("kitapla", "kitap"),
        ("bıçakla", "bıçak"),
        ("ayakla", "ayak"),
        ("amaçla", "amaç"),
        ("panikle", "panik"),
    ],
)
def test_instrumental_after_a_hard_consonant(analyzer, word, lemma):
    assert any(
        parse.lemma == lemma and ":Ins" in parse.formatted
        for parse in analyzer.analyze_word(word)
    )


@pytest.mark.parametrize(
    "word, lemma", [("kitabla", "kitap"), ("ayağla", "ayak"), ("bıçağla", "bıçak")]
)
def test_instrumental_after_a_softened_consonant_is_rejected(analyzer, word, lemma):
    assert lemma not in {parse.lemma for parse in analyzer.analyze_word(word)}


@pytest.mark.parametrize(
    "word, lemma",
    [
        ("müteahhitin", "müteahhit"),
        ("müteahhite", "müteahhit"),
        ("keşife", "keşif"),
        ("müdafiinin", "müdafii"),
    ],
)
def test_everyday_spelling_of_court_words(analyzer, word, lemma):
    assert lemma in {
        parse.lemma for parse in analyzer.analyze_word(word) if parse.pos != "Unk"
    }


@pytest.mark.parametrize(
    "word, lemma",
    [
        ("alçağa", "alçak"),
        ("ufağı", "ufak"),
        ("yumuşağı", "yumuşak"),
        ("çabuğu", "çabuk"),
    ],
)
def test_adjectives_get_voicing(analyzer, word, lemma):
    assert lemma in {parse.lemma for parse in analyzer.analyze_word(word)}


@pytest.mark.parametrize("word", ["bozuku", "ortakı", "yumuşakı"])
def test_unvoiced_adjective_before_a_vowel_is_rejected(analyzer, word):
    assert [parse.lemma for parse in analyzer.analyze_word(word)] == ["Unk"]


@pytest.mark.parametrize(
    "word, lemmas",
    [
        # https://github.com/obulat/zeyrek/issues/19
        ("çekilişle", ["çek", "çekil", "çekiliş"]),
        ("çocukluğumuz", ["çocuk", "çocukluk"]),
        ("gidişte", ["git", "gidiş"]),
        ("kitabımda", ["kitap"]),
    ],
)
def test_derived_lemmas(analyzer, word, lemmas):
    assert lemmas in analyzer.derived_lemmas(word)


def test_derived_lemmas_of_an_unknown_word(analyzer):
    assert analyzer.derived_lemmas("xqzt") == []


@pytest.mark.parametrize(
    "word, lemma",
    [
        # https://github.com/obulat/zeyrek/issues/34
        ("Rezzâk-ı", "Rezzak"),
        ("bakiye-i", "bakiye"),
        ("Mün'im-i", "Münim"),
        ("Şeyh-ül", "şeyh"),
        ("Zülcelâle", "Zülcelâl"),
    ],
)
def test_ottoman_compounds(analyzer, word, lemma):
    assert lemma in {parse.lemma for parse in analyzer.analyze_word(word)}


@pytest.mark.parametrize(
    ("word", "lemma"),
    [("te'lif", "telif"), ("i'lan", "ilân"), ("san'at", "sanat"), ("Mes'ud", "Mesud")],
)
def test_ottoman_apostrophes_stand_for_a_letter(analyzer, word, lemma):
    assert lemma in {parse.lemma for parse in analyzer.analyze_word(word)}


@pytest.mark.parametrize("word", ["Matt'in", "Levi's", "McDonald's", "Erdoğan'n"])
def test_foreign_apostrophes_arent_ottoman(analyzer, word):
    """Without the apostrophe, these would be "Matti" with -n, "Levis" and so on."""
    assert [parse.lemma for parse in analyzer.analyze_word(word)] == ["Unk"]


def test_hyphen_without_an_izafet_is_still_unknown(analyzer):
    assert [parse.lemma for parse in analyzer.analyze_word("ev-ler")] == ["Unk"]


def test_an_analyzer_with_its_own_lexicon_does_not_change_other_analyzers():
    MorphAnalyzer(lexicon=RootLexicon.from_lines(["beyaz [P:Adj]"]))
    formatted = {parse.formatted for parse in MorphAnalyzer().analyze_word("onun")}
    assert "[o:Pron,Pers] o:Pron+A3sg+nun:Gen" in formatted


@pytest.mark.parametrize(
    ("word", "formatted"),
    [
        # Words added to Zemberek's dictionary in 2026.
        ("blokzincir", ["[blokzincir:Noun] blokzincir:Noun+A3sg"]),
        # A LocaleEn word is lowercased with English rules.
        ("aids", ["[AIDS:Noun,Abbrv] aids:Noun+A3sg"]),
        # "AI [Pr:eyay,ai,eya]" takes the suffixes of each reading.
        ("AI'ya", ["[AI:Noun,Abbrv] aı:Noun+A3sg+ya:Dat"]),
        ("AI'ye", ["[AI:Noun,Abbrv] aı:Noun+A3sg+ye:Dat"]),
        # Roots keep their hyphens and lose their dots.
        ("e-posta", ["[e-posta:Noun] e-posta:Noun+A3sg"]),
        ("Prof.", ["[Prof:Noun,Abbrv] prof:Noun+A3sg"]),
    ],
)
def test_zemberek_0_20_dictionary(analyzer, word, formatted):
    assert [parse.formatted for parse in analyzer.analyze_word(word)] == formatted


def test_abbreviations_do_not_take_become_or_acquire(analyzer):
    formatted = [parse.formatted for parse in analyzer.analyze_word("alan")]
    assert not [f for f in formatted if "Abbrv" in f]


def test_a_word_already_in_the_dictionaries_adds_no_stems(tmp_path):
    analyzer = MorphAnalyzer()
    stems = analyzer.morphotactics.stem_transitions
    before = len(stems.prefix_matches("kitabı"))
    dictionary = tmp_path / "words.txt"
    dictionary.write_text("kitap [A:Voicing]\nglorbu\n", encoding="utf8")
    analyzer.add_dictionary(str(dictionary))
    assert len(stems.prefix_matches("kitabı")) == before
    assert stems.prefix_matches("glorbu")


@pytest.mark.parametrize(
    "word",
    [
        "yoksa", "yok", "yoktan", "yoku", "yoğu", "gasp", "gasptan", "stok",
        "stoktan", "kayıt", "kayıttan", "Selçuklu", "sır", "koyun", "hal",
    ],
)  # fmt: skip
def test_analyses_are_not_duplicated(analyzer, word):
    formatted = [parse.formatted for parse in analyzer.analyze_word(word)]
    assert formatted != ["Unk"]
    assert len(formatted) == len(set(formatted))


@pytest.mark.parametrize(
    "word, formatted",
    [
        ("yoku", "[yok:Adj] yok:Adj|Zero→Noun+A3sg+u:Acc"),
        ("yoğu", "[yok:Adj] yoğ:Adj|Zero→Noun+A3sg+u:Acc"),
    ],
)
def test_both_voicings_of_yok_are_kept(analyzer, word, formatted):
    assert formatted in [parse.formatted for parse in analyzer.analyze_word(word)]


def test_duplicate_analyses_keep_the_item_with_the_lower_index():
    lexicon = RootLexicon.from_lines(
        ["yok [P:Adj; A:NoVoicing; Index:2]", "yok [P:Adj; A:Voicing; Index:1]"]
    )
    analyses = MorphAnalyzer(lexicon=lexicon)._parse("yoksa")
    assert analyses
    assert {analysis.dict_item.index for analysis in analyses} == {1}


def test_added_dictionary_clears_the_cache(tmp_path):
    analyzer = MorphAnalyzer()
    assert [parse.lemma for parse in analyzer.analyze_word("glorbuda")] == ["Unk"]
    dictionary = tmp_path / "words.txt"
    dictionary.write_text("glorbu [P:Noun]\n", encoding="utf8")
    analyzer.add_dictionary(str(dictionary))
    assert "glorbu" in {parse.lemma for parse in analyzer.analyze_word("glorbuda")}


def test_a_word_defined_twice_is_added_once():
    lexicon = RootLexicon.from_lines(["glorbu", "glorbu"])
    assert [item.id_ for item in lexicon.items] == ["glorbu_Noun"]


@pytest.mark.parametrize(
    "text, formatted",
    [
        ("Bu kitabı okudum.", "[kitap:Noun] kitab:Noun+A3sg+ı:Acc"),
        ("Ali'nin kitabı masada.", "[kitap:Noun] kitab:Noun+A3sg+ı:P3sg"),
    ],
)
def test_disambiguate_chooses_the_analysis_from_the_sentence(analyzer, text, formatted):
    assert analyzer.disambiguate(text)[1].formatted == formatted


@pytest.mark.parametrize(
    "text, lemmas",
    [
        ("Mektup onun tarafından yazıldı.", ["mektup", "o", "taraf", "yazmak", "."]),
        ("Bu sene çok kar yağdı.", ["bu", "sene", "çok", "kar", "yağmak", "."]),
        ("xqzt geldi.", ["xqzt", "gelmek", "."]),
    ],
)
def test_lemmatize_uses_the_sentence(analyzer, text, lemmas):
    assert analyzer.lemmatize(text) == lemmas


def test_disambiguate_keeps_unknown_words(analyzer):
    assert [parse.lemma for parse in analyzer.disambiguate("xqzt geldi.")] == [
        "Unk",
        "gelmek",
        ".",
    ]


def test_disambiguation_model_weights():
    from zeyrek.disambiguation import default_weights

    weights = default_weights()
    assert len(weights) == 321_644
    # A perceptron updates the weights of a lemma in the three positions together.
    assert weights.get("10:kitap") == weights.get("10b:kitap") != 0
    assert weights.get("10:xqzt") == 0


def test_disambiguation_accuracy_on_the_annotated_sentences(analyzer):
    from tests.evaluate_disambiguation import evaluate

    result = evaluate(analyzer)
    assert not result.missing
    assert result.model / result.ambiguous > 0.92


def _choice(analyzer, text, word):
    return next(p.formatted for p in analyzer.disambiguate(text) if p.word == word)


@pytest.mark.parametrize(
    ("text", "word", "formatted"),
    [
        ("Dün Umut geldi.", "Umut", "[Umut:Noun,Prop] umut:Noun+A3sg"),
        ("Dün umut geldi.", "umut", "[umut:Noun] umut:Noun+A3sg"),
        ("Bu kararı Batı destekledi.", "Batı", "[Batı:Noun,Prop] batı:Noun+A3sg"),
        ("Bu kararı batı destekledi.", "batı", "[batı:Noun] batı:Noun+A3sg"),
        ("Dün Deniz geldi.", "Deniz", "[Deniz:Noun,Prop] deniz:Noun+A3sg"),
        ("Dün deniz duruldu.", "deniz", "[deniz:Noun] deniz:Noun+A3sg"),
        ("Dün Hakan geldi.", "Hakan", "[Hakan:Noun,Prop] hakan:Noun+A3sg"),
        # "Döndü" and "Duran" are names too, but the dictionaries leave them out, as
        # the verbs are far more common at the start of a sentence.
        ("Döndü ve baktı.", "Döndü", "[dönmek:Verb] dön:Verb+dü:Past+A3sg"),
    ],
)
def test_the_case_of_a_word_tells_a_name_from_a_noun(analyzer, text, word, formatted):
    assert _choice(analyzer, text, word) == formatted


def test_celal_takes_front_vowels(analyzer):
    assert "[Celal:Noun,Prop] celal:Noun+A3sg+e:Dat" in [
        parse.formatted for parse in analyzer.analyze_word("Celal'e")
    ]


@pytest.mark.parametrize(
    ("text", "lemmas"),
    [
        ("Piyade er Serkan geldi", {"er", "ermek"}),
        # In all-lowercase text, case says nothing, so the proper noun stays possible.
        ("piyade er serkan geldi", {"er", "ermek", "Er"}),
        ("Piyade Er Serkan geldi", {"er", "ermek", "Er"}),
    ],
)
def test_a_lowercase_word_loses_its_proper_nouns(text, lemmas):
    from zeyrek.disambiguation import drop_lowercase_proper_nouns

    analyzer = MorphAnalyzer(pure_python=True)
    tokens = text.split()
    analyses = [list(analyzer._parse(token)) for token in tokens]
    kept = drop_lowercase_proper_nouns(tokens, analyses)
    assert {a.dict_item.lemma for a in kept[1]} == lemmas
    # "Serkan" is only a proper noun, so it's kept in lowercase too.
    assert kept[2] == analyses[2] != []


@pytest.mark.parametrize(
    ("text", "word", "formatted"),
    [
        # The genitive four words back needs a possessed word.
        (
            "Bir polis memurumuzun olay yerinde kalbi durdu.",
            "kalbi",
            "[kalp:Noun] kalb:Noun+A3sg+i:P3sg",
        ),
        # "yardımı" takes the genitive, so "yaralıları" stays an object.
        (
            "Vatandaşların yardımı ile kurtarılan bazı yaralıları hastaneye götürdü.",
            "yaralıları",
            "[yara:Noun] yara:Noun+A3sg|lı:With→Adj|Zero→Noun+lar:A3pl+ı:Acc",
        ),
        # A participle before a verb is the verb's object, not an adjective.
        (
            "Dolandırıcılık yaptıkları iddia edilen 6 kişi tutuklandı.",
            "yaptıkları",
            "[yapmak:Verb] yap:Verb|tık:PastPart→Noun+A3sg+ları:P3pl",
        ),
        (
            "Yaptıkları iş çok güzel.",
            "Yaptıkları",
            "[yapmak:Verb] yap:Verb|tık:PastPart→Adj+ları:P3pl",
        ),
        # "Öğrencilerin" is the subject of "okumaları", and "kitabı" its object.
        (
            "Öğrencilerin bu sergiden sonra bu kitabı okumaları gerekiyor.",
            "kitabı",
            "[kitap:Noun] kitab:Noun+A3sg+ı:Acc",
        ),
        # "sözleşmesinin" takes "futbolcunun", and "olması" takes it in turn.
        (
            (
                "Sezon sonunda 8 futbolcunun sözleşmesinin bitecek olması yönetimi "
                "şimdiden düşündürmeye başladı."
            ),
            "yönetimi",
            "[yönetim:Noun] yönetim:Noun+A3sg+i:Acc",
        ),
        # "önerisiyle" takes "bankacıların", with "da" between them.
        (
            (
                "Dış borçlanma yapamayan hükümet de bankacıların da önerisiyle faiz "
                "kazançlarını beyan dışında tutarak dövize talebi önledi."
            ),
            "talebi",
            "[talep:Noun] taleb:Noun+A3sg+i:Acc",
        ),
        # A name with -I after an apostrophe is an accusative.
        (
            (
                "FKÖ'nün 15 Kasım 1988'de Cezayir'deki simgesel bağımsızlık ilanından bu "
                "yana Filistin'i tanıyan devletlerin sayısı arttı."
            ),
            "Filistin'i",
            "[Filistin:Noun,Prop] filistin:Noun+A3sg+i:Acc",
        ),
        # "alan" is also a noun, field, so it isn't the verb that follows.
        (
            "Kopyalamak üzere seçtiğiniz alan gizlenmiş hücreler içeriyor.",
            "seçtiğiniz",
            "[seçmek:Verb] seç:Verb|tiğ:PastPart→Adj+iniz:P2pl",
        ),
        # "varolan" isn't a verb that follows: both participles modify "konsolu".
        (
            "Yeni konsol için temel olarak kullanmak istediğiniz varolan konsolu açın.",
            "istediğiniz",
            "[istemek:Verb] iste:Verb|diğ:PastPart→Adj+iniz:P2pl",
        ),
        # "yarısındaki" takes "yılın" across "ilk".
        (
            (
                "Örneğin, ilk iki çeyreği gruplandırarak yılın ilk yarısındaki "
                "satışları dönem satışlarıyla karşılaştırabilirsiniz."
            ),
            "satışları",
            "[satış:Noun] satış:Noun+lar:A3pl+ı:Acc",
        ),
        # "listenin veya veritabanının" is one genitive, which "sütununda" takes.
        (
            (
                "Bir listenin veya veritabanının bir sütununda belirttiğiniz "
                "koşulları karşılayan hücreleri sayar."
            ),
            "koşulları",
            "[koşul:Noun] koşul:Noun+lar:A3pl+ı:Acc",
        ),
        # "işleminin" is the subject of "içermeyeceğini", later in the clause.
        (
            (
                "Arama işleminin devre dışı bırakılmış hesapları içerip "
                "içermeyeceğini belirtir."
            ),
            "hesapları",
            "[hesap:Noun] hesap:Noun+lar:A3pl+ı:Acc",
        ),
        # "Maçın" is the possessor of "tarafı", not the subject of a later verb.
        (
            (
                "Maçın tek güzel tarafı ise hafta sonu futbol derbisinden önce bu "
                "maçta salonu dolduran iki takım taraftarlarının olay çıkarmaması ve "
                "küfürsüz tezahürat etmeleri oldu."
            ),
            "tarafı",
            "[taraf:Noun] taraf:Noun+A3sg+ı:P3sg",
        ),
        # After a singular genitive, "eserlerini" is "his works", not "their work".
        (
            "Gece sadece Zeki Müren'in unutulmaz eserlerini seslendirecek.",
            "eserlerini",
            "[eser:Noun] eser:Noun+ler:A3pl+i:P3sg+ni:Acc",
        ),
        (
            "Kadın adamın söylediklerini yazdı.",
            "söylediklerini",
            "[söylemek:Verb] söyle:Verb|dik:PastPart→Noun+ler:A3pl+i:P3sg+ni:Acc",
        ),
        # "yönetiminin" is the subject of "olduğunu": the government is in their hands.
        (
            "Ülkenin yönetiminin ellerinde olduğunu söylediler.",
            "ellerinde",
            "[el:Noun] el:Noun+A3sg+leri:P3pl+nde:Loc",
        ),
        # A plural genitive leaves "their book" as it is.
        (
            "Çocukların kitaplarını okudum.",
            "kitaplarını",
            "[kitap:Noun] kitap:Noun+A3sg+ları:P3pl+nı:Acc",
        ),
        # Making "numaraları" possessive doesn't change the words around it.
        (
            "Sirkin esas numaraları yine kirli olacak.",
            "numaraları",
            "[numara:Noun] numara:Noun+lar:A3pl+ı:P3sg",
        ),
        ("Sirkin esas numaraları yine kirli olacak.", "esas", "[esas:Adj] esas:Adj"),
    ],
)
def test_disambiguation_rules(analyzer, text, word, formatted):
    assert _choice(analyzer, text, word) == formatted


@pytest.mark.parametrize(
    "word, formatted",
    [
        ("kendi", "[kendi:Pron,Reflex] kendi:Pron+A3sg+P3sg"),
        ("bence", "[ben:Pron,Pers] ben:Pron+A1sg+ce:Equ"),
        ("öteki", "[öte:Noun] öte:Noun+A3sg|ki:Rel→Adj"),
        ("deyip", "[demek:Verb] de:Verb|yip:AfterDoingSo→Adv"),
        ("deyişle", "[demek:Verb] de:Verb|yiş:Inf3→Noun+A3sg+le:Ins"),
        (
            "görmezden",
            "[görmek:Verb] gör:Verb+me:Neg|z:AorPart→Adj|Zero→Noun+A3sg+den:Abl",
        ),
        (
            "evdelerdi",
            "[ev:Noun] ev:Noun+A3sg+de:Loc|Zero→Verb+Pres+ler:A3pl+di:Past",
        ),
        ("benimki", "[ben:Pron,Pers] ben:Pron+A1sg+im:Gen|ki:Rel→Pron+A3sg"),
        ("gibi", "[GİB:Noun,Abbrv] gib:Noun+A3sg+i:P3sg"),
        ("Tl'lik", "[Tl:Noun,Abbrv] tl:Noun+A3sg|lik:Ness→Noun+A3sg"),
        ("para", "[Par:Noun,Abbrv] par:Noun+A3sg+a:Dat"),
    ],
)
def test_morphotactics_match_zemberek(analyzer, word, formatted):
    assert formatted in [parse.formatted for parse in analyzer.analyze_word(word)]


@pytest.mark.parametrize(
    "word, formatted",
    [
        ("diyip", "[demek:Verb] di:Verb|yip:AfterDoingSo→Adv"),
        ("kendi", "[kendi:Pron,Reflex] kendi:Pron+A2sg+P3sg"),
        ("ordu", "[Ord:Noun,Abbrv] ord:Noun+A3sg+u:Acc"),
    ],
)
def test_morphotactics_reject_what_zemberek_rejects(analyzer, word, formatted):
    assert formatted not in [parse.formatted for parse in analyzer.analyze_word(word)]


@pytest.mark.parametrize(
    "word, formatted",
    [
        ("Hastanesi'ne", "[hastane:Noun] hastane:Noun+A3sg+si:P3sg+ne:Dat"),
        ("Irak'ta", "[ırak:Noun] ırak:Noun+A3sg+ta:Loc"),
        ("Irak'ta", "[Irak:Noun,Prop] ırak:Noun+A3sg+ta:Loc"),
        ("TBMM'nin", "[Tbmm:Noun,Abbrv] tbmm:Noun+A3sg+nin:Gen"),
        ("H.T.'nin", "[Ht:Noun,Abbrv] ht:Noun+A3sg+nin:Gen"),
        ("2.", "[2.:Num,Ord] 2.:Num"),
        ("10:30'da", "[10:30:Num,Clock] 10:30:Num|Zero→Noun+A3sg+da:Loc"),
        ("10.00'da", "[10.00:Num,Clock] 10.00:Num|Zero→Noun+A3sg+da:Loc"),
        (
            "10.05.2026'da",
            "[10.05.2026:Num,Date] 10.05.2026:Num|Zero→Noun+A3sg+da:Loc",
        ),
        ("%50'si", "[%50:Num,Percent] %50:Num|Zero→Noun+A3sg+si:P3sg"),
        ("5/8", "[5/8:Num,Ratio] 5/8:Num"),
        ("3-5", "[3-5:Num,Range] 3-5:Num"),
        ("IV'ün", "[IV:Num,RomanNumeral] IV:Num|Zero→Noun+A3sg+ün:Gen"),
        ("XIX.", "[XIX.:Num,RomanNumeral] XIX.:Num"),
        (
            "www.google.com'a",
            "[www.google.com:Noun,Url] wwwgooglecom:Noun+A3sg+a:Dat",
        ),
        ("@obulat'a", "[@obulat:Noun,Mention] ?obulat:Noun+A3sg+a:Dat"),
        (":)", "[:):Noun,Emoticon] :):Noun+A3sg"),
        ("#istanbul", "[?istanbul:Noun,HashTag] ?istanbul:Noun+A3sg"),
        ("ali@example.com", "[ali?example.com:Noun,Email] ali?example.com:Noun+A3sg"),
        ("10da", "[10:Num,Card] 10:Num|Zero→Noun+A3sg+da:Loc"),
        ("S3'te", "[S3:Noun,Abbrv] s3:Noun+A3sg+te:Loc"),
        ("meb.gov.tr'ye", "[meb.gov.tr:Noun,Url] mebgovtr:Noun+A3sg+ye:Dat"),
        (
            "1000000000000000000'dan",
            "[1000000000000000000:Noun,Prop] 1000000000000000000:Noun+A3sg+dan:Abl",
        ),
        ("😀", "[😀:Noun,Emoticon] 😀:Noun+A3sg"),
        ("’", "[':Punc] ':Punc"),
    ],
)
def test_unknown_tokens_like_zemberek(analyzer, word, formatted):
    assert formatted in [parse.formatted for parse in analyzer.analyze_word(word)]


@pytest.mark.parametrize(
    "word", ["1.000.000.000.000.000.000'de", "IIII'te", "XIX'", "'te", "XYZ."]
)
def test_unknown_tokens_zemberek_does_not_analyze(analyzer, word):
    assert [parse.formatted for parse in analyzer.analyze_word(word)] == ["Unk"]


def test_known_proper_nouns_do_not_get_a_common_reading(analyzer):
    assert [parse.formatted for parse in analyzer.analyze_word("Ankara'da")] == [
        "[Ankara:Noun,Prop] ankara:Noun+A3sg+da:Loc"
    ]


@pytest.mark.parametrize(
    "number, ending",
    [
        ("123", "üç"),
        ("12300", "yüz"),
        ("a20", "yirmi"),
        ("100", "yüz"),
        ("10.00", "sıfır"),
        ("1abc", ""),
    ],
)
def test_numeral_ending(number, ending):
    assert unknown_tokens.numeral_ending(number) == ending


def item_analyses(analyzer, word):
    return [
        (analysis.dict_item.id_, "+".join(m.id_ for m, _ in analysis.morphemes))
        for analysis in analyzer._analyze(word)
    ]


@pytest.mark.parametrize(
    ("word", "item", "analysis"),
    [
        # The graph named the demonstrative "o" without the index the dictionary gives
        # it, so it never got the readings that "bu" and "şu" get.
        ("onsuz", "o_Pron_Demons_1", "Pron+A3sg+Without+Adj"),
        ("onlu", "o_Pron_Demons_1", "Pron+A3sg+With+Adj"),
        ("onunki", "o_Pron_Demons_1", "Pron+A3sg+Gen+Rel+Pron+A3sg"),
        # "umum" was a pronoun without "Quant", which the graph expects, so it had
        # no pronoun analyses. It's now like "herkes" and "tümü".
        ("umum", "umum_Pron_Quant", "Pron+A3pl"),
        ("umumu", "umum_Pron_Quant", "Pron+A3pl+Acc"),
        ("öbürü", "öbür_Pron_Quant", "Pron+A3sg+P3sg"),
        ("öbürüne", "öbür_Pron_Quant", "Pron+A3sg+P3sg+Dat"),
        ("kimisi", "kimi_Pron_Quant", "Pron+A3sg+P3sg"),
        ("öteki", "öteki_Pron", "Pron+A3sg+P3sg"),
        ("ötekiler", "öteki_Pron", "Pron+A3pl"),
    ],
)
def test_pronouns_that_the_graph_names(analyzer, word, item, analysis):
    assert (item, analysis) in item_analyses(analyzer, word)


@pytest.mark.parametrize(
    ("word", "item", "analysis"),
    [
        ("Boğaziçi'ne", "Boğaziçi_Noun_Prop", "Noun+A3sg+Dat"),
        ("Kocaeli'nde", "Kocaeli_Noun_Prop", "Noun+A3sg+Loc"),
        ("Beyoğlu'ndan", "Beyoğlu_Noun_Prop", "Noun+A3sg+Abl"),
        # Zemberek 0.22.0 has no analysis for this form, though it is written too.
        ("Kocaeli'de", "Kocaeli_Noun_Prop", "Noun+A3sg+Loc"),
        ("zeytinyağına", "zeytinyağı_Noun", "Noun+A3sg+Dat"),
    ],
)
def test_names_that_end_like_a_possessive(analyzer, word, item, analysis):
    assert (item, analysis) in item_analyses(analyzer, word)


def test_a_compound_takes_no_case_without_n(analyzer):
    assert item_analyses(analyzer, "zeytinyağıya") == []


@pytest.mark.parametrize(
    ("word", "item", "analysis"),
    [
        ("Kürdü", "Kürt_Noun_Prop", "Noun+A3sg+Acc"),
        # Zemberek 0.22.0 has no analysis for a name that keeps its last letter.
        ("Kürt'ü", "Kürt_Noun_Prop", "Noun+A3sg+Acc"),
        ("uleması", "ulema_Noun", "Noun+A3pl+P3sg"),
        ("tamsayıya", "tamsayı_Noun", "Noun+A3sg+Dat"),
        ("buçuğu", "buçuk_Num_Card", "Num+Zero+Noun+A3sg+Acc"),
        ("frangı", "frank_Noun", "Noun+A3sg+Acc"),
        ("ayırdında", "ayırt_Noun", "Noun+A3sg+P3sg+Loc"),
        ("büyükşehrin", "büyükşehir_Noun", "Noun+A3sg+Gen"),
        ("büyükşehirin", "büyükşehir_Noun_1", "Noun+A3sg+Gen"),
    ],
)
def test_inflected_forms_of_dictionary_words(analyzer, word, item, analysis):
    assert (item, analysis) in item_analyses(analyzer, word)


@pytest.mark.parametrize("word", ["iki", "ilk", "in", "it"])
def test_common_words_are_not_abbreviations(analyzer, word):
    items = [item for item, _ in item_analyses(analyzer, word)]
    assert items and not any(item.endswith("_Abbrv") for item in items)


@pytest.mark.parametrize(
    ("sentence", "word", "reading"),
    [
        # With the entries of Zemberek 0.22.0, each word would get another reading.
        ("Çocuk topu attı.", "topu", "[top:Noun] top:Noun+A3sg+u:Acc"),
        ("Diğeri gitti.", "Diğeri", "[diğer:Adj] diğer:Adj|Zero→Noun+A3sg+i:P3sg"),
        (
            "Bu spor adrenalin dolu.",
            "adrenalin",
            "[adrenalin:Noun] adrenalin:Noun+A3sg",
        ),
        ("İtalya güzel.", "İtalya", "[İtalya:Noun,Prop] italya:Noun+A3sg"),
        ("Seyahat uzun sürdü.", "Seyahat", "[seyahat:Noun] seyahat:Noun+A3sg"),
        ("Onunla bu yüzden", "Onunla", "[o:Pron,Pers] o:Pron+A3sg+nunla:Ins"),
    ],
)
def test_common_readings_are_chosen(analyzer, sentence, word, reading):
    chosen = {parse.word: parse.formatted for parse in analyzer.disambiguate(sentence)}
    assert chosen[word] == reading


@pytest.mark.parametrize("word", ["içeri", "dışarı"])
def test_inside_and_outside_are_postpositions(analyzer, word):
    """As in "kapıdan içeri girdi" and "evden dışarı çıktı"."""
    assert (f"{word}_Postp_PCAbl", "Postp") in item_analyses(analyzer, word)


@pytest.mark.parametrize(("stem", "surface"), [("araba", "ı"), ("kitap", "aı")])
def test_only_the_first_vowel_of_a_suffix_is_dropped_after_a_vowel(
    analyzer, stem, surface
):
    """No suffix starts with two vowels, but Zemberek counts a dropped vowel as the
    first position, so the vowel after it is kept."""
    morphotactics = analyzer.morphotactics
    transition = SuffixTransition(morphotactics.noun_S, morphotactics.a3pl_S, "AI")
    attributes = calculate_phonetic_attributes(stem)
    assert generate_surface(transition, attributes) == surface


@pytest.mark.parametrize(
    ("word", "analyses"),
    [
        # The circumflex is only in "hâlâ", so "hal" with -a and "hala" don't fit.
        ("hâlâ", ["[hâlâ:Adv] hala:Adv"]),
        # Without it, every reading fits.
        (
            "hala",
            [
                "[hâlâ:Adv] hala:Adv",
                "[hal:Noun] hal:Noun+A3sg+a:Dat",
                "[hala:Noun] hala:Noun+A3sg",
            ],
        ),
        # "adet" and "âdet" are two items. Only "âdet" has the circumflex.
        ("âdet", ["[âdet:Noun] adet:Noun+A3sg"]),
        # The stem of a compound keeps its circumflex.
        (
            "rüzgârgülü",
            [
                "[rüzgârgülü:Noun] rüzgargülü:Noun+A3sg",
                "[rüzgârgülü:Noun] rüzgargülü:Noun+A3sg+P3sg",
            ],
        ),
    ],
)
def test_a_circumflex_must_be_in_the_stem(analyzer, word, analyses):
    """As Zemberek's `matchesCircumflex` checks: each circumflex of the word is in
    the stem, where the lemma has it."""
    assert [parse.formatted for parse in analyzer.analyze_word(word)] == analyses


def test_words_the_dictionaries_write_without_a_circumflex_are_analyzed(analyzer):
    """Zemberek gives "Usûl" no analysis, as the dictionary writes "usul". Every
    analysis is kept when none has the word's circumflexes."""
    assert [parse.formatted for parse in analyzer.analyze_word("Usûl")] == [
        "[usul:Adv] usul:Adv",
        "[usul:Noun] usul:Noun+A3sg",
    ]


def test_a_with_a_circumflex_is_a_back_vowel(analyzer):
    """ "â" takes the suffixes of "a", as in "Mevlânâ'yı", not "Mevlânâ'yi". The
    dictionaries don't have "Meclâ"."""
    assert [parse.formatted for parse in analyzer.analyze_word("Meclâ'yı")] == [
        "[Meclâ:Noun,Prop] meclâ:Noun+A3sg+yı:Acc"
    ]


def test_reciprocal_verbs_of_zemberek_0_21(analyzer):
    """Zemberek's dictionary has had `ağlaşmak [A:Reciprocal]` since 2019."""
    assert "[ağlaşmak:Verb] ağlaş:Verb|Recip→Verb+ıyor:Prog1+lar:A3pl" in [
        parse.formatted for parse in analyzer.analyze_word("ağlaşıyorlar")
    ]


@pytest.mark.parametrize(
    "word, formatted",
    [
        ("öpmüş", "[öpmek:Verb] öp:Verb+müş:Narr+A3sg"),
        ("deyince", "[demek:Verb] de:Verb|yince:When→Adv"),
        ("yiyince", "[yemek:Verb] yi:Verb|yince:When→Adv"),
        ("değillerdi", "[değil:Verb] değil:Verb+Neg+Pres+ler:A3pl+di:Past"),
        ("yoklardı", "[yok:Adj] yok:Adj|Zero→Verb+Pres+lar:A3pl+dı:Past"),
        ("varlardı", "[var:Adj] var:Adj|Zero→Verb+Pres+lar:A3pl+dı:Past"),
        ("sanayiine", "[sanayi:Noun] sanayi:Noun+A3sg+i:P3sg+ne:Dat"),
    ],
)
def test_words_zemberek_gives_no_correct_analysis(analyzer, word, formatted):
    assert formatted in [parse.formatted for parse in analyzer.analyze_word(word)]


def test_opmek_is_not_reciprocal(analyzer):
    assert [parse.formatted for parse in analyzer.analyze_word("öptü")] == [
        "[öpmek:Verb] öp:Verb+tü:Past+A3sg"
    ]


@pytest.mark.parametrize(
    "word, lemma",
    [
        ("sanayii", "sanayi"),
        ("camii", "cami"),
        ("bayii", "bayi"),
        ("Camii'ne", "cami"),
        ("Sanayii'nde", "sanayi"),
    ],
)
def test_possessive_of_an_arabic_word_has_its_lemma(analyzer, word, lemma):
    assert lemmas(analyzer, word) == [lemma]


@pytest.mark.parametrize("word", ["sanayicii", "sanayilii", "camicii", "bayicilii"])
def test_older_possessive_of_an_arabic_word_not_after_a_derivation(analyzer, word):
    assert lemmas(analyzer, word) == ["Unk"]


def test_older_possessive_of_an_arabic_word_has_one_analysis(analyzer):
    assert [parse.formatted for parse in analyzer.analyze_word("camiine")] == [
        "[cami:Noun] cami:Noun+A3sg+i:P3sg+ne:Dat"
    ]
    assert [parse.formatted for parse in analyzer.analyze_word("mevkiine")] == [
        "[mevki:Noun] mevki:Noun+A3sg+i:P3sg+ne:Dat"
    ]


@pytest.mark.parametrize(
    ("word", "reading"),
    [
        (
            "anlatın",
            "[anlamak:Verb] anla:Verb|t:Caus→Verb|ın:Pass→Verb+Imp+A2sg",
        ),
        (
            "gelebilindi",
            "[gelmek:Verb] gel:Verb|ebil:Able→Verb|in:Pass→Verb+di:Past+A3sg",
        ),
        ("oturdurdu", "[oturmak:Verb] otur:Verb|dur:Caus→Verb+du:Past+A3sg"),
        ("onlarlı", "[o:Pron,Pers] o:Pron+nlar:A3pl|lı:With→Adj"),
        ("gerilerki", "[geri:Noun] geri:Noun+ler:A3pl|ki:Rel→Adj"),
        ("düşeyazır", "[düşmek:Verb] düş:Verb|eyaz:Almost→Verb+ır:Aor+A3sg"),
    ],
)
def test_suffixes_that_do_not_go_together(analyzer, word, reading):
    assert reading not in [parse.formatted for parse in analyzer.analyze_word(word)]


@pytest.mark.parametrize(
    ("word", "reading"),
    [
        (
            "seninleyiz",
            "[sen:Pron,Pers] sen:Pron+A2sg+inle:Ins|Zero→Verb+Pres+yiz:A1pl",
        ),
        ("sendeyiz", "[sen:Pron,Pers] sen:Pron+A2sg+de:Loc|Zero→Verb+Pres+yiz:A1pl"),
        ("onlarsız", "[o:Pron,Pers] o:Pron+nlar:A3pl|sız:Without→Adj"),
        ("düşeyazar", "[düşmek:Verb] düş:Verb|eyaz:Almost→Verb+ar:Aor+A3sg"),
        ("aksuyun", "[aksu:Noun] aksu:Noun+A3sg+yun:Gen"),
        ("yiyekaldı", "[yemek:Verb] yi:Verb|yekal:Stay→Verb+dı:Past+A3sg"),
        ("yiyesiye", "[yemek:Verb] yi:Verb|yesiye:Adamantly→Adv"),
        ("demece", "[demek:Verb] de:Verb|mece:ActOf→Noun+A3sg"),
        (
            "süregelinen",
            "[sürmek:Verb] sür:Verb|egel:EverSince→Verb|in:Pass→Verb|en:PresPart→Adj",
        ),
        ("tweetliyor", "[tweetlemek:Verb] tweetl:Verb+iyor:Prog1+A3sg"),
        ("5G'ye", "[5g:Noun,Prop] 5g:Noun+A3sg+ye:Dat"),
        (
            "1000000000000'a",
            "[1000000000000:Num,Card] 1000000000000:Num|Zero→Noun+A3sg+a:Dat",
        ),
    ],
)
def test_suffix_rules_of_zemberek_0_22(analyzer, word, reading):
    assert reading in [parse.formatted for parse in analyzer.analyze_word(word)]


def test_a_root_keeps_its_final_g_in_derived_lemmas(analyzer):
    assert ["dağ", "dağlı"] in analyzer.derived_lemmas("dağlı")
    assert ["çocuk", "çocukluk"] in analyzer.derived_lemmas("çocukluğumuz")


@pytest.mark.parametrize("pure_python", [True, False])
@pytest.mark.parametrize(
    ("word", "lemmas"),
    [
        ("çocuğumsu", ["çocuk", "çocuğumsu"]),
        ("çocukluğumsu", ["çocuk", "çocukluk", "çocukluğumsu"]),
        ("tabağındakileri", ["tabak", "tabağındaki"]),
        ("psikoloğumsu", ["psikolog", "psikoloğumsu"]),
        ("zeytinyağlı", ["zeytinyağı", "zeytinyağlı"]),
        ("boyunbağlı", ["boyunbağı", "boyunbağlı"]),
    ],
)
def test_derived_lemmas_are_words(pure_python, word, lemmas):
    analyzer = MorphAnalyzer(pure_python=pure_python)
    derived = analyzer.derived_lemmas(word)
    assert lemmas in derived
    # No analysis has a "k" before a vowel or a "k" for the "ğ" of "yağ".
    assert {each[-1] for each in derived} <= {lemmas[-1]}


@pytest.mark.parametrize("pure_python", [True, False])
@pytest.mark.parametrize(
    ("line", "word"),
    [
        ("antique [Pr:antik]", "antique"),
        ("boutique [Pr:butik]", "boutique"),
        ("banque [Pr:bank]", "banque"),
        ("zodiaq", "zodiaq"),
    ],
)
def test_words_read_with_a_final_stop_they_are_not_written_with(
    tmp_path, pure_python, line, word
):
    dictionary = tmp_path / "words.txt"
    dictionary.write_text(f"{line}\n", encoding="utf8")
    analyzer = MorphAnalyzer(pure_python=pure_python)
    analyzer.add_dictionary(str(dictionary))
    assert f"[{word}:Noun] {word}:Noun+A3sg" in [
        parse.formatted for parse in analyzer.analyze_word(word)
    ]


@pytest.mark.parametrize("pure_python", [True, False])
@pytest.mark.parametrize("word", ["sizlersiz", "bizlersiz"])
def test_plural_biz_and_siz_do_not_take_without(pure_python, word):
    analyzer = MorphAnalyzer(pure_python=pure_python)
    assert [parse.formatted for parse in analyzer.analyze_word(word)] == ["Unk"]


@pytest.mark.parametrize("pure_python", [True, False])
@pytest.mark.parametrize("word", ["sıcak", "sıcaktan", "sıcaklığını"])
def test_sicak_is_not_an_informal_future(pure_python, word):
    analyzer = MorphAnalyzer(informal=True, pure_python=pure_python)
    assert "sımak" not in {parse.lemma for parse in analyzer.analyze_word(word)}


@pytest.mark.parametrize("pure_python", [True, False])
@pytest.mark.parametrize(
    ("word", "lemma"),
    [
        ("Şaş'ın", "Şaş"),
        ("Çorum'da", "Çorum"),
        ("Savaşı'nın", "savaş"),
        ("Eğitim'in", "eğitim"),
        ("Cin'de", "Çin"),
        ("Tubitak'in", "TÜBİTAK"),
    ],
)
def test_diacritics_before_an_apostrophe(pure_python, word, lemma):
    analyzer = MorphAnalyzer(ignore_diacritics=True, pure_python=pure_python)
    assert analyzer.lemmatize(word) == [lemma]


@pytest.mark.parametrize("pure_python", [True, False])
def test_a_name_that_looks_like_an_abbreviation_without_diacritics(pure_python):
    analyzer = MorphAnalyzer(ignore_diacritics=True, pure_python=pure_python)
    assert "[Sa:Noun,Prop] sa:Noun+A3sg+dan:Abl" in [
        parse.formatted for parse in analyzer.analyze_word("Sa'dan")
    ]


@pytest.mark.parametrize("pure_python", [True, False])
@pytest.mark.parametrize(
    ("word", "lemmas"),
    [
        ("UNICEF'te", {"Unicef"}),
        ("BITCOIN'de", {"bitcoin", "Bitcoin"}),
        ("DİYARBAKIR'da", {"Diyarbakır"}),
        ("ABDULAZİZ'de", {"Abdülaziz", "Abdulaziz"}),
    ],
)
def test_a_capital_i_without_diacritics_does_not_make_up_a_name(
    pure_python, word, lemmas
):
    analyzer = MorphAnalyzer(ignore_diacritics=True, pure_python=pure_python)
    assert {parse.lemma for parse in analyzer.analyze_word(word)} == lemmas


def test_an_apostrophe_word_without_its_diacritics():
    analyzer = MorphAnalyzer(ignore_diacritics=True)
    assert "[üniversite:Noun] üniversite:Noun+A3sg+nin:Gen" in [
        parse.formatted for parse in analyzer.analyze_word("Universite'nin")
    ]
