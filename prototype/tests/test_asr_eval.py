"""Scoring used by tools/asr_eval.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from asr_eval import numbers_right, read_sentences, wer, words  # noqa: E402


def test_words_ignore_case_punctuation_and_number_spacing():
    assert words("Flat B-204, number 98765 43210!") == ["flat", "b204", "number", "9876543210"]
    assert words("I'm here") == ["im", "here"]


def test_wer():
    assert wer("paid 450 rupees", "Paid 450 rupees.") == 0
    assert wer("meet Meera in flat 201", "meet the viewer in flag 201") == 3 / 5
    assert wer("a b", "") == 1


def test_numbers_right():
    assert numbers_right("flat 711, phone 9876543210", "flat 711 phone 987654321") == (1, 2)
    assert numbers_right("फ्लैट ७११", "फ्लैट 711") == (1, 1)


def test_sentences_file_parses():
    items = read_sentences(Path(__file__).resolve().parents[1] / "tools" / "eval_sentences_en.txt")
    assert len(items) == 12
    assert {t for t, _ in items} == {"gate_entry", "expense"}


def test_telugu_number_words_count_as_the_number():
    assert numbers_right("ఫ్లాట్ 503", "ఫ్లాట్ ఐదు వందల మూడు") == (1, 1)
    assert wer("ఫ్లాట్ 503 కి", "ఫ్లాట్ ఐదు వందల మూడు కి") == 0


def test_telugu_sentences_file_parses():
    items = read_sentences(Path(__file__).resolve().parents[1] / "tools" / "eval_sentences_te.txt")
    assert len(items) == 10
    assert {t for t, _ in items} == {"gate_entry", "expense"}
