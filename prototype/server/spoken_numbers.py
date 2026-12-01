"""Which numbers were said in a transcript, in digits or in words (English and Hindi)?

Used to check the AI's answers, so it only has to recognise numbers that were really said. A
number it can't recognise is flagged for review, never silently accepted.
"""
import re
import unicodedata
from decimal import Decimal

DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_EN = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
       "fifteen sixteen seventeen eighteen nineteen").split()
_EN_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
# Hindi has its own word for every number from 0 to 99, in order here.
_HI = """
शून्य एक दो तीन चार पांच छह सात आठ नौ
दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस
बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस
तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस
चालीस इकतालीस बयालीस तैंतालीस चौवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास
पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ
साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर
सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी
अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी
नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे
""".split()
_HI_OTHER = {"पाँच": 5, "छः": 6, "छ": 6, "छे": 6, "पन्द्रह": 15, "सतरह": 17, "अट्ठारह": 18,
             "इक्यानबे": 91, "बानबे": 92, "तिरानबे": 93, "चौरानबे": 94, "पचानबे": 95,
             "छियानबे": 96, "सत्तानबे": 97, "अट्ठानबे": 98, "निन्यानबे": 99}
# English numbers as the Hindi model writes them, with the spellings it may choose between.
_HI_ENGLISH = {
    0: "जीरो ज़ीरो ओ", 1: "वन", 2: "टू", 3: "थ्री", 4: "फोर फ़ोर", 5: "फाइव फ़ाइव", 6: "सिक्स",
    7: "सेवन", 8: "एट", 9: "नाइन", 10: "टेन", 11: "इलेवन एलेवन", 12: "ट्वेल्व ट्वेल्भ",
    13: "थर्टीन", 14: "फोर्टीन फ़ोर्टीन", 15: "फिफ्टीन फ़िफ़्टीन", 16: "सिक्सटीन सिक्स्टीन",
    17: "सेवनटीन सेवेंटीन", 18: "एटीन", 19: "नाइनटीन नाइंटीन"}
_HI_ENGLISH_TENS = {
    20: "ट्वेंटी ट्वेन्टी", 30: "थर्टी", 40: "फोर्टी फ़ोर्टी", 50: "फिफ्टी फ़िफ़्टी",
    60: "सिक्सटी सिक्स्टी", 70: "सेवनटी सेवेंटी सेवन्टी", 80: "एटी", 90: "नाइनटी नाइंटी"}


def _key(word: str) -> str:
    return unicodedata.normalize("NFD", word.casefold())      # one spelling for ज़ and ज + nukta


_WORDS = {_key(w): Decimal(n) for n, w in enumerate(_EN)}
_WORDS |= {_key(w): Decimal(20 + 10 * n) for n, w in enumerate(_EN_TENS)}
_WORDS |= {_key(w): Decimal(n) for n, w in enumerate(_HI)}
_WORDS |= {_key(w): Decimal(n) for w, n in _HI_OTHER.items()}
_WORDS |= {_key(w): Decimal(n) for n, words in (_HI_ENGLISH | _HI_ENGLISH_TENS).items()
           for w in words.split()}
_WORDS |= {_key("oh"): Decimal(0), _key("डेढ़"): Decimal("1.5"), _key("ढाई"): Decimal("2.5")}
_TENS = {_key(w) for w in [*_EN_TENS, *" ".join(_HI_ENGLISH_TENS.values()).split()]}
_MULTIPLIERS = {_key(w): n for n, words in {
    100: "hundred सौ हंड्रेड हन्ड्रेड", 1000: "thousand हजार हज़ार थाउजेंड थाउज़ेंड थाउजैंड", 100_000: "lakh lakhs लाख लैक लैख",
    10_000_000: "crore crores करोड़ क्रोर"}.items() for w in words.split()}
_REPEATS = {_key(w): n for w, n in {"double": 2, "triple": 3, "डबल": 2, "ट्रिपल": 3}.items()}
_AND = {_key(w) for w in ("and", "एंड", "ऐंड", "एन्ड")}
# Also how "to" and "for" are written, so "फोर हंड्रेड फोर ऑटो" is "four hundred for auto".
_TO_OR_FOR = {_key(w) for w in ("टू", "फोर", "फ़ोर")}
_CURRENCY = {_key(w) for w in "rupee rupees rs रुपये रुपए रुपया रूपये रूपए रुपीज रुपीज़ रूपीज रूपीज़".split()}
_HALF_MORE = _key("साढ़े")
_TOKEN = re.compile(r"\d+(?:\.\d+)?|[^\W\d_ऀ-ॿ]+|[ऀ-ॣ॰-ॿ]+")


def _runs(text: str) -> list[list[str]]:
    """Split a transcript into stretches of neighbouring number tokens."""
    text = text.translate(DEVANAGARI_DIGITS)
    text = re.sub(r"(?<![\d.])\d{1,3}(?:,\d{2,3})*,\d{3}\b", lambda m: m.group().replace(",", ""), text)
    runs, run = [], []
    tokens = [_key(t) for t in _TOKEN.findall(text)]
    for i, token in enumerate(tokens):
        is_number = (token[0].isdecimal() or token in _WORDS or token in _MULTIPLIERS
                     or token in _REPEATS or token == _HALF_MORE)
        # "two hundred and fifty"
        joins = token in _AND and run and run[-1] in _MULTIPLIERS and tokens[i + 1:i + 2]
        if is_number:
            run.append(token)
        elif not joins:
            runs.append(run)
            # Unless the currency follows, a last "फोर" may be the word "for": allow both readings.
            if len(run) > 1 and run[-1] in _TO_OR_FOR and token not in _CURRENCY:
                runs.append(run[:-1])
            run = []
    return [r for r in [*runs, run] if r]


def _terms(run: list[str]) -> list[str]:
    """A run of number tokens -> the numbers it says: "two hundred fifty" -> ["250"]."""
    terms: list[str] = []
    total, group, last_mult = Decimal(0), None, None     # number being built; lakh/thousand done
    previous = literal = None
    half = Decimal(0)
    repeat = 1

    def flush():
        nonlocal total, group, last_mult, previous, literal, repeat
        if group is not None or last_mult is not None:
            plain = last_mult is None and literal is not None
            text = literal if plain else format((total + (group or 0)).normalize(), "f")
            terms.extend([text] * repeat)
            repeat = 1
        total, group, last_mult, previous, literal = Decimal(0), None, None, None, None

    for token in run:
        if token in _REPEATS:
            flush()
            repeat = _REPEATS[token]
        elif token == _HALF_MORE:
            flush()
            half = Decimal("0.5")
        elif token in _MULTIPLIERS:
            size = _MULTIPLIERS[token]
            if previous == "hundred" and size == 100 or (
                    size > 100 and last_mult is not None and size >= last_mult):
                flush()
            amount = Decimal(1) if group is None else group
            if size == 100:
                group, previous = amount * 100, "hundred"
            else:
                total, group, last_mult, previous = total + amount * size, None, size, "big"
            literal = None
        else:
            value = Decimal(token) if token[0].isdecimal() else _WORDS[token]
            adds_to_hundred = previous == "hundred" and value < 100
            adds_to_ten = previous == "tens" and 1 <= value <= 9 and not token[0].isdecimal()
            if adds_to_hundred or adds_to_ten:
                group += value
                literal = None
            else:
                if group is not None or previous == "big" and value >= last_mult:
                    flush()
                group = value + half
                literal = token if token[0].isdecimal() and not half else None
            half = Decimal(0)
            previous = "tens" if token in _TENS else "number"
    flush()
    return terms


def _chunks(terms: list[str]) -> list[str]:
    """Digits said one at a time belong together: ["7", "1", "1", "400"] -> ["711", "400"]."""
    chunks, single = [], False
    for term in terms:
        if single and len(term) == 1:
            chunks[-1] += term
        else:
            chunks.append(term)
        single = len(term) == 1
    return chunks


def heard_amounts(text: str) -> set[Decimal]:
    """Amounts said in the text. Neighbouring numbers are never joined ("400 500")."""
    return {Decimal(n) for run in _runs(text) for n in _chunks(_terms(run))}


def unclear_amounts(text: str) -> set[Decimal]:
    """Amounts like the 100 in "rupees for 100", which may be a misheard "four hundred"."""
    found = set()
    for match in re.finditer(r"\b(?:for|to|too)\s+", text, re.IGNORECASE):
        rest = text[match.end():]
        first = _TOKEN.match(rest.translate(DEVANAGARI_DIGITS))
        runs = _runs(rest)
        if not (first and runs and _runs(first.group())):
            continue
        amount = Decimal(_terms(runs[0])[0]) if _terms(runs[0]) else Decimal(0)
        if amount >= 100 and str(amount).startswith("1"):
            found.add(amount)
    return found


def heard_digits(text: str) -> set[str]:
    """Digit strings said in the text, also joined with their neighbours, the way flat and
    phone numbers are said ("seven eleven" -> 711, "98765 43210" -> 9876543210)."""
    found = set()
    for run in _runs(text):
        chunks = [c.replace(".", "") for c in _chunks(_terms(run))]
        for start in range(len(chunks)):
            for end in range(start + 1, len(chunks) + 1):
                found.add("".join(chunks[start:end]))
    return found
