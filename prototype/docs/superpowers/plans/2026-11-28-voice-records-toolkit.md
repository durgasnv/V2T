# Voice Records Toolkit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Capture voice notes as named, timestamped files; transcribe them (English, Hindi); convert the transcript into a validated record of a chosen type (`gate_entry`, `expense`), via a CLI, an HTTP API and a `/notes` page.

**Architecture:** Three stage modules with file-based hand-off: `notes.py` (store: WAV + JSON sidecar per note), `pipeline.py` (per-language Whisper + shared Ollama call), `records.py` (schema files → Ollama JSON-schema extraction → code validation). `voicekit.py` orchestrates the stages and is the CLI; `notes_api.py` exposes the same `Toolkit` over HTTP on the existing server.

**Tech Stack:** Python 3.12, FastAPI, faster-whisper, PyAV 19 (bundled with faster-whisper), Ollama 0.30.8 `/api/chat` with `format`, vanilla JS, pytest, playwright-core 1.56.1.

**Spec:** `docs/superpowers/specs/2026-11-28-voice-records-toolkit-design.md`

## Global Constraints

- All paths below are relative to `prototype/`. Run Python as `.venv/bin/python`.
- Everything runs locally: Whisper on CPU, Ollama at `LLM_URL` (default `http://127.0.0.1:11434/api/chat`). No network services added.
- Languages: exactly `en` and `hi`. Language is always forced, never auto-detected, for notes.
- ASR models: `en` → `ASR_MODEL_EN` (falls back to `ASR_MODEL`, default `small.en`); `hi` → `ASR_MODEL_HI` (default `small`).
- LLM: `LLM_MODEL` (default `qwen2.5:3b`) with fallback on HTTP 404 to `LLM_FALLBACK_MODEL` (default `qwen2.5:1.5b`); temperature 0.
- Records are extracted from the **raw** transcript; the dictation cleanup step is never applied to notes.
- Audio stored as 16 kHz mono PCM16 WAV; never modified after capture.
- Notes root: `NOTES_DIR` (default `prototype/notes/`, already git-ignored). Note id: `YYYY-MM-DD/HHMMSS-<type>-<lang>`, `-2`, `-3`… on clash.
- A field the speaker didn't say stays `null` and is flagged; `capture_time` fields are filled by code from `captured_at`, never by the model.
- The existing dictation page `/`, WebSocket `/v1/dictate`, SDK, extension and their 16 tests must keep passing unchanged.

## Review Focus

1. **Extension mode leaks notes.** With `ALLOWED_ORIGINS="*"` any website may use the dictation socket; the notes API (names, phone numbers) must still accept only the server's own origins. → Task 5 test `test_notes_api_rejects_foreign_origin_even_in_extension_mode`.
2. **Hostile/malformed note ids** (`../../etc/passwd`, `x/y`) must give "not found", never touch files outside the notes root. → Task 2 `test_rejects_bad_ids`, Task 5 `test_bad_id_is_404`.
3. **Silent or empty recording** (transcript `""`): record is `needs_review` with every required field "not said", and the LLM is not called. → Task 3 `test_empty_transcript_skips_model`.
4. **Model returns messy values**: `"₹400"`, `"४००"`, `"1,200"`, `"four hundred"`, extra keys, or non-JSON → numbers converted where possible, otherwise flagged; extra keys dropped; non-JSON becomes a stored error, not a crash. → Task 3 `test_number_normalisation`, `test_non_json_raises`, Task 4 `test_extract_failure_is_stored`.
5. **Ollama is off**: capturing and transcribing still succeed and are saved; the record holds `{"error": ...}` and the API still returns 200 with the note. → Task 4 `test_extract_failure_is_stored`, Task 5 `test_post_note_with_llm_down`.

---

### Task 1: Per-language ASR and shared Ollama call

**Files:**
- Modify: `server/pipeline.py`
- Test: `tests/test_pipeline_lang.py`

**Interfaces:**
- Produces:
  - `ASR_MODELS: dict[str, str]` = `{"en": os.getenv("ASR_MODEL_EN", ASR_MODEL), "hi": os.getenv("ASR_MODEL_HI", "small")}`
  - `Pipeline.__init__(self, asr_model: str = ASR_MODEL, loader: Callable[[str], Any] | None = None)` — `loader(name)` returns a WhisperModel-like object; default builds `WhisperModel(name, device=ASR_DEVICE, compute_type=ASR_COMPUTE_TYPE)`. `self.asr` stays the dictation model.
  - `Pipeline.transcribe_language(self, pcm: bytes, language: str) -> tuple[str, str]` → `(text, model_name)`. Raises `ValueError("unsupported language: xx")` for anything not in `ASR_MODELS`. Loads each model once, lazily, under a `threading.Lock`; reuses `self.asr` when `ASR_MODELS[language] == asr_model`. Calls `model.transcribe(audio, language=language, beam_size=ASR_BEAM, vad_filter=True, condition_on_previous_text=False)`. All Whisper calls on the instance (including existing `transcribe`) hold one `threading.Lock`.
  - `async def ollama_chat(messages: list[dict], fmt: dict | None = None, num_predict: int = 256) -> tuple[str, str]` → `(content, model_used)`; the 404 → fallback logic moves here from `Pipeline.cleanup`, which now calls it. Raises on HTTP error.

- [ ] **Step 1: Write failing tests** with a fake loader recording `(name)` calls and a fake model whose `transcribe` returns `([Seg(" नमस्ते ")], None)` and records kwargs:
  - `test_routes_languages_to_models`: `Pipeline("small.en", loader=fake)`; `transcribe_language(pcm, "hi")` returns `("नमस्ते", "small")`; kwargs `language == "hi"`.
  - `test_models_load_once`: two `"hi"` calls → loader called with `"small"` exactly once; `"en"` call does not load again (reuses `small.en`).
  - `test_unknown_language_rejected`: `pytest.raises(ValueError, match="unsupported language: ta")`.
  - `test_ollama_chat_passes_format_and_falls_back`: monkeypatch `pipeline.httpx.AsyncClient` (same fake as `test_cleanup_falls_back_when_preferred_model_is_missing`); assert first request json has `"format" == {"type": "object"}`, result `== ("{}", LLM_FALLBACK_MODEL)` when the preferred model 404s.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_pipeline_lang.py -q` → FAIL (`transcribe_language`/`ollama_chat` missing).
- [ ] **Step 3: Implement** the interfaces above in `server/pipeline.py`. `ollama_chat` sends `fmt` as `"format"` only when not `None`.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests -q` → all pass (16 old + 4 new).
- [ ] **Step 5: Commit** `feat: per-language ASR models and shared Ollama call`.

### Task 2: Note store

**Files:**
- Create: `server/notes.py`
- Test: `tests/test_notes.py`

**Interfaces:**
- Produces:
  - `LANGUAGES = ("en", "hi")`; `ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}/\d{6}-[a-z_]+-[a-z]{2}(-\d+)?$")`
  - `class NoteNotFound(KeyError)`
  - `class NoteStore(root: Path)`:
    - `save_audio(pcm: bytes, record_type: str, language: str, captured_at: datetime | None = None) -> dict` — `captured_at` defaults to `datetime.now().astimezone()`; writes `<id>.wav` and `<id>.json` with keys `id, captured_at` (ISO, `timespec="seconds"`, with offset), `record_type, language, audio_seconds` (2 decimals). Returns the sidecar.
    - `load(note_id: str) -> dict`; `update(note_id: str, key: str, value) -> dict` (replaces only that key; write to temp file then `os.replace`); `set_fields(note_id, **values) -> dict` (same, several top-level keys); `read_pcm(note_id) -> bytes`; `audio_path(note_id) -> Path`.
    - `list(date: str | None = None, status: str | None = None) -> list[dict]` newest first; `status` matches `sidecar["record"]["status"]`.
    - Any id not matching `ID_RE` or not on disk → `NoteNotFound`.
  - `decode_to_pcm16(source: Path | bytes) -> bytes` — PyAV open (bytes via `io.BytesIO`), `av.AudioResampler(format="s16", layout="mono", rate=16000)`, concatenates frames (flush at end). Raises `ValueError("could not decode audio")` on failure.

- [ ] **Step 1: Write failing tests** (use `tmp_path`):
  - `test_save_names_and_sidecar`: `save_audio(b"\0\0"*16000, "gate_entry", "hi", datetime(2026,11,28,9,42,15,tzinfo=IST))` → id `"2026-11-28/094215-gate_entry-hi"`, `audio_seconds == 1.0`, `captured_at == "2026-11-28T09:42:15+05:30"`, WAV readable by `wave` as 16000 Hz/1 ch/2 bytes.
  - `test_same_second_gets_suffix`: second save with same args → id ends `-gate_entry-hi-2`.
  - `test_update_keeps_other_keys`: `update(id, "transcript", {...})` then `update(id, "record", {...})` → both present, original keys unchanged.
  - `test_rejects_bad_ids`: `load("../../etc/passwd")`, `load("2026-11-28/nope")`, `read_pcm("x/y")` → `NoteNotFound`.
  - `test_list_filters`: three notes on two dates, one with `record.status == "needs_review"` → `list(date=...)` and `list(status="needs_review")` return the right ids, newest first.
  - `test_decode_resamples_to_16k`: write a 1 s 48 kHz stereo WAV with `wave`; `len(decode_to_pcm16(path)) ` within 2% of `32000`; `decode_to_pcm16(b"junk")` raises `ValueError`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_notes.py -q` → FAIL (module missing).
- [ ] **Step 3: Implement** `server/notes.py` per the interfaces.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests -q` → all pass.
- [ ] **Step 5: Commit** `feat: voice note store (wav + json sidecar)`.

### Task 3: Record schemas, extraction and validation

**Files:**
- Create: `schemas/gate_entry.json`, `schemas/expense.json`, `server/records.py`
- Test: `tests/test_records.py`

**Interfaces:**
- Consumes: `ollama_chat` (Task 1) as the default `chat`.
- Schema file shape (data, copy field lists exactly):
  ```json
  {"name": "gate_entry", "version": 1,
   "title": {"en": "Gate entry", "hi": "गेट एंट्री"},
   "fields": [{"name": "visitor_name", "description": "...", "type": "string", "required": true, "source": "spoken"}],
   "examples": [{"language": "en", "transcript": "...", "fields": {...}}, {"language": "hi", ...}]}
  ```
  - `gate_entry` fields: `visitor_name` (string, required), `flat` (string, required), `purpose` (string), `phone` (string, `"pattern": "^[6-9]\\d{9}$"`, `"digits_only": true`), `time_in` (`"source": "capture_time"`).
  - `expense` fields: `amount` (number, required, description says rupees), `purpose` (string, required), `paid_to` (string), `paid_at` (`capture_time`). Titles `"Expense"` / `"खर्च"`.
  - One `en` and one `hi` example per schema (e.g. `"रमेश फ्लैट सात सौ ग्यारह के लिए आए हैं"` → `{"visitor_name": "रमेश", "flat": "711", "purpose": null, "phone": null}`).
- Produces:
  - `SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "schemas"`
  - `load_schemas(directory: Path = SCHEMAS_DIR) -> dict[str, dict]` — raises `ValueError` naming the file for unknown `type` (allowed `string|integer|number`), unknown `source` (`spoken|capture_time`), duplicate field names, or `name` ≠ file stem.
  - `ollama_format(schema: dict) -> dict` — `{"type": "object", "properties": {name: {"type": [t, "null"], "description": d}}, "required": [all spoken names]}`; capture_time fields excluded.
  - `build_extraction_messages(transcript: str, schema: dict, language: str) -> list[dict]` — system prompt with field descriptions and the rules: copy values as said; `null` when not said; never guess; numbers as digits (`सात सौ ग्यारह → 711`); keep names in the spoken script. Then the example for `language` as a user/assistant pair (assistant content = `json.dumps(fields, ensure_ascii=False)`), then the transcript.
  - `validate(raw: dict, schema: dict, transcript: str, captured_at: str) -> tuple[dict, list[str]]` — returns every schema field (unknown keys dropped). Problem strings exactly: `"<f>: not said"` (required and null/blank), `"<f>: not a number"`, `"<f>: invalid format"`, `"<f>: not found in transcript"`. Numbers: strip `₹`, `Rs`, commas, spaces; map Devanagari digits `०-९`; `int`/`float` per type. `digits_only`: strip non-digits before the pattern check. Transcript check: only string values containing a letter, compared case-folded with punctuation and whitespace collapsed.
  - `async def extract_record(transcript: str, schema: dict, language: str, captured_at: str, chat=ollama_chat) -> dict` → `{"fields", "status": "complete"|"needs_review", "problems", "model", "ms", "at", "schema_version"}`. Empty/blank transcript → no `chat` call, `model: None`. Content that isn't a JSON object → `ValueError("model did not return JSON")`.

- [ ] **Step 1: Write failing tests** (fake `chat` returns a canned JSON string and records calls):
  - `test_shipped_schemas_load`: `set(load_schemas()) == {"gate_entry", "expense"}`; a temp schema with `"type": "date"` raises `ValueError` mentioning its filename.
  - `test_ollama_format_excludes_capture_time`: for `gate_entry`, properties keys `== {"visitor_name","flat","purpose","phone"}`, `properties["flat"]["type"] == ["string", "null"]`.
  - `test_extraction_prompt_has_descriptions_and_language_example`: Hindi messages contain the `visitor_name` description and `"रमेश"`; the last message contains the transcript.
  - `test_validate_missing_required_and_capture_time`: raw `{"visitor_name": "Ramesh", "flat": None, "purpose": None, "phone": None, "extra": 1}`, transcript `"Ramesh has come"` → `fields["time_in"] == captured_at`, `"extra" not in fields`, problems `== ["flat: not said"]`.
  - `test_number_normalisation`: expense with amount `"₹400"` → `400`; `"४००"` → `400`; `"1,200"` → `1200`; `"four hundred"` → problem `"amount: not a number"`.
  - `test_phone_pattern`: `"98765 43210"` → `"9876543210"`, no problem; `"12345"` → `"phone: invalid format"`.
  - `test_invented_name_flagged`: name `"Suresh"`, transcript `"Ramesh has come for flat 711"` → `"visitor_name: not found in transcript"`; flat `"711"` not flagged.
  - `test_empty_transcript_skips_model`: `extract_record("  ", gate, "en", ts, chat=fake)` → fake not called, `status == "needs_review"`, problems include `"visitor_name: not said"` and `"flat: not said"`.
  - `test_extract_complete_record`: fake returns `{"visitor_name":"Ramesh","flat":"711","purpose":"parcel","phone":null}` for `"Ramesh has come for flat 711 with a parcel"` → `status == "complete"`, `model` is the fake's model name, `schema_version == 1`, fake received `fmt == ollama_format(gate)`.
  - `test_non_json_raises`: fake returns `"Sure! Here it is"` → `pytest.raises(ValueError, match="did not return JSON")`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_records.py -q` → FAIL.
- [ ] **Step 3: Write the two schema files and implement `server/records.py`.**
- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests -q` → all pass.
- [ ] **Step 5: Commit** `feat: record schemas, extraction and validation`.

### Task 4: Toolkit and `voicekit` CLI

**Files:**
- Create: `server/voicekit.py`
- Test: `tests/test_voicekit.py`

**Interfaces:**
- Consumes: `NoteStore`, `decode_to_pcm16`, `LANGUAGES` (Task 2); `load_schemas`, `extract_record` (Task 3); a transcriber with `transcribe_language(pcm, language) -> (text, model)` (Task 1).
- Produces:
  - `class Toolkit(store: NoteStore, transcriber, schemas: dict[str, dict], chat=ollama_chat)`:
    - `capture(pcm: bytes, record_type: str, language: str, captured_at: datetime | None = None) -> dict` — `ValueError` for unknown type / language.
    - `async transcribe(note_id: str) -> dict` — runs the transcriber in `asyncio.to_thread`; stores `transcript = {"text", "model", "ms", "at"}`, or `{"error": "<Type>: msg"}` on failure. Returns the sidecar.
    - `async extract(note_id: str, record_type: str | None = None) -> dict` — with `record_type`, first sets the sidecar's `record_type` (id unchanged). No transcript text → `record = {"error": "no transcript"}`. Any exception from `extract_record` → `record = {"error": "<Type>: msg"}`.
    - `async run(pcm, record_type, language, captured_at=None) -> dict` — capture, transcribe, extract.
    - `pending(stage: str) -> list[str]` — ids lacking `"transcript"` (stage `transcribe`) or having transcript text but no `"record"` (stage `extract`).
  - `main(argv: list[str] | None = None, toolkit: Toolkit | None = None) -> int` with argparse subcommands `capture <file> --type --lang [--at ISO]`, `transcribe <id>|--all-pending`, `extract <id>|--all-pending [--type]`, `run <file> --type --lang [--at]`, `show <id>`, `list [--date] [--status]`. Prints the id (capture), the sidecar as indented JSON with `ensure_ascii=False` (show/run), or one line per note `id  status  transcript[:60]` (list). Bad input → message on stderr, exit 2. Without `toolkit`, builds the real one (`NoteStore(Path(os.getenv("NOTES_DIR", <prototype>/notes)))`, `Pipeline()`, `load_schemas()`). Runnable as `.venv/bin/python server/voicekit.py …`.

- [ ] **Step 1: Write failing tests** with `FakeTranscriber` (returns `("Ramesh has come for flat 711", "fake-asr")`) and fake chat:
  - `test_run_writes_all_stages`: `asyncio.run(tk.run(pcm, "gate_entry", "en"))` → sidecar has `transcript.text`, `record.fields.flat == "711"`, and reloading from disk gives the same.
  - `test_capture_rejects_unknown_type_and_language`: `"stock"` and `"ta"` → `ValueError`.
  - `test_extract_failure_is_stored`: chat raises `httpx.ConnectError("down")` → `record == {"error": "ConnectError: down"}`, `transcript` still present.
  - `test_transcribe_failure_is_stored`: transcriber raises `ValueError("unsupported language: hi")` → `transcript["error"]` contains it; later `extract` stores `{"error": "no transcript"}`.
  - `test_reextract_with_other_type`: after run as `gate_entry`, `extract(id, "expense")` → `record_type == "expense"`, `id` unchanged, record fields are the expense fields.
  - `test_cli_capture_list_show`: `main(["capture", wav, "--type", "expense", "--lang", "en", "--at", "2026-11-28T10:00:00+05:30"], toolkit=tk)` → 0 and stdout id `2026-11-28/100000-expense-en`; `main(["transcribe", "--all-pending"], tk)` then `main(["list"], tk)` shows the id; `main(["show", "bad"], tk) == 2`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_voicekit.py -q` → FAIL.
- [ ] **Step 3: Implement `server/voicekit.py`.**
- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests -q` → all pass.
- [ ] **Step 5: Commit** `feat: voicekit toolkit and CLI`.

### Task 5: Notes HTTP API

**Files:**
- Create: `server/notes_api.py`
- Modify: `server/server.py` (`create_app` gains `toolkit: Toolkit | None = None`, `notes_origins: set[str] | None = None`; `main()` builds the toolkit and passes `notes_origins = {http://localhost:<port>, http://127.0.0.1:<port>} ∪ explicit ALLOWED_ORIGINS entries`, never `*`)
- Test: `tests/test_notes_api.py`

**Interfaces:**
- Consumes: `Toolkit` (Task 4), `NoteNotFound`, `decode_to_pcm16` (Task 2).
- Produces: `add_notes_routes(app: FastAPI, toolkit: Toolkit, allowed_origins: set[str]) -> None`, routes:
  - `POST /v1/notes?type=&lang=` — body is audio (any format PyAV decodes); max 20 MB → 413; undecodable → 400; under 0.3 s → 400 `"recording too short"`; unknown type/lang → 400. Runs all stages; returns the sidecar (200 even if `record.error`).
  - `GET /v1/notes?date=&status=` → list; `GET /v1/notes/{date}/{name}` → sidecar; `GET /v1/notes/{date}/{name}/audio` → `audio/wav`; `POST /v1/notes/{date}/{name}/transcribe`; `POST /v1/notes/{date}/{name}/extract?type=`. `NoteNotFound` → 404.
  - `GET /v1/record-types` → `[{"name", "title", "fields": [{"name","required","source"}]}]`.
  - Every route: if an `Origin` header is present and not in `allowed_origins` → 403. (No header — CLI/curl on localhost — is allowed.)

- [ ] **Step 1: Write failing tests** (`TestClient(create_app(FakePipeline(), allowed_origins=set(), partials=False, toolkit=tk, notes_origins={"http://127.0.0.1:8765"}))`, a WAV built with `wave`):
  - `test_post_note_runs_all_stages`: POST 1 s WAV `?type=gate_entry&lang=en` with `Origin: http://127.0.0.1:8765` → 200, `record.fields.flat == "711"`; then `GET /v1/notes/<id>` equal; `/audio` content-type `audio/wav`.
  - `test_notes_api_rejects_foreign_origin_even_in_extension_mode`: same app (dictation origins empty = any) → POST and GET with `Origin: https://evil.example` → 403.
  - `test_bad_input`: `type=stock` → 400; body `b"junk"` → 400; 0.1 s WAV → 400 with `"recording too short"`.
  - `test_bad_id_is_404`: `GET /v1/notes/2026-11-28/..%2F..%2Fsecret` and `/v1/notes/x/y` → 404.
  - `test_post_note_with_llm_down`: chat raises → 200, `transcript.text` present, `"error" in record`.
  - `test_record_types`: names `{"gate_entry","expense"}`, `gate_entry` title has `"hi"`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_notes_api.py -q` → FAIL.
- [ ] **Step 3: Implement `server/notes_api.py` and wire it in `server/server.py`.**
- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests -q` → all pass (old dictation tests untouched).
- [ ] **Step 5: Commit** `feat: notes HTTP API`.

### Task 6: `/notes` page

**Files:**
- Create: `server/static/notes.html`, `tests/notes_e2e.mjs`
- Modify: `server/server.py` (routes `GET /notes` → `notes.html`, `GET /pcm16-worklet.js` → `extension/pcm16-worklet.js`, `application/javascript`)
- Test: `tests/test_notes_api.py` (add `test_serves_notes_page`)

**Interfaces:**
- Consumes: the Task 5 routes.
- Page behaviour: record-type buttons from `/v1/record-types` (title in the chosen language); language buttons `English` / `हिंदी` (choice in `localStorage`, wrapped in try/catch); one large hold-to-record button (pointer down/up, plus holding Space); on release builds a 16 kHz mono WAV from the worklet's PCM16 frames and POSTs it; shows "Transcribing…", then the transcript and a field table where fields named in `problems` are highlighted with the problem text; `record.error` shown as a notice. Below: today's notes (`GET /v1/notes?date=<today>`), newest first, each with `<audio controls>`, type, status. Styling follows the existing `index.html` tokens (light/dark).

- [ ] **Step 1: Write failing test** `test_serves_notes_page`: `GET /notes` contains `"Voice notes"` and `"/v1/record-types"`; `GET /pcm16-worklet.js` contains `"registerProcessor"`.
- [ ] **Step 2: Run** it → FAIL (404).
- [ ] **Step 3: Implement the routes and `notes.html`.**
- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests -q` → all pass.
- [ ] **Step 5: Write `tests/notes_e2e.mjs`** modelled on `tests/browser_e2e.mjs`: Chromium with `--use-fake-ui-for-media-stream --use-fake-device-for-media-stream --use-file-for-fake-audio-capture=tests/gate_en.wav` (clip from Task 7; write the test now, run it in Task 7), open `http://127.0.0.1:8765/notes`, choose Gate entry + English, hold the button 6 s, wait ≤60 s for the field table; checks: transcript contains `711`, `flat` row shows `711`, today's list has one more entry, its audio element has a `src`. Prints `N/N checks`.
- [ ] **Step 6: Commit** `feat: voice notes page`.

### Task 7: Real clips, smoke test, README

**Files:**
- Create: `tests/gate_en.wav`, `tests/expense_en.wav` (via `powershell.exe -File tests/make_sample.ps1 -Text "..." -Name ...`), `tests/smoke_notes.py`
- Modify: `README.md` (prototype) — new "Voice notes toolkit" section

- [ ] **Step 1: Make clips:** `"Ramesh has come for flat 711 to deliver a parcel. His number is 9876543210."` → `gate_en.wav`; `"Paid rupees 400 for auto fare to Suresh."` → `expense_en.wav`.
- [ ] **Step 2: Write `tests/smoke_notes.py`** against the running server (`httpx`, `Origin: http://127.0.0.1:8765`): POST each clip; PASS when gate record has `flat == "711"`, `"ramesh" in visitor_name.lower()`, `phone == "9876543210"`, and expense has `amount == 400`. If `tests/gate_hi.wav` / `tests/expense_hi.wav` exist, POST with `lang=hi` and print transcript + record (no assertions). Print timings. Exit 1 on any failed check.
- [ ] **Step 3: Run** `ollama pull qwen2.5:3b` (if missing), start `.venv/bin/python server/server.py`, then `.venv/bin/python tests/smoke_notes.py` → PASS; record the timings. Then `node tests/notes_e2e.mjs ~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome` → all checks pass. If extraction fails a check, fix the prompt/examples (not the assertions) and re-run.
- [ ] **Step 4: CLI check:** `.venv/bin/python server/voicekit.py run tests/expense_en.wav --type expense --lang en` prints a record with `amount: 400`; `… list` shows it.
- [ ] **Step 5: README:** what the toolkit is (3 stages), the notes folder layout, CLI commands, `/notes` page, record schema format and how to add a type, env vars (`ASR_MODEL_EN`, `ASR_MODEL_HI`, `NOTES_DIR`), the Hindi caveat (small model, needs real recordings), and the measured timings.
- [ ] **Step 6: Run** `.venv/bin/python -m pytest tests -q` → all pass.
- [ ] **Step 7: Commit** `test: notes smoke test and clips; docs: toolkit README`.
