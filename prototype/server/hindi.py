"""Hindi number words -> digits ("सात सौ ग्यारह" -> "711"), by rules, like telugu.py.

The local LLM got everyday amounts wrong: डेढ़ सौ (150) became 100, ढाई सौ (250) became 1300,
साढ़े तीन सौ (350) became 300. So numbers are written as digits before it sees the transcript.
Hindi has its own word for every number up to 99, so they are all listed.
"""
import re
import unicodedata

from numwords import convert, english_letters

DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def plain(word: str) -> str:
    """One spelling for each word: no nukta dot (ज़ = ज, ड़ = ड), chandrabindu as anusvara."""
    word = unicodedata.normalize("NFD", word).replace("़", "").replace("ँ", "ं")
    return unicodedata.normalize("NFC", word)


_UNDER_HUNDRED = """
शून्य ज़ीरो|एक|दो|तीन|चार|पांच पाँच|छह छः छे छै|सात|आठ|नौ|दस|ग्यारह|बारह|तेरह|चौदह|पंद्रह पन्द्रह
|सोलह|सत्रह|अठारह|उन्नीस|बीस|इक्कीस|बाईस|तेईस|चौबीस|पच्चीस|छब्बीस|सत्ताईस|अट्ठाईस अठाईस|उनतीस
|तीस|इकतीस इकत्तीस|बत्तीस|तैंतीस|चौंतीस|पैंतीस|छत्तीस|सैंतीस|अड़तीस|उनतालीस|चालीस|इकतालीस
|बयालीस|तैंतालीस|चवालीस चौवालीस|पैंतालीस|छियालीस|सैंतालीस|अड़तालीस|उनचास|पचास|इक्यावन
|बावन|तिरेपन तिरपन|चौवन|पचपन|छप्पन|सत्तावन|अट्ठावन|उनसठ|साठ|इकसठ|बासठ|तिरसठ|चौंसठ|पैंसठ
|छियासठ|सड़सठ सरसठ|अड़सठ|उनहत्तर|सत्तर|इकहत्तर|बहत्तर|तिहत्तर|चौहत्तर|पचहत्तर|छिहत्तर
|सतहत्तर|अठहत्तर|उन्यासी उनासी|अस्सी|इक्यासी|बयासी|तिरासी|चौरासी|पचासी|छियासी|सत्तासी
|अट्ठासी|नवासी|नब्बे|इक्यानवे|बानवे|तिरानवे|चौरानवे|पचानवे|छियानवे|सत्तानवे|अट्ठानवे|निन्यानवे
"""
NUMBERS = {plain(word): value
           for value, spellings in enumerate(_UNDER_HUNDRED.replace("\n", "").split("|"))
           for word in spellings.split()}
assert len(set(NUMBERS.values())) == 100
# English digits as they come out in Devanagari ("नाइन एट सेवन").
ENGLISH = {plain(w): v for w, v in {
    "वन": 1, "टू": 2, "थ्री": 3, "फोर": 4, "फ़ोर": 4, "फाइव": 5, "फ़ाइव": 5, "सिक्स": 6,
    "सेवन": 7, "एट": 8, "एइट": 8, "नाइन": 9}.items()}
# Bigger English numbers too, in the spellings Whisper uses ("टू हंड्रेड फिफ्टी", "सेवन इलेवन").
ENGLISH_TEENS = {plain(w): v for v, words in enumerate((
    "टेन", "इलेवन इलेवेन एलेवन", "ट्वेल्व ट्वेल्व्ह ट्वेल्भ", "थर्टीन", "फोर्टीन फ़ोर्टीन",
    "फिफ्टीन फ़िफ़्टीन", "सिक्सटीन", "सेवनटीन सेवेनटीन सेवेंटीन", "एटीन एइटीन",
    "नाइनटीन नाइंटीन"), start=10) for w in words.split()}
ENGLISH_TENS = {plain(w): v for v, words in zip(range(20, 100, 10), (
    "ट्वेंटी ट्वेन्टी", "थर्टी", "फोर्टी फ़ोर्टी", "फिफ्टी फ़िफ़्टी", "सिक्सटी",
    "सेवेंटी सेवनटी सेवन्टी", "एटी एइटी", "नाइंटी नाइनटी नाइन्टी")) for w in words.split()}
SCALES = {plain(w): v for w, v in {
    "सौ": 100, "सो": 100, "हज़ार": 1000, "हजार": 1000, "लाख": 100000, "करोड़": 10**7,
    "हंड्रेड": 100, "हन्ड्रेड": 100, "हंड्रड": 100, "थाउज़ेंड": 1000, "थाउज़ंड": 1000,
    "थाउसेंड": 1000, "थाउज़न्ड": 1000, "थाउज़न": 1000}.items()}
REPEATS = {plain(w): v for w, v in {"डबल": 2, "ट्रिपल": 3}.items()}
KINDS = {**{w: ("unit" if v < 10 else "ten" if v % 10 == 0 and v >= 20 else "teen", v)
            for w, v in NUMBERS.items()},
         **{w: ("unit", v) for w, v in ENGLISH.items()},
         **{w: ("teen", v) for w, v in ENGLISH_TEENS.items()},
         **{w: ("ten", v) for w, v in ENGLISH_TENS.items()},
         **{w: ("scale", v) for w, v in SCALES.items()},
         **{w: ("repeat", v) for w, v in REPEATS.items()}}
# "एक" is also "a", "दो" is also "give", "सो" is also "sleep": numbers only next to other numbers.
NEVER_ALONE = frozenset({"एक", "दो", "सो", "one"})

# Everyday fractions, said before a scale: डेढ़ सौ 150, ढाई हज़ार 2500, साढ़े तीन सौ 350,
# सवा सौ 125, सवा दो सौ 225, पौने दो सौ 175. Without a scale they are times ("ढाई बजे"): left alone.
WHOLE = {plain("डेढ़"): 1.5, plain("ढाई"): 2.5}
PLUS = {plain("साढ़े"): 0.5, plain("सवा"): 0.25, plain("पौने"): -0.25}


def _fraction(words: list[str]) -> tuple[int, int] | None:
    """A fraction amount at the start of `words` -> (value, words used), or None."""
    first = plain(words[0])
    if first in WHOLE and len(words) > 1 and plain(words[1]) in SCALES:
        return int(WHOLE[first] * SCALES[plain(words[1])]), 2
    if first not in PLUS:
        return None
    count = NUMBERS.get(plain(words[1])) if len(words) > 1 else None
    scale_at = 2 if count else 1
    if scale_at >= len(words) or plain(words[scale_at]) not in SCALES:
        return None
    count = count or 1
    if first == plain("पौने") and scale_at == 1 or first == plain("साढ़े") and count < 3:
        return None              # "पौने सौ", "साढ़े एक सौ" are not said: don't guess
    return int((count + PLUS[first]) * SCALES[plain(words[scale_at])]), scale_at + 1


def _fractions_as_digits(text: str) -> str:
    parts = re.split(r"(\s+)", text)            # words at even positions, spaces at odd ones
    out, i = [], 0
    while i < len(parts):
        found = _fraction(parts[i::2]) if parts[i].strip() else None
        if found:
            value, used = found
            out.append(str(value))
            i += 2 * used - 1                     # skip the words used and the spaces between
        else:
            out.append(parts[i])
            i += 1
    return "".join(out)


def _tokens(word: str):
    if re.fullmatch(r"[0-9]+", word):
        return [("digits", word)], ""
    kind = KINDS.get(plain(word))
    return ([kind], "") if kind else english_letters(word)


def _unclear(word: str) -> bool:
    return plain(word) in WHOLE or plain(word) in PLUS


def words_to_digits(text: str) -> str:
    """Write the numbers in a Hindi transcript as digits; everything else stays as it is."""
    text = text.translate(DEVANAGARI_DIGITS)
    return convert(_fractions_as_digits(text), _tokens, _unclear, NEVER_ALONE)
