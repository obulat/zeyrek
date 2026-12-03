# Zeyrek and Zemberek

Zeyrek is a port of [Zemberek](https://github.com/ahmetaa/zemberek-nlp) 0.21.0, the Java
library for Turkish. It uses Zemberek's dictionaries, its morphotactics and its
disambiguation model, and it gives the same analyses for almost every word. This page
says where it doesn't, why, and which answer is right when the annotated corpora can
tell.

## How the two were compared

Every word of five annotated corpora, about 500,000 words, went through zeyrek and
through Zemberek 0.21.0. For each word, two things were compared: the set of analyses,
and the analysis each disambiguator chooses in the sentence. The corpora are the test
sets of TrMor2016 and TrMor2006 and of UD Turkish BOUN and IMST, which people
annotated by hand, and TrMor2018, which was annotated semi-automatically.

| Corpus | Words | Same analyses | Same choice |
|---|---:|---:|---:|
| TrMor2016 test | 19,262 | 99.97% | 99.66% |
| TrMor2006 test | 862 | 100.00% | 99.77% |
| UD Turkish BOUN test | 12,015 | 99.95% | 99.68% |
| UD Turkish IMST test | 9,750 | 99.97% | 99.88% |
| TrMor2018 | 460,669 | 99.97% | 99.74% |

Zeyrek's Python and Rust analyzers give the same answer for every one of these words,
so everything below is true of both.

The annotations say which answer is right, with two limits. UD gives only the lemma,
which can't tell an accusative from a possessive, or a proper noun from a common
noun with the same lemma. TrMor2018 is about 95.6% correct overall, but much less on
exactly the words where zeyrek and Zemberek disagree: in a hand check of 60 of them,
its tag was wrong about one time in three. So the verdicts below lean on the
hand-annotated TrMor2016 and TrMor2006 sentences, and on TrMor2018 only where the
margin is large.

## What's the same

The analyses come from the same dictionaries and the same morphotactic graph, so a
word gets the same analyses in both, with the exceptions below. Zeyrek's dictionaries
match Zemberek 0.21.0's, plus a few words.

The disambiguator is the same model. Without zeyrek's rules, its search picks
Zemberek's analysis for every word of the corpora but four. In those four sentences,
Zemberek's own answer depends on what it analyzed before. Its disambiguator numbers
each lemma and its groups as it meets them, and caches scores by that number. After
16,384 numbers, it makes new ones from a hash, and those can collide, so a candidate
can get another one's cached score. Run on their own, those sentences get zeyrek's
answers.

## Rules on top of the model

Zemberek's model scores each word with the two words before it. Some choices in
Turkish depend on words further away, and the model also never learned what a
capital letter means. Zeyrek corrects it with a few rules, added in
[Correct the disambiguator with rules for genitives, participles and case - #63](https://github.com/obulat/zeyrek/pull/63).
Most of the differences in choice come from them.

### A word written in lowercase isn't a proper noun

Zemberek lowercases words before it analyzes them, so in its training data every
proper noun was lowercase, and the model can't use case. When a word written in
lowercase has a common reading, zeyrek drops its proper-noun readings. It only does
this in sentences that have capital letters, since in all-lowercase text case says
nothing.

> Kadınlar hafif **nazdan** hoşlanırlar, zor olanı severler.

Zemberek reads *nazdan* as the name *Naz*; zeyrek reads it as *naz*, coyness, which is
right. In "Sanki **elif** elif uzuyordu, inceliyordu", *elif* is the letter alif, not
the name Elif, as Zemberek has it.

This is clearly better. Where the two differ, zeyrek is right 17 times in the
hand-annotated sentences and Zemberek never, and in TrMor2018, zeyrek 289 times and
Zemberek 9. The rule can still be wrong
when a text writes a name in lowercase. In "Şimdi yaşadığım **batının** verimli
bölgelerinden doğduğum yörelere her gidişimde…", the annotators read *batı* as the
region, the West, and gave the lemma *Batı*, which is Zemberek's reading.

### A genitive needs a possessed word

A genitive, such as *cironun*, is followed by a possessed word, such as *doları*. When
that word is several words further on, the model, which looks only two words back,
often reads its -I as the accusative. Zeyrek reads an -I word as possessive when its
clause has a third-person genitive that no other word has taken.

> Demek ki bu **cironun** 40 milyon **doları** Avrupa'ya ihraç edilen Lassa lastiklerden,
> 55 milyon doları da Brisa'nın Bridgestone'a ihracatından oluşuyor.

Here *doları* is "its dollars", the possessive, as zeyrek reads it. Zemberek reads it
as the object.

The rule is right more often than not. In the hand-annotated sentences, zeyrek is
right 18 times and Zemberek 11; in TrMor2018, allowing for its errors, about 300 times
against 220. It's wrong in three kinds of sentence:

- The genitive already has its possessed word, but not right after it, so the rule
  thinks it's free. In "Dış borçlanma yapamayan hükümet de **bankacıların** da
  önerisiyle faiz kazançlarını beyan dışında tutarak dövize **talebi** önledi", the
  genitive belongs to *önerisiyle*, and *talebi* is the object of *önledi*. A chain of
  genitives counts twice the same way: in "8 futbolcunun sözleşmesinin bitecek olması
  **yönetimi** şimdiden düşündürmeye başladı", *yönetimi* is the object.
- The genitive is the subject of a clause later in the sentence, and the -I word is
  that clause's object: "Futbol **Federasyonu'nun** **Serkan'ı** ihbar etmesi kesinlikle
  söz konusu değildir." The rule doesn't look ahead.
- A name with -I after an apostrophe, such as *Serkan'ı* or *Filistin'i*, is almost
  always accusative. The rule made it possessive in 31 of 33 such cases.

The same word can go either way. In "Bunların bize yıllık geliri en kötü şartlarda 28
milyon **doları** bulacak", *doları* is the object of *bulacak*, and Zemberek is right.

### A participle before a verb is a noun

A participle such as *yaptıkları* is an adjective when it modifies the noun after it,
and a noun when it's the object or subject of the verb after it. The model often
reads it as an adjective either way. Zeyrek makes it a noun when a verb follows.

> OSD ve TAYSAD yetkililerinin … bir şov niteliğinde olması için çaba
> **harcadıkları** ifade ediliyor.

Here zeyrek is right: *harcadıkları* is what *ifade ediliyor* reports. But in "Osmanlı
resim sanatının doruğa **ulaştığı** yıllardı", the participle modifies *yıllardı*, and
the rule is wrong. It also misfires when the next word only looks like a verb: in
"Kopyalamak üzere **seçtiğiniz** alan filtre uygulanarak gizlenmiş hücreler
içeriyorsa…", *alan* is the noun "field", not the participle of *almak*.

The annotations can't settle this one: the hand-annotated sentences have one case each
way, and TrMor2018 tags the same construction both ways.

### The second search changes the words around

After a rule changes a word, zeyrek searches the sentence again with that word fixed,
and the model can then change its neighbours too. Sometimes that's for the worse: in
"Sirkin **esas** numaraları yine kirli, kanlı olacak", *numaraları* becomes possessive,
which is right, and *esas* becomes a noun, which is wrong. On balance, these changes
are slightly worse than Zemberek's choices: zeyrek is right 15 times, Zemberek 20.

## Dictionary and graph changes

Zeyrek's dictionaries add a few words and readings that Zemberek doesn't have:

- *içişleri*, internal affairs, as in "İçişleri Bakanı'nın imzasıyla". Zemberek reads
  it as a form of the verb *içmek*.
- *içeri* as a postposition, as in "kapıdan içeri girdi", as *dışarı* already is.
- *yapıştırıcı*, as in "etiket yapıştırıcısı", and a reading of *müteahhit* without
  voicing, *müteahhiti*.
- *öbürü* as a pronoun, and *topu* and *umum* as quantifying pronouns, as in "hepi
  topu" and "öbürü de".

The pronoun *topu* is a mistake to fix: it's almost always "the ball" in the corpora,
as in "Rahatlıkla **topu** filelere gönderiyor", but the model chooses the pronoun in
all 28 sentences that have the word.

Zemberek's graph also has a rule for the demonstrative *o* in words like *onsuz*, but
it looks the item up under an id that doesn't exist, so the rule never applies.
Zeyrek's applies it, which the annotations agree with.

## Numbers

Turkish separates thousands with dots. Zeyrek reads *1.000* as the number "bin", a
cardinal, and its suffixes follow, as in *1.000'den*. Zemberek reads it as a real
number, one point zero zero zero, and gives no analysis to *24.950.000*. In "Maçı da
58.008 kişi izledi", the annotations agree with zeyrek, as they do for all 19 such
numbers in the corpora.

## Apostrophes inside words

In Ottoman words such as *Mün'im*, the apostrophe stands for a letter, not for the
start of a suffix. When nothing else analyzes a word with an apostrophe inside it,
zeyrek analyzes it without the apostrophe. Zemberek gives such words no analysis.
This also gives readings to words that aren't Ottoman, mostly wrong ones: *Matt'in*
becomes *Matti* and *Levi's* becomes *Levis*.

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
