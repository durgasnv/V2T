"""Stage 3 of the voice records toolkit: transcript -> structured record.

Each kind of record (gate entry, expense, ...) is a schema file in schemas/. The local LLM is
forced to answer in that schema's JSON shape; then code, not the model, checks the answer:
required fields present, numbers really numbers, formats right, and text values actually
present in the transcript (so invented names get flagged).
"""
import json
import math
import re
import time
import unicodedata
from pathlib import Path

from notes import now_iso
from pipeline import digit_groups, ollama_chat
from telugu import words_to_digits

SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "schemas"
FIELD_TYPES = {"string", "integer", "number"}
SOURCES = {"spoken", "capture_time"}
INVISIBLE_JOINERS = "\u200c\u200d"
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

EXTRACTION_RULES = (
    "You turn a transcript of a short voice note into a JSON record of type '{title}'. "
    "Fields:\n{fields}\n"
    "Rules: copy values as the speaker said them. Use null for anything not said. "
    "Never guess or invent a value. The speaker may be a guard describing someone, or the "
    "person themselves (\"my name is X\" / \"मेरा नाम X है\" means X is their own name). "
    "Write numbers as digits (सात सौ ग्यारह -> 711, "
    "four hundred -> 400). Keep names in the script they were spoken in. "
    "Output only the JSON object."
)


def load_schemas(directory: Path = SCHEMAS_DIR) -> dict[str, dict]:
    schemas = {}
    for path in sorted(Path(directory).glob("*.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        problem = _schema_problem(schema, path.stem)
        if problem:
            raise ValueError(f"{path.name}: {problem}")
        schemas[schema["name"]] = schema
    return schemas


def _schema_problem(schema: dict, stem: str) -> str | None:
    if schema.get("name") != stem:
        return f"name must be '{stem}'"
    seen = set()
    for field in schema.get("fields", []):
        name = field.get("name")
        if not name or name in seen:
            return f"missing or duplicate field name {name!r}"
        seen.add(name)
        if field.get("type") not in FIELD_TYPES:
            return f"field {name}: unknown type {field.get('type')!r}"
        if field.get("source", "spoken") not in SOURCES:
            return f"field {name}: unknown source {field.get('source')!r}"
    return None if seen else "no fields"


def _spoken(schema: dict) -> list[dict]:
    return [f for f in schema["fields"] if f.get("source", "spoken") == "spoken"]


def ollama_format(schema: dict) -> dict:
    """JSON schema for Ollama's `format`: every spoken field present, each may be null."""
    fields = _spoken(schema)
    return {
        "type": "object",
        "properties": {f["name"]: {"type": [f["type"], "null"], "description": f["description"]}
                       for f in fields},
        "required": [f["name"] for f in fields],
    }


def _title(schema: dict) -> str:
    title = schema.get("title") or {}
    return title.get("en") or schema["name"] if isinstance(title, dict) else str(title)


def build_extraction_messages(transcript: str, schema: dict, language: str,
                              numbers: list[str] | None = None) -> list[dict]:
    fields = "\n".join(
        f"- {f['name']} ({f['type']}, {'required' if f.get('required') else 'optional'}): "
        f"{f['description']}" for f in _spoken(schema))
    messages = [{"role": "system",
                 "content": EXTRACTION_RULES.format(title=_title(schema), fields=fields)}]
    # English and Hindi examples, whatever the note's language: the prompt then starts the same way
    # for all notes of this type, and Ollama reuses its work on that start (saves 5-20 s on this
    # CPU). Telugu examples follow for Telugu notes only: they changed some English answers.
    examples = schema.get("examples", [])
    shown = [e for e in examples if e["language"] != "te"]
    if language == "te":
        shown += [e for e in examples if e["language"] == "te"]
    for example in shown:
        messages += [
            {"role": "user", "content": f"Transcript: «{example['transcript']}»"},
            {"role": "assistant", "content": json.dumps(example["fields"], ensure_ascii=False)},
        ]
    if language == "te":
        transcript = words_to_digits(transcript)
    content = f"Transcript: «{transcript}»"
    if numbers:
        content += ("\nNumbers an English speech model heard in the same audio (use them when the "
                    "transcript misses a number that was said in English): " + ", ".join(numbers))
    messages.append({"role": "user", "content": content})
    return messages


def transcription_hint(schema: dict, language: str) -> str | None:
    """Short text that tells Whisper what this kind of note is about (falls back to English)."""
    hints = schema.get("hints") or {}
    return hints.get(language) or hints.get("en") or None


def _to_number(value, kind: str):
    if isinstance(value, bool):
        raise ValueError
    if isinstance(value, (int, float)):
        number = value
    else:
        text = str(value).translate(DEVANAGARI_DIGITS)
        text = re.sub(r"(?i)rs\.?|₹|rupees?|,|\s", "", text)
        number = float(text)
    if not math.isfinite(float(number)):
        raise ValueError
    if kind == "integer":
        if float(number) != int(number):
            raise ValueError
        return int(number)
    return int(number) if float(number).is_integer() else float(number)


def _normalise(text: str) -> str:
    """Case-fold, punctuation/symbols -> space, collapse whitespace (works for Devanagari)."""
    chars = (" " if unicodedata.category(c)[0] in "PSZ" else c for c in text.casefold())
    return " ".join("".join(chars).split())


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text.translate(DEVANAGARI_DIGITS))


def _not_heard(value: str, field: dict, heard: str) -> bool:
    """True when a string value can't have come from the transcript (catches invented values)."""
    if not field.get("digits_only") and any(c.isalpha() for c in value) \
            and _normalise(value) not in heard:
        return True
    # Digits must match when the transcript has digits too (spoken words like "seven eleven"
    # can't be checked this way, so they are left alone).
    digits, heard_digits = _digits(value), _digits(heard)
    return bool(digits and heard_digits and digits not in heard_digits)


def _without_joiners(text: str) -> str:
    """Zero-width joiners are spelling details in Telugu ("అనిల్‌ని"): ignore them when comparing."""
    return text.translate(dict.fromkeys(map(ord, INVISIBLE_JOINERS)))


def validate(raw: dict, schema: dict, transcript: str, captured_at: str,
             numbers=(), language: str | None = None) -> tuple[dict, list[str]]:
    """Check the model's answer against the transcript -> (clean fields, problems).

    Telugu is checked more strictly: number words are converted by rules first, so EVERY number in
    the record must be one that was heard. (The LLM turned "five hundred three" into 402.)
    """
    fields, problems = {}, []
    telugu = language == "te"
    if telugu:
        transcript = _without_joiners(words_to_digits(transcript))
    heard_numbers = {*digit_groups(transcript, shortest=1), *numbers} if telugu else set()
    heard = _normalise(" ".join([transcript, *numbers]))
    for f in schema["fields"]:
        name = f["name"]
        if f.get("source", "spoken") == "capture_time":
            fields[name] = captured_at
            continue
        value = raw.get(name)
        if isinstance(value, str):
            value = value.strip()
            if telugu:
                value = words_to_digits(value).strip(INVISIBLE_JOINERS)
        if value is None or value == "":
            fields[name] = None
            if f.get("required"):
                problems.append(f"{name}: not said")
            continue
        if f["type"] in ("integer", "number"):
            try:
                value = _to_number(value, f["type"])
            except (ValueError, TypeError, OverflowError):
                fields[name] = value if isinstance(value, str) else str(value)
                problems.append(f"{name}: not a number")
                continue
        else:
            value = str(value)
            if f.get("digits_only"):
                value = re.sub(r"\D", "", value.translate(DEVANAGARI_DIGITS))
                if not value:                        # e.g. the model copied a word, no digits
                    fields[name] = None
                    if f.get("required"):
                        problems.append(f"{name}: not said")
                    continue
            if f.get("pattern") and not re.fullmatch(f["pattern"], value):
                fields[name] = value
                problems.append(f"{name}: invalid format")
                continue
            if _not_heard(_without_joiners(value) if telugu else value, f, heard):
                fields[name] = value
                problems.append(f"{name}: not found in transcript")
                continue
        fields[name] = value
        if telugu and not heard_numbers.issuperset(digit_groups(str(value), shortest=1)):
            problems.append(f"{name}: not found in transcript")
    return fields, problems


async def extract_record(transcript: str, schema: dict, language: str, captured_at: str,
                         chat=ollama_chat, numbers: list[str] | None = None) -> dict:
    t0 = time.monotonic()
    model = None
    raw: dict = {}
    if transcript.strip():
        content, model = await chat(build_extraction_messages(transcript, schema, language, numbers),
                                    fmt=ollama_format(schema))
        try:
            raw = json.loads(content)
        except (json.JSONDecodeError, TypeError):
            raw = None
        if not isinstance(raw, dict):
            raise ValueError("model did not return JSON")
    fields, problems = validate(raw, schema, transcript, captured_at, numbers or (), language)
    return {
        "fields": fields,
        "status": "needs_review" if problems else "complete",
        "problems": problems,
        "model": model,
        "ms": int((time.monotonic() - t0) * 1000),
        "at": now_iso(),
        "schema_version": schema.get("version", 1),
    }
