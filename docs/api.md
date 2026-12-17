# API reference

## Analyzer

```{eval-rst}
.. autoclass:: zeyrek.MorphAnalyzer
   :members: analyze, analyze_word, disambiguate, analyze_sentences, lemmatize, derived_lemmas, generate, generate_from_item, to_formal, add_dictionary

.. autoclass:: zeyrek.Parse
   :exclude-members: word, lemma, pos, morphemes, formatted
   :special-members: __contains__, __len__

.. autoclass:: zeyrek.SentenceAnalysis
   :exclude-members: text, start, end, words

.. autoclass:: zeyrek.WordAnalysis
   :exclude-members: word, start, end, best, analyses
```

## Spell checking

```{eval-rst}
.. autoclass:: zeyrek.SpellChecker
   :members: check, suggest, suggest_in_context
```

## Dependency parsing

```{eval-rst}
.. autoclass:: zeyrek.DependencyParser
   :members: parse, parse_with_diagnostics, parse_conllu, uses_rust

.. autoclass:: zeyrek.dependency.DependencyTree
   :members: root, children, to_conllu
   :exclude-members: text, nodes, multiword_tokens

.. autoclass:: zeyrek.dependency.DependencyNode
   :members: to_conllu
   :exclude-members: id, form, lemma, upos, xpos, feats, head, deprel, misc

.. autoclass:: zeyrek.dependency.ParseDiagnostics
   :members: mean_probability, uncertain_words
   :exclude-members: tree, confidences

.. autoclass:: zeyrek.biaffine.Confidence
   :members: probability, is_uncertain
   :exclude-members: head, deprel, head_probability, deprel_probability, head_margin, deprel_margin, other_head, other_head_deprel, other_deprel

.. autoclass:: zeyrek.dependency.MultiwordToken
   :members: to_conllu
   :exclude-members: start, end, form, misc

.. autofunction:: zeyrek.dependency.read_conllu
.. autofunction:: zeyrek.dependency.default_model
```

## Tokenization

```{eval-rst}
.. automodule:: zeyrek.tokenization
   :no-members:

.. autofunction:: zeyrek.tokenization.tokenize
.. autofunction:: zeyrek.tokenization.tokenize_to_strings
.. autofunction:: zeyrek.tokenization.detokenize
.. autofunction:: zeyrek.tokenization.sentences
.. autofunction:: zeyrek.tokenization.sentence_spans
.. autofunction:: zeyrek.tokenization.sentences_of_paragraph

.. autoclass:: zeyrek.tokenization.Token
   :exclude-members: text, type, start, end

.. autoclass:: zeyrek.tokenization.TokenType
   :members:
   :undoc-members:
```

## Restoring Turkish letters

```{eval-rst}
.. autofunction:: zeyrek.deasciifier.deasciify

.. autoclass:: zeyrek.LatticeDeasciifier
   :members: deasciify, deasciify_known_words, uses_rust

.. autoclass:: zeyrek.CircumflexMode
   :members:
```

## Syllables and hyphenation

```{eval-rst}
.. automodule:: zeyrek.hyphenation
   :no-members:

.. autofunction:: zeyrek.hyphenation.syllables
.. autofunction:: zeyrek.hyphenation.syllable_boundaries
.. autofunction:: zeyrek.hyphenation.split_index
```

## Language identification

```{eval-rst}
.. autoclass:: zeyrek.langid.LanguageIdentifier
   :members: languages, identify, identify_fast, scores, scores_fast, contains_language

.. autofunction:: zeyrek.langid.preprocess
```

## Numbers

```{eval-rst}
.. automodule:: zeyrek.numbers
   :no-members:

.. autofunction:: zeyrek.numbers.to_words
.. autofunction:: zeyrek.numbers.digits_to_words
.. autofunction:: zeyrek.numbers.ordinal_to_words
.. autofunction:: zeyrek.numbers.ordinal
.. autofunction:: zeyrek.numbers.to_number
.. autofunction:: zeyrek.numbers.number_word_value
.. autofunction:: zeyrek.numbers.replace_number_words
.. autofunction:: zeyrek.numbers.separate_connected_numbers
.. autofunction:: zeyrek.numbers.separate_numbers
.. autofunction:: zeyrek.numbers.has_number
.. autofunction:: zeyrek.numbers.has_only_number
.. autofunction:: zeyrek.numbers.roman_to_decimal
```

## Normalizing noisy text

```{eval-rst}
.. autoclass:: zeyrek.SentenceNormalizer
   :members: normalize, uses_rust
```

## Formatters

```{eval-rst}
.. autoclass:: zeyrek.formatters.Formatter
   :members: format

.. autoclass:: zeyrek.formatters.DefaultFormatter

.. autoclass:: zeyrek.formatters.MorphemesFormatter

.. autoclass:: zeyrek.formatters.OflazerFormatter

.. autoclass:: zeyrek.formatters.SequenceFormatter

.. autoclass:: zeyrek.formatters.StemEndingFormatter

.. autoclass:: zeyrek.formatters.UDFormatter

.. autoclass:: zeyrek.formatters.ReadableFormatter

.. autoclass:: zeyrek.formatters.ConlluFormatter

.. autoclass:: zeyrek.formatters.ApertiumFormatter

.. autoclass:: zeyrek.formatters.UniMorphFormatter

.. autoclass:: zeyrek.formatters.StrictOflazerFormatter

.. autoclass:: zeyrek.formatters.SegmentedFormatter
```

A formatter gets each analysis as a `SingleAnalysis`:

```{eval-rst}
.. autoclass:: zeyrek.rulebasedanalyzer.SingleAnalysis
   :exclude-members: dict_item, stem, suffix, morphemes, group_boundaries, pos

.. autoclass:: zeyrek.morphotactics.Morpheme
   :exclude-members: name, id_, pos, derivational, informal
```
