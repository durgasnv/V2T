"""Number words -> digits by rules, shared by the Telugu and Hindi readers.

Each language gives a way to read ONE written word into number tokens; this module reads runs
of those tokens as numbers, the same way for both languages: "two thousand five hundred three"
is a count before each falling scale. Tokens are (kind, value) pairs:
  unit 0-9, teen 10-19 (and other whole words under 100), ten 20, 30..., scale 100/1000/...,
  scales (a plural scale that needs a count before it), repeat (double/triple),
  one-scale (a word that always means one hundred), digits (already written as digits).
Anything only half understood is left in words: the number check in records.py then flags
whatever number the LLM makes of it.
"""
import re
from typing import Callable

SCALE_KINDS = ("scale", "scales")
TOKEN = re.compile(r"[^\s,.;:!?।]+")

Parsed = tuple[list[tuple], str] | None          # (number tokens, case ending stuck to the word)


# English number words in English letters: Hindi and Telugu speakers often say numbers in English,
# and a transcript can carry them that way ("two fifty", "flat seven eleven").
_ENGLISH_UNITS = "zero one two three four five six seven eight nine".split()
_ENGLISH_TEENS = "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen"
_ENGLISH_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
ENGLISH_LETTERS = {
    **{w: ("unit", v) for v, w in enumerate(_ENGLISH_UNITS)},
    **{w: ("teen", v) for v, w in enumerate(_ENGLISH_TEENS.split(), start=10)},
    **{w: ("ten", v) for v, w in zip(range(20, 100, 10), _ENGLISH_TENS)},
    "hundred": ("scale", 100), "thousand": ("scale", 1000),
    "lakh": ("scale", 100000), "lac": ("scale", 100000), "crore": ("scale", 10**7),
    "double": ("repeat", 2), "triple": ("repeat", 3),
}


def english_letters(word: str) -> Parsed:
    kind = ENGLISH_LETTERS.get(word.lower())
    return ([kind], "") if kind else None


class Unclear(ValueError):
    """Number words that don't add up to a number."""


def _below_hundred(tokens: list[tuple], i: int) -> tuple[int | None, int]:
    """Number under 100 (or a written number of any size) at i -> (value, next position)."""
    if i == len(tokens):
        return None, i
    kind, value = tokens[i]
    if kind == "digits":
        return int(value), i + 1
    if kind == "ten" and i + 1 < len(tokens) and tokens[i + 1][0] == "unit" and tokens[i + 1][1]:
        return value + tokens[i + 1][1], i + 2
    return (value, i + 1) if kind in ("unit", "teen", "ten") else (None, i)


def _one_number(tokens: list[tuple], i: int) -> tuple[str, int]:
    """The number starting at i, read by falling scale: 2 thousand, 5 hundred, 3."""
    start, total, ceiling = i, 0, float("inf")
    while i < len(tokens):
        kind, value = tokens[i]
        if kind == "repeat":
            if i == start and i + 1 < len(tokens) and tokens[i + 1][0] == "unit":
                return str(tokens[i + 1][1]) * value, i + 2
            break
        count, after = _below_hundred(tokens, i)
        scale = tokens[after] if after < len(tokens) else (None, 0)
        if scale[0] in SCALE_KINDS and scale[1] < ceiling and count != 0:
            if count is None and scale[0] == "scales":
                raise Unclear
            total += (1 if count is None else count) * scale[1]
            ceiling, i = scale[1], after + 1
        elif kind == "one-scale" and value < ceiling:            # "నూట" is always one hundred
            total += value
            ceiling, i = value, i + 1
        elif count is not None and i == start:
            return (value if kind == "digits" else str(count)), after
        elif count and count < ceiling and not (scale[0] in SCALE_KINDS and scale[1] <= total):
            total += count
            i = after
            break
        else:
            break
    if i < len(tokens) and tokens[i][0] in SCALE_KINDS and tokens[i][1] > total > 0:
        total, i = total * tokens[i][1], i + 1                   # "నూట యాభై వేలు"
    return str(total), max(i, start + 1)


def _read(tokens: list[tuple]) -> str | None:
    """A run of number tokens -> digits. Short groups are digits said one after another."""
    if all(kind == "digits" for kind, _v in tokens):
        return None                                              # already written as digits
    groups, i = [], 0                                            # may raise Unclear
    while i < len(tokens):
        if tokens[i][0] == "repeat" and not (i + 1 < len(tokens) and tokens[i + 1][0] == "unit"):
            raise Unclear
        text, i = _one_number(tokens, i)
        groups.append(text)
    if all(len(g) <= 3 and (len(g) < 3 or len(set(g)) == 1) for g in groups) \
            and not {"scale", "scales", "one-scale"} & {kind for kind, _v in tokens}:
        return "".join(groups)
    return ", ".join(groups)


def convert(text: str, parse_word: Callable[[str], Parsed], unclear_word: Callable[[str], bool],
            never_alone: frozenset[str] = frozenset()) -> str:
    """Write the numbers in `text` as digits; everything else stays as it is.

    parse_word: one written word -> its number tokens, or None if it is not a number word.
    unclear_word: True for a word that starts like a number we can't read; numbers next to one
        are left in words, so only part of a number is never offered.
    never_alone: words that are a number only next to other number words (Hindi "दो" is also
        "give", "एक" is also "a").
    """
    text = re.sub(r"(?<=\d),(?=(?:\d{2},)*\d{3}\b)", "", text)   # 1,200 and 2,50,000
    words = list(TOKEN.finditer(text))
    out, position, i = [], 0, 0
    while i < len(words):
        tokens, j, suffix = [], i, ""
        while j < len(words) and not suffix:
            if j > i and text[words[j - 1].end():words[j].start()].strip() not in ("", ","):
                break                                            # a full stop ends the number
            parsed = parse_word(words[j].group())
            if parsed is None:
                break
            tokens += parsed[0]
            suffix = parsed[1]
            j += 1
        if not tokens:
            i += 1
            continue
        unclear = any(0 <= k < len(words) and parse_word(words[k].group()) is None
                      and unclear_word(words[k].group()) for k in (i - 1, j))
        alone = j == i + 1 and words[i].group().lower() in never_alone
        try:
            digits = None if unclear or alone else _read(tokens)
        except Unclear:
            digits = None
        if digits is not None:
            out += [text[position:words[i].start()], digits, suffix]
            position = words[j - 1].end()
        i = j
    return "".join(out) + text[position:]
