"""Record types: schema loading, extraction prompt, validation, extraction with a fake LLM."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from records import (build_extraction_messages, extract_record, load_schemas,  # noqa: E402
                     ollama_format, transcription_hint, validate)

SCHEMAS = load_schemas()
GATE = SCHEMAS["gate_entry"]
EXPENSE = SCHEMAS["expense"]
TS = "2026-11-28T09:42:15+05:30"


class FakeChat:
    def __init__(self, content):
        self.content = content
        self.calls = []

    async def __call__(self, messages, fmt=None, num_predict=256):
        self.calls.append({"messages": messages, "fmt": fmt})
        if isinstance(self.content, Exception):
            raise self.content
        return self.content, "fake-llm"


def test_shipped_schemas_load(tmp_path):
    assert set(SCHEMAS) == {"gate_entry", "expense"}
    bad = json.loads((Path(__file__).resolve().parents[1] / "schemas" / "expense.json").read_text())
    bad["fields"][0]["type"] = "date"
    (tmp_path / "expense.json").write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="expense.json"):
        load_schemas(tmp_path)


def test_ollama_format_excludes_capture_time():
    fmt = ollama_format(GATE)
    assert set(fmt["properties"]) == {"visitor_name", "meeting", "flat", "purpose", "phone"}
    assert fmt["properties"]["flat"]["type"] == ["string", "null"]
    assert set(fmt["required"]) == {"visitor_name", "meeting", "flat", "purpose", "phone"}


def test_extraction_prompt_has_descriptions_and_language_example():
    messages = build_extraction_messages("सुरेश फ्लैट 204 के लिए आए हैं", GATE, "hi")
    everything = "\n".join(m["content"] for m in messages)
    name_desc = next(f["description"] for f in GATE["fields"] if f["name"] == "visitor_name")
    assert name_desc in messages[0]["content"]
    assert "रमेश" in everything
    assert "सुरेश फ्लैट 204 के लिए आए हैं" in messages[-1]["content"]


def test_validate_missing_required_and_capture_time():
    raw = {"visitor_name": "Ramesh", "flat": None, "purpose": None, "phone": None, "extra": 1}
    fields, problems = validate(raw, GATE, "Ramesh has come", TS)
    assert fields["time_in"] == TS
    assert "extra" not in fields
    assert problems == ["flat: not said"]


@pytest.mark.parametrize("said, expected", [("₹400", 400), ("४००", 400), ("1,200", 1200),
                                            ("Rs 50", 50), (400, 400), ("12.5", 12.5)])
def test_number_normalisation(said, expected):
    raw = {"amount": said, "purpose": "auto fare", "paid_to": None}
    fields, problems = validate(raw, EXPENSE, f"paid {said} for auto fare", TS)
    assert fields["amount"] == expected
    assert problems == []


def test_number_in_words_is_flagged():
    raw = {"amount": "four hundred", "purpose": "auto fare", "paid_to": None}
    fields, problems = validate(raw, EXPENSE, "paid four hundred for auto fare", TS)
    assert problems == ["amount: not a number"]


def test_phone_pattern():
    base = {"visitor_name": "Ramesh", "flat": "711", "purpose": None}
    heard = "Ramesh flat 711, number 98765 43210"
    fields, problems = validate({**base, "phone": "98765 43210"}, GATE, heard, TS)
    assert fields["phone"] == "9876543210" and problems == []
    fields, problems = validate({**base, "phone": "12345"}, GATE, heard, TS)
    assert problems == ["phone: invalid format"]


def test_invented_name_flagged():
    raw = {"visitor_name": "Suresh", "flat": "711", "purpose": None, "phone": None}
    _fields, problems = validate(raw, GATE, "Ramesh has come for flat 711", TS)
    assert problems == ["visitor_name: not found in transcript"]


def test_empty_transcript_skips_model():
    chat = FakeChat("{}")
    record = asyncio.run(extract_record("  ", GATE, "en", TS, chat=chat))
    assert chat.calls == []
    assert record["status"] == "needs_review"
    assert record["model"] is None
    assert "visitor_name: not said" in record["problems"]
    assert "flat: not said" in record["problems"]


def test_extract_complete_record():
    chat = FakeChat(json.dumps({"visitor_name": "Ramesh", "flat": "711",
                                "purpose": "parcel", "phone": None}))
    record = asyncio.run(extract_record("Ramesh has come for flat 711 with a parcel",
                                        GATE, "en", TS, chat=chat))
    assert record["status"] == "complete"
    assert record["problems"] == []
    assert record["fields"]["flat"] == "711"
    assert record["fields"]["time_in"] == TS
    assert record["model"] == "fake-llm"
    assert record["schema_version"] == 2
    assert chat.calls[0]["fmt"] == ollama_format(GATE)


def test_non_json_raises():
    chat = FakeChat("Sure! Here it is")
    with pytest.raises(ValueError, match="did not return JSON"):
        asyncio.run(extract_record("Ramesh flat 711", GATE, "en", TS, chat=chat))


@pytest.mark.parametrize("schema", list(SCHEMAS.values()), ids=list(SCHEMAS))
def test_shipped_examples_pass_their_own_validation(schema):
    for example in schema["examples"]:
        _fields, problems = validate(example["fields"], schema, example["transcript"], TS)
        assert problems == [], (example["language"], problems)


@pytest.mark.parametrize("said", ["NaN", "nan", "Infinity", float("inf"), float("nan")])
def test_non_finite_amount_is_flagged(said):
    raw = {"amount": said, "purpose": "auto fare", "paid_to": None}
    fields, problems = validate(raw, EXPENSE, "paid for auto fare", TS)
    assert problems == ["amount: not a number"]
    json.dumps(fields, allow_nan=False)          # must stay storable as strict JSON


def test_wrong_flat_number_flagged():
    raw = {"visitor_name": "Mohan", "flat": "305", "purpose": None, "phone": None}
    _fields, problems = validate(raw, GATE, "Mohan has come for flat 350", TS)
    assert problems == ["flat: not found in transcript"]
    raw["flat"] = "B-350"
    assert validate(raw, GATE, "Mohan has come for flat B 350", TS)[1] == []


def test_wrong_phone_number_flagged():
    raw = {"visitor_name": "Mohan", "flat": "350", "purpose": None, "phone": "9876543211"}
    _fields, problems = validate(raw, GATE, "Mohan flat 350, number 987-654-3210", TS)
    assert problems == ["phone: not found in transcript"]


def test_transcription_hint_per_language():
    assert "flat" in transcription_hint(GATE, "en")
    assert "फ्लैट" in transcription_hint(GATE, "hi")
    assert transcription_hint(GATE, "ta") == transcription_hint(GATE, "en")
    assert transcription_hint({"name": "x", "fields": []}, "en") is None


def test_visitor_speaking_about_themselves():
    """'My name is Asha, I'm here to meet Meera' -> visitor Asha, meeting Meera."""
    examples = [e for e in GATE["examples"] if e["fields"].get("meeting")]
    assert {e["language"] for e in examples} == {"en", "hi"}
    messages = build_extraction_messages("मेरा नाम आशा है", GATE, "hi")
    shown = "\n".join(m["content"] for m in messages)
    for example in (e for e in GATE["examples"] if e["language"] == "hi"):
        assert example["transcript"] in shown          # every Hindi example is shown
    assert "my name is" in messages[0]["content"].lower()
    raw = {"visitor_name": "आशा", "meeting": "मीरा", "flat": "201",
           "purpose": "स्लीप ओवर", "phone": None}
    said = "मेरा नाम आशा है और मैं मीरा को मीट करने जा रही हूं, फ्लैट नंबर 201, स्लीप ओवर"
    fields, problems = validate(raw, GATE, said, TS)
    assert problems == [] and fields["meeting"] == "मीरा"
    raw["meeting"] = "सुनीता"
    assert validate(raw, GATE, said, TS)[1] == ["meeting: not found in transcript"]


def test_phone_with_no_digits_counts_as_not_said():
    raw = {"visitor_name": "Mohan", "meeting": None, "flat": "350", "purpose": None, "phone": "हाई"}
    fields, problems = validate(raw, GATE, "Mohan flat 350 हाई", TS)
    assert fields["phone"] is None and problems == []


def test_numbers_from_english_pass_reach_prompt_and_validation():
    said = "मेरा नाम आशा है, फ्लैट नंबर 403 और मेरा फोन नंबर है"
    messages = build_extraction_messages(said, GATE, "hi", numbers=["403", "9123456780"])
    assert "9123456780" in messages[-1]["content"]
    raw = {"visitor_name": "आशा", "meeting": None, "flat": "403", "purpose": None,
           "phone": "9123456780"}
    assert validate(raw, GATE, said, TS)[1] == ["phone: not found in transcript"]
    assert validate(raw, GATE, said, TS, numbers=["403", "9123456780"])[1] == []
    chat = FakeChat(json.dumps(raw, ensure_ascii=False))
    record = asyncio.run(extract_record(said, GATE, "hi", TS, chat=chat, numbers=["9123456780"]))
    assert record["status"] == "complete"
    assert "9123456780" in chat.calls[0]["messages"][-1]["content"]


def test_prompt_start_is_the_same_for_every_language():
    """Ollama reuses work for a prompt start it has seen: keep it identical across languages."""
    en = build_extraction_messages("Ramesh flat 711", GATE, "en")
    hi = build_extraction_messages("रमेश फ्लैट 711", GATE, "hi", numbers=["711"])
    assert en[:-1] == hi[:-1]
    assert len(en) == 2 + 2 * len(GATE["examples"])


def gate_problems(said, **values):
    raw = {"visitor_name": "Ramesh", "flat": "711", **values}
    return validate(raw, GATE, said, TS)[1]


def amount_problems(amount, said, numbers=()):
    raw = {"amount": amount, "purpose": "auto"}
    return validate(raw, EXPENSE, said, TS, numbers)[1]


@pytest.mark.parametrize("amount, said", [
    (9000, "paid 400 for auto"), (40, "paid 400 for auto"), (400500, "paid 400 500 for auto"),
    (200, "paid 1,200 for auto"), (500, "paid for auto"), (4000, "paid four hundred for auto")])
def test_amount_that_was_not_said_is_flagged(amount, said):
    assert amount_problems(amount, said) == ["amount: not found in transcript"]


@pytest.mark.parametrize("amount, said", [
    (1200, "paid 1,200 for auto"), (120000, "paid 1,20,000 for auto"), (12.5, "paid 12.50 for auto"),
    (250, "paid two hundred fifty for auto"), (1250, "one thousand two hundred and fifty auto"),
    (25, "paid twenty-five for auto"), (100, "paid a hundred for auto"), (150000, "1.5 lakh auto"),
    (400, "auto चार सौ रुपये"), (150, "auto डेढ़ सौ"), (350, "auto साढ़े तीन सौ"),
    (2075, "auto दो हज़ार पचहत्तर"), (500, "auto 5 सौ"), (400, "auto ४०० रुपये")])
def test_amount_said_in_digits_or_words_is_accepted(amount, said):
    assert amount_problems(amount, said) == []


def test_amount_heard_only_by_the_english_pass_is_accepted():
    assert amount_problems(400, "auto के लिए", ["400"]) == []


@pytest.mark.parametrize("amount", [-400, 0])
def test_amount_must_be_positive(amount):
    assert "amount: too small" in amount_problems(amount, f"paid {amount} 400 for auto")


@pytest.mark.parametrize("flat, said", [
    ("1198", "Ramesh flat 711 phone 9876543210"), ("71", "Ramesh flat 711"),
    ("1198", "Ramesh flat 711 9876543210"), ("71", "Ramesh flat 7 1 1"),
    ("712", "Ramesh flat seven eleven"), ("B-711", "Ramesh flat 711")])
def test_flat_must_be_a_whole_number_that_was_said(flat, said):
    assert gate_problems(said, flat=flat) == ["flat: not found in transcript"]


@pytest.mark.parametrize("flat, said", [
    ("711", "Ramesh flat seven eleven"), ("711", "Ramesh flat 711 9876543210"),
    ("711", "Ramesh flat 7 1 1"), ("201", "Ramesh फ्लैट दो जीरो वन"), ("B-204", "Ramesh flat B204"),
    ("B-204", "Ramesh flat B two zero four"), ("204", "Ramesh flat two oh four")])
def test_flat_that_was_said_is_accepted(flat, said):
    assert gate_problems(said, flat=flat) == []


@pytest.mark.parametrize("name", ["mes", "Ram"])
def test_part_of_a_word_is_not_a_name(name):
    assert gate_problems("Ramesh flat 711", visitor_name=name) == [
        "visitor_name: not found in transcript"]


def test_phone_not_said_is_flagged_even_without_digits_in_transcript():
    assert gate_problems("Ramesh flat seven eleven", phone="9123456780") == [
        "phone: not found in transcript"]


def test_phone_said_in_words_is_accepted():
    said = "Ramesh flat 711 number nine one two three four five six seven eight zero"
    assert gate_problems(said, phone="9123456780") == []
    said = "Ramesh flat 711 number nine one double three four five six seven eight zero"
    assert gate_problems(said, phone="9133456780") == []


def test_superscript_digit_in_transcript_does_not_crash():
    assert amount_problems(400, "paid 400 for ² auto") == []


# English numbers as the Hindi model writes them. The first two are its real output.
@pytest.mark.parametrize("amount, said", [
    (400, "पेट रुपये फोर हंड्रेड फोर ऑटो फेयर टू सुरेश"),
    (711, "रमेश एस कम फ्लैट सेवन हंड्रेड एंड इलेवन टू डिलीवर पार्सल"),
    (404, "auto फोर हंड्रेड फोर रुपये"), (250, "auto टू हंड्रेड फिफ्टी रुपये"),
    (1250, "auto वन थाउजेंड टू हंड्रेड एंड फिफ्टी"), (25, "auto ट्वेंटी फाइव रुपीज"),
    (15, "auto फिफ्टीन"), (90, "auto नाइंटी"), (150000, "auto 1.5 लैक")])
def test_english_amount_written_in_hindi_script_is_accepted(amount, said):
    assert amount_problems(amount, said + " auto") == []


@pytest.mark.parametrize("amount, said", [
    (404, "फोर हंड्रेड रुपये फोर auto"), (400, "auto फोर हंड्रेड फोर रुपये"),
    (4000, "फोर हंड्रेड फोर auto"), (402, "auto फोर हंड्रेड एंड टूर")])
def test_wrong_amount_is_flagged_for_hindi_script(amount, said):
    assert amount_problems(amount, said) == ["amount: not found in transcript"]


@pytest.mark.parametrize("flat, said", [
    ("711", "Ramesh फ्लैट सेवन हंड्रेड एंड इलेवन टू डिलीवर पार्सल"),
    ("711", "Ramesh फ्लैट सेवन इलेवन"), ("B-204", "Ramesh फ्लैट B टू ओ फोर में"),
    ("704", "Ramesh फ्लैट सेवन जीरो फोर में")])
def test_english_flat_written_in_hindi_script_is_accepted(flat, said):
    assert gate_problems(said, flat=flat) == []


def test_wrong_flat_is_flagged_for_hindi_script():
    said = "Ramesh फ्लैट सेवन हंड्रेड एंड इलेवन टू डिलीवर"
    assert gate_problems(said, flat="71") == ["flat: not found in transcript"]


# small.en turned "four hundred" into "for 100": the wrong amount is in the transcript.
@pytest.mark.parametrize("amount, said", [
    (100, "Paid rupees for 100 for auto fare"), (150, "Paid rupees for 150 for auto"),
    (1000, "Paid for 1,000 rupees auto"), (100, "paid rupees for hundred for auto"),
    (100, "paid rupees to 100 for auto"), (100, "paid rupees for one hundred for auto")])
def test_amount_after_for_or_to_is_unclear(amount, said):
    assert amount_problems(amount, said) == ["amount: unclear, may be four/two instead of for/to"]


@pytest.mark.parametrize("amount, said", [
    (100, "paid 100 rupees for auto"), (400, "paid 400 for auto"), (450, "paid for 450 rupees auto"),
    (900, "paid for 100 eggs auto 900 rupees"), (1001, "auto 1001"), (12, "paid for 12 rupees auto")])
def test_clear_amounts_stay_accepted(amount, said):
    assert amount_problems(amount, said) == []


@pytest.mark.parametrize("phone, said", [
    ("+91 98765 43210", "+91 98765 43210"), ("919876543210", "+919876543210"),
    ("9876543210", "+919876543210"), ("09876543210", "098765 43210"), ("9876543210", "09876543210")])
def test_phone_country_code_is_removed(phone, said):
    raw = {"visitor_name": "Ramesh", "flat": "711", "phone": phone}
    fields, problems = validate(raw, GATE, f"Ramesh flat 711, number {said}", TS)
    assert (fields["phone"], problems) == ("9876543210", [])


def test_invented_phone_with_country_code_is_still_flagged():
    assert gate_problems("Ramesh flat 711, number +91 98765 43210", phone="919876543211") == [
        "phone: not found in transcript"]


def test_phone_that_really_starts_with_91_is_kept():
    raw = {"visitor_name": "Ramesh", "flat": "711", "phone": "9198765432"}
    fields, problems = validate(raw, GATE, "Ramesh flat 711, number 9198765432", TS)
    assert (fields["phone"], problems) == ("9198765432", [])


def test_names_are_added_to_the_english_hint_only():
    base = transcription_hint(GATE, "en")
    assert transcription_hint(GATE, "en", ["Ramesh", "Divya"]) == base + " Names: Ramesh, Divya."
    assert transcription_hint(GATE, "hi", ["Ramesh"]) == transcription_hint(GATE, "hi")
    assert transcription_hint(GATE, "en", []) == base


def test_long_name_list_is_cut_at_a_whole_name():
    hint = transcription_hint(GATE, "en", [f"Person{n}" for n in range(1000)])
    names = hint.split("Names: ")[1].rstrip(".").split(", ")
    assert names == [f"Person{n}" for n in range(len(names))]
    assert 10 < len(names) and len(", ".join(names)) <= 300


def test_names_are_not_added_for_expenses():
    # With names in the hint, small.en heard a clean "four hundred" as "for 100".
    assert transcription_hint(EXPENSE, "en", ["Ramesh"]) == transcription_hint(EXPENSE, "en")
