# Local Dictation: a Wispr Flow–style prototype

Hold **Ctrl + Shift + Space** in any text box, speak, and release. Your words are typed at the cursor.
Everything runs **on this computer**: speech recognition (Whisper) and cleanup (a small local AI via Ollama).

```
 Browser                                   This PC (127.0.0.1:8765)
 ┌──────────────────────────┐  WebSocket  ┌─────────────────────────────────────┐
 │ local-dictation.js       │  ─────────► │ server.py                           │
 │  hotkey → mic → 16 kHz   │  audio      │  1. Whisper small.en  (speech→text) │
 │  audio frames (40 ms)    │             │  2. Ollama qwen2.5:1.5b (cleanup)   │
 │  types result at cursor  │ ◄─────────  │                                     │
 └──────────────────────────┘  text       └─────────────────────────────────────┘
```

## Folder map

| Path | What it is |
|---|---|
| `server/server.py` | The local server: receives audio, returns text |
| `server/pipeline.py` | The two AI steps: Whisper (speech→text) and Ollama (cleanup) |
| `server/static/index.html` | Demo page with the "what just happened" panel |
| `sdk/local-dictation.js` | The dictation script: hotkey, mic, sending, typing |
| `extension/` | Chrome extension that injects the same script into every website |
| `tests/` | Automated tests + an end-to-end smoke test |
| `DESIGN.md`, `docs/plan.md` | Design and build plan |

## One-time setup (WSL / Linux, Python 3.10+)

```bash
cd prototype
python3 -m venv .venv
.venv/bin/pip install -r server/requirements.txt
ollama pull qwen2.5:3b            # optional: the cleanup model (~2 GB)
```

If `qwen2.5:3b` is not installed, the server automatically falls back to `qwen2.5:1.5b`
(~1 GB), which is faster but occasionally changes pronouns. Set `LLM_MODEL` and
`LLM_FALLBACK_MODEL` to choose explicitly.

The first server start downloads the Whisper model (~480 MB). If the download stalls, start it with
`HF_HUB_DISABLE_XET=1`.

## Run

**One step:** double-click `start.bat` in Windows Explorer, or run `./start.sh` in WSL. It sets up
Python on the first run, starts Ollama if it isn't running, starts the server and opens the page.
Ctrl+C stops it. Options: `--extension` (let the Chrome extension use it on any site),
`--notes` (open the voice notes page).

Or by hand:

```bash
# Terminal 1: cleanup model (skip if Ollama already runs as a service)
ollama serve

# Terminal 2: dictation server
.venv/bin/python server/server.py               # demo page only
ALLOWED_ORIGINS="*" .venv/bin/python server/server.py   # also allow the extension on any site
```

Open **http://localhost:8765** in Chrome on Windows (WSL forwards `localhost` automatically).

## Install the extension (works on any website)

1. Run `./tools/sync-extension.sh` after any change to `sdk/local-dictation.js`.
2. Chrome → `chrome://extensions` → turn on **Developer mode** → **Load unpacked** → pick the `extension` folder.
3. Start the server with `ALLOWED_ORIGINS="*"`.
4. On any site, click in a text box and hold **Ctrl+Shift+Space**. Allow the microphone the first time; Chrome may also ask to allow access to "local network devices". Allow that too.

## Tuning and custom vocabulary

Server environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `ASR_MODEL` | `small.en` | Whisper model. Use `small` for auto-detect/multilingual, `large-v3-turbo` with a GPU. |
| `ASR_DEVICE` / `ASR_COMPUTE_TYPE` | `cpu` / `int8` | Set `cuda` / `float16` on an NVIDIA GPU. |
| `ASR_BEAM` | `5` | Beam search width; `1` is greedy. |
| `ASR_PROMPT_CHARS` | `500` | How much text before the cursor primes spelling/style. |
| `LLM_MODEL` | `qwen2.5:3b` | Cleanup model; falls back on HTTP 404. |
| `LLM_FALLBACK_MODEL` | `qwen2.5:1.5b` | Used when the preferred model is not pulled. |
| `LLM_TIMEOUT` | `60` | Seconds allowed for cleanup. |
| `SHARED_SECRET` | unset | Require `secret` in `init` — recommended in extension mode. |

Page/extension config (`window.LocalDictationConfig` before loading `/sdk.js`, or
`LocalDictation.config` afterwards):

```js
window.LocalDictationConfig = {
  language: null,              // omit/null = Whisper auto-detect
  cleanup: true,
  dictionary: ["Kubernetes", "Durga"],   // Whisper hotwords + exact spellings in cleanup
  style: "formal",             // casual | formal | genz
  editing: "medium",           // light | medium | heavy
  replacements: { "Monday": "Mon" },     // exact map applied after the model
  snippets: { ";mtg": "meeting" },       // exact expansion applied after the model
  secret: "same-as-server",    // if SHARED_SECRET is set
};
```

The demo page exposes **Custom words**, **Style** and **Editing** controls. Replacements and
snippets are deliberately exact string maps; the LLM handles fillers, false starts and punctuation.

## Tests

```bash
.venv/bin/python -m pytest tests -q        # protocol tests (fake AI, ~5 s)
.venv/bin/python tests/smoke_real.py       # real speech → text test (server must be running)
.venv/bin/python tests/smoke_real.py --messy   # shows raw vs cleaned on "um… no wait…" speech

# Browser test: real Chromium with a fake microphone playing tests/messy.wav
npm install && npx playwright-core install chromium     # one time
ALLOWED_ORIGINS=http://127.0.0.1:8000 .venv/bin/python server/server.py   # in another terminal
node tests/browser_e2e.mjs ~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome
```

## Voice records toolkit (voice note → text → record)

The same server also turns short voice notes into structured records: for example
*"Ramesh has come for flat 711"* becomes a gate entry `{visitor_name, meeting, flat, purpose, phone, time_in}`
and *"paid rupees 400 for auto fare"* becomes an expense `{amount, purpose, paid_to, paid_at}`.
It works in three separate stages, and each one can be re-run on its own:

| Stage | What it does | Output |
|---|---|---|
| 1 · Capture | Saves the raw recording with time, record type and language | `notes/<date>/<HHMMSS>-<type>-<lang>.wav` |
| 2 · Transcribe | Whisper, language forced (`en` → `small.en`, `hi` / `te` → Hindi- / Telugu-trained small), hinted with the record type | `"transcript"` in the `.json` next to it |
| 3 · Record | Local AI fills the record type's fields, then code checks them | `"record"`: fields, `complete` / `needs_review`, problems |

The record step never guesses: a field that wasn't said stays empty and is flagged, times come
from the recording, not the AI, and names that aren't in the transcript are flagged.
Dictation's "clean up" step is not used for records.

**Web page:** open **http://localhost:8765/notes**, pick the record type and language, hold the
button, speak, release. You see the transcript, the record (problem fields highlighted) and
today's notes with playback.

**Command line** (any audio file; run from `prototype/`):

```bash
.venv/bin/python server/voicekit.py run note.wav --type gate_entry --lang hi   # all 3 stages
.venv/bin/python server/voicekit.py capture note.m4a --type expense --lang en  # stage 1 → prints id
.venv/bin/python server/voicekit.py transcribe --all-pending                   # stage 2
.venv/bin/python server/voicekit.py extract <id> --type expense                # stage 3 (re-run, re-type)
.venv/bin/python server/voicekit.py list --status needs_review
.venv/bin/python server/voicekit.py show <id>
```

**Adding a record type** = adding a file `schemas/<name>.json` (no code). Each field has
`name`, `description` (shown to the AI), `type` (`string` / `integer` / `number`), `required`,
optional `pattern`, `digits_only` and `person` (a name: a value with digits in it is dropped), and `source` (`spoken`, or `capture_time` to fill it from
the recording time). Add `en`, `hi` and `te` examples (the AI sees the
English and Hindi ones for every note, the Telugu ones for Telugu notes; keep those to two) and `hints`: one short line per language with the words this kind of note
uses ("flat number, phone number"). Whisper gets the hint as context, which fixes mishearings
like "flag number" → "flat number"; add names or words your notes use often there too.
For Hindi, write numbers in the hint as digits ("फ्लैट नंबर 402"): a hint in words makes the
Hindi model spell numbers out ("दो जीरो वन"), which the record step then gets wrong.
See `schemas/gate_entry.json`. A gate entry works whether a guard describes the visitor
("Ramesh has come for flat 711") or the visitor speaks ("my name is Asha, I'm here to meet
Meera in flat 201"): `visitor_name` is the speaker, `meeting` is who they came to see.

**Settings:** `NOTES_DIR` (default `prototype/notes/`, git-ignored: notes contain names and phone
numbers), `NOTES_TZ` (e.g. `Asia/Kolkata`: **set this on WSL**, which runs in UTC even when Windows
doesn't), `ASR_MODEL_EN`, `ASR_MODEL_HI`, `ASR_MODEL_TE`, plus the `LLM_*` settings above. The notes API only
answers the server's own pages, even when `ALLOWED_ORIGINS="*"` is set for the extension.

**Hindi and Telugu:** run **`tools/fetch-models.sh` once** (`tools/fetch-models.sh telugu` for only
one). For Hindi it downloads the Hindi-trained Whisper
[`vasista22/whisper-hindi-small`](https://huggingface.co/vasista22/whisper-hindi-small) and converts
it for faster-whisper into `models/whisper-hindi-small-ct2` (~240 MB, git-ignored). The converter
needs PyTorch, so the script puts it in its own `models/.convert-venv` (~1 GB, safe to delete
afterwards). Without the model, Hindi notes fail with a message telling you to run the script.
On a real 24 s Hindi gate entry the general `small` model produced mostly garbage; this one got
the name, flat, purpose and sentence right in about 7 s. Long numbers spoken in Hindi can still
lose a digit, which the record step flags as `needs_review`. `ASR_MODEL_HI=small` switches back.

**Numbers said in English inside Hindi** ("मेरा फोन नंबर है nine six seven…") stop the Hindi model,
so Hindi notes also get a quick English pass that keeps **only the numbers** it hears (its words are
often invented on Hindi audio). The AI sees them next to the transcript, the checker accepts them,
and the page shows them under the transcript. Adds ~4–5 s.

**Telugu** works the same way, with
[`vasista22/whisper-telugu-small`](https://huggingface.co/vasista22/whisper-telugu-small) and the
English numbers pass. Two things differ, because the local AI turned "ఐదు వందల మూడు" (503) into flat 402:
number words are turned into digits by rules (`server/telugu.py`) before the AI sees them, and a
record is `needs_review` if it has any number that wasn't heard. Forms the rules don't know
stay in words, so they get flagged, not guessed. The saved transcript keeps what Whisper wrote.

**Everyday speech in Hindi and Telugu notes.** People say amounts the casual way, and the local AI
got them wrong without any warning: डेढ़ सौ (150) became 100, ढाई सौ (250) became 1300, साढ़े तीन सौ
(350) became 300, రెండొందల యాభై (250) became 50, and ఐదొందలు (500) / వెయ్యిన్నర (1500) were lost.
Now Hindi gets the same rules as Telugu (`server/hindi.py`: every number word up to 99, सौ/हज़ार/
लाख/करोड़, डेढ़/ढाई/साढ़े/सवा/पौने before a scale, डबल/ट्रिपल, English digits in Devanagari), and
Telugu also reads the short forms (రెండొందలు, ఐదొందలు) and "and a half" (వెయ్యిన్నర, రెండున్నర
వేలు). Both share one reader, `server/numwords.py`. Hindi notes are now checked as strictly as
Telugu ones. Words that only call out or show surprise (भैया, यार, అన్నా, రా, బాబోయ్, bro…) are
never kept as a name or reason on their own (`ADDRESS_WORDS` in `server/records.py`): "ऑटो वाले
भैया" stays, a lone "రా" doesn't. This is checked in code: telling the AI about these words made
it answer English notes in Hindi script.
On 25 made-up slang notes (text, not audio): every amount is right (was 3/12 Hindi, 5/13 Telugu
fully right; now 7/12 and 8/13). What is left is the AI mixing up who was paid with what for
("दूधवाले को", "పాల అబ్బాయికి"), or rewording the reason, which gets flagged.

**English inside Hindi and Telugu notes.** People switch to English for numbers and some words
("Uber driver को fifteen hundred दिए", "flat seven eleven"). The Hindi and Telugu models usually
write that English in their own script ("टू हंड्रेड फिफ्टी", "సెవెన్ ఇలెవెన్"). The rules used to
know only English 0-9, so "दो हज़ार फाइव हंड्रेड" (2500) became "2005 हंड्रेड", a wrong number the
checker would have accepted. Now both readers know English teens, tens, hundred and thousand in
their script (with common spellings) and in English letters, and pairs like "seven eleven" (711)
and "two fifty" (250). A name with digits in it ("number 9876543210", which the AI really gave as a
visitor) is dropped, so that note is now flagged. On 13 made-up mixed notes (text, not audio):
8 fully right (was 4) and every number right. The AI sometimes writes "डिलीवरी" back as
"delivery", which the checker flags, and still mixes up who was paid with what for.
On 16 public news-style clips (FLEURS `te_in`, 2026-12-13) about a third of words differed from the
reference, partly word spacing, and 5–6 of 8 numbers were right. It has **not been measured on real
gate or expense notes yet**: record `tools/eval_sentences_te.txt`, then run
`.venv/bin/python tools/asr_eval.py --lang te --models models/whisper-telugu-small-ct2 --show`.
A misheard number can still pass as complete if it is a valid number. A 7 s note took 13 s to
transcribe and 20 s to fill in as the first Telugu note after a start; later records took 6–13 s.

**Speed on this laptop (CPU):** speech-to-text 2–4 s for a 4–10 s English note, ~10–15 s for a 25 s
Hindi note (Hindi model + numbers pass) (`ASR_BEAM=1` is ~40% faster, slightly less careful); record ~5 s (English) to ~10 s (long Hindi note) with
`qwen2.5:3b`. The server loads every model in the background as it starts and asks Ollama to keep
the LLM in memory for `LLM_KEEP_ALIVE` (default `2h`), so the first note isn't slow either.

**Tests:** `.venv/bin/python tests/smoke_notes.py` (server running) checks real English clips;
`node tests/notes_e2e.mjs <chrome>` drives the `/notes` page with a fake microphone.

## 2-minute demo script for mentors

1. **The idea (15 s).** "Wispr Flow streams your voice to its cloud. I rebuilt the same flow so it runs entirely on my laptop. No internet, no audio leaves the machine."
2. **Demo page (45 s).** Open `http://localhost:8765`. Hold the keys and say:
   *"um so the meeting is on uh Tuesday at three no wait at four"*.
   Release. Point at the panel: step 2 shows the **raw** Whisper text with the "um"s, step 3 shows the **cleaned** text ("So the meeting is on Tuesday at 4."), with timings for each step.
3. **Toggle cleanup off, then add a custom word (15 s).** First dictate verbatim/faster. Then type `Kubernetes` into **Custom words**, set **Style** to formal, and dictate again to show context and vocabulary biasing.
4. **Any website (30 s).** Open Gmail, ChatGPT or any site with the extension, dictate into its text box. Same script, same server.
5. **How it maps to Wispr (15 s).** Same pipeline (16 kHz audio in 40 ms chunks → speech recognition → AI cleanup → type at cursor). The difference is where the AI runs: Wispr's cloud vs this PC.

**If something goes wrong live:** "Local server not reachable" means server.py isn't running. If cleanup shows "Skipped", Ollama isn't running, but the raw text still gets typed.

## Slang and Indian English (dictation)

Casual words like *gonna*, *y'all*, *innit*, *yaar*, *arre*, *na*, *prepone*, *lakh* broke in two places:
Whisper misheard them ("yaar" -> "you're", "arre" -> "or"), and the cleanup AI "corrected" them
("prepone" -> "postpone", "45 lakh" -> "4.5 lakh", "y'all" -> "you all"). Three fixes:

- **Whisper hint:** English dictation starts Whisper's prompt with one slang sentence
  (`ASR_SLANG_PROMPT`; set it to empty to turn off). A plain word list also worked but lost
  punctuation and spelled out numbers.
- **Cleanup rule + example:** keep slang exactly as said; never swap it for formal English.
- **Safety net:** if the cleaned text has a number the speaker never said, or lost a protected slang
  word (`SLANG_WORDS` / `SLANG_PHRASES` in `server/pipeline.py`), Whisper's text is used instead.

On 20 slang sentences (Windows US voice): cleanup kept the slang in 11/20 before and 20/20 after
(end to end). Bigger Whisper models (`medium.en`, `large-v3-turbo`) were only ~1% more accurate and
4-6x slower, so `small.en` stays. Not yet tested on real Indian-accented voices.

## Limits (prototype)

- CPU only: expect about 1–3 s for speech-to-text and 1–4 s for cleanup (`qwen2.5:3b` is slower than the 1.5b fallback).
- Browser only; system-wide dictation in desktop apps would need a native helper (as Wispr has).
- Default ASR model is English (`small.en`). For other languages set `ASR_MODEL=small` and `language: null` in the config.
- Live previews still re-transcribe a short trailing window; true incremental decoding is not implemented.
