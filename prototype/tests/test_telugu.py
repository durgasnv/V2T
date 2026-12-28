"""Telugu number words -> digits, by rules (the local AI gets these wrong)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from telugu import words_to_digits  # noqa: E402


@pytest.mark.parametrize("said, expected", [
    ("సురేష్ ఫ్లాట్ ఐదు వందల మూడు కి వచ్చారు", "సురేష్ ఫ్లాట్ 503 కి వచ్చారు"),
    ("ఐదు వందల మూడుకి వచ్చారు", "503కి వచ్చారు"),          # suffix stuck to the number
    ("ఐదువందల మూడు", "503"),                                 # written as one word
    ("ఏడు వందల పదకొండు", "711"),
    ("వెయ్యి నూట పదహారు", "1116"),
    ("నూట యాభై రూపాయలు", "150 రూపాయలు"),
    ("వెయ్యి ఐదు వందలు", "1500"),
    ("పదిహేను వందలు", "1500"),
    ("రెండు లక్షల యాభై వేలు", "250000"),
    ("నూట యాభై వేలు", "150000"),
    ("వంద వేలు", "100000"),
    ("ఇరవై ఐదు", "25"),
    ("ఫ్లాట్ ఐదు.", "ఫ్లాట్ 5."),
])
def test_number_words(said, expected):
    assert words_to_digits(said) == expected


@pytest.mark.parametrize("said, expected", [
    ("ఏడు ఒకటి ఒకటి", "711"),
    ("ఐదు సున్నా మూడు", "503"),
    ("తొమ్మిది ఎనిమిది ఏడు ఆరు ఐదు నాలుగు మూడు రెండు ఒకటి సున్నా", "9876543210"),
    ("తొమ్మిది, ఎనిమిది, ఏడు", "987"),
    ("తొంభై ఎనిమిది డెబ్బై ఆరు యాభై నాలుగు ముప్పై రెండు పది", "9876543210"),
    ("పదకొండు సున్నా రెండు", "1102"),
    ("సెవెన్ డబుల్ వన్", "711"),                              # English digits, Telugu script
    ("నైన్ ఎయిట్ సెవెన్ సిక్స్ ఫైవ్ ఫోర్ త్రీ టూ వన్ జీరో", "9876543210"),
])
def test_digits_said_one_by_one(said, expected):
    assert words_to_digits(said) == expected


@pytest.mark.parametrize("said, expected", [
    ("2 వేల 500", "2500"),
    ("5 వందలు", "500"),
    ("౭౧౧", "711"),
    ("1,200 రూపాయలు", "1200 రూపాయలు"),
    ("2,50,000", "250000"),
])
def test_digits_and_mixtures(said, expected):
    assert words_to_digits(said) == expected


@pytest.mark.parametrize("said, expected", [
    ("పెట్రోల్ కి రెండొందల యాభై అయింది", "పెట్రోల్ కి 250 అయింది"),
    ("కూరగాయలకి మూడొందలు పోయాయి", "కూరగాయలకి 300 పోయాయి"),
    ("ఐదొందలు ఇచ్చాను", "500 ఇచ్చాను"),
    ("ఐదొందలకి", "500కి"),
    ("తొమ్మిదొందల తొంభై", "990"),
    ("కరెంట్ బిల్లు వెయ్యిన్నర కట్టాను", "కరెంట్ బిల్లు 1500 కట్టాను"),
    ("వందన్నర", "150"),
    ("లక్షన్నర", "150000"),
    ("రెండున్నర వేలు", "2500"),
    ("రెండున్నర వందలు ఇచ్చాను", "250 ఇచ్చాను"),
])
def test_everyday_spoken_forms(said, expected):
    assert words_to_digits(said) == expected


@pytest.mark.parametrize("said, expected", [
    ("వంద రెండు వందలు", "100, 200"),
    ("రెండు మూడు వందలు", "2, 300"),
])
def test_separate_numbers_are_not_glued(said, expected):
    assert words_to_digits(said) == expected


@pytest.mark.parametrize("said", [
    "రెండున్నర గంటలు",                  # two and a half hours: not an amount
    "ఐదు వందల ఇరవయ్యైదు",                # 525 in a joined spelling: don't offer 500
    "ఫ్లాట్ ఎన్ని వందల రెండు",           # 802 misheard (real audio): don't offer 102
    "వందల మంది వచ్చారు",                 # "hundreds of people"
    "ఒక పార్సెల్ వచ్చింది",                # "a parcel"
    "వందన, లక్ష్మి వచ్చారు",              # names that start like numbers
    "ఫోన్ 98765 43210",
    "ఫ్లాట్ B-204",
    "",
])
def test_left_alone(said):
    assert words_to_digits(said) == said


@pytest.mark.parametrize("said, expected", [
    ("ఫ్లాట్ సెవెన్ ఇలెవెన్", "ఫ్లాట్ 711"),          # "seven eleven", said in pairs
    ("టూ హండ్రెడ్ ఫిఫ్టీ రూపాయలు", "250 రూపాయలు"),
    ("టూ ఫిఫ్టీ", "250"),
    ("ఫిఫ్టీన్ హండ్రెడ్", "1500"),
    ("టూ థౌజండ్ అయింది", "2000 అయింది"),
    ("ట్వెంటీ ఫైవ్", "25"),
    ("రెండు వేల ఫైవ్ హండ్రెడ్", "2500"),           # Telugu and English in one number
    ("నైంటీ నైన్", "99"),
    ("two fifty రూపాయలు", "250 రూపాయలు"),          # English letters inside a Telugu transcript
    ("Two Thousand Five Hundred", "2500"),
])
def test_english_numbers_inside_telugu(said, expected):
    assert words_to_digits(said) == expected
