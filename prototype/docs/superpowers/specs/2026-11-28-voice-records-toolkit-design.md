# Voice records toolkit (capture → transcribe → record): design

Date: 2026-11-28 · Status: draft for approval
Replaces: `2026-11-26-multilingual-mobile-design.md` and its plan (superseded at the user's request).

## Why
The mentor's direction (call, 2026-11-28): the goal is not a dictation app but a **voice data
capture toolkit**. Applications such as a MyGate-style gate log ("so-and-so has come for flat
711"), an expense log ("pay rupees 400 for auto fare") or a store-room inventory ("part 8497 AB,
picking up three, approved by …") should be easy to build because the toolkit provides
**modular, multi-stage** tools:

1. **Capture** the raw voice note, with good naming and a point in time.
2. **Transcribe** it to text.
3. **Convert** the text to a structured record. How to parse depends on the *kind of record*;
   there is no single general "voice → data" routine.
4. (Later) a **second, direct voice → record path**, compared with path 1→2→3; mismatches flag
   records that need human work.

The mentor asked for "the first two simple things". This design covers those two:
**(1) capture + transcribe voice notes, (2) text → record for two record types.**
Stage 4 is designed for, not built.

## Goals
- Every voice note is kept as a file with a predictable name, capture time, record type and
  language. Each stage writes its own output file next to it, so any stage can be re-run alone
  (e.g. re-extract with a better model) without re-recording.
- Record types are **data, not code**: one schema file per type. Two shipped: `gate_entry`,
  `expense`. Adding `stock_pickup` = adding a schema file.
- Languages: English and Hindi (Devanagari). Other Indian languages later via config.
- Usable two ways: a command-line tool (works on any audio file) and a simple web page to
  record a note and see transcript + record.
- Everything local (Whisper + Ollama), as today.

## Non-goals (this step)
- The direct voice → record path and the mismatch report (stage 4).
- Telugu, Tamil, Kannada; code-mixed speech gets tried but no special handling.
- Accounts, hosting, a database, a phone-first PWA, HTTPS/Wi-Fi phone testing.
- Editing or approving records in the UI.

## Anti-goals (a failure even if it "works")
- **Invented values.** A field the speaker didn't say must stay empty and be flagged, never
  guessed (no made-up phone number, no "PM" added).
- Changed facts: a wrong flat number, amount or name copied in silently. Validation must catch
  what it can (formats), and the record keeps the transcript it came from so a human can check.
- Losing the raw audio. The voice note is the source of truth; later stages never modify it.
- Breaking the existing dictation server, SDK, extension or their 16 tests.

## Constraints
- CPU-only laptop, WSL2, 7 GB RAM. Ollama 0.30.8 (supports JSON-schema `format`).
  Installed: `qwen2.5:1.5b`; `qwen2.5:3b` not yet pulled. Whisper `small.en` downloaded.
- Small local models are only fair at Hindi; expect more flagged fields there.
- Voice notes contain names and phone numbers: personal data. Stored only on this machine,
  never committed.

## Approaches considered (stage 3, text → record)
| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Local LLM forced to a JSON schema per record type, then code validation | Local, new types = new schema; small models weaker at Hindi |
| B | Hand-written rules per type | Predictable, but brittle to phrasing and per-language work |
| C | Cloud LLM (e.g. Claude) | Best accuracy, but data leaves the laptop, per-note cost |

Chosen by the user: **A**. The schema + validation layer is model-independent, so C can be
swapped in later (e.g. when hosted) by changing only the model call.

## Design

### 1. Voice notes on disk
```
notes/                                   (git-ignored; root set by NOTES_DIR)
  2026-11-28/
    094215-gate_entry-hi.wav             stage 1: 16 kHz mono PCM16 WAV, never modified
    094215-gate_entry-hi.json            note metadata + stage outputs (see below)
```
Note id = `<date>/<HHMMSS>-<type>-<lang>` (add `-2`, `-3` on a same-second clash).
The JSON sidecar:
```json
{
  "id": "2026-11-28/094215-gate_entry-hi",
  "captured_at": "2026-11-28T09:42:15+05:30",
  "record_type": "gate_entry", "language": "hi", "audio_seconds": 4.2,
  "transcript": {"text": "...", "model": "small", "ms": 2100, "at": "..."},
  "record": {
    "fields": {"visitor_name": "Ramesh", "flat": "711", "phone": null, "time_in": "2026-11-28T09:42:15+05:30"},
    "status": "needs_review",
    "problems": ["phone: not said"],
    "model": "qwen2.5:3b", "ms": 1800, "at": "...", "schema_version": 1
  }
}
```
A stage that hasn't run has no key; a stage that failed stores `{"error": "..."}`. Re-running
a stage overwrites only its own key.

### 2. Record type schemas (`schemas/<type>.json`)
Each lists fields with: `name`, `description` (goes into the LLM prompt), `type`
(string / integer / number), `required`, optional `pattern` (e.g. phone `^[6-9]\d{9}$`),
and `source`: `spoken` (extracted from the transcript) or `capture_time` (filled from
`captured_at` by code, never by the model).

- `gate_entry`: visitor_name (req), flat (req), purpose, phone (pattern), time_in (capture_time).
- `expense`: amount (req, number, rupees), purpose (req), paid_to, paid_at (capture_time).

`schema_version` is stored in each record.

### 3. Transcription (stage 2)
- Reuses `Pipeline`, extended to one Whisper model per language, loaded on first use:
  `en` → `small.en` (as today), `hi` → faster-whisper `small` multilingual with language
  forced to `hi`. Override per language with `ASR_MODEL_EN` / `ASR_MODEL_HI` (e.g. a converted
  `vasista22/whisper-hindi-small` later). Language is always forced, never auto-detected.
- Stores the **raw** transcript. The dictation "cleanup" step is **not** used for records;
  extraction reads the raw text.

### 4. Extraction (stage 3)
- Ollama `/api/chat` with `format` = a JSON schema generated from the record schema (spoken
  fields only; every field nullable), temperature 0, model `LLM_MODEL` with the existing
  fallback to `qwen2.5:1.5b`.
- Prompt: the field descriptions, "copy values as said; use null when not said; never guess;
  write numbers as digits (सात सौ ग्यारह → 711); keep names in the script spoken". One short
  example per language.
- Then code (not the model) validates: required present, type converts, pattern matches; also
  checks each spoken string value appears (normalised) in the transcript, else flags
  "not found in transcript" (catches inventions). `status` = `complete` or `needs_review`
  with a `problems` list.

### 5. Command-line tool (`server/voicekit.py`)
```
voicekit capture  <audio.wav> --type gate_entry --lang hi   → copies/converts into notes/, prints id
voicekit transcribe <id|--all-pending>
voicekit extract    <id|--all-pending> [--type expense]     → --type re-files under another type
voicekit run <audio.wav> --type ... --lang ...              → all three stages
voicekit show <id>     /    voicekit list [--date ...] [--status needs_review]
```
Non-WAV input is decoded via PyAV (already installed with faster-whisper) and resampled
to 16 kHz.

### 6. HTTP API + page (same server, port 8765)
- `POST /v1/notes` (audio body + `type`, `lang` query) → saves, runs stages 2 and 3, returns
  the sidecar JSON. `GET /v1/notes`, `GET /v1/notes/{id}`, `GET /v1/notes/{id}/audio`,
  `POST /v1/notes/{id}/transcribe|extract`. `GET /v1/record-types`.
- Same origin rule as today: only the server's own pages may call it.
- Page `/notes`: pick record type and language (Hindi label in Devanagari), hold-to-record
  button, then shows the transcript and the record as a small table with flagged fields
  highlighted, and a list of today's notes with play buttons. Reuses the existing PCM16
  audio worklet; the page builds the WAV client-side.
- The dictation page `/`, WebSocket, SDK and extension are untouched.

### 7. Ready for stage 4 (not built)
The sidecar already allows a second record key (e.g. `record_direct`) and the record keeps
the model and transcript, so a later compare step only adds code.

### 8. Tests
- Unit (fake ASR/LLM, existing style): note naming + clash suffix, sidecar stage
  re-run keeps other keys, capture_time fields filled by code, validation (missing required,
  bad phone, number conversion, value not in transcript → needs_review), language routing
  en/hi/unknown → error, extraction prompt contains schema descriptions, API origin check.
- Real smoke test: English gate entry + expense from recorded/synthesised clips; Hindi
  clips from FLEURS or a real recording (a native speaker's recording is the real check).
- Browser e2e: `/notes` with the fake-mic Chromium setup records a clip and shows a record.

## Calls made in the design (not discussed; correct if wrong)
- The record type is **chosen when recording** (by the app or the person), not guessed from
  speech, following the mentor's point that parsing depends on the kind of record.
- `captured_at` uses the machine's local time with its UTC offset. For `voicekit capture` of an
  existing file it is "now" unless `--at <ISO time>` is given.
- The "appears in transcript" check applies to string fields only; numbers are not checked
  this way (spoken "four hundred" vs `400`).
- Hindi uses the stock multilingual `small` model first (no conversion step); a fine-tuned
  model is a config change later.
- `notes/` is git-ignored; nothing is deleted automatically.

## Left to the builder
Module layout inside `server/`, exact prompt wording, page styling (follow DESIGN.md),
how the CLI is invoked (script vs `python -m`), test clip creation.

## Open items
- Real Hindi recordings for testing; native-speaker check of Hindi output.
- Whether `qwen2.5:3b` is good enough at Hindi extraction, measured on real clips.
- Next record types (stock pick-up) and stage 4, after the mentor sees this.
