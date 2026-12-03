import logging
from typing import NamedTuple

from zeyrek import tr
from zeyrek.attributes import (
    PhoneticAttribute,
    PrimaryPos,
    RootAttribute,
    calculate_phonetic_attributes,
)
from zeyrek.lexicon import DictionaryItem
from zeyrek.morphotactics import (
    Morpheme,
    SearchPath,
    SuffixTransition,
    SurfaceTransition,
    generate_surface,
    nom,
    pnon,
)

logger = logging.getLogger(__name__)


class RuleBasedAnalyzer:
    MAX_REPEATING_SUFFIX_TYPE_COUNT = 3
    """
    This is a Morphological Analyzer implementation.

    With `ignore_diacritics`, it ignores the diacritic marks of the input, so for
    "siraci" or "şıraçi" it returns the analyses of both "sıracı" and "şıracı".
    """

    def __init__(self, morphotactics, ignore_diacritics: bool = False):
        self.morphotactics = morphotactics
        self.stem_transitions = morphotactics.stem_transitions
        self.ignore_diacritics = ignore_diacritics

    def analyze(self, word):
        """The analyses of a normalized word. A word with a circumflex, such as
        "hâlâ", is searched without it, and keeps only the analyses whose stem has
        each of its circumflexes: "hâlâ" is the adverb, not "hal" or "hala".

        Unlike Zemberek, which keeps no analysis then, it keeps them all when none
        has the circumflexes: the dictionaries write many words without them, such as
        "usul" for "usûl". Ignoring diacritics, every analysis is kept."""
        search_input = tr.normalize_circumflex(word)
        check_circumflex = search_input != word and not self.ignore_diacritics
        candidates = self.stem_transitions.prefix_matches(
            search_input, self.ignore_diacritics
        )
        if check_circumflex:
            # Stems of compounds such as "rüzgârgül" keep their circumflex.
            candidates = [*candidates, *self.stem_transitions.prefix_matches(word)]

        paths = [
            SearchPath.initial(candidate, search_input[len(candidate.surface) :])
            for candidate in candidates
        ]
        found = self.search(paths)
        if check_circumflex:
            found = [path for path in found if _matches_circumflex(path, word)] or found
        return _deduplicate([parse_analysis(path) for path in found])

    def analyze_with_stem(self, stem_transition, ending: str):
        """Analyzes the ending of a word whose stem is not in the lexicon."""
        paths = [SearchPath.initial(stem_transition, ending)]
        return [parse_analysis(path) for path in self.search(paths)]

    def search(self, current_paths):
        # searches through morphotactics graph.
        if len(current_paths) > 30:
            current_paths = self.prune_cyclic_paths(current_paths)
        result = []
        # new Paths are generated with matching transitions.
        while len(current_paths) > 0:
            all_new_paths = []
            for path in current_paths:
                # if there are no more letters to consume and path can be terminated, we accept this
                # path as a correct result.
                if (
                    len(path.tail) == 0
                    and path.is_terminal
                    and PhoneticAttribute.CannotTerminate
                    not in path.phonetic_attributes
                ):
                    logger.debug("APPENDING RESULT: %s", path)
                    result.append(path)
                    continue
                # Creates new paths with outgoing and matching transitions.
                new_paths = self.advance(path)
                logger.debug("\n--\nNew paths are: ")
                for p in new_paths:
                    logger.debug("-- %s", p)
                logger.debug("")
                all_new_paths.extend(new_paths)
            current_paths = all_new_paths
        return result

    def advance(self, path: SearchPath):
        """
        for all allowed matching outgoing transitions, new paths are generated.
        Transition `conditions` are used for checking if a `search path`
        is allowed to pass a transition.
        :param path:
        :return:
        """
        new_paths = []
        # for all outgoing transitions.
        for transition in path.current_state.outgoing:
            if not isinstance(transition, SuffixTransition):
                continue
            # if tail is empty and this transitions surface is not empty, no need to check.
            if len(path.tail) == 0 and transition.has_surface_form:
                logger.debug(
                    "Rejecting path %s: Path and transition surface mismatch: ", path
                )
                continue

            surface = generate_surface(transition, path.phonetic_attributes)

            # no need to go further if generated surface form is not a prefix of the paths's tail.
            tail_starts_with = (
                tr.starts_with_ignore_diacritics(path.tail, surface)
                if self.ignore_diacritics
                else path.tail.startswith(surface)
            )
            if not tail_starts_with:
                logger.debug(
                    "Rejecting path %s: tail doesnt start with %s-%s",
                    path,
                    path.tail,
                    surface,
                )
                continue

            # check conditions.
            if not transition.can_pass(path):
                logger.debug("Rejecting path %s-%s: can't pass", path, transition)
                continue

            # epsilon (empty) transition. Add and continue. Use existing attributes.
            if not transition.has_surface_form:
                blank_surface_transition = SurfaceTransition("", transition)
                new_path = path.copy(blank_surface_transition, path.phonetic_attributes)
                new_paths.append(new_path)
                logger.debug("Appending path %s", new_path)
                continue

            surface_transition = SurfaceTransition(surface, transition)

            # if tail is equal to surface, no need to calculate phonetic attributes.
            tail_equals_surface = len(path.tail) == len(surface)
            attributes = (
                set(path.phonetic_attributes)
                if tail_equals_surface
                else calculate_phonetic_attributes(
                    surface, tuple(path.phonetic_attributes)
                )
            )
            mark_suffix_end(transition, attributes)
            p = path.copy(surface_transition, attributes)
            logger.debug("P path: %s", p)
            new_paths.append(p)
        logger.debug("FINAL: ")
        for i, p in enumerate(new_paths):
            logger.debug("\t %s: %s", i, p)
        return new_paths

    # for preventing excessive branching during search, we remove paths that has more than
    # MAX_REPEATING_SUFFIX_TYPE_COUNT morpheme-state types.
    def prune_cyclic_paths(self, tokens):
        result = []
        for token in tokens:
            remove = False
            type_counts = {}
            for node in token.transitions:
                if node.state.id_ in type_counts:
                    type_counts[node.state.id_] += 1
                else:
                    type_counts[node.state.id_] = 1
                if type_counts[node.state.id_] > self.MAX_REPEATING_SUFFIX_TYPE_COUNT:
                    remove = True
                    break
            if not remove:
                result.append(token)
        return result


def mark_suffix_end(
    transition: SuffixTransition, attributes: set[PhoneticAttribute]
) -> None:
    """Updates the phonetic attributes of a path after a suffix with letters.

    This is required for suffixes like `cik` and `ciğ`: if "cik" is generated,
    `ExpectsConsonant` is added, so only a suffix that starts with a consonant can
    follow. Likewise, if "ciğ" is generated, a suffix that starts with a vowel has
    to follow.
    """
    attributes.discard(PhoneticAttribute.CannotTerminate)
    last_token = transition.last_template_token
    if last_token.type_ == "LAST_VOICED":
        attributes.add(PhoneticAttribute.ExpectsConsonant)
    elif last_token.type_ == "LAST_NOT_VOICED":
        attributes.add(PhoneticAttribute.ExpectsVowel)
        attributes.add(PhoneticAttribute.CannotTerminate)


# Single Analysis contains more information about the word analysis that is not necessary for API:
class SingleAnalysis(NamedTuple):
    """One analysis of a word, as the analyzer finds it.

    A `zeyrek.formatters.Formatter` writes it as a string.

    Attributes:
        dict_item: The dictionary item of the word's root. Its `lemma`,
            `primary_pos` and `secondary_pos` are the lemma and parts of speech.
        stem: The root as it is written in the word, such as `"kitab"` in
            `"kitabımdan"`.
        suffix: The rest of the word after the stem, such as `"ımdan"`.
        morphemes: Each morpheme and the letters it adds to the word, starting with
            the root, such as `(Morpheme(name="Ablative", id_="Abl", ...), "dan")`.
        group_boundaries: The index in `morphemes` where each inflectional group
            starts.
        pos: The part of speech of the word's last inflectional group.
    """

    dict_item: DictionaryItem
    stem: str
    suffix: str
    morphemes: tuple[tuple[Morpheme, str], ...]
    group_boundaries: tuple[int, ...]
    pos: PrimaryPos


def _matches_circumflex(path: SearchPath, word: str) -> bool:
    """Whether each circumflex of `word` is in the path's stem, at a letter where
    the lemma has the same circumflex. Suffixes have no circumflexes."""
    stem_length = len(path.transitions[0].surface)
    lemma = None
    for i, letter in enumerate(word):
        if tr.normalize_circumflex(letter) == letter:
            continue
        if i >= stem_length:
            return False
        if lemma is None:
            lemma = _lemma_with_circumflex(path.dict_item)
        if i >= len(lemma) or lemma[i] != letter:
            return False
    return True


def _lemma_with_circumflex(item: DictionaryItem) -> str:
    """The item's lemma as a stem is written: lowercase, without the infinitive
    suffix of a verb, and without dots, hyphens and apostrophes, but with its
    circumflexes. A `Dummy` item's lemma is that of the item it refers to."""
    from zeyrek.unknown_tokens import normalize_apostrophes

    if item.has_attribute(RootAttribute.Dummy):
        item = item.ref_item
    if item.primary_pos == PrimaryPos.Punctuation:
        return item.lemma
    lemma = item.normalized_lemma
    if item.has_attribute(RootAttribute.LocaleEn):
        lemma = lemma.lower()
    else:
        lemma = tr.lower(lemma)
    return "".join(c for c in normalize_apostrophes(lemma) if c not in ".-'")


def parse_analysis(search_path: SearchPath) -> SingleAnalysis:
    """The analysis of a path that the search found, from the item of its stem and
    each state it reaches with the letters it adds: for "kedilere", the morphemes
    "kedi:Noun", "ler:A3pl" and "e:Dat".
    """
    dict_item = search_path.dict_item
    morphemes: list[tuple[Morpheme, str]] = []
    derivation_count = 0

    for transition in search_path.transitions:
        state, surface = transition.state, transition.surface
        if state.derivative:
            derivation_count += 1
        # we skip these two morphemes as they create visual noise and does not carry much information.
        if state.morpheme in [nom, pnon]:
            continue
        morphemes.append((state.morpheme, surface))
    group_boundaries = [
        0 for _ in range(derivation_count + 1)
    ]  # we assume there is always an IG
    group_boundaries[0] = 0
    derivation_counter = 1
    for morpheme_counter, mdata in enumerate(morphemes):
        if mdata[0].derivational:
            group_boundaries[derivation_counter] = morpheme_counter
            derivation_counter += 1
    # if dictionary item is `Dummy`, use the referenced item.
    # `Dummy` items are usually generated for some compound words. For example for `zeytinyağı`
    # a DictionaryItem is generated with root "zeytinyağ". But here we switch to the original.
    if dict_item.has_attribute(RootAttribute.Dummy):
        dict_item = dict_item.ref_item
    ending = "".join([_[1] for _ in morphemes[1:]]) if len(morphemes) > 1 else ""
    pos = "Unknown"
    for m in morphemes[group_boundaries[-1] :]:
        if m[0].pos is not None:
            pos = m[0].pos
            break

    return SingleAnalysis(
        dict_item,
        morphemes[0][1],
        ending,
        tuple(morphemes),
        tuple(group_boundaries),
        pos,
    )


def _deduplicate(analyses: list[SingleAnalysis]) -> list[SingleAnalysis]:
    """Drops analyses that differ only in their dictionary item, as Zemberek does.

    Two items with the same lemma and part of speech, such as `yok` with and without
    voicing, give the same analysis of `yok`. The item with the lower index is kept.
    """
    kept: dict[tuple, SingleAnalysis] = {}
    for analysis in analyses:
        item = analysis.dict_item
        key = (
            item.lemma,
            item.primary_pos,
            item.secondary_pos,
            analysis.morphemes,
        )
        if key not in kept or item.index < kept[key].dict_item.index:
            kept[key] = analysis
    return list(kept.values())
