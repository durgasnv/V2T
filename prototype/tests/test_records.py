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
    fields, problems = validate(raw, EXPENSE, "paid for auto fare", TS)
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
        _fields, problems = validate(example["fields"], schema, example["transcript"], TS,
                                     language=example["language"])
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
    assert {e["language"] for e in examples} == {"en", "hi", "te"}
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
    shared = [e for e in GATE["examples"] if e["language"] != "te"]
    assert len(en) == 2 + 2 * len(shared)
    # Telugu examples come after that shared start, and only for Telugu notes: in every prompt they
    # changed an English answer ("B 204" became "B204", which the checker then flagged).
    te = build_extraction_messages("రమేష్ ఫ్లాట్ 711", GATE, "te")
    assert te[:len(en) - 1] == en[:-1]
    assert len(te) == 2 + 2 * len(GATE["examples"])


# ---- Telugu ---------------------------------------------------------------------------------
TE_FLAT = "సురేష్ ఫ్లాట్ ఐదు వందల మూడు కి డెలివరీ కోసం వచ్చారు"


def te_gate(**values):
    return {"visitor_name": "సురేష్", "meeting": None, "flat": None, "purpose": None,
            "phone": None, **values}


@pytest.mark.parametrize("schema", list(SCHEMAS.values()), ids=list(SCHEMAS))
def test_every_record_type_speaks_telugu(schema):
    assert schema["title"]["te"]
    assert transcription_hint(schema, "te") != transcription_hint(schema, "en")
    assert 1 <= sum(e["language"] == "te" for e in schema["examples"]) <= 2


def test_telugu_number_words_reach_the_model_as_digits():
    assert "ఫ్లాట్ 503 కి" in build_extraction_messages(TE_FLAT, GATE, "te")[-1]["content"]


def test_telugu_wrong_number_is_never_complete():
    """The real failure: "five hundred three" came back as flat 402, marked complete."""
    _fields, problems = validate(te_gate(flat="402"), GATE, TE_FLAT, TS, language="te")
    assert problems == ["flat: not found in transcript"]
    assert validate(te_gate(flat="503"), GATE, TE_FLAT, TS, language="te")[1] == []
    fields, problems = validate(te_gate(flat="ఐదు వందల మూడు"), GATE, TE_FLAT, TS, language="te")
    assert fields["flat"] == "503" and problems == []


@pytest.mark.parametrize("said, amount, ok", [
    ("ఆటో కోసం వెయ్యి రెండు వందలు ఇచ్చాను", 1200, True),
    ("ఆటో కోసం రెండున్నర వందలు ఇచ్చాను", 100, False),        # 250, not understood: flag it
    ("ఆటో కోసం 1,200 ఇచ్చాను", 200, False),                  # only part of the number
    ("ఆటో కోసం వంద రెండు వందలు ఇచ్చాను", 100200, False),
    ("ఆటో కోసం ఇచ్చాను", 50, False),                          # no number said at all
])
def test_telugu_amounts(said, amount, ok):
    raw = {"amount": amount, "purpose": "ఆటో", "paid_to": None}
    problems = validate(raw, EXPENSE, said, TS, language="te")[1]
    assert problems == ([] if ok else ["amount: not found in transcript"])


def test_telugu_numbers_pass_counts_as_heard():
    raw = te_gate(flat="403", phone="9123456780")
    said = "సురేష్ ఫ్లాట్ 403 ఫోన్ నంబర్"
    assert validate(raw, GATE, said, TS, language="te")[1] == ["phone: not found in transcript"]
    assert validate(raw, GATE, said, TS, ["9123456780"], language="te")[1] == []


def test_telugu_name_with_invisible_joiner():
    said = "సురేష్ అనిల్\u200cని కలవడానికి ఫ్లాట్ 402 కి వచ్చారు"
    fields, problems = validate(te_gate(meeting="అనిల్\u200c", flat="402"), GATE, said, TS,
                                language="te")
    assert fields["meeting"] == "అనిల్" and problems == []


def test_number_check_is_strict_for_hindi_and_telugu_only():
    raw = {"visitor_name": "रमेश", "flat": "402"}
    problems = validate(raw, GATE, "रमेश फ्लैट पांच सौ तीन", TS, language="hi")[1]
    assert problems == ["flat: not found in transcript"]
    raw = {"visitor_name": "Ramesh", "flat": "402"}
    assert validate(raw, GATE, "Ramesh flat five hundred three", TS, language="en")[1] == []


# ---- Everyday speech: fractions and words of address ----------------------------------------
@pytest.mark.parametrize("said, amount, ok", [
    ("डेढ़ सौ रुपये दिए दूधवाले को", 150, True),
    ("डेढ़ सौ रुपये दिए दूधवाले को", 100, False),          # what the local AI really answered
    ("ढाई सौ का पेट्रोल डलवाया", 1300, False),
    ("साढ़े तीन सौ रुपये गए सब्ज़ी में", 350, True),
])
def test_hindi_amounts(said, amount, ok):
    raw = {"amount": amount, "purpose": "पेट्रोल", "paid_to": None}
    problems = [p for p in validate(raw, EXPENSE, said, TS, language="hi")[1]
                if not p.startswith("purpose")]
    assert problems == ([] if ok else ["amount: not found in transcript"])


def test_hindi_number_words_reach_the_model_as_digits():
    said = "डेढ़ सौ रुपये दिए दूधवाले को"
    assert "150 रुपये" in build_extraction_messages(said, EXPENSE, "hi")[-1]["content"]


@pytest.mark.parametrize("language, said, value", [
    ("te", "కూరగాయలకి మూడొందలు పోయాయి రా", "రా"),
    ("te", "రీఛార్జ్ కి రెండు వేలు అయింది బాబోయ్", "బాబోయ్"),
    ("hi", "अरे यार, दो हज़ार का रिचार्ज", "यार"),
    ("hi", "भैया को पचास रुपये दिए", "भैया"),
    ("en", "paid fifty to the auto bhaiya", "bhaiya"),
])
def test_a_word_of_address_alone_is_not_a_name(language, said, value):
    raw = {"amount": None, "purpose": "x", "paid_to": value}
    fields, _problems = validate(raw, EXPENSE, said, TS, language=language)
    assert fields["paid_to"] is None


@pytest.mark.parametrize("value", ["ऑटो वाले भैया", "ఆటో అన్న", "लक्ष्मी दीदी", "Ramesh bhaiya"])
def test_a_name_with_a_word_of_address_is_kept(value):
    said = f"{value} 50"
    raw = {"amount": 50, "purpose": None, "paid_to": value}
    fields, _problems = validate(raw, EXPENSE, said, TS)
    assert fields["paid_to"] == value


def test_required_word_of_address_alone_is_not_said():
    said = "అన్నా, 711 కి వచ్చాడు"
    _fields, problems = validate(te_gate(visitor_name="అన్నా", flat="711"), GATE, said, TS,
                                language="te")
    assert problems == ["visitor_name: not said"]



def test_telugu_record_end_to_end():
    chat = FakeChat(json.dumps(te_gate(flat="104"), ensure_ascii=False))
    record = asyncio.run(extract_record(TE_FLAT, GATE, "te", TS, chat=chat))
    assert record["status"] == "needs_review"


@pytest.mark.parametrize("schema, field", [(GATE, "visitor_name"), (GATE, "meeting"),
                                           (EXPENSE, "paid_to")])
def test_people_fields_are_marked_as_names(schema, field):
    assert next(f for f in schema["fields"] if f["name"] == field).get("person") is True


def test_a_name_with_digits_is_not_a_name():
    """The real failure: a Telugu visitor came back as "number 9876543210", marked complete."""
    said = "నా number 9876543210, ఫ్లాట్ 711"
    raw = te_gate(visitor_name="number 9876543210", flat="711", phone="9876543210")
    fields, problems = validate(raw, GATE, said, TS, language="te")
    assert fields["visitor_name"] is None and problems == ["visitor_name: not said"]
