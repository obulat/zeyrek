"""
Splitting Turkish text into sentences and tokens.

This is a port of Zemberek's `TurkishTokenizer` and `TurkishSentenceExtractor`. The
tokenizer follows the rules of Zemberek's lexer grammar, `TurkishLexer.g4`: at each
position the longest match wins, and of matches of the same length, the rule that
comes first. The sentence extractor decides at each ".", "!", "?" and "…" whether a
sentence ends there, with a few rules and Zemberek's trained model,
`resources/tokenization/sentence-boundary-model.bin`.
"""

import functools
import re
from collections.abc import Iterable
from enum import Enum
from importlib import resources
from typing import NamedTuple

from zeyrek import tr
from zeyrek.binary import Reader

_RESOURCES = resources.files("zeyrek") / "resources" / "tokenization"


class TokenType(Enum):
    """The kinds of tokens, as Zemberek's lexer names them."""

    SpaceTab = "SpaceTab"
    NewLine = "NewLine"
    Time = "Time"
    Date = "Date"
    PercentNumeral = "PercentNumeral"
    Number = "Number"
    URL = "URL"
    Email = "Email"
    HashTag = "HashTag"
    Mention = "Mention"
    MetaTag = "MetaTag"
    Emoji = "Emoji"
    Emoticon = "Emoticon"
    RomanNumeral = "RomanNumeral"
    AbbreviationWithDots = "AbbreviationWithDots"
    Abbreviation = "Abbreviation"
    Word = "Word"
    WordAlphanumerical = "WordAlphanumerical"
    WordWithSymbol = "WordWithSymbol"
    Punctuation = "Punctuation"
    UnknownWord = "UnknownWord"
    Unknown = "Unknown"


class Token(NamedTuple):
    """A token of a text.

    Attributes:
        text: The token, which is `text[start:end]` of the text it comes from.
        type: The kind of token.
        start: Where the token starts in the text.
        end: Where the token ends in the text.
    """

    text: str
    type: TokenType
    # The token is text[start:end].
    start: int
    end: int


_LETTERS = "a-zA-ZçğıöşüâîûÇĞİÖŞÜÂÎÛ"
_CAPITALS = "A-ZÇĞİÖŞÜÂÎÛ"
_ALNUM = f"0-9{_LETTERS}"
_APOSTROPHE = "'’"
_SUFFIX = f"(?:[{_APOSTROPHE}][{_LETTERS}]+)"
# Unicode's Extended_Pictographic characters, as Zemberek's lexer reads them.
_PICTOGRAPHIC = (
    "\u203c\u2049\u2139\u2194-\u2199\u21a9\u21aa\u231a\u231b\u2328\u2388\u23cf"
    "\u23e9-\u23f3\u23f8-\u23fa\u24c2\u25aa\u25ab\u25b6\u25c0\u25fb-\u25fe"
    "\u2600-\u2605\u2607-\u2612\u2614-\u2685\u2690-\u2705\u2708-\u2712\u2714\u2716"
    "\u271d\u2721\u2728\u2733\u2734\u2744\u2747\u274c\u274e\u2753-\u2755\u2757"
    "\u2763-\u2767\u2795-\u2797\u27a1\u27b0\u27bf\u2934\u2935\u2b05-\u2b07\u2b1b"
    "\u2b1c\u2b50\u2b55\u3030\u303d\u3297\u3299"
    "\U0001f000-\U0001f0ff\U0001f10d-\U0001f10f\U0001f12f\U0001f16c-\U0001f171"
    "\U0001f17e\U0001f17f\U0001f18e\U0001f191-\U0001f19a\U0001f1ad-\U0001f1e5"
    "\U0001f201-\U0001f20f\U0001f21a\U0001f22f\U0001f232-\U0001f23a"
    "\U0001f23c-\U0001f23f\U0001f249-\U0001f3fa\U0001f400-\U0001f53d"
    "\U0001f546-\U0001f64f\U0001f680-\U0001f6ff\U0001f774-\U0001f77f"
    "\U0001f7d5-\U0001f7ff\U0001f80c-\U0001f80f\U0001f848-\U0001f84f"
    "\U0001f85a-\U0001f85f\U0001f888-\U0001f88f\U0001f8ae-\U0001f8ff"
    "\U0001f90c-\U0001f93a\U0001f93c-\U0001f945\U0001f947-\U0001faff"
    "\U0001fc00-\U0001fffd"
)
_EMOJI_BASE = (
    f"[{_PICTOGRAPHIC}\U0001f3fb-\U0001f3ff][\ufe0e\ufe0f\U0001f3fb-\U0001f3ff]*"
)
_PUNCTUATION_CHARS = "<>‘…=.,!?%$&*+@:;®™©℠|~`°±×÷§–—₺€£¥"
_HOUR = "(?:[01][0-9]|2[0-3])"
_MINUTE = "[0-5][0-9]"
_YEAR = "(?:1[7-9][0-9][0-9]|20[0-9][0-9]|[0-9][0-9])"
_URL_CHAR = f"[{_ALNUM}\\-_/?&+;=\\[\\]%#~:]"
_URL_FRAGMENT = f"(?:{_URL_CHAR}(?:{_URL_CHAR}|\\.)*{_URL_CHAR}|{_URL_CHAR})"
_EMAIL_PART = f"[{_ALNUM}_]+"
_NUMBERS = [
    rf"[+\-]?[0-9]+[.,][0-9]+(?:[Ee][+\-]?[0-9]+)?{_SUFFIX}?",
    rf"[+\-]?[0-9]+[Ee][+\-]?[0-9]+{_SUFFIX}?",
    rf"[+\-]?[0-9]+{_SUFFIX}?",
    rf"[+\-]?[0-9]+/[0-9]+{_SUFFIX}?",
    rf"(?:[0-9]+\.)+[0-9]+{_SUFFIX}?",
    rf"(?:[0-9]+,)+[0-9]+{_SUFFIX}?",
    rf"[0-9]+\.?{_SUFFIX}?",
]
_EMOTICONS = [
    ":)", ":-)", ":-]", ":D", ":-D", "8-)", ";)", ";‑)", ":(", ":-(", ":'(", ":')",
    ":P", ":p", ":|", "=|", "=)", "=(", ":‑/", ":/", ":^)", "¯\\_(ツ)_/¯", "O_o",
    "o_O", "O_O", "\\o/", "<3",
]  # fmt: skip
_NOT_UNKNOWN = (
    f" \\t\\u00a0\\n\\r{re.escape(_PUNCTUATION_CHARS)}\\\\\\-()/\\[\\]{{}}^"
    f"'’\"”“»«{_PICTOGRAPHIC}☀☘☝☹☺♥♻✌✔❣❤➡"
)

_PUNCTUATION_START = (
    f'[{_APOSTROPHE}"”“»«{re.escape(_PUNCTUATION_CHARS)}\\\\\\-/()\\[\\]{{}}^]'
)
_EMOTICON_START = f"[{re.escape(''.join({emoticon[0] for emoticon in _EMOTICONS}))}]"

# The rules, in the grammar's order. Each has a character class of the characters
# its tokens can start with, and its alternatives, of which the longest match wins.
_RULES: list[tuple[TokenType, str, list[str]]] = [
    (TokenType.SpaceTab, "[ \\t\\u00a0]", ["[ \\t\\u00a0]+"]),
    (TokenType.NewLine, "[\\n\\r]", ["[\\n\\r]"]),
    (
        TokenType.Time,
        "[0-2]",
        [f"{_HOUR}[:.]{_MINUTE}(?:[:.]{_MINUTE})?{_SUFFIX}?"],
    ),
    (
        TokenType.Date,
        "[0-9]",
        [
            f"[0-3]?[0-9]\\.[0-1]?[0-9]\\.{_YEAR}{_SUFFIX}?",
            f"[0-3]?[0-9]/[0-1]?[0-9]/{_YEAR}{_SUFFIX}?",
        ],
    ),
    (TokenType.PercentNumeral, "%", [f"%{number}" for number in _NUMBERS]),
    (TokenType.Number, "[+\\-0-9]", _NUMBERS),
    (
        TokenType.URL,
        "[0-9a-zA-Z_]",
        [
            f"https?://{_URL_FRAGMENT}{_SUFFIX}?",
            f"(?:https?://)?www\\.{_URL_FRAGMENT}{_SUFFIX}?",
            (
                f"[0-9a-zA-Z_]+\\.(?:com|org|edu|gov|net|info)(?:\\.tr)?"
                f"(?:/{_URL_FRAGMENT})?{_SUFFIX}?"
            ),
        ],
    ),
    (
        TokenType.Email,
        f"[{_ALNUM}_]",
        [
            (
                f"{_EMAIL_PART}(?:[.\\-+]{_EMAIL_PART})*@{_EMAIL_PART}"
                f"(?:-{_EMAIL_PART})*(?:\\.{_EMAIL_PART}(?:-{_EMAIL_PART})*)+{_SUFFIX}?"
            )
        ],
    ),
    (TokenType.HashTag, "#", [f"#[{_ALNUM}_]+{_SUFFIX}?"]),
    (TokenType.Mention, "@", [f"@[{_ALNUM}_]+{_SUFFIX}?"]),
    (TokenType.MetaTag, "<", [f"<[{_ALNUM}_]+>"]),
    (
        TokenType.Emoji,
        f"[\U0001f1e6-\U0001f1ff{_PICTOGRAPHIC}\U0001f3fb-\U0001f3ff]",
        [
            "[\U0001f1e6-\U0001f1ff][\U0001f1e6-\U0001f1ff]",
            f"{_EMOJI_BASE}(?:\u200d{_EMOJI_BASE})*",
        ],
    ),
    (
        TokenType.Emoticon,
        _EMOTICON_START,
        [re.escape(emoticon) for emoticon in _EMOTICONS],
    ),
    (TokenType.RomanNumeral, "[IVX]", [f"[IVX]+\\.?{_SUFFIX}?"]),
    (
        TokenType.AbbreviationWithDots,
        f"[{_CAPITALS}]",
        [f"(?:[{_CAPITALS}]\\.)+[{_CAPITALS}]?{_SUFFIX}?"],
    ),
    (TokenType.Word, f"[{_LETTERS}]", [f"[{_LETTERS}]+"]),
    (TokenType.WordAlphanumerical, f"[{_ALNUM}]", [f"[{_ALNUM}]+"]),
    (
        TokenType.WordWithSymbol,
        f"[{_ALNUM}]",
        [f"[{_ALNUM}]+(?:-[{_ALNUM}]+)+{_SUFFIX}?", f"[{_ALNUM}]+{_SUFFIX}+"],
    ),
    (
        TokenType.Punctuation,
        _PUNCTUATION_START,
        [
            f'[{_APOSTROPHE}"”“»«]',
            "\\.\\.\\.",
            "\\(!\\)",
            "\\(\\?\\)",
            f"[{re.escape(_PUNCTUATION_CHARS)}\\\\\\-/()\\[\\]{{}}^]",
        ],
    ),
    (
        TokenType.UnknownWord,
        f"[^{_NOT_UNKNOWN}]",
        [f"[^{_NOT_UNKNOWN}]+(?:[{_APOSTROPHE}][^{_NOT_UNKNOWN}]+)*"],
    ),
    (TokenType.Unknown, ".", ["."]),
]


# Bounded, since every character a text has is a key: CJK text or emoji would
# otherwise grow it for as long as the process runs.
@functools.lru_cache(maxsize=1024)
def _patterns_starting_with(char: str) -> tuple[tuple[TokenType, re.Pattern], ...]:
    """The patterns of the rules whose tokens can start with `char`, in order."""
    return tuple(
        (token_type, re.compile(pattern, re.DOTALL))
        for token_type, start, patterns in _RULES
        if re.fullmatch(start, char, re.DOTALL)
        for pattern in patterns
    )


@functools.cache
def _lexer_abbreviations() -> frozenset[str]:
    """The abbreviations a word and a dot after it make, such as "Prof.". An abbreviation
    without a vowel in either case, such as "Dr.", is added in lowercase too."""
    result = set()
    for line in (_RESOURCES / "abbreviations.txt").read_text("utf8").splitlines():
        for part in line.split():
            if part.endswith("."):
                result.add(part)
                if not any(map(tr.is_vowel, part)):
                    result.add(tr.lower(part))
    return frozenset(result)


# What an e-mail address can have before its "@".
_LOCAL_PART = re.compile(f"[{_ALNUM}_.+\\-]*")


def _lex(text: str) -> list[Token]:
    tokens = []
    position = 0
    local_part_end = 0
    while position < len(text):
        # An e-mail address can start only in a run of the characters of a local part
        # that ends at an "@". Finding where the run ends once, rather than letting the
        # pattern scan to it from each letter, keeps lexing "a.a.a.…" linear.
        if position >= local_part_end:
            local_part_end = _LOCAL_PART.match(text, position).end()
        can_be_email = text.startswith("@", local_part_end)
        best_type, best_end = TokenType.Unknown, position + 1
        for token_type, pattern in _patterns_starting_with(text[position]):
            if token_type == TokenType.Email and not can_be_email:
                continue
            match = pattern.match(text, position)
            if match and match.end() > best_end:
                best_type, best_end = token_type, match.end()
            elif match and match.end() == best_end and best_type == TokenType.Unknown:
                best_type = token_type
        tokens.append(Token(text[position:best_end], best_type, position, best_end))
        position = best_end
    return tokens


_ONLY_LETTERS = re.compile(f"[{_LETTERS}]+")


def is_one_token(text: str) -> bool:
    """Whether `tokenize` gives `text` back as a single token without looking at
    it: a word made only of letters is, since the rule for words matches all of it
    and no rule can match more. Its type can still be another, such as
    `RomanNumeral` for "XIV"."""
    return _ONLY_LETTERS.fullmatch(text) is not None


def tokenize(text: str, keep_spaces: bool = False) -> list[Token]:
    """
    The tokens of `text`, without the spaces and line breaks unless `keep_spaces`.

    Suffixes after an apostrophe, abbreviations, ordinals, times, URLs and emoji stay
    in one token.

    >>> [token.text for token in tokenize("Prof. Dr. Ali'nin 2. kitabı.")]
    ['Prof.', 'Dr.', "Ali'nin", '2.', 'kitabı', '.']

    Args:
        text: The text to split.
        keep_spaces: Whether to keep the spaces and line breaks as tokens.

    Returns:
        The tokens of the text, in order.
    """
    tokens = _lex(text)
    result = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        following = tokens[i + 1] if i + 1 < len(tokens) else None
        if (
            token.type == TokenType.Word
            and following is not None
            and following.text == "."
            and token.text + "." in _lexer_abbreviations()
        ):
            token = Token(
                token.text + ".", TokenType.Abbreviation, token.start, following.end
            )
            i += 1
        i += 1
        if keep_spaces or token.type not in (TokenType.SpaceTab, TokenType.NewLine):
            result.append(token)
    return result


def tokenize_to_strings(text: str) -> list[str]:
    """Splits a text into tokens, as `tokenize` does, and returns their text."""
    return [token.text for token in tokenize(text)]


_LINE_BREAKS = frozenset({"\n", "\r", "\r\n"})
_OPENING_BRACKETS = frozenset("([{“«")
_CLOSING_BRACKETS = frozenset(")]}”»")
_ATTACHED_TO_PREVIOUS = frozenset(
    {",", ".", "!", "?", ":", ";", "...", "…", "°", "®", "™", "℠"}
)
_CURRENCIES = frozenset("₺$€£¥")


def _starts_with_digit(text: str) -> bool:
    # isdecimal, not isdigit, which is true for "²" too.
    return text[0].isdecimal()


def _is_temperature_scale(text: str) -> bool:
    return text in ("C", "F", "C.", "F.") or (
        len(text) > 1 and text[0] in "CF" and text[1] in _APOSTROPHE
    )


def detokenize(tokens: Iterable[str | Token | None]) -> str:
    """
    Joins tokens back into text, spaced as Turkish is written.

    A port of Zemberek's `TurkishDetokenizer`. Tokens are separated by a space, except
    that punctuation such as ",", "." and "!" attaches to the token before it, brackets
    and quotes to the tokens inside them, a suffix after an apostrophe to the closing
    quote or bracket before it, a currency sign to its number, and "/" to both sides.
    Line breaks are kept, with no space around them. For text spaced the usual way, it
    undoes `tokenize`:

    >>> tokens = tokenize_to_strings("“Çalıkuşu”'nu 25°C'de, %60 nemde okudum.")
    >>> tokens
    ['“', 'Çalıkuşu', '”', "'", 'nu', '25', '°', "C'de", ',', '%60', 'nemde', 'okudum', '.']
    >>> detokenize(tokens)
    "“Çalıkuşu”'nu 25°C'de, %60 nemde okudum."

    If the tokens include `SpaceTab` tokens, as `tokenize(text, keep_spaces=True)` gives,
    their text is joined as it is, giving back the text they came from. A string of
    spaces is a token like any other.

    Args:
        tokens: The tokens, as strings or as `Token` objects. Empty strings and `None`
            are skipped.

    Returns:
        The text.
    """
    tokens = list(tokens)
    texts = [token.text if isinstance(token, Token) else token for token in tokens]
    if any(
        isinstance(token, Token) and token.type == TokenType.SpaceTab
        for token in tokens
    ):
        return "".join(text for text in texts if text is not None)
    texts = [text for text in texts if text]

    parts = []
    previous = None
    in_double_quotes = in_single_quotes = False
    # What the previous token says about the one after it.
    attach_next = after_closing = after_suffix_apostrophe = False
    for i, text in enumerate(texts):
        following = texts[i + 1] if i + 1 < len(texts) else None
        if text in _LINE_BREAKS:
            parts.append(text)
            previous = text
            attach_next, after_closing, after_suffix_apostrophe = True, False, False
            continue

        attach = previous is None or attach_next or after_suffix_apostrophe
        attach_next = closes = suffix_apostrophe = False
        if text == '"':
            if in_double_quotes:
                attach = closes = True
            else:
                attach_next = True
            in_double_quotes = not in_double_quotes
        elif (
            text in _APOSTROPHE
            and after_closing
            and following is not None
            and following[0].isalpha()
        ):
            # Before the "'" case, so that the apostrophe of a suffix after a closing
            # quote or bracket doesn't open a quote: "Soner"'e, (2020)'de.
            attach = suffix_apostrophe = True
        elif text == "'":
            if in_single_quotes:
                attach = closes = True
            else:
                attach_next = True
            in_single_quotes = not in_single_quotes
        elif text == "‘" or text in _OPENING_BRACKETS:
            attach_next = True
        elif text == "’" or text in _CLOSING_BRACKETS:
            attach = closes = True
        elif text in _ATTACHED_TO_PREVIOUS:
            attach = True
        elif text == "/":
            attach = attach_next = True
        elif text in _CURRENCIES:
            if previous is not None and (
                _starts_with_digit(previous)
                or (previous[0] == "%" and previous[1:2].isdecimal())
            ):
                attach = True
            elif following is not None and _starts_with_digit(following):
                attach_next = True
        elif text == "%":
            attach_next = following is not None and _starts_with_digit(following)
        elif previous == "°" and _is_temperature_scale(text):
            attach = True

        if not attach:
            parts.append(" ")
        parts.append(text)
        previous = text
        after_closing, after_suffix_apostrophe = closes, suffix_apostrophe
    return "".join(parts)


# --------------------------- Sentences ---------------------------

_BOUNDARY_CHARS = ".!?…"
_WEB_WORDS = (
    "http:",
    ".html",
    "www",
    ".tr",
    ".edu",
    ".com",
    ".net",
    ".gov",
    ".org",
    "@",
)
_LOWER_VOWELS = "aeıioöuüâîû"
_UPPER_VOWELS = "AEIİOÖUÜÂÎÛ"
_PARAGRAPHS = re.compile(r"[^\n\r]+")


@functools.cache
def _segmenter_abbreviations() -> frozenset[str]:
    """Words a dot after which doesn't end a sentence, such as "Prof"."""
    result = set()
    for line in (_RESOURCES / "abbreviations.txt").read_text("utf8").splitlines():
        line = line.strip()
        if not line:
            continue
        abbreviation = re.sub(r"\.$", "", re.sub(r"\s+", "", line))
        if line.endswith(".") or abbreviation[0].isupper():
            result.add(abbreviation)
        if not tr.contains_vowel(abbreviation):
            result.add(tr.lower(abbreviation))
    return frozenset(result)


@functools.cache
def _boundary_weights() -> dict[str, float]:
    """The weights of the sentence boundary model: a count, then each feature's name,
    written by Java's `DataOutputStream.writeUTF`, and its weight."""
    data = (_RESOURCES / "sentence-boundary-model.bin").read_bytes()
    reader = Reader(data, "sentence boundary model")
    return {reader.utf(): reader.float() for _ in range(reader.count())}


def _is_space(char: str) -> bool:
    """Java's `Character.isWhitespace`, which doesn't count no-break spaces."""
    return char.isspace() and char not in "\u00a0\u2007\u202f"


def _meta_char(char: str) -> str:
    if char.isupper():
        return "V" if char in _UPPER_VOWELS else "C"
    if char.islower():
        return "v" if char in _LOWER_VOWELS else "c"
    if char.isdigit():
        return "d"
    if _is_space(char):
        return " "
    if char in _BOUNDARY_CHARS:
        return char
    return "-"


def _meta_chars(text: str) -> str:
    return "".join(_meta_char(char) for char in text)


@functools.cache
def _longest_feature() -> int:
    return max(map(len, _boundary_weights()))


def _shape_feature(name: str, text: str, start: int, end: int) -> str | None:
    """The feature `name` of the shape of `text[start:end]`, or None if it's longer
    than any feature of the model. Such a feature has no weight, and leaving it out
    keeps a long chunk from being copied at each of its boundaries."""
    if len(name) + 1 + end - start > _longest_feature():
        return None
    return f"{name}:{_meta_chars(text[start:end])}"


class _Chunk:
    """The text of a paragraph between two spaces, with what the possible sentence
    boundaries in it share. Working it out once, rather than at each boundary, keeps
    a chunk such as "!!!…" linear."""

    def __init__(self, paragraph: str, pointer: int):
        self.start = paragraph.rfind(" ", 0, pointer) + 1
        end = paragraph.find(" ", pointer)
        self.end = len(paragraph) if end == -1 else end
        word = paragraph[self.start : self.end]
        self.is_abbreviation = word in _segmenter_abbreviations()
        self.has_web_word = any(web in word for web in _WEB_WORDS)
        self.first_vowel_or_digit = next(
            (
                i
                for i, char in enumerate(word, self.start)
                if char in tr.vowels_lower_set or char.isdigit()
            ),
            self.end,
        )
        self.last_vowel = max(
            (
                i
                for i, char in enumerate(word, self.start)
                if char in tr.vowels_lower_set
            ),
            default=-1,
        )
        # Whether the word is all uppercase, or all digits, without the boundary: the
        # boundary character is neither, so it must be the only character that isn't.
        self.is_upper = len(word) > 1 and sum(not c.isupper() for c in word) == 1
        self.is_digits = len(word) > 1 and sum(not c.isdigit() for c in word) == 1
        following = self.end + 1
        self.next_word_first = (
            paragraph[following]
            if following < len(paragraph) and paragraph[following] != " "
            else None
        )


class _Boundary:
    """The context of a possible sentence boundary at `paragraph[pointer]`, in `chunk`,
    with the last dot before it at `previous_dot`, or -1 if there is none."""

    def __init__(self, paragraph: str, chunk: _Chunk, pointer: int, previous_dot: int):
        self.paragraph = paragraph
        self.chunk = chunk
        self.pointer = pointer
        self.previous_dot = previous_dot
        self.char = paragraph[pointer]
        self.previous = paragraph[pointer - 1] if pointer > 0 else "_"
        self.next = paragraph[pointer + 1] if pointer < len(paragraph) - 1 else "_"
        self.previous_two = paragraph[pointer - 2 : pointer] if pointer >= 2 else "__"
        self.next_two = (
            paragraph[pointer + 1 : pointer + 3]
            if pointer <= len(paragraph) - 3
            else "__"
        )

    def is_not_boundary(self) -> bool:
        if self.char != ".":
            return self.next in ("'", ")") or self.next in _BOUNDARY_CHARS
        chunk = self.chunk
        # Only dots get here, and the dots of a chunk split it, so these slices add up
        # to its length.
        since_dot = self.paragraph[
            max(chunk.start, self.previous_dot + 1) : self.pointer
        ]
        return (
            len(since_dot) == 1
            or (self.previous == "." and self.pointer - chunk.start == 2)
            or (self.previous.isdigit() and self.next.isdigit())
            or self.next == "'"
            or self.next in _BOUNDARY_CHARS
            or chunk.is_abbreviation
            or since_dot in _segmenter_abbreviations()
            or chunk.has_web_word
        )

    def features(self) -> list[str]:
        chunk = self.chunk
        features = [
            f"1:{str(self.previous.isupper()).lower()}",
            f"1b:{str(_is_space(self.next)).lower()}",
            f"1a:{self.previous}",
            f"1b:{self.next}",
            f"2p:{self.previous_two}",
            f"2n:{self.next_two}",
            f"7c:{str(self.paragraph[chunk.start].isupper()).lower()}",
        ]
        if shape := _shape_feature("9c", self.paragraph, chunk.start, chunk.end):
            features.append(shape)
        right = self.pointer + 1
        if right < chunk.end:
            features.append(f"7r:{str(self.paragraph[right].isupper()).lower()}")
            if shape := _shape_feature("9r", self.paragraph, right, chunk.end):
                features.append(shape)
            if chunk.last_vowel < right:
                features.append("rcc:true")
        if chunk.next_word_first is not None:
            features.append(f"7n:{str(chunk.next_word_first.isupper()).lower()}")
        if chunk.start < self.pointer <= chunk.first_vowel_or_digit:
            features.append("lcc:true")
        if chunk.is_upper:
            features.append("11u:true")
        if chunk.is_digits:
            features.append("11d:true")
        return features


def _sentence_spans(paragraph: str) -> list[tuple[int, int]]:
    weights = _boundary_weights()
    spans = []
    begin = 0
    chunk = None
    previous_dot = -1
    for j, char in enumerate(paragraph):
        if char not in _BOUNDARY_CHARS:
            continue
        if chunk is None or j >= chunk.end:
            chunk = _Chunk(paragraph, j)
        boundary = _Boundary(paragraph, chunk, j, previous_dot)
        if char == ".":
            previous_dot = j
        if boundary.is_not_boundary():
            continue
        if sum(weights.get(feature, 0.0) for feature in boundary.features()) > 0:
            if j + 1 > begin:
                spans.append((begin, j + 1))
            begin = j + 1
    if begin < len(paragraph):
        spans.append((begin, len(paragraph)))
    return spans


def sentences_of_paragraph(paragraph: str) -> list[str]:
    """
    The sentences of a paragraph, which shouldn't have line breaks.

    >>> sentences_of_paragraph("Prof. Dr. Ali geldi. Saat 10.30'da gitti!")
    ['Prof. Dr. Ali geldi.', "Saat 10.30'da gitti!"]

    Args:
        paragraph: The paragraph to split.

    Returns:
        The sentences, without the spaces around them.
    """
    sentences = []
    for start, end in _sentence_spans(paragraph):
        sentence = paragraph[start:end].strip(_JAVA_TRIMMED)
        if sentence:
            sentences.append(sentence)
    return sentences


# Java's `String.trim`-like stripping: every character up to the space.
_JAVA_TRIMMED = "".join(chr(code) for code in range(33))


def sentence_spans(text: str) -> list[tuple[int, int]]:
    """Where each sentence of `text` starts and ends, as `sentences` splits it.

    >>> text = "Ali geldi. Saat 10.30'da gitti!"
    >>> [text[start:end] for start, end in sentence_spans(text)]
    ['Ali geldi.', "Saat 10.30'da gitti!"]

    Args:
        text: The text to split.

    Returns:
        The start and end of each sentence in `text`, without the spaces around it.
    """
    spans = []
    for paragraph in _PARAGRAPHS.finditer(text):
        offset = paragraph.start()
        for start, end in _sentence_spans(paragraph.group()):
            sentence = paragraph.group()[start:end]
            stripped = sentence.strip(_JAVA_TRIMMED)
            if stripped:
                start += offset + len(sentence) - len(sentence.lstrip(_JAVA_TRIMMED))
                spans.append((start, start + len(stripped)))
    return spans


def sentences(text: str) -> list[str]:
    """The sentences of `text`, which ends a paragraph at each line break.

    In a paragraph, Zemberek's sentence boundary model decides whether a sentence
    ends at each ".", "!", "?" and "…". A dot after an abbreviation or in a time
    doesn't end a sentence.

    >>> sentences("Prof. Dr. Ali geldi. Saat 10.30'da gitti!")
    ['Prof. Dr. Ali geldi.', "Saat 10.30'da gitti!"]

    Args:
        text: The text to split.

    Returns:
        The sentences, without the spaces around them.
    """
    return [text[start:end] for start, end in sentence_spans(text)]
