"""Hindi number words -> digits, by rules, including the everyday ones the local AI got wrong
(डेढ़ सौ became 100, ढाई सौ became 1300)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from hindi import words_to_digits  # noqa: E402


@pytest.mark.parametrize("said, expected", [
    ("रमेश फ्लैट सात सौ ग्यारह के लिए आए हैं", "रमेश फ्लैट 711 के लिए आए हैं"),
    ("पचास रुपये दिए", "50 रुपये दिए"),
    ("बत्तीस", "32"),
    ("निन्यानवे", "99"),
    ("एक सौ", "100"),
    ("दो हज़ार का रिचार्ज", "2000 का रिचार्ज"),
    ("दो हजार पांच सौ", "2500"),
    ("दो हज़ार पाँच सौ", "2500"),
    ("दो लाख", "200000"),
    ("बारह सौ", "1200"),
])
def test_number_words(said, expected):
    assert words_to_digits(said) == expected


@pytest.mark.parametrize("said, expected", [
    ("डेढ़ सौ रुपये दिए", "150 रुपये दिए"),
    ("डेढ सौ", "150"),                     # written without the dot
    ("ढाई सौ का पेट्रोल", "250 का पेट्रोल"),
    ("साढ़े तीन सौ रुपये", "350 रुपये"),
    ("सवा सौ रुपये", "125 रुपये"),
    ("सवा दो सौ", "225"),
    ("पौने दो सौ", "175"),
    ("डेढ़ हज़ार बिजली का बिल", "1500 बिजली का बिल"),
    ("साढ़े चार हज़ार", "4500"),
    ("ढाई लाख", "250000"),
    ("सवा लाख", "125000"),
])
def test_everyday_fractions(said, expected):
    assert words_to_digits(said) == expected


@pytest.mark.parametrize("said, expected", [
    ("नौ आठ सात छह पांच चार तीन दो एक शून्य", "9876543210"),
    ("डबल नाइन आठ सात छह पांच चार तीन दो एक", "9987654321"),
    ("नाइन एट सेवन सिक्स फाइव फोर थ्री टू वन ज़ीरो", "9876543210"),
    ("सात ट्रिपल एक", "7111"),
])
def test_digits_said_one_by_one(said, expected):
    assert words_to_digits(said) == expected


@pytest.mark.parametrize("said", [
    "पैसे दो",                      # "give the money", not 2
    "एक आदमी आया",                  # "a man came"
    "ढाई बजे आएगा",                 # half past two: a time, not an amount
    "साढ़े तीन बजे",
    "फोन 98765 43210",
    "फ्लैट B-204",
    "",
])
def test_left_alone(said):
    assert words_to_digits(said) == said


@pytest.mark.parametrize("said, expected", [
    ("फ्लैट नंबर सेवन इलेवन", "फ्लैट नंबर 711"),          # "seven eleven", said in pairs
    ("टू हंड्रेड फिफ्टी रुपये दिए", "250 रुपये दिए"),
    ("टू फिफ्टी रुपये", "250 रुपये"),
    ("फिफ्टीन हंड्रेड का बिल", "1500 का बिल"),
    ("फ़िफ़्टीन हन्ड्रेड", "1500"),
    ("टू थाउज़ेंड का रिचार्ज", "2000 का रिचार्ज"),
    ("टू थाउजेंड", "2000"),
    ("ट्वेंटी फाइव रुपये", "25 रुपये"),
    ("दो हज़ार फाइव हंड्रेड", "2500"),             # Hindi and English in one number
    ("नाइनटी नाइन", "99"),
    ("two fifty रुपये", "250 रुपये"),              # English letters inside a Hindi transcript
    ("flat seven eleven", "flat 711"),
    ("Two Thousand Five Hundred", "2500"),
])
def test_english_numbers_inside_hindi(said, expected):
    assert words_to_digits(said) == expected
