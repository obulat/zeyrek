"""
Identifying the language of a text.

This is a port of Zemberek's `LanguageIdentifier`. Each language has a character trigram
model, and the language whose model gives the text's trigrams the highest probability
wins. The models are Zemberek's compressed ones: a minimal perfect hash gives the index
of a trigram, a 16-bit fingerprint tells whether the model has it, and a model without
it backs off to the trigram's first two characters, then its first one, then a fixed
penalty.

`pip install "zeyrek[langid]"` installs Zemberek's `tr_group` models, in the
`zeyrek-langid-models` package: Turkish, Azerbaijani, German, English, Kurdish, Kyrgyz
and Uzbek, and `unk`, a model of the other languages together. The models of all of
Zemberek's 61 languages are in `lang-id/src/main/resources/models/compressed` in
Zemberek's repository, and `LanguageIdentifier(models_dir)` reads them, or any other
folder of `.clm` models.
"""

import functools
import re
import struct
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path

from zeyrek.mphf import MultiLevelMphf, java_hash, mphf_hash, utf16_units

UNKNOWN = "unk"

_REMOVED_CHARS = re.compile(r"[0-9\"#$%^&*()_+\-=/|\\<>{}\[\];:,]")
# Java's \s, without Unicode spaces.
_WHITESPACE = re.compile(r"[ \t\n\x0b\f\r]+")

_ELIMINATION_STEP = 20
_UNKNOWN_CHAR_PENALTY = -10.0
_BACK_OFF = -2.0


def preprocess(text: str) -> str:
    """Remove digits and the characters `"#$%^&*()_+-=/|\\<>{}[];:,`, turn each run of
    ASCII whitespace into one space and lowercase the text, as Zemberek does before
    identifying its language.

    >>> from zeyrek.langid import preprocess
    >>> preprocess("Merhaba,  Dünya! 2024")
    'merhaba dünya! '
    """
    text = _REMOVED_CHARS.sub("", text)
    return _WHITESPACE.sub(" ", text).lower()


class _Model:
    """A language's character n-gram model, read from Zemberek's `.clm` format."""

    def __init__(self, data: bytes):
        view = memoryview(data)
        self.order, id_length = struct.unpack_from(">iH", view)
        offset = 6 + id_length
        self.id = bytes(view[6:offset]).decode()
        self._lookups: list[tuple[float, ...]] = [()]
        self._data: list[bytes] = [b""]
        self._mphfs: list[MultiLevelMphf | None] = [None]
        for _ in range(self.order):
            (size,) = struct.unpack_from(">i", view, offset)
            offset += 4
            self._lookups.append(struct.unpack_from(f">{size}d", view, offset))
            offset += 8 * size
            (count,) = struct.unpack_from(">i", view, offset)
            offset += 4
            self._data.append(bytes(view[offset : offset + 3 * count]))
            offset += 3 * count
            mphf, offset = MultiLevelMphf.read(view, offset)
            self._mphfs.append(mphf)
        self.probability = functools.lru_cache(maxsize=100_000)(self._probability)

    def _probability(self, gram: tuple[int, ...]) -> float:
        """The natural log probability of a gram. A gram the model doesn't have costs 2
        more than the gram without its last character, as in Zemberek."""
        if not gram:
            return _UNKNOWN_CHAR_PENALTY
        fingerprint = mphf_hash(gram)
        index = 3 * self._mphfs[len(gram)].index(gram, fingerprint)
        data = self._data[len(gram)]
        if fingerprint & 0xFFFF == data[index] << 8 | data[index + 1]:
            return self._lookups[len(gram)][data[index + 2]]
        return _BACK_OFF + self.probability(gram[:-1])


def _java_hash_map_order(keys: list[str]) -> list[str]:
    """The order a Java `HashMap` iterates over `keys`, put in it in this order.

    Zemberek keeps the models in a `HashMap`, and when models score the same, as they all
    do for a text with no trigram to score, the first one in the map wins.
    """
    capacity = 16
    while len(keys) > capacity * 3 // 4:
        capacity *= 2

    def bucket(key: str) -> int:
        h = java_hash(utf16_units(key))
        return (h ^ (h >> 16)) & (capacity - 1)

    return sorted(keys, key=bucket)


def _tr_group() -> Traversable:
    try:
        return resources.files("zeyrek_langid_models") / "tr_group"
    except ModuleNotFoundError as error:
        raise ImportError(
            "The language identification models aren't installed. Install them with "
            '`pip install "zeyrek[langid]"`, or pass a folder of .clm models to '
            "LanguageIdentifier."
        ) from error


_Scores = list[tuple[str, float]]


class LanguageIdentifier:
    """Identifies the language of a text with Zemberek's character n-gram models.

    Without `models_dir`, it loads the `tr_group` models of the `langid` extra, and raises
    `ImportError` when they aren't installed. With it, it loads every `.clm` file in that
    folder, such as the 61 languages in `lang-id/src/main/resources/models/compressed` in
    Zemberek's repository. `languages` are the file names up to the first dot, and the
    results are the language each model names inside, which is the same for Zemberek's
    models.

    `max_sample_count` limits the trigrams that `identify`, `identify_fast`, `scores` and
    `scores_fast` score, spread over the text, which makes long texts faster. 0 or less
    scores all of them.

    >>> from zeyrek.langid import LanguageIdentifier
    >>> identifier = LanguageIdentifier()
    >>> identifier.languages
    ['az', 'de', 'en', 'ku', 'ky', 'tr', 'uz']
    >>> identifier.identify("Merhaba dünya ve tüm gezegenler.")
    'tr'
    """

    def __init__(self, models_dir: str | Path | None = None):
        if models_dir is None:
            tr_group = _tr_group()
            names = (tr_group / "langs.txt").read_text(encoding="utf-8").split(",")
            languages = [name.strip() for name in names if name.strip()]
            files = [
                (name, (tr_group / f"{name}.clm").read_bytes()) for name in languages
            ]
        else:
            paths = sorted(Path(models_dir).glob("*.clm"))
            if not paths:
                raise ValueError(f"There are no .clm models in {models_dir}.")
            files = [(path.name.split(".")[0], path.read_bytes()) for path in paths]
        models = {language: _Model(data) for language, data in files}
        self._models = [models[key] for key in _java_hash_map_order(list(models))]
        self._order = self._models[0].order
        self._languages = sorted(language for language in models if language != UNKNOWN)

    @property
    def languages(self) -> list[str]:
        """The languages this identifier can tell apart, without `unk`."""
        return list(self._languages)

    def identify(self, text: str, max_sample_count: int | None = None) -> str:
        """Return the language of `text`.

        It returns `unk` for a text shorter than three characters after `preprocess`, and
        when the `unk` model of `tr_group`, made of other languages, scores best. A text of
        exactly three characters has no trigram Zemberek scores, so every model scores 0
        and the first one in Zemberek's hash map wins: `de` for `tr_group`.

        >>> identifier = LanguageIdentifier()
        >>> identifier.identify("Merhaba dünya ve tüm gezegenler.")
        'tr'
        >>> identifier.identify("Hello world and all the planets.", max_sample_count=50)
        'en'
        """
        units = utf16_units(preprocess(text))
        if len(units) < self._order:
            return UNKNOWN
        # Without a sample count, Zemberek samples as many trigrams as there are, which
        # scores all of them in the sampling order rather than in text order. Summing in
        # that order keeps the scores the same as Zemberek's to the last bit.
        count = len(units) - 1 if max_sample_count is None else max_sample_count
        scores = self._score(self._grams(units, self._stepping(units, count)))
        return max(scores, key=lambda score: score[1])[0]

    def identify_fast(self, text: str, max_sample_count: int = -1) -> str:
        """Return the language of `text`, keeping only the best `n // 2 + 1` of the `n`
        models after every 20 trigrams, until two are left. This is faster when there are
        many models, such as all 61 of Zemberek's, and can be less accurate.

        >>> LanguageIdentifier().identify_fast("Hola mundo y todos los planetas.", 50)
        'unk'
        """
        scores = self.scores_fast(text, max_sample_count)
        return scores[0][0] if scores else UNKNOWN

    def scores(self, text: str, max_sample_count: int = -1) -> _Scores:
        """Return each language with its score for `text`, a sum of natural log
        probabilities, the best first.

        >>> scores = LanguageIdentifier().scores("Merhaba dünya ve tüm gezegenler.")
        >>> scores[:2]
        [('tr', -67.46123751352945), ('de', -91.06263647404455)]
        """
        if len(utf16_units(text)) < self._order:
            return []
        units = utf16_units(preprocess(text))
        return _sorted(self._score(self._samples(units, max_sample_count)))

    def scores_fast(self, text: str, max_sample_count: int = -1) -> _Scores:
        """Like `scores`, but dropping models after every 20 trigrams, as `identify_fast`
        does, so it can return fewer languages."""
        # Zemberek checks the length before `preprocess` here, so a text that
        # `preprocess` empties is still scored, and the first model wins.
        if len(utf16_units(text)) < self._order:
            return []
        units = utf16_units(preprocess(text))
        return self._score_with_elimination(units, max_sample_count)

    def contains_language(
        self, text: str, language: str, slice_size: int, sample_per_slice: int = -1
    ) -> bool:
        """Return whether any slice of `slice_size` characters of `text`, after
        `preprocess`, is in `language`. `slice_size` can't be less than 10.

        Each slice is identified as `identify_fast` would, with at most `sample_per_slice`
        trigrams. The last slice takes the rest of the text when less than a whole slice
        would be left after it.

        >>> identifier = LanguageIdentifier()
        >>> text = "merhaba dünya ve tüm gezegenler Hola mundo y todos los planetas"
        >>> identifier.contains_language(text, "tr", 20)
        True
        >>> identifier.contains_language(text, "en", 20)
        False
        """
        if slice_size < 10:
            raise ValueError("The slice size can't be less than 10.")
        units = utf16_units(preprocess(text))
        slice_size = min(slice_size, len(units))
        if sample_per_slice < 0 or sample_per_slice > slice_size:
            sample_per_slice = slice_size
        if len(units) < self._order:
            return False
        begin = end = 0
        while end < len(units):
            end = begin + slice_size
            if len(units) - end < slice_size:
                end = len(units)
            scores = self._score_with_elimination(units[begin:end], sample_per_slice)
            if scores[0][0] == language:
                return True
            begin += slice_size
        return False

    def _stepping(self, units: tuple[int, ...], gram_amount: int) -> list[int]:
        """The starts of the trigrams to score. Up to `gram_amount` of them are taken a
        step apart, the step at least 3, and each time they pass the end they start again
        one character further. With `gram_amount` 0 or less, every start in order."""
        if len(units) <= self._order:
            return []
        limit = len(units) - self._order + 1
        if gram_amount <= 0:
            return list(range(limit))
        count = min(gram_amount, limit)
        step = max(limit // count, 3)
        starts = []
        point = first = 0
        for _ in range(count):
            starts.append(point)
            point += step
            if point >= limit:
                first += 1
                point = first
        return starts

    def _grams(
        self, units: tuple[int, ...], starts: list[int]
    ) -> list[tuple[int, ...]]:
        return [units[start : start + self._order] for start in starts]

    def _samples(
        self, units: tuple[int, ...], max_sample_count: int
    ) -> list[tuple[int, ...]]:
        count = len(units) if max_sample_count <= 0 else max_sample_count
        return self._grams(units, self._stepping(units, count))

    def _score(self, grams: list[tuple[int, ...]]) -> _Scores:
        scores = []
        for model in self._models:
            score = 0.0
            for gram in grams:
                score += model.probability(gram)
            scores.append((model.id, score))
        return scores

    def _score_with_elimination(
        self, units: tuple[int, ...], max_sample_count: int
    ) -> _Scores:
        models = self._models
        scores = [0.0] * len(models)
        for i, gram in enumerate(self._samples(units, max_sample_count)):
            if i and i % _ELIMINATION_STEP == 0 and len(models) > 2:
                ranked = sorted(range(len(models)), key=lambda m: -scores[m])
                kept = ranked[: len(models) // 2 + 1]
                models = [models[m] for m in kept]
                scores = [scores[m] for m in kept]
            for m, model in enumerate(models):
                scores[m] += model.probability(gram)
        return _sorted(
            [(model.id, score) for model, score in zip(models, scores, strict=True)]
        )


def _sorted(scores: _Scores) -> _Scores:
    # A stable sort, as Java's, keeps models that score the same in the map's order.
    return sorted(scores, key=lambda score: -score[1])
