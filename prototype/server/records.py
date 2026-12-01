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
from decimal import Decimal
from pathlib import Path

from notes import now_iso
from pipeline import ollama_chat
from spoken_numbers import DEVANAGARI_DIGITS, heard_amounts, heard_digits, unclear_amounts

SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "schemas"
FIELD_TYPES = {"string", "integer", "number"}
MAX_NAMES_CHARS = 300
SOURCES = {"spoken", "capture_time"}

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
    # Every example, whatever the note's language: the prompt then starts the same way for all
    # notes of this type, and Ollama reuses its work on that start (saves 5-20 s on this CPU).
    for example in schema.get("examples", []):
        messages += [
            {"role": "user", "content": f"Transcript: «{example['transcript']}»"},
            {"role": "assistant", "content": json.dumps(example["fields"], ensure_ascii=False)},
        ]
    content = f"Transcript: «{transcript}»"
    if numbers:
        content += ("\nNumbers an English speech model heard in the same audio (use them when the "
                    "transcript misses a number that was said in English): " + ", ".join(numbers))
    messages.append({"role": "user", "content": content})
    return messages


def transcription_hint(schema: dict, language: str, names=()) -> str | None:
    """Short text that tells Whisper what this kind of note is about (falls back to English).

    `names` (people who come often) help Whisper spell them. English only: untested on Hindi.
    Only for types with "use_names": on expenses, names made small.en mishear amounts.
    """
    hints = schema.get("hints") or {}
    hint = hints.get(language) or hints.get("en") or None
    if language != "en" or not names or not schema.get("use_names"):
        return hint
    used, length = [], 0                 # Whisper drops the START of a long prompt: keep it short
    for name in names:
        length += len(name) + 2
        if length > MAX_NAMES_CHARS:
            break
        used.append(name)
    return " ".join(filter(None, [hint, f"Names: {', '.join(used)}." if used else None])) or None


def load_names(path: Path) -> list[str]:
    """Names file: one per line, most frequent first. Missing file = no names."""
    try:
        lines = Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except FileNotFoundError:
        return []
    return [name for line in lines if (name := line.strip()) and not name.startswith("#")]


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


def _words(text: str) -> str:
    """Normalised words with letters and digits apart ("B204", "B-204" -> "b 204")."""
    text = _normalise(text.translate(DEVANAGARI_DIGITS))
    return " ".join(re.sub(r"(?<=\d)(?=[^\W\d])|(?<=[^\W\d])(?=\d)", " ", text).split())


def _has_words(words: str, heard: str) -> bool:
    return f" {words} " in f" {heard} "              # whole words only: "Ram" is not in "Ramesh"


def _amount_not_heard(value, transcript: str, numbers) -> bool:
    heard = heard_amounts(transcript).union(*(heard_amounts(n) for n in numbers))
    return Decimal(str(value)) not in heard


def _not_heard(value: str, transcript: str, numbers) -> bool:
    """True when a string value can't have come from the transcript (catches invented values)."""
    words, heard = _words(value), _words(transcript)
    groups = re.findall(r"\d+", words)
    if not groups:
        return any(c.isalpha() for c in words) and not _has_words(words, heard)
    digits = heard_digits(transcript).union(*(heard_digits(n) for n in numbers))
    if "".join(groups) not in digits and not all(g in digits for g in groups):
        return True
    if _has_words(words, heard):
        return False
    # Numbers may be written differently ("B two zero four"), but the words must still be there.
    return any(not _has_words(part.strip(), heard)
               for part in re.split(r"\d+", words) if any(c.isalpha() for c in part))


def _without_prefix(value: str, field: dict) -> str:
    """"919876543210" -> "9876543210", only when the value doesn't fit the pattern as it is."""
    pattern = field.get("pattern")
    if pattern and not re.fullmatch(pattern, value):
        for prefix in field.get("optional_prefixes", []):
            if value.startswith(prefix) and re.fullmatch(pattern, value[len(prefix):]):
                return value[len(prefix):]
    return value


def _spoken_forms(value: str, heard_as: str, field: dict) -> list[str]:
    return [value, heard_as, *(p + value for p in field.get("optional_prefixes", []))]


def validate(raw: dict, schema: dict, transcript: str, captured_at: str,
             numbers=()) -> tuple[dict, list[str]]:
    fields, problems = {}, []
    for f in schema["fields"]:
        name = f["name"]
        if f.get("source", "spoken") == "capture_time":
            fields[name] = captured_at
            continue
        value = raw.get(name)
        if isinstance(value, str):
            value = value.strip()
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
            if "min" in f and value < f["min"]:
                problems.append(f"{name}: too small")
            elif _amount_not_heard(value, transcript, numbers):
                problems.append(f"{name}: not found in transcript")
            elif Decimal(str(value)) in unclear_amounts(transcript):
                problems.append(f"{name}: unclear, may be four/two instead of for/to")
        else:
            value = str(value)
            if f.get("digits_only"):
                value = re.sub(r"\D", "", value.translate(DEVANAGARI_DIGITS))
                if not value:                        # e.g. the model copied a word, no digits
                    fields[name] = None
                    if f.get("required"):
                        problems.append(f"{name}: not said")
                    continue
            heard_as = value
            value = _without_prefix(value, f)
            if f.get("pattern") and not re.fullmatch(f["pattern"], value):
                fields[name] = value
                problems.append(f"{name}: invalid format")
                continue
            if all(_not_heard(v, transcript, numbers) for v in _spoken_forms(value, heard_as, f)):
                problems.append(f"{name}: not found in transcript")
        fields[name] = value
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
    fields, problems = validate(raw, schema, transcript, captured_at, numbers or ())
    return {
        "fields": fields,
        "status": "needs_review" if problems else "complete",
        "problems": problems,
        "model": model,
        "ms": int((time.monotonic() - t0) * 1000),
        "at": now_iso(),
        "schema_version": schema.get("version", 1),
    }
