# Zeyrek and Zemberek

Zeyrek is a port of [Zemberek](https://github.com/ahmetaa/zemberek-nlp) 0.21.0, the Java
library for Turkish, with the dictionaries and suffix rules of Zemberek 0.22.0 and a later
disambiguation model than that of 0.21.0. It gives the same analyses for almost every word. This page
says where it doesn't, why, and which answer the annotated corpora support.

## How the two were compared

Every word of five annotated corpora, about 500,000 words, went through zeyrek and
through Zemberek 0.21.0. For each word, two things were compared: the set of analyses,
and the analysis each disambiguator chooses in the sentence. The corpora are the test
sets of TrMor2016 and TrMor2006 and of UD Turkish BOUN and IMST, which people
annotated by hand, and TrMor2018, which was annotated semi-automatically.

| Corpus | Words | Same analyses | Same choice |
|---|---:|---:|---:|
| TrMor2016 test | 19,262 | 99.97% | 99.70% |
| TrMor2006 test | 862 | 100.00% | 99.77% |
| UD Turkish BOUN test | 12,015 | 99.96% | 99.73% |
| UD Turkish IMST test | 9,750 | 99.97% | 99.90% |
| TrMor2018 | 460,669 | 99.98% | 99.78% |

Zeyrek's Python and Rust analyzers give the same answer for every one of these words,
so everything below is true of both.

Where the two choose differently, the annotations agree with zeyrek more often:

| Corpus | Only zeyrek right | Only Zemberek right |
|---|---:|---:|
| TrMor2016 and TrMor2006 tests | 37 | 4 |
| TrMor2018 | 634 | 167 |

The annotations have limits. UD gives only the lemma, which can't tell an accusative
from a possessive, or a proper noun from a common noun with the same lemma. TrMor2018
is about 95.6% correct overall, but much less on exactly the words where zeyrek and
Zemberek disagree: in a hand check of 60 of them, its tag was wrong about one time in
three. So the verdicts below lean on the hand-annotated TrMor2016 and TrMor2006
sentences, and on reading TrMor2018's sentences where its tags and the grammar
disagree.

## What's the same

The analyses come from the same dictionaries and the same morphotactic graph, so a
word gets the same analyses in both, with the exceptions below.

The counts on this page were measured with zeyrek 1.0.0, which had the dictionaries and
the disambiguation model of Zemberek 0.21.0. Zeyrek now has the dictionaries
and suffix rules of 0.22.0,
with the differences listed [below](#dictionary-and-graph-changes), and a later model, which Zemberek retrained in
[use input token casing for proper-noun features - zemberek-nlp#491](https://github.com/ahmetaa/zemberek-nlp/pull/491)
to use the case of proper nouns, so it chooses differently from 0.21.0 more often.

With the same model, the disambiguator made the same choices: without zeyrek's rules, its
search picked Zemberek's analysis for every word of the corpora but four. In those four sentences,
Zemberek's own answer depends on what it analyzed before. Its disambiguator numbers
each lemma and its groups as it meets them, and caches scores by that number. After
16,384 numbers, it makes new ones from a hash, and those can collide, so a candidate
can get another one's cached score. Run on their own, those sentences get zeyrek's
answers.

## Rules on top of the model

Zemberek's model scores each word with the two words before it. Some choices in
Turkish depend on words further away, and the model of Zemberek 0.21.0 also never
learned what a capital letter means. Zeyrek corrects it with a few
rules, first added in
[Correct the disambiguator with rules for genitives, participles and case - #63](https://github.com/obulat/zeyrek/pull/63).
Most of the differences in choice come from them.

When a rule changes a word, zeyrek searches the sentence again to pick among that
word's corrected readings, with every other word kept as the model chose it.

### A word written in lowercase isn't a proper noun

Zemberek lowercases words before it analyzes them. Until Zemberek retrained its model
with the case of the original words, every proper noun in its training data was
lowercase, and the model couldn't use case. When a word written in
lowercase has a common reading, zeyrek drops its proper-noun readings. It only does
this in sentences that have capital letters, since in all-lowercase text case says
nothing.

> Kadınlar hafif **nazdan** hoşlanırlar, zor olanı severler.

Zemberek reads *nazdan* as the name *Naz*; zeyrek reads it as *naz*, coyness, which is
right. In "Sanki **elif** elif uzuyordu, inceliyordu", *elif* is the letter alif, not
the name Elif, as Zemberek has it.

Where the two differ, zeyrek is right 16 times in the hand-annotated sentences and
Zemberek never, and in TrMor2018, zeyrek 290 times and Zemberek never. The one kind of
sentence it can't get right is one that writes a name in lowercase. In "Şimdi
yaşadığım **batının** verimli bölgelerinden doğduğum yörelere her gidişimde…", the
annotators read *batı* as the region, the West, and gave the lemma *Batı*.

### A genitive needs a possessed word

A genitive, such as *cironun*, is followed by a possessed word, such as *doları*. When
that word is several words further on, the model, which looks only two words back,
often reads its -I as the accusative. Zeyrek reads an -I word as possessive when its
clause has a third-person genitive that no other word has taken.

> Demek ki bu **cironun** 40 milyon **doları** Avrupa'ya ihraç edilen Lassa lastiklerden,
> 55 milyon doları da Brisa'nın Bridgestone'a ihracatından oluşuyor.

Here *doları* is "its dollars", the possessive, as zeyrek reads it. Zemberek reads it
as the object.

A genitive is taken by a possessive word after it, even with *da* or *de* in between,
as in "bankacıların da önerisiyle", or up to three adjectives, determiners or adverbs,
as in "vaktinin her dakikasını" and "yılın ilk yarısındaki". A noun between them
stops it: in "sayıların metin şeklinde temsilleri", *şeklinde* belongs to *metin*, and
*temsilleri* takes the genitive. A verb made a noun with a possessive, such as
*olması*, takes a genitive too. Four more cases keep the accusative:

- A possessive genitive takes the genitive before it and is free itself, so a chain
  counts once. In "8 futbolcunun sözleşmesinin bitecek olması **yönetimi** şimdiden
  düşündürmeye başladı", *olması* takes the chain, and *yönetimi* is the object.
- Two genitives joined by *ve*, *veya*, *ile* or *ya da* count as one. In "Bir
  listenin veya veritabanının bir sütununda belirttiğiniz **koşulları** karşılayan
  hücreleri sayar", *sütununda* takes both, and *koşulları* is the object.
- When a verb made a noun with a possessive comes later in the clause, the genitive
  can be its subject and the -I word its object: "Öğrencilerin bu **kitabı**
  okumaları", "AB'nin gruba yeni **üyeleri** dahil etmesi", "Arama işleminin devre
  dışı bırakılmış **hesapları** içerip içermeyeceğini". Each such verb takes one
  genitive. A participle used as an adjective, such as *verdiği*, modifies a noun and
  doesn't count, and neither do *olmak* and *bulunmak*, which take no object, so
  "Türkiye'nin en önemli **şehri** olduğunu" stays possessive. Nor does a verb take
  the genitive when it comes right before the -I word or only modifiers come between
  them, as in "Maçın tek güzel **tarafı** ise … taraftarlarının olay çıkarmaması":
  the genitive is the -I word's own.
- A name with -I after an apostrophe, such as *Serkan'ı* or *Filistin'i*, is an
  accusative.

In the hand-annotated sentences, zeyrek is right 18 times where Zemberek isn't, and
Zemberek 3 times.

#### Where the rule is inconsistent

The rule decides by where words stand, not by what the grammar says, so the same
construction can get a different answer when an unrelated word comes between. In
Turkish, what usually decides it is the verb the -I word belongs to: a verb that takes
no object, such as *durmak*, *sertleşmek*, *olmak* or a passive, can't have an
accusative, so the -I word is possessive, its subject; a verb that takes one, such as
*bulmak*, *almak* or *götürmek*, usually has the -I word as its object. The rule looks
at the verb only to exempt *olmak* and *bulunmak*.

- **A possessed word counts only after its genitive and modifiers.** In "Vatandaşların
  yardımı ile kurtarılan bazı **yaralıları** hastaneye götürdü", *yardımı* takes the
  genitive, and *yaralıları* is the object, as it should be. With a pronoun between,
  "Vatandaşların bize yardımı ile …", *yardımı* no longer counts, and *yaralıları*
  becomes possessive.
  The same thing makes "**Bunların** bize yıllık **geliri** en kötü şartlarda 28 milyon
  **doları** bulacak" wrong: *doları* is the object of *bulacak*, but zeyrek reads it
  as possessive.
- **Each possessed word takes its own genitive.** Two words joined by *ve* can share
  one, but the rule doesn't know that. When the model already reads the first as
  possessive, it takes the genitive, and an accusative after *ve* stays. In "hata
  değerinin olası nedenleri ve **çözümleri** gösterilmiştir", the model reads both as
  accusatives. The rule corrects words from the last to the first, so both become
  possessive, which is right.
- **A later verb made a noun takes the genitive, whatever the verb.** In "onların her
  yıl belli bir miktarda **lastiği** bizden satın almalarını", that makes *lastiği* the
  object of *almalarını*, which is right. But the rule doesn't check that the verb
  takes an object: in "Annesinin bu sözler üzerine **yüzü** sertleşmesi", it makes
  *yüzü* an accusative, though *sertleşmek*, to harden, takes none.
- **Names are an exception by spelling.** A name with -I after an apostrophe, such as
  *Serkan'ı*, is always accusative, because that was right in 31 of 33 cases. A
  common noun in the same place goes through the rule.

The obvious fixes for these trade one error for others. Counting every possessive word
as taking a genitive made 68 right choices wrong in TrMor2018 and one wrong choice
right, because several words can share a genitive, as *nedenleri* and *çözümleri* do.
Without the limits above, the other fixes also broke more than the gold shows. Letting
nouns come between a genitive and its possessed word, as in *metin şeklinde*, broke 38
words in TrMor2018 and fixed 54, by a model's reading of each changed word. Taking every
later verb made a noun, participles included, as the genitive's broke 26 and fixed 40.
The rule as it is broke 15 and fixed 52. Tracking the genitives in the model's search, instead of after it,
was worse on every corpus. Looking at whether the verb takes an object would address
all of these, but it needs a list of which verbs do, which the dictionaries don't
have.

### After a singular genitive, -lArI is "his books"

A word such as *kitaplarını* is either "their book", with a plural possessive, or "his
books", a plural with a singular possessive. After a singular genitive it can only be
"his books", but the model, and Zemberek, often choose "their book":

> Kadın adamın **söylediklerini** yazdı.

Here *söylediklerini* is "what the man said", and zeyrek reads it so. Zemberek reads
it as "what they said". The genitive is found as for the rule above, across up to
three modifiers, as in "Ali'nin evdeki **kitaplarını**". A plural genitive, as in
"Çocukların kitaplarını", leaves the word as the model chose it. So does a genitive
that is the subject of *olmak* right after the word: "Ülkenin yönetiminin
**ellerinde** olduğunu söylediler" means "They said that the country's government was
in their hands".

### A participle before a verb is a noun

A participle such as *yaptıkları* is an adjective when it modifies the noun after it,
and a noun when it's the object or subject of the verb after it. The model often
reads it as an adjective either way. Zeyrek makes it a noun when a verb follows.

> OSD ve TAYSAD yetkililerinin … bir şov niteliğinde olması için çaba
> **harcadıkları** ifade ediliyor.

Here *harcadıkları* is what *ifade ediliyor* reports, and zeyrek is right. The next
word only counts as a verb if it can't be anything else, so in "Kopyalamak üzere
**seçtiğiniz** alan…", where *alan* is the noun "field", and in "Osmanlı resim
sanatının doruğa **ulaştığı** yıllardı", the participle stays an adjective. Nor does a
participle that modifies the same noun count: in "kullanmak **istediğiniz** varolan
konsolu açın", both *istediğiniz* and *varolan* modify *konsolu*.

TrMor2018 tags most of the remaining differences against zeyrek, but for a reason
that isn't about this rule: it tags a participle that stands for a noun as an
adjective, as in "Sonunda **dediğim** oldu" and "Hiç … birşeyler **denediğiniz** oldu
mu?", where zeyrek's noun is the grammatical reading.

## Dictionary and graph changes

Zeyrek's dictionaries add a few words and readings that Zemberek doesn't have:

- *içişleri*, internal affairs, as in "İçişleri Bakanı'nın imzasıyla". Zemberek reads
  it as a form of the verb *içmek*, drinking.
- *içeri* as a postposition, as in "kapıdan içeri girdi", as *dışarı* already is.
- *yapıştırıcı*, as in "etiket yapıştırıcısı", and second forms of three nouns:
  *müteahhiti*, *emlakı* and *büyükşehirin* beside *müteahhidi*, *emlaki* and
  *büyükşehrin*.
- *yanısıra* with a genitive before it, which Zemberek 0.21.0 had and 0.22.0 doesn't.
- 348 first names and surnames, most of them also common words, such as *Deniz*, *Gül*
  and *Hakan*. Zemberek had them until 2018. Names that are more often an ordinary word
  at the start of a sentence, such as *Döndü* and *Duran*, are still left out. A
  capital at the start of a sentence can still make a common word a name, as in
  "**Denizin** üzerinde bir gemi vardı."

A few entries stay as they were in Zemberek 0.21.0, because the forms that 0.22.0 gives
them are rare or wrong in the corpora:

- *frank*, *ayırt*, *ağıt*, *klik*, *marmelat* and *mujik* keep their voicing: *frangı*,
  "farkın ayırdında".
- *topu*, *diğeri* and *başkası* aren't pronouns of their own. As one, *topu* would be
  chosen in "Çocuk **topu** attı" too. The annotators tagged *topu* as the noun *top* in
  all 24 of its sentences in TrMor2018, including "hepi **topu** bir masası var", and
  they give *diğeri* and *başkası* the lemmas *diğer* and *başka*.
- *I*, *In*, *It*, *Ilk*, *Iki*, *Italy* and a dozen more aren't read as English words.
  In 0.22.0, *iki* is also the abbreviation *Iki*, and *İtalya* the dative of *Italy*.
- *adrenal* and *anal* take back vowels, as in *adrenalın*. With front vowels,
  *adrenalin* would also be "of the adrenal", and chosen in "Bu spor **adrenalin** dolu".
- *Seyahat* isn't a first name, which it would be at the start of every sentence about a
  journey.

Names such as *Kocaeli* and *Boğaziçi* take the cases with -n, as in *Boğaziçi'ne* and
*Kocaeli'nde*, as in Zemberek 0.22.0. Zeyrek also accepts them without it, as
*Kocaeli'de* is written too. And a name whose last letter softens, such as *Kürt*, can
keep it before an apostrophe: *Kürdü* and *Kürt'ü*.

Four more differences from Zemberek 0.21.0 come from words that it analyzes wrongly in
the TrMor and UD Turkish corpora. Zemberek 0.22.0 analyzes them as zeyrek does.

- *öpmek* isn't a reciprocal verb. Zemberek's dictionary marked it `Reciprocal`, as it
  does *öpüşmek*, so *öptü* and *öpmüş* were read as forms of *öpüşmek*: "they
  kissed each other". The corpora have *öpmüş* in TrMor2016 and 31 forms of *öpmek* in
  TrMor2018.
- *deyince* and *yiyince*, "when one says" and "when one eats". Zemberek's graph listed
  the suffixes that the stems *de*, *di*, *ye* and *yi* take, and -(y)IncA wasn't among
  them, so *deyince* was read as the noun *deyi*. It occurs in UD BOUN and UD IMST,
  twice each, and 15 times in TrMor2018.
- *değillerdi*, "they weren't". Zemberek put -lAr before -dI only after a case, as in
  *evdelerdi*, so it read *değillerdi* as a form of *değillemek*. *değildiler* was
  already analyzed. The word occurs in UD BOUN. *yok* and *var* take -lAr there too:
  *yoklardı*, *varlardı*. These two aren't in the corpora.
- *sanayii*, *camii*, *bayii* and *mevkii* are analyzed as *sanayi*, *cami*, *bayi* and
  *mevki* with the possessive -i, the older spelling of *sanayisi*, as the corpora
  annotate them. The four words have a new root attribute, `P3sgWithoutS`. Zemberek
  listed each -ii form as a word of its own, whose lemma was *sanayii*, and which also
  read *camiine* as *camii* with -n and -e. The corpora have them in UD IMST
  (*sanayiine*), TrMor2016 and TrMor2018.

The graph of Zemberek 0.21.0 also has a rule for the demonstrative *o* in words like
*onsuz*, but it looks the item up under an id that doesn't exist, so the rule never
applies. Zeyrek and Zemberek 0.22.0 apply it, and the annotations agree: "Sen,
**onsuz** tamamlanmamış olacaktın" has the demonstrative. Zemberek 0.22.0 also reads
*onunla* as a demonstrative. Zeyrek doesn't, since the annotators almost always tag it as
the personal pronoun, "with him", and the disambiguation model would choose the
demonstrative more often.

With informal analysis, Zemberek 0.22.0 reads *sıcak*, "hot", also as a spoken future of
*sımak*. Zeyrek doesn't: without its last vowel, the stem *sı* has no vowel left.

## Derived lemmas

`derived_lemmas` follows Zemberek's `getLemmas`, except for words with *ğ*. Zemberek
0.22.0 turns the *ğ* of a stem into *k* even when a suffix that starts with a vowel
follows, so *çocuğumsu* gets *çocukumsu*, and *zeytinyağlı* gets *zeytinyaklı*. Zeyrek
gives *çocuğumsu* and *zeytinyağlı*.

## Numbers

Turkish separates thousands with dots. Zeyrek reads *1.000* as the number "bin", a
cardinal, and its suffixes follow, as in *1.000'den*. Zemberek reads it as a real
number, one point zero zero zero, and gives no analysis to *24.950.000*. In "Maçı da
58.008 kişi izledi", the annotations agree with zeyrek, as they do for all 19 such
numbers in the corpora.

## Apostrophes inside words

In Ottoman words such as *Mün'im*, *te'lif* or *san'at*, the apostrophe stands for a
letter, not for the start of a suffix. When nothing else analyzes a word with an
apostrophe inside it, zeyrek analyzes it without the apostrophe, if the stem goes on
for at least two letters after it. Zemberek gives such words no analysis. Names such as
*Matt'in* and *Levi's*, where only a suffix follows the apostrophe, get no analysis in
either.

## Formats

The CoNLL-U, Apertium, UniMorph, strict Oflazer and segmented formatters write what
Zemberek's write, compared on words that between them have every feature and tag Zemberek
writes for the 10,000 most frequent words. Informal morphemes, as in "geliyom", get
the tags of the formal morphemes they stand for, in Zemberek since 0.22.0.

Zemberek's CoNLL-U formatter also writes whole sentences, splitting a copula or
"-ki" off its word as a multiword token, and its Apertium formatter writes a
sentence as a stream of `^word/analysis$` units. Zeyrek's formatters write one
analysis at a time, as its other formatters do.

Zemberek's `SegmentedSurfaceFormatter` also writes Leipzig glosses. Zeyrek's `"leipzig"`
formatter writes its own, with a gloss for every morpheme.

## Dependency parsing

Zemberek 0.22.0 writes more detailed XPOS tags, such as `Stop`, `Det` and `Conj`, and gives them to
its dependency parser too. The parser's model was trained before them and doesn't know them, so
zeyrek writes the new tags but gives the model the ones it learned, `Punc` and `_`. A few words get
another head or relation than in Zemberek: in "Bakın Deniz Feneri ile ilgili olarak hiçbir şey
konuşmuyo.", *şey* is the object, where with the new tags it is the subject.

`parse_with_diagnostics` also finds the next best head of a word, and how far behind it
was, in another way than Zemberek's `parseWithDiagnostics`. The parser chooses a head by
its score and that of the best relation to it, and zeyrek compares the heads by the same
sum. Zemberek compares them without the relations, so a head that barely won can look
certain.

## Ottoman compounds

Ottoman Turkish joins nouns with the Persian izafet, as in "bakiye-i ömür", and with
the Arabic article, as in "Şeyh-ül İslam", written after a hyphen. Zemberek has no
analysis for such a word. Zeyrek analyzes the noun before the hyphen, so *bakiye-i*
and *devlet-i* get the analyses of *bakiye* and *devlet*.

## Circumflexes

A circumflex tells apart words that are otherwise spelled the same: *hâlâ*, still, and
*hala*, aunt. Like Zemberek, zeyrek keeps only the analyses whose stem has the word's
circumflexes, so *hâlâ* is only the adverb.

Zemberek keeps nothing when no analysis has them. The dictionaries write many words
without their circumflex, so a correctly written word can go without an analysis:
"**Usûl** böyledir." gets none from Zemberek, as the dictionary has only *usul*. Zeyrek
keeps every analysis then. Of the 40 TrMor2018 words with a circumflex that the two
analyze differently, zeyrek's way chooses the right analysis for 27, and Zemberek's
for 18.

## Restoring Turkish letters

`LatticeDeasciifier` scores words with Zemberek's model and gets their candidate
spellings from zeyrek's analyses. It was compared with Zemberek's `LatticeDeasciifier`
on 871 texts: news paragraphs, sentences with and without their Turkish letters and in
uppercase, and random strings of letters, digits, emoji and punctuation. Each text was
restored with `deasciify` in each circumflex mode and with `deasciify_known_words`, and
zeyrek gives Zemberek's text every time, in Python and in Rust. The tests check 197 of
those texts, in `tests/data/lattice-deasciifier-zemberek.tsv`. Restoring the words
above that the two analyze differently, such as *içişleri*, *onsuz* and *usul*, gives
Zemberek's text too.

## Spelling suggestions

The spell checker suggests the same words as Zemberek's `TurkishSpellChecker`, and
ranks them the same way: `suggest` as Zemberek's `suggestForWord(word)`, with its
unigram model, and `suggest_in_context` as `suggestForWord(word, left, right, lm)`
with its bigram model, `lm.2gram.slm.gz`. Words with exactly the same score can come
in another order, since each implementation finds them in its own order. As zeyrek doesn't
read *I* or *Iki* as English words, it doesn't suggest them either.

Zemberek's bigram model keeps a 16-bit fingerprint of each word pair instead of the
pair, so about one pair in 65,000 that the model doesn't have matches the fingerprint
of one it has, and gets its probability. Zeyrek's copy of the model has those pairs
too, so that it ranks every pair as Zemberek does.

## Normalizing noisy text

`SentenceNormalizer` builds each sentence's candidates with zeyrek's analyzer,
tokenizer, `LatticeDeasciifier` and bigram model, and chooses among them with
Zemberek's model. It was compared with Zemberek's `TurkishSentenceNormalizer` on
56,316 sentences: the sentences of Zemberek's sentence boundary test text and of its
normalizer tests and examples, each as it is and typed without Turkish letters,
informally, with typos, with words split and joined, in other casings and as on social
media. Zeyrek gives Zemberek's sentence for all but 11 of them, in Python and in Rust.
The tests check 468 of them, in `tests/data/sentence-normalizer-zemberek.tsv`.

That was with the dictionaries of Zemberek 0.21.0. The other 11 differed because
zeyrek's analyzer does. These differences remain with the dictionaries of 0.22.0:

- zeyrek analyzes the noun of an Ottoman compound such as *devlet-i*, so it keeps
  "devlet-i Aliyye", where Zemberek, with no analysis, writes "devleti Aliyye". For
  the same reason it writes the title "Âfâk-ı Irak" as "âfâk-ı Irak".
- zeyrek keeps the analyses of a word whose circumflex no stem has, so it knows the
  names in "ebû tâlib" and "fâtıma", and capitalizes them.
