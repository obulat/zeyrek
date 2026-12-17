"""
Word generation: the words a stem or a dictionary item makes with a list of
morphemes.

This is a port of Zemberek's `WordGenerator`. It walks the morphotactics graph as
the analyzer does, but instead of matching the letters of a word, each suffix with
letters has to add the next morpheme of the list. Suffixes without letters, such as
`A3sg`, `Pnon` and `Nom`, are passed through whether the list names them or not, so
`elma` with `Dat` is "elmaya", `elma:Noun+A3sg+ya:Dat`.
"""

from collections.abc import Sequence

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
    StemTransition,
    SuffixTransition,
    SurfaceTransition,
    TurkishMorphotactics,
    generate_surface,
)
from zeyrek.rulebasedanalyzer import SingleAnalysis, mark_suffix_end, parse_analysis

# A path and the morphemes it still has to add.
_GenerationPath = tuple[SearchPath, tuple[Morpheme, ...]]


def _without_turkish_spellings(
    item: DictionaryItem, transitions: list[StemTransition]
) -> list[StemTransition]:
    """The stems of an item without those that `add_spelling_variants` makes to read
    an English word written with "ı", such as "bıtcoın" for "bitcoin"."""
    if not item.has_attribute(RootAttribute.LocaleEn):
        return transitions
    surfaces = {transition.surface for transition in transitions}
    return [
        transition
        for transition in transitions
        if "ı" not in transition.surface
        or transition.surface.replace("ı", "i") not in surfaces
    ]


class WordGenerator:
    """Generates words from a stem or a dictionary item and the ids of morphemes,
    with the graph of `morphotactics`."""

    def __init__(self, morphotactics: TurkishMorphotactics):
        self.morphotactics = morphotactics
        self._morphemes = {
            state.morpheme.id_: state.morpheme for state in morphotactics.states()
        }

    def generate(self, stem: str, morpheme_ids: Sequence[str]) -> list[SingleAnalysis]:
        """The analyses of the words that the morphemes make with the dictionary items
        that `stem` names, as Zemberek's `generate(String, List<String>)` finds them."""
        morphemes = self._morphemes_of(morpheme_ids)
        return self._generate(self._stems_named(stem), morphemes)

    def _stems_named(self, stem: str) -> list[StemTransition]:
        """The stems of the items that `stem` names. `stem` can leave out the
        circumflexes of the lemma, as "hala" does for "hâlâ". A compound such as
        "zeytinyağı" comes with the `Dummy` item "zeytinyağ", which makes its plural.

        If no item has the lemma `stem` as it is typed, the stems written as `stem` are
        included, such as "kitab", or the name "Erkan" for "erkan"."""
        lexicon = self.morphotactics.lexicon
        stem_transitions = self.morphotactics.stem_transitions
        with_lemma = self._items_with_lemma(stem)
        items = dict.fromkeys(with_lemma + self._items_without_circumflexes(stem))
        for item in list(items):
            items.update(dict.fromkeys(lexicon.compound_roots(item)))
        stems = [
            transition
            for item in items
            for transition in _without_turkish_spellings(
                item, stem_transitions.transitions_from_item(item)
            )
        ]
        if not with_lemma:
            stems += stem_transitions.transitions_from_stem(stem)
        return list(dict.fromkeys(stems))

    def _items_with_lemma(self, stem: str) -> list[DictionaryItem]:
        """The items with the lemma `stem`, and the verbs with the lemma `stem` and
        "-mak" or "-mek"."""
        lexicon = self.morphotactics.lexicon
        items = dict.fromkeys(lexicon.get_matching_items(stem))
        for ending in ("mak", "mek"):
            for item in lexicon.get_matching_items(stem + ending):
                if item.primary_pos == PrimaryPos.Verb:
                    items[item] = None
        return list(items)

    def _items_without_circumflexes(self, stem: str) -> list[DictionaryItem]:
        """The items whose lemma without circumflexes is `stem`, with or without the
        "-mak" or "-mek" of a verb. Stems are written without circumflexes."""
        stem_transitions = self.morphotactics.stem_transitions
        written = tr.lower(stem)
        transitions = list(stem_transitions.transitions_from_stem(written))
        if written.endswith(("mak", "mek")):
            transitions += stem_transitions.transitions_from_stem(written[:-3])
        return [
            transition.dict_item
            for transition in transitions
            if stem
            in (
                tr.normalize_circumflex(transition.dict_item.lemma),
                tr.normalize_circumflex(transition.dict_item.normalized_lemma),
            )
        ]

    def generate_from_item(
        self, item: DictionaryItem, morpheme_ids: Sequence[str]
    ) -> list[SingleAnalysis]:
        """The analyses of the words that the stems of a dictionary item make with
        the morphemes."""
        return self._generate_from_item(item, self._morphemes_of(morpheme_ids))

    def to_formal(self, analysis: SingleAnalysis) -> SingleAnalysis | None:
        """The formal word of an analysis with informal morphemes, as Zemberek's
        `InformalAnalysisConverter.convert` finds it: the first word that the
        analysis's dictionary item makes with the formal morpheme in place of each
        informal one. "yapıcam", `yap:Verb+ıca:Fut_Informal+m:A1sg`, is "yapacağım".

        Returns the analysis itself when it has no informal morphemes, and `None`
        when the formal morphemes make no word or the item isn't in the lexicon."""
        if not any(morpheme.informal for morpheme, _ in analysis.morphemes):
            return analysis
        morphemes = tuple(morpheme.formal for morpheme, _ in analysis.morphemes)
        generated = self._generate_from_item(analysis.dict_item, morphemes)
        return generated[0] if generated else None

    def _generate_from_item(
        self, item: DictionaryItem, morphemes: tuple[Morpheme, ...]
    ) -> list[SingleAnalysis]:
        candidates = self.morphotactics.stem_transitions.transitions_from_item(item)
        return self._generate(candidates, morphemes)

    def _morphemes_of(self, ids: Sequence[str]) -> tuple[Morpheme, ...]:
        """The morphemes with these ids, without empty ids. Raises `ValueError` for
        an id that no state of the graph has."""
        morphemes = []
        for id_ in ids:
            if not id_:
                continue
            if id_ not in self._morphemes:
                raise ValueError(f'Unknown morpheme "{id_}"')
            morphemes.append(self._morphemes[id_])
        return tuple(morphemes)

    def _generate(
        self, candidates: list[StemTransition], morphemes: tuple[Morpheme, ...]
    ) -> list[SingleAnalysis]:
        paths: list[_GenerationPath] = []
        for candidate in candidates:
            # The tail is never consumed, so conditions that need letters after the
            # suffix, such as `HasTail`, always pass.
            path = SearchPath.initial(candidate, " ")
            # The list can start with the part of speech of the stem, such as `Noun`.
            if morphemes and morphemes[0] == path.current_state.morpheme:
                paths.append((path, morphemes[1:]))
            else:
                paths.append((path, morphemes))
        return [parse_analysis(path) for path in self._search(paths)]

    def _search(self, paths: list[_GenerationPath]) -> list[SearchPath]:
        result = []
        while paths:
            new_paths = []
            for path, morphemes in paths:
                if (
                    not morphemes
                    and path.is_terminal
                    and PhoneticAttribute.CannotTerminate
                    not in path.phonetic_attributes
                ):
                    result.append(path)
                    continue
                new_paths.extend(self._advance(path, morphemes))
            paths = new_paths
        return result

    @staticmethod
    def _advance(
        path: SearchPath, morphemes: tuple[Morpheme, ...]
    ) -> list[_GenerationPath]:
        """The paths after each suffix that can follow `path`. A suffix with letters
        has to add the next morpheme. A suffix without letters can be taken even when
        the list doesn't name it; when it adds the next morpheme, that one is done."""
        new_paths = []
        for transition in path.current_state.outgoing:
            if not isinstance(transition, SuffixTransition):
                continue
            adds_next = bool(morphemes) and transition.to_.morpheme == morphemes[0]
            if transition.has_surface_form and not adds_next:
                continue
            if not transition.can_pass(path):
                continue
            rest = morphemes[1:] if adds_next else morphemes
            if not transition.has_surface_form:
                empty = SurfaceTransition("", transition)
                new_path = path.copy(empty, path.phonetic_attributes, False)
                new_paths.append((new_path, rest))
                continue
            surface = generate_surface(transition, path.phonetic_attributes)
            attributes = calculate_phonetic_attributes(
                surface, tuple(path.phonetic_attributes)
            )
            mark_suffix_end(transition, attributes)
            surface_transition = SurfaceTransition(surface, transition)
            new_paths.append((path.copy(surface_transition, attributes, False), rest))
        return new_paths
