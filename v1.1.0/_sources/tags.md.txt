# Tags

The `pos` and `morphemes` of a `Parse`, and the default `formatted` string, use Zemberek's short
names for parts of speech and morphemes:

```pycon
>>> import zeyrek
>>> analyzer = zeyrek.MorphAnalyzer()
>>> parse = analyzer.analyze_word("kitaplarımdan")[0]
>>> parse.pos, parse.morphemes
('Noun', ['Noun', 'A3pl', 'P1sg', 'Abl'])
>>> parse.formatted
'[kitap:Noun] kitap:Noun+lar:A3pl+ım:P1sg+dan:Abl'
```

A word's analysis starts with the part of speech of its root. Agreement, possessive and case
morphemes follow on nouns, and tense, mood and person morphemes on verbs. A derivational morpheme
starts a new inflectional group with its own part of speech, written after `|` and before `→` in
the default format: `güzel:Adj|lik:Ness→Noun+A3sg` is the adjective `güzel` made a noun.

A noun without a possessive or a case suffix has the morphemes `Pnon` and `Nom`. Zemberek
leaves them out of analyses, so they never appear in `morphemes`.

## Parts of speech

| Tag      | Part of speech      | Example        |
| -------- | ------------------- | -------------- |
| `Noun`   | Noun                | ev             |
| `Adj`    | Adjective           | güzel          |
| `Adv`    | Adverb              | hızla          |
| `Verb`   | Verb                | gelmek         |
| `Pron`   | Pronoun             | ben            |
| `Num`    | Numeral             | üç             |
| `Det`    | Determiner          | bu             |
| `Conj`   | Conjunction         | ve             |
| `Postp`  | Postposition        | için           |
| `Interj` | Interjection        | eyvah          |
| `Ques`   | Question particle   | mı             |
| `Dup`    | Duplicator          | abur (cubur)   |
| `Punc`   | Punctuation         | .              |
| `Unk`    | Unknown             |                |

The secondary part of speech follows a comma in the dictionary item, as in
`[Ankara:Noun,Prop]`:

| Tag            | Meaning                                       | Example         |
| -------------- | --------------------------------------------- | --------------- |
| `Prop`         | Proper noun                                   | Ankara          |
| `Abbrv`        | Abbreviation                                  | TBMM            |
| `Time`         | Time noun                                     | yarın           |
| `Pers`         | Personal pronoun                              | ben             |
| `Demons`       | Demonstrative pronoun                         | bu              |
| `Ques`         | Question pronoun                              | kim             |
| `Quant`        | Quantifying pronoun                           | hepsi           |
| `Reflex`       | Reflexive pronoun                             | kendi           |
| `Card`         | Cardinal number                               | iki             |
| `Ord`          | Ordinal number                                | ikinci          |
| `Dist`         | Distributive number                           | ikişer          |
| `Real`         | Real number                                   | 2,5             |
| `PCNom`        | Postposition after the nominative             | ile             |
| `PCDat`        | Postposition after the dative                 | göre            |
| `PCAcc`        | Postposition after the accusative             | takiben         |
| `PCAbl`        | Postposition after the ablative               | beri            |
| `PCGen`        | Postposition after the genitive               | kadar           |
| `PCIns`        | Postposition after the instrumental           | birlikte        |

## Agreement, possession and case

In the examples, the letters each morpheme adds are in bold.

| Tag    | Meaning                       | Example        |
| ------ | ----------------------------- | -------------- |
| `A1sg` | 1st person singular           | geldi**m**     |
| `A2sg` | 2nd person singular           | geldi**n**     |
| `A3sg` | 3rd person singular           | ev             |
| `A1pl` | 1st person plural             | geldi**k**     |
| `A2pl` | 2nd person plural             | geldi**niz**   |
| `A3pl` | 3rd person plural             | ev**ler**      |
| `P1sg` | 1st person singular possessive | ev**im**      |
| `P2sg` | 2nd person singular possessive | ev**in**      |
| `P3sg` | 3rd person singular possessive | ev**i**       |
| `P1pl` | 1st person plural possessive  | ev**imiz**     |
| `P2pl` | 2nd person plural possessive  | ev**iniz**     |
| `P3pl` | 3rd person plural possessive  | ev**leri**     |
| `Dat`  | Dative                        | ev**e**        |
| `Acc`  | Accusative                    | ev**i**        |
| `Loc`  | Locative                      | ev**de**       |
| `Abl`  | Ablative                      | ev**den**      |
| `Gen`  | Genitive                      | ev**in**       |
| `Ins`  | Instrumental                  | ev**le**       |
| `Equ`  | Equative                      | siz**ce**      |

## Tense, mood and polarity

| Tag      | Meaning                          | Example          |
| -------- | -------------------------------- | ---------------- |
| `Pres`   | Present, on nouns used as verbs  | evdeyim          |
| `Past`   | Past                             | oku**du**        |
| `Narr`   | Narrative (reported) past        | oku**muş**       |
| `Prog1`  | Progressive                      | oku**yor**       |
| `Prog2`  | Progressive, formal              | oku**makta**     |
| `Aor`    | Aorist                           | oku**r**         |
| `Fut`    | Future                           | oku**yacak**     |
| `Cond`   | Conditional                      | okur**sa**       |
| `Imp`    | Imperative                       | oku              |
| `Opt`    | Optative                         | oku**ya**lım     |
| `Desr`   | Desire                           | oku**sa**        |
| `Neces`  | Necessity                        | oku**malı**      |
| `Neg`    | Negative                         | oku**ma**dı      |
| `Unable` | Negative of ability              | oku**yama**dı    |
| `Cop`    | Copula                           | evde**dir**      |

## Derivations

Each of these starts a new inflectional group. In the examples, the letters a morpheme adds are in bold.
Some add none: `Zero`, or `Recip` and `Reflex` in verbs like `gülüşmek` and `yıkanmak`, whose
root already has them.

| Tag        | Meaning                                    | Example           |
| ---------- | ------------------------------------------ | ----------------- |
| `Zero`     | Changes the part of speech with no suffix  | güzeldi           |
| `Dim`      | Diminutive                                 | kedi**cik**       |
| `Ness`     | Noun of a quality                          | güzel**lik**      |
| `With`     | Having                                     | ev**li**          |
| `Without`  | Lacking                                    | ev**siz**         |
| `Related`  | Related to                                 | tarih**sel**      |
| `JustLike` | Like, -ish                                 | çocuk**su**       |
| `Rel`      | Relative, the one at or of                 | evde**ki**        |
| `Agt`      | Agent, the one who does or sells           | kitap**çı**       |
| `Become`   | Become                                     | taş**laş**tı      |
| `Acquire`  | Acquire                                    | para**lan**dı     |
| `Ly`       | Adverb from an adjective                   | güzel**ce**       |
| `Caus`     | Causative                                  | yap**tır**dı      |
| `Pass`     | Passive                                    | yap**ıl**dı       |
| `Recip`    | Reciprocal                                 | gülüştüler        |
| `Reflex`   | Reflexive                                  | yıkandı           |
| `Able`     | Ability                                    | yap**abil**ir     |
| `Repeat`   | Keep doing                                 | yap**adur**du     |
| `Almost`   | Almost do                                  | düş**eyaz**dı     |
| `Hastily`  | Do quickly                                 | yap**ıver**di     |
| `EverSince`| Have been doing ever since                 | sür**egel**en     |
| `Stay`     | Freeze while doing                         | bak**akal**dı     |
| `Start`    | Start doing                                | yaz**akoy**du     |
| `Inf1`     | Infinitive -mAk                            | oku**mak**        |
| `Inf2`     | Infinitive -mA                             | oku**ma**sı       |
| `Inf3`     | Infinitive -yIş                            | oku**yuş**        |
| `ActOf`    | Game or act of                             | kovala**maca**    |
| `FeelLike` | Feel like doing                            | gül**esi**        |
| `NotState` | Not doing, as a state                      | oku**mazlık**     |
| `PastPart` | Past participle                            | oku**duğ**um      |
| `NarrPart` | Narrative participle                       | okun**muş**       |
| `FutPart`  | Future participle                          | oku**yacağ**ı     |
| `PresPart` | Present participle                         | oku**yan**        |
| `AorPart`  | Aorist participle                          | görme**z**        |
| `AsIf`     | As if                                      | okur**casına**    |
| `While`    | While                                      | okur**ken**       |
| `When`     | When                                       | oku**yunca**      |
| `SinceDoingSo` | Since                                  | gel**eli**        |
| `AsLongAs` | As long as, the more                       | oku**dukça**      |
| `ByDoingSo`| By doing                                   | oku**yarak**      |
| `Adamantly`| Intensely                                  | öl**esiye**       |
| `AfterDoingSo` | After doing                            | oku**yup**        |
| `WithoutHavingDoneSo` | Without doing                   | oku**madan**      |
| `WithoutBeingAbleToHaveDoneSo` | Without being able to do | oku**yamadan**  |

## Informal morphemes

An analyzer created with `informal=True` also uses these morphemes of spoken Turkish. Each
stands for the formal morpheme in brackets.

| Tag                | Meaning                          | Example          |
| ------------------ | -------------------------------- | ---------------- |
| `Prog1_Informal`   | Progressive (`Prog1`)            | gel**iyo**m      |
| `Fut_Informal`     | Future (`Fut`)                   | yap**ca**z       |
| `FutPart_Informal` | Future participle (`FutPart`)    | gid**iceğ**im    |
| `Neg_Informal`     | Negative (`Neg`)                 | yaz**mı**ycam    |
| `Unable_Informal`  | Negative of ability (`Unable`)   | yaz**amı**ycam   |
| `Opt_Informal`     | Optative (`Opt`)                 | yap**ı**yim      |
| `A1sg_Informal`    | First person singular (`A1sg`)   | yapı**yim**      |
| `A1pl_Informal`    | First person plural (`A1pl`)     | yaza**k**        |
