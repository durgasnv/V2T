"""Telugu number words -> digits ("ఐదు వందల మూడు" -> "503"), by rules.

The small local LLM turns number words into wrong numbers (503 became 402), so they are converted
before it sees the transcript. Anything only half understood is left in words: the number check
in records.py then flags whatever number the LLM makes of it.
"""
import re

TELUGU_DIGITS = str.maketrans("౦౧౨౩౪౫౬౭౮౯", "0123456789")

UNITS = {
    "సున్నా": 0, "సున్న": 0, "ఒకటి": 1, "ఒకట": 1, "రెండు": 2, "మూడు": 3, "నాలుగు": 4,
    "ఐదు": 5, "అయిదు": 5, "ఆరు": 6, "ఏడు": 7, "ఎనిమిది": 8, "ఎనమిది": 8, "తొమ్మిది": 9,
    # English digits, as they come out in Telugu script
    "జీరో": 0, "వన్": 1, "టూ": 2, "త్రీ": 3, "ఫోర్": 4, "ఫైవ్": 5, "సిక్స్": 6, "సెవెన్": 7,
    "ఎయిట్": 8, "ఎయిట": 8, "నైన్": 9,
}
TEENS = {
    "పది": 10, "పదకొండు": 11, "పన్నెండు": 12, "పదమూడు": 13, "పద్నాలుగు": 14, "పధ్నాలుగు": 14,
    "పదిహేను": 15, "పదహైదు": 15, "పదహారు": 16, "పదిహేడు": 17, "పద్దెనిమిది": 18,
    "పందొమ్మిది": 19, "పంతొమ్మిది": 19, "పాతిక": 25,
}
TENS = {
    "ఇరవై": 20, "ముప్పై": 30, "ముప్ఫై": 30, "నలభై": 40, "నలబై": 40, "యాభై": 50, "యాబై": 50,
    "ఏభై": 50, "అరవై": 60, "డెబ్బై": 70, "డెబ్భై": 70, "ఎనభై": 80, "ఎనబై": 80, "తొంభై": 90,
    "తొంబై": 90,
}
SCALES = {"వంద": 100, "నూరు": 100, "వెయ్యి": 1000, "వేయి": 1000, "లక్ష": 100000}
# "hundreds", "thousands": only a number when a count comes before them.
PLURAL_SCALES = {"వందల": 100, "వందలు": 100, "వేల": 1000, "వేలు": 1000,
                 "లక్షల": 100000, "లక్షలు": 100000}
SCALE_KINDS = ("scale", "scales")
REPEATS = {"డబుల్": 2, "ట్రిపుల్": 3}
KINDS = {word: (kind, value)
         for kind, words in (("unit", UNITS), ("teen", TEENS), ("ten", TENS), ("scale", SCALES),
                             ("scales", PLURAL_SCALES), ("repeat", REPEATS), ("one-scale", {"నూట": 100}))
         for word, value in words.items()}
SUFFIXES = ("లోకి", "లోని", "కి", "కు", "లో", "ని", "ను", "తో")

_WORD = "|".join(sorted(KINDS, key=len, reverse=True))
# A whole written word made only of number words, with at most one case ending.
_NUMBER = re.compile(rf"((?:{_WORD})+)‌?({'|'.join(SUFFIXES)})?")
# Starts like a number but isn't one we can read ("రెండున్నర", "ఇరవయ్యైదు").
_STEMS = re.compile("|".join(sorted({w for w in KINDS} | {w[:-1] for w in (*TEENS, *TENS)},
                                    key=len, reverse=True)))
_TOKEN = re.compile(r"[^\s,.;:!?।]+")


class Unclear(ValueError):
    """Number words that don't add up to a number."""


def _tokens(word: str) -> tuple[list[tuple], str] | None:
    """One written word -> (number tokens, case ending), or None if it isn't a number."""
    if re.fullmatch(r"[0-9]+", word):
        return [("digits", word)], ""
    match = _NUMBER.fullmatch(word)
    if not match:
        return None
    return [KINDS[w] for w in re.findall(_WORD, match[1])], match[2] or ""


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


def words_to_digits(text: str) -> str:
    """Write the numbers in a Telugu transcript as digits; everything else stays as it is."""
    text = text.translate(TELUGU_DIGITS)
    text = re.sub(r"(?<=\d),(?=(?:\d{2},)*\d{3}\b)", "", text)   # 1,200 and 2,50,000
    words = list(_TOKEN.finditer(text))
    out, position, i = [], 0, 0
    while i < len(words):
        tokens, j, suffix = [], i, ""
        while j < len(words) and not suffix:
            if j > i and text[words[j - 1].end():words[j].start()].strip() not in ("", ","):
                break                                            # a full stop ends the number
            parsed = _tokens(words[j].group())
            if parsed is None:
                break
            tokens += parsed[0]
            suffix = parsed[1]
            j += 1
        if not tokens:
            i += 1
            continue
        unclear = any(0 <= k < len(words) and _tokens(words[k].group()) is None
                      and _STEMS.match(words[k].group()) for k in (i - 1, j))
        try:
            digits = None if unclear else _read(tokens)
        except Unclear:
            digits = None
        if digits is not None:
            out += [text[position:words[i].start()], digits, suffix]
            position = words[j - 1].end()
        i = j
    return "".join(out) + text[position:]
