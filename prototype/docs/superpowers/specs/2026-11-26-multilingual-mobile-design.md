# Multilingual mobile dictation (English, Telugu, Hindi): design

Date: 2026-11-26 · Status: superseded by 2026-11-28-voice-records-toolkit-design.md

## Why
The prototype is being turned into a dictation tool for a community where most people
do not speak English. They need to speak **Telugu, Hindi or English and get text back in
the same language** (no translation), on their **phones**, through **a web page**.
The end goal (assigned) is a hosted service usable from anywhere; **this step is a local
web version** that runs on the laptop, built so it can be hosted later without a rewrite.

## Goals
- Same-language dictation for `en`, `te`, `hi`: Telugu in Telugu script, Hindi in Devanagari.
- A phone-first page: pick language → tap mic → speak → editable text → Copy / Share.
- Works on the laptop browser (localhost) and on a real phone over home Wi-Fi.
- Existing English behaviour, the SDK, the Chrome extension and all current tests keep working.

## Non-goals (this step)
- Public hosting, accounts/login, GPU, scaling, cost work.
- Translation between languages.
- Training our own models (we use published fine-tuned ones).
- Typing directly into other phone apps (browsers can't; Copy/Share covers it).
- Code-mixed speech (Telugu+English, Hinglish) — test it, but no special handling.

## Anti-goals (would be a failure even if it "works")
- Telugu/Hindi coming back in English letters or translated to English.
- The AI cleanup "fixing" correct Telugu/Hindi into wrong text.
- A page a non-English reader can't find their way around (language names must be in
  their own script; the main flow must not need reading English).

## Constraints
- CPU-only laptop (WSL2); current English latency ~2 s ASR + ~2 s cleanup.
- Browsers only allow the microphone on `localhost` or HTTPS → phone testing needs HTTPS.
- Must stay deployable later: no laptop-only assumptions baked into the page (server URL
  comes from the page's own origin).

## Approaches considered
| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | One specialist model per language, loaded on first use | Best Telugu/Hindi accuracy at CPU-friendly size; 3 model downloads, up to ~3× memory |
| B | One multilingual `large-v3-turbo` for all, language forced | One model, but ~3–5× slower on CPU and weaker Telugu |
| C | Whisper in the phone browser (transformers.js) | No server, but huge downloads, slow on cheap phones, a rewrite |

Chosen by the user: **A**, because it gives the best Telugu/Hindi on modest hardware and
slots into the existing server.

## Design

### 1. Models (server/pipeline.py)
| Language | Default model | Override env var |
|---|---|---|
| `en` | `small.en` (current) | `ASR_MODEL_EN` (falls back to existing `ASR_MODEL`) |
| `te` | `models/whisper-telugu-small-ct2` (from `vasista22/whisper-telugu-small`) | `ASR_MODEL_TE` |
| `hi` | `models/whisper-hindi-small-ct2` (from `vasista22/whisper-hindi-small`) | `ASR_MODEL_HI` |

- `Pipeline` keeps a dict of loaded models and loads one the first time its language is
  used (guarded by a lock so two requests don't load it twice). English is loaded at
  startup as today, so first English use stays fast.
- `language` missing or not one of en/te/hi → treated as `en` (keeps the SDK/extension
  behaviour unchanged). Whisper is always called with the language forced, never auto-detect.
- One transcription at a time across all languages (existing `model_lock`) — a CPU
  can't run two well in parallel anyway.
- A missing Telugu/Hindi model folder gives the client a clear error message
  ("Telugu model not installed — run tools/fetch-models.sh"), not a crash.

### 2. Model setup script (tools/fetch-models.sh)
Downloads the two Hugging Face models and converts them to faster-whisper format with
the `ct2-transformers-converter` already in the venv (`--quantization int8`, copying the
tokenizer/preprocessor files). Output goes in `prototype/models/`, which is git-ignored.
Safe to re-run (skips models already converted).

### 3. Cleanup per language
- English: AI cleanup on by default, as today.
- Telugu/Hindi: **cleanup off** on the server side regardless of what the client sends
  (the 1.5B model is not trustworthy in these languages). Exact replacements/snippets
  still apply. Can be revisited later with a bigger multilingual model.

### 4. Phone page (server/static/app.html, served at `/app`)
```
┌───────────────────────────────┐
│ [ తెలుగు ] [ हिंदी ] [ English ] │  big buttons, own script, choice remembered
│ ┌───────────────────────────┐ │
│ │ text appears here (editable)│ │  live preview while speaking, final text after
│ └───────────────────────────┘ │
│            ( 🎤 )             │  tap start / tap stop; clear recording state
│      [ కాపీ ]   [ షేర్ ]        │  Copy / Share labels in the chosen language
└───────────────────────────────┘
```
- Uses the existing SDK (`/sdk.js`) and protocol; sends `language` in `init`. The SDK
  already exposes `LocalDictation.start()/stop()` (the desktop page's mic button uses them),
  so the phone's tap-to-talk needs no SDK changes; the language is set on
  `LocalDictation.config.language` before `start()`.
- Server URL derived from the page's own address (`ws://` or `wss://` + same host), so the
  same page works on localhost, Wi-Fi HTTPS and a future hosted domain.
- Short UI strings (buttons, "listening…", errors) translated for te/hi/en.
  Translations are my best effort and **need checking by a native speaker**.
- New dictation appends to the text box; Copy uses the clipboard API, Share uses the
  Web Share API (falls back to Copy where Share isn't supported).
- Installable on the home screen: a small web manifest + icon. (No offline service
  worker — it needs the server anyway.)
- Existing desktop demo page at `/` stays as is.

### 5. Phone testing over Wi-Fi (HTTPS mode)
- `HTTPS=1` env var: server makes (once) a self-signed certificate in `prototype/certs/`
  (git-ignored) using `openssl`, listens on `0.0.0.0` with TLS, and prints the laptop's
  LAN address to open on the phone. The phone shows a one-time "not secure" warning.
- In HTTPS mode the allowed origins include `https://<lan-ip>:<port>`.
- Without `HTTPS=1`, behaviour is unchanged (127.0.0.1 only).
- WSL2 note: this laptop's WSL uses NAT networking (WSL address 172.30.x.x, no
  `.wslconfig`), so the phone reaches Windows, not WSL. The README gives the one-line
  Windows `netsh interface portproxy` command (run as admin) plus the firewall rule, and the
  server prints the Windows LAN address to open, not the WSL one.

### 6. Tests
- Unit tests (fake pipeline, existing style): language routing (te/hi/en/unknown→en),
  lazy load happens once, cleanup skipped for te/hi, missing-model error message.
- Real smoke test per language with a short clip: English uses the existing sample;
  Telugu and Hindi clips — **we need real recordings** (FLEURS test clips can be used to
  start; a native speaker's own recording is the real check).
- Browser e2e: `/app` loads, language buttons switch and persist, Copy works.

## Left to the builder
File/function naming, exact UI styling (follow DESIGN.md), the PWA icon, the precise
error wording, and how the openssl call is made.

## Open items
- Native-speaker review of the Telugu/Hindi UI strings and of real transcription quality.
- Hosting choice and budget (next step, after this works locally).
