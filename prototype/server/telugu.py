"""Telugu number words -> digits ("ఐదు వందల మూడు" -> "503"), by rules.

The small local LLM turns number words into wrong numbers (503 became 402), so they are converted
before it sees the transcript. Anything only half understood is left in words: the number check
in records.py then flags whatever number the LLM makes of it.
Everyday spoken forms are rewritten first: "రెండొందలు" (200), "వెయ్యిన్నర" (1500),
"రెండున్నర వేలు" (2500). The local LLM read "రెండొందల యాభై" (250) as 50.
"""
import re

from numwords import convert, english_letters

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
# Bigger English numbers too, in the spellings Whisper uses ("టూ హండ్రెడ్ ఫిఫ్టీ", "సెవెన్ ఇలెవెన్").
# Kept apart from TEENS/TENS so their shortened forms don't mark Telugu words as unclear.
ENGLISH_TEENS = {w: v for v, words in enumerate((
    "టెన్", "ఇలెవెన్ ఎలెవెన్ ఇలవెన్", "ట్వెల్వ్", "థర్టీన్", "ఫోర్టీన్", "ఫిఫ్టీన్", "సిక్స్టీన్",
    "సెవెంటీన్ సెవెన్టీన్", "ఎయిటీన్ ఏటీన్", "నైంటీన్ నైన్టీన్"), start=10) for w in words.split()}
ENGLISH_TENS = {w: v for v, words in zip(range(20, 100, 10), (
    "ట్వెంటీ ట్వెంటి", "థర్టీ", "ఫోర్టీ ఫార్టీ", "ఫిఫ్టీ", "సిక్స్టీ", "సెవెంటీ సెవెన్టీ",
    "ఎయిటీ ఏటీ", "నైంటీ నైన్టీ")) for w in words.split()}
SCALES = {"వంద": 100, "నూరు": 100, "వెయ్యి": 1000, "వేయి": 1000, "లక్ష": 100000,
          "హండ్రెడ్": 100, "హండ్రడ్": 100, "హన్డ్రెడ్": 100,
          "థౌజండ్": 1000, "థౌజెండ్": 1000, "తౌజండ్": 1000, "థౌసండ్": 1000}
# "hundreds", "thousands": only a number when a count comes before them.
PLURAL_SCALES = {"వందల": 100, "వందలు": 100, "వేల": 1000, "వేలు": 1000,
                 "లక్షల": 100000, "లక్షలు": 100000}
REPEATS = {"డబుల్": 2, "ట్రిపుల్": 3}
KINDS = {word: (kind, value)
         for kind, words in (("unit", UNITS), ("teen", TEENS), ("ten", TENS), ("scale", SCALES),
                             ("teen", ENGLISH_TEENS), ("ten", ENGLISH_TENS),
                             ("scales", PLURAL_SCALES), ("repeat", REPEATS), ("one-scale", {"నూట": 100}))
         for word, value in words.items()}
SUFFIXES = ("లోకి", "లోని", "కి", "కు", "లో", "ని", "ను", "తో")

_WORD = "|".join(sorted(KINDS, key=len, reverse=True))
# A whole written word made only of number words, with at most one case ending.
_NUMBER = re.compile(rf"((?:{_WORD})+)‌?({'|'.join(SUFFIXES)})?")
# Starts like a number but isn't one we can read ("ఇరవయ్యైదు", "రెండున్నర" on its own).
_STEMS = re.compile("|".join(sorted({w for w in KINDS} | {w[:-1] for w in (*TEENS, *TENS)},
                                    key=len, reverse=True)))

# "రెండొందలు" = "రెండు వందలు": the unit loses its last vowel sign and joins "ఒందలు".
_HUNDREDS_SAID_SHORT = {unit[:-1]: unit for unit in (
    "రెండు", "మూడు", "నాలుగు", "ఐదు", "అయిదు", "ఆరు", "ఏడు", "ఎనిమిది", "ఎనమిది", "తొమ్మిది")}
_SHORT_HUNDREDS = re.compile(rf"(?<!\S)({'|'.join(_HUNDREDS_SAID_SHORT)})ొందల")
_ENDING = rf"‌?({'|'.join(SUFFIXES)})?(?!\S)"
# "and a half": "వెయ్యిన్నర" 1500, and "రెండున్నర వేలు" 2500 (a count and a half, then a scale).
_SCALE_AND_HALF = re.compile(rf"(?<!\S)(వెయ్యి|వేయి|వంద|లక్ష)న్నర{_ENDING}")
_HALF_UNITS = {**{w: v for w, v in UNITS.items() if 0 < v and not w.isascii()}, "పది": 10}
_COUNT_AND_HALF = re.compile(
    rf"(?<!\S)({'|'.join(sorted(_HALF_UNITS, key=len, reverse=True))})న్నర\s+"
    rf"({'|'.join(sorted(PLURAL_SCALES, key=len, reverse=True))}){_ENDING}")


def _everyday_forms(text: str) -> str:
    text = _SHORT_HUNDREDS.sub(lambda m: _HUNDREDS_SAID_SHORT[m[1]] + " వందల", text)
    text = _SCALE_AND_HALF.sub(
        lambda m: str(int(1.5 * SCALES[m[1]])) + (m[2] or ""), text)
    return _COUNT_AND_HALF.sub(
        lambda m: str(int((_HALF_UNITS[m[1]] + 0.5) * PLURAL_SCALES[m[2]])) + (m[3] or ""), text)


def _tokens(word: str):
    """One written word -> (number tokens, case ending), or None if it isn't a number."""
    if re.fullmatch(r"[0-9]+", word):
        return [("digits", word)], ""
    match = _NUMBER.fullmatch(word)
    if not match:
        return english_letters(word)
    return [KINDS[w] for w in re.findall(_WORD, match[1])], match[2] or ""


def words_to_digits(text: str) -> str:
    """Write the numbers in a Telugu transcript as digits; everything else stays as it is."""
    text = _everyday_forms(text.translate(TELUGU_DIGITS))
    return convert(text, _tokens, lambda word: bool(_STEMS.match(word)))
