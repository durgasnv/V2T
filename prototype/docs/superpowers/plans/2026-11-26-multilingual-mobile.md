> **Superseded** by `docs/superpowers/specs/2026-11-28-voice-records-toolkit-design.md` (2026-11-28). Do not execute.

# Multilingual Mobile Dictation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Same-language dictation for English, Telugu and Hindi through a phone-first web page, running locally and testable from a real phone over Wi-Fi.

**Architecture:** The server normalises the session language to `en|te|hi` and the `Pipeline` routes audio to one faster-whisper model per language, loading Telugu/Hindi on first use. A new `/app` page drives the existing SDK with tap-to-talk. An opt-in `HTTPS=1` mode serves the same app over TLS on the LAN.

**Tech Stack:** Python 3.12, FastAPI/uvicorn, faster-whisper (CTranslate2), Ollama (English cleanup only), vanilla JS + existing `sdk/local-dictation.js`, pytest, playwright-core.

**Spec:** `docs/superpowers/specs/2026-11-26-multilingual-mobile-design.md`

## Global Constraints
- Languages are exactly `en`, `te`, `hi`. Anything else (missing, `null`, `"ta"`, `"EN-us"`) → `en`.
- Whisper is always called with the language forced; never auto-detect.
- Default models: `en` = `ASR_MODEL_EN` or `ASR_MODEL` or `small.en`; `te` = `ASR_MODEL_TE` or `models/whisper-telugu-small-ct2`; `hi` = `ASR_MODEL_HI` or `models/whisper-hindi-small-ct2`. Relative paths resolve against `prototype/`.
- AI cleanup runs only for `en`; for `te`/`hi` it is skipped server-side whatever the client sends. Replacements/snippets still apply.
- `prototype/models/` and `prototype/certs/` are git-ignored.
- Without `HTTPS=1`, server behaviour is unchanged: binds `127.0.0.1`, plain HTTP.
- Existing `/`, `/sdk.js`, extension and current tests keep working (one existing test is intentionally changed in Task 1).
- UI language labels in their own script: `తెలుగు`, `हिंदी`, `English`.
- Commits: single-line conventional messages, no co-author trailer.
- Unit tests: `.venv/bin/python -m pytest tests -q` from `prototype/`.

## Review Focus
1. Person switches language between two dictations on the same page → second result uses the new language's model (Task 1 test `test_language_switch_between_sessions`).
2. A client sends an unsupported code like `"ta"` or `"EN"` → treated as English, no crash (Task 1 test `test_unknown_language_falls_back_to_english`).
3. Telugu chosen but its model was never downloaded → person sees a readable "not installed" error, server keeps serving English (Task 1 test `test_missing_model_reports_error_and_server_survives`).
4. Phone browser without Web Share (or desktop) → Share button falls back to copying (Task 4 e2e check `share falls back to copy`).
5. Phone page opened from the LAN address (`https://192.168.x.x:8765`) → WebSocket accepted although that origin isn't in the configured list (Task 2 test `test_same_origin_allowed_on_any_host`).

---

### Task 1: Per-language models and routing

**Files:**
- Modify: `server/pipeline.py` (config block at top; `class Pipeline`)
- Modify: `server/server.py` (`transcribe()`, `finish()` inside `create_app`)
- Modify: `tests/test_server.py:127-129` (replace `test_language_auto_detects_when_omitted`)
- Create: `tests/test_pipeline_models.py`

**Interfaces:**
- Produces (pipeline.py):
  - `LANGUAGES: tuple[str, ...] = ("en", "te", "hi")`
  - `CLEANUP_LANGUAGES: frozenset[str] = frozenset({"en"})`
  - `def normalize_language(value) -> str` — returns one of `LANGUAGES`, lower-casing and stripping first (`" TE "` → `"te"`), else `"en"`.
  - `def default_model_paths() -> dict[str, str]` — from env vars per Global Constraints; relative model dirs made absolute against `prototype/`.
  - `class ModelNotInstalled(RuntimeError)` with `language: str`; `str(e)` = `"{Name} model not installed. Run tools/fetch-models.sh"` where Name is `Telugu`/`Hindi`/`English`.
  - `Pipeline(model_paths: dict[str, str] | None = None, load_model: Callable[[str], Any] | None = None, preload: tuple[str, ...] = ("en",))` — `load_model` defaults to building a `WhisperModel(path, device=ASR_DEVICE, compute_type=ASR_COMPUTE_TYPE)`. Loads `preload` languages in `__init__`.
  - `Pipeline.model_for(language: str)` — returns the cached model, loading once under a `threading.Lock`. Before loading a non-`en` language whose path is a local path that doesn't exist, raise `ModelNotInstalled`.
  - `Pipeline.transcribe(pcm, language, prompt, hotwords=None) -> str` — same signature as today; uses `model_for(normalize_language(language))` and passes the normalised code as `language=`.
- Produces (server.py): `finish()` skips `pipeline.cleanup` when `normalize_language(init.get("language")) not in CLEANUP_LANGUAGES`; result messages gain `"language": <normalised code>`.
- Consumes: nothing new.

- [ ] **Step 1: Write failing pipeline tests** in `tests/test_pipeline_models.py`, using a fake `load_model` that records paths and returns an object whose `.transcribe(audio, **kw)` returns `([Seg("ok")], None)` and records `kw["language"]`:
  - `test_normalize_language`: `normalize_language(x)` for `"te"→"te"`, `" HI "→"hi"`, `None→"en"`, `"ta"→"en"`, `""→"en"`, `123→"en"`.
  - `test_only_english_loaded_at_start`: after `Pipeline(paths, fake)`, loads == `[paths["en"]]`.
  - `test_language_loaded_once_on_first_use`: two `transcribe(..., "te", ...)` calls → `paths["te"]` appears in loads exactly once; the model got `language="te"` both times.
  - `test_concurrent_first_use_loads_once`: 4 threads call `model_for("hi")` simultaneously (fake loader sleeps 0.2 s) → one load.
  - `test_missing_model_dir_raises`: `paths["te"] = tmp_path/"nope"` → `pytest.raises(ModelNotInstalled, match="Telugu model not installed")`.
  - `test_default_model_paths_env`: with monkeypatched `ASR_MODEL_TE=/x/te`, `default_model_paths()["te"] == "/x/te"`; without env, `["te"]` ends with `models/whisper-telugu-small-ct2` and is absolute; `["en"] == "small.en"` when neither `ASR_MODEL_EN` nor `ASR_MODEL` set.

- [ ] **Step 2: Write failing server tests** in `tests/test_server.py` (FakePipeline as today):
  - Replace `test_language_auto_detects_when_omitted` with `test_language_defaults_to_english`: no `language` in init → `pipe.seen_languages[-1] == "en"`.
  - `test_unknown_language_falls_back_to_english`: `init_extra={"language": "ta"}` → `"en"`; result `msg["language"] == "en"`.
  - `test_telugu_and_hindi_skip_cleanup`: for `"te"` and `"hi"` with `cleanup=True` → `msg["text"] == "hello world"`, `msg["cleanup_ms"] is None`, `pipe.seen_cleanups == []`.
  - `test_telugu_still_applies_replacements`: `language="te"`, `replacements={"hello": "హలో"}` → `msg["text"] == "హలో world"`.
  - `test_language_switch_between_sessions`: two `run_session` calls on one client with `"te"` then `"en"` → `pipe.seen_languages[-2:] == ["te", "en"]`; English one is cleaned (`"Hello world."`).
  - `test_missing_model_reports_error_and_server_survives`: FakePipeline subclass whose `transcribe` raises `ModelNotInstalled("te")` when language is `"te"`; a te session receives `{"type": "error"}` with message containing `"Telugu model not installed"`; a following `en` session on the same client returns a normal result. (Write a small helper that returns the first error-or-result message, since `run_session` asserts no errors.)

  Note: the server must pass the **normalised** language to `pipeline.transcribe` so the FakePipeline sees `"en"`/`"te"`.

- [ ] **Step 3: Run tests, confirm they fail**
  Run: `.venv/bin/python -m pytest tests -q`
  Expected: new tests FAIL (ImportError for `normalize_language`/`ModelNotInstalled`, assertion errors in server tests).

- [ ] **Step 4: Implement** the Interfaces above in `pipeline.py` and `server.py`. In `main()`, keep `Pipeline()` (English preloaded); update the startup print to list which te/hi model folders exist.

- [ ] **Step 5: Run all tests, confirm pass**
  Run: `.venv/bin/python -m pytest tests -q`
  Expected: all pass (16 existing, 1 of them replaced, + 11 new = 27).

- [ ] **Step 6: Commit**
  `git add server/pipeline.py server/server.py tests/test_server.py tests/test_pipeline_models.py && git commit -m "feat(server): route dictation to per-language whisper models"`

---

### Task 2: Same-origin WebSockets and HTTPS mode

**Files:**
- Modify: `server/server.py` (origin check in `dictate()`; `main()`)
- Create: `server/tls.py`
- Modify: `tests/test_server.py`
- Modify: `../.gitignore` (repo root): add `prototype/models/` and `prototype/certs/`

**Interfaces:**
- Produces (server.py): the origin check accepts when `origin in allowed_origins` **or** the origin's `host[:port]` equals the request's `Host` header (same-origin page). Unchanged: empty `allowed_origins` = allow any.
- Produces (tls.py):
  - `def ensure_cert(cert_dir: Path) -> tuple[Path, Path]` — returns `(cert.pem, key.pem)`; creates them once with `openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj /CN=local-dictation` via `subprocess.run(check=True)`; reuses existing files.
  - `def lan_addresses() -> list[str]` — best-effort IPv4 addresses a phone could use. On WSL (`/proc/version` contains `microsoft`), ask Windows via `powershell.exe -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.PrefixOrigin -eq 'Dhcp' }).IPAddress"` (timeout 5 s); otherwise the UDP-socket trick. Never raises; returns `[]` on failure.
- `main()` with `HTTPS=1`: `host="0.0.0.0"`, `ssl_certfile`/`ssl_keyfile` from `ensure_cert(prototype/certs)`, prints `Phone: https://<ip>:<port>/app` per address (or "find your PC's IP with ipconfig" if none). Without `HTTPS=1`: unchanged.

- [ ] **Step 1: Write failing tests** in `tests/test_server.py`:
  - `test_same_origin_allowed_on_any_host`: app with `allowed_origins={"http://localhost:8765"}`; connect with headers `{"origin": "https://192.168.1.5:8765", "host": "192.168.1.5:8765"}` → session returns a result.
  - `test_cross_origin_still_rejected`: same app, headers `{"origin": "https://evil.example", "host": "192.168.1.5:8765"}` → `WebSocketDisconnect` (close 4403), as in the existing `test_rejects_disallowed_origin`.
  - `test_ensure_cert_creates_once(tmp_path)`: first call creates both files; second call returns the same paths and doesn't change `cert.pem`'s mtime.

- [ ] **Step 2: Run, confirm fail**
  Run: `.venv/bin/python -m pytest tests -q -k "origin or cert"`
  Expected: the new tests FAIL; `test_rejects_disallowed_origin` still passes.

- [ ] **Step 3: Implement** the Interfaces above. `run_session` may need an optional `headers` parameter.

- [ ] **Step 4: Run all tests, confirm pass**
  Run: `.venv/bin/python -m pytest tests -q` → all pass.

- [ ] **Step 5: Manual check**
  Run: `HTTPS=1 .venv/bin/python server/server.py` → prints at least one `https://…:8765/app` line; `curl -sk https://127.0.0.1:8765/ -o /dev/null -w '%{http_code}'` → `200`. Stop the server.

- [ ] **Step 6: Commit**
  `git add server/server.py server/tls.py tests/test_server.py ../.gitignore && git commit -m "feat(server): add https lan mode and same-origin websocket check"`

---

### Task 3: Model setup script and real per-language smoke test

**Files:**
- Create: `tools/fetch-models.sh`
- Create: `tools/convert_model.py`
- Modify: `tests/smoke_real.py`
- Create: `tests/telugu.wav`, `tests/hindi.wav`, `tests/clips.json`

**Interfaces:**
- `tools/fetch-models.sh`: creates a separate conversion venv `tools/.convert-venv` (add `prototype/tools/.convert-venv/` to the root `.gitignore`; keeps torch out of the server venv) with `ctranslate2` and `transformers[torch]` (CPU torch from `https://download.pytorch.org/whl/cpu`), then runs `convert_model.py` for `vasista22/whisper-telugu-small → models/whisper-telugu-small-ct2` and `vasista22/whisper-hindi-small → models/whisper-hindi-small-ct2`. Skips a model whose output dir already has `model.bin`. Sets `HF_HUB_DISABLE_XET=1`.
- `tools/convert_model.py <hf_repo> <out_dir>`: uses `ctranslate2.converters.TransformersConverter(repo).convert(out_dir, quantization="int8")`, then saves the repo's tokenizer with `WhisperTokenizerFast.from_pretrained(repo).save_pretrained(out_dir)` (the vasista22 repos have no `tokenizer.json`; faster-whisper needs it) and copies `preprocessor_config.json`.
- `tests/smoke_real.py`: new `--lang en|te|hi` flag (default `en`). `en` keeps today's pass rule. `te`/`hi` stream `tests/telugu.wav`/`tests/hindi.wav` with `cleanup: true` and pass when: result has no error, `msg["language"]` equals the flag, `msg["cleanup_ms"] is None`, and ≥ 80 % of letter characters in `raw_text` are in the language's script (Telugu U+0C00–U+0C7F, Devanagari U+0900–U+097F). Prints raw text, the reference from `clips.json`, and timings.
- `tests/clips.json`: `{"te": {"file": "telugu.wav", "source": "...", "reference": "..."}, "hi": {...}}`.

- [ ] **Step 1: Get test clips.** One 5–15 s clip each of Telugu and Hindi speech with a known transcript (Google FLEURS test split `te_in` / `hi_in`, CC-BY 4.0, or a recording the user provides). Convert to 16 kHz mono PCM16 with `ffmpeg -i in -ar 16000 -ac 1 -sample_fmt s16 tests/telugu.wav`. Record source and reference text in `tests/clips.json`.

- [ ] **Step 2: Write the smoke-test changes** and run against the current server **before** models exist.
  Run: `.venv/bin/python tests/smoke_real.py --lang te` (server running)
  Expected: FAIL with an error mentioning `Telugu model not installed`.

- [ ] **Step 3: Write `fetch-models.sh` and `convert_model.py`; run it.**
  Run: `bash tools/fetch-models.sh`
  Expected: `models/whisper-telugu-small-ct2/` and `models/whisper-hindi-small-ct2/` each contain `model.bin`, `tokenizer.json`, `preprocessor_config.json`. Re-running prints "already converted" for both and finishes in seconds.

- [ ] **Step 4: Restart server; run all three smoke tests.**
  Run: `.venv/bin/python tests/smoke_real.py --lang en && .venv/bin/python tests/smoke_real.py --lang te && .venv/bin/python tests/smoke_real.py --lang hi`
  Expected: three PASS. If te/hi output is garbled or mostly Latin script, try `without_timestamps=True` for non-`en` models in `Pipeline.transcribe` (fine-tuned checkpoints often trained without timestamps) and re-run; record which setting was used in `docs/progress.md`.

- [ ] **Step 5: Record timings** (first-use load time and warm ASR ms per language) in `docs/progress.md`.

- [ ] **Step 6: Commit**
  `git add tools/fetch-models.sh tools/convert_model.py tests/smoke_real.py tests/telugu.wav tests/hindi.wav tests/clips.json ../.gitignore docs/progress.md && git commit -m "feat(tools): add telugu and hindi model setup and smoke tests"`
  (Include `server/pipeline.py` if Step 4 changed it.)

---

### Task 4: Phone page

**Files:**
- Create: `server/static/app.html`
- Create: `server/static/manifest.webmanifest`
- Create: `server/static/icon.svg`
- Modify: `server/server.py` (routes)
- Modify: `tests/test_server.py`
- Create: `tests/app_e2e.mjs`
- Modify: `package.json` (script `test:app`)

**Interfaces:**
- Consumes: SDK `window.LocalDictation.{start(), stop(), isActive(), config}` and `window` event `"localdictation"` with `detail.stage` in `listening|partial|processing|result|error|idle` (`detail.message` on error, `detail.text` on partial, result fields on result). Set `window.LocalDictationConfig` **before** loading `/sdk.js`: `{ server: (location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/v1/dictate", language: <saved or "te">, fallbackTarget: <textarea>, showPill: false }`.
- Produces (server.py): `GET /app` → `app.html`; `GET /manifest.webmanifest` (media type `application/manifest+json`); `GET /icon.svg`.
- Page element ids (used by the e2e test): `#lang-te`, `#lang-hi`, `#lang-en` (buttons, `aria-pressed` on the active one), `#text` (textarea), `#mic` (button), `#status`, `#copy`, `#share`.
- Behaviour:
  - Language choice saved in `localStorage["ld-lang"]` (wrapped in try/catch); default `te`. `<html lang>` and all UI strings switch with it. Clicking a language while recording does nothing.
  - Tap `#mic` → focus `#text`, put cursor at end, `LocalDictation.start()`; tap again → `stop()`. `#mic` gets `aria-pressed="true"` and a recording style while listening.
  - New text appends at the cursor (SDK inserts at cursor; start with cursor at end).
  - `#status` shows the translated state; on `error` stage it shows the translated "couldn't reach the server" text for connection errors, else the server message.
  - `#copy` → `navigator.clipboard.writeText(text)`, falls back to `select()` + `document.execCommand("copy")`; status shows "Copied".
  - `#share` → `navigator.share({ text })` when available, else does what Copy does.
  - Mobile layout: full-height column, mic button ≥ 72 px, language buttons ≥ 44 px tall, textarea fills the rest, `env(safe-area-inset-bottom)` padding; follow the colour tokens and light/dark scheme in `server/static/index.html` / `DESIGN.md`.
- UI strings (exact; native-speaker review is an open item):

| key | en | te | hi |
|---|---|---|---|
| tap | Tap the mic and speak | మైక్ నొక్కి మాట్లాడండి | माइक दबाकर बोलिए |
| listening | Listening… tap to stop | వింటోంది… ఆపడానికి నొక్కండి | सुन रहा है… रोकने के लिए दबाएँ |
| processing | Writing… | రాస్తోంది… | लिख रहा है… |
| copy | Copy | కాపీ | कॉपी |
| share | Share | షేర్ | शेयर |
| copied | Copied | కాపీ అయింది | कॉपी हो गया |
| offline | Can't reach the server | సర్వర్ అందుబాటులో లేదు | सर्वर से जुड़ नहीं पा रहे |
| placeholder | Your words appear here | మీ మాటలు ఇక్కడ కనిపిస్తాయి | आपके शब्द यहाँ दिखेंगे |

- Manifest: `name` "Voice Typing", `short_name` "Voice", `start_url` "/app", `display` "standalone", icon `/icon.svg` (`sizes` "any", `type` "image/svg+xml"); colours from the page tokens.

- [ ] **Step 1: Write failing route test** `test_serves_phone_app` in `tests/test_server.py`: `/app` returns 200 and contains `తెలుగు`, `हिंदी`, `id="mic"`, `/sdk.js`; `/manifest.webmanifest` JSON has `start_url == "/app"`; `/icon.svg` is 200. Existing `test_serves_demo_page_and_sdk` still passes.

- [ ] **Step 2: Run, confirm fail**: `.venv/bin/python -m pytest tests -q -k phone_app` → FAIL (404).

- [ ] **Step 3: Implement** routes, `app.html`, manifest and icon.

- [ ] **Step 4: Run all unit tests** → pass.

- [ ] **Step 5: Write `tests/app_e2e.mjs`** (same fake-mic launch style as `tests/browser_e2e.mjs`, Chromium path as argv[2], phone viewport 390×844, `isMobile: true`, clipboard permissions granted). Checks, each printed PASS/FAIL, exit code 1 on any FAIL:
  - `default language is Telugu`: `#lang-te[aria-pressed=true]`, `html[lang=te]`, `#copy` text `కాపీ`.
  - `language choice persists`: click `#lang-en`, reload → `#lang-en[aria-pressed=true]`.
  - `english dictation`: with English chosen and fake mic playing `tests/sample.wav`, tap `#mic`, wait clip length + 0.8 s, tap `#mic`; within 60 s `#text` contains `quick brown fox` (case-insensitive).
  - `telugu dictation`: new context with `tests/telugu.wav` as the fake mic, `#lang-te`; `#text` gains ≥ 5 Telugu-script characters.
  - `copy`: tap `#copy` → `navigator.clipboard.readText()` equals `#text` value; `#status` shows `Copied` in the current language.
  - `share falls back to copy`: with `navigator.share` deleted via `page.addInitScript`, tap `#share` → clipboard equals `#text` value.
  - `layout fits phone`: `document.documentElement.scrollWidth <= 390`.
  Add `"test:app": "node tests/app_e2e.mjs"` to `package.json`.

- [ ] **Step 6: Run e2e** (server running with models installed):
  Run: `npm run -s test:app -- ~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome`
  Expected: 7/7 PASS. Also re-run `node tests/browser_e2e.mjs <same chrome>` with `ALLOWED_ORIGINS=http://127.0.0.1:8000` → 8/8 (desktop page and extension unaffected).

- [ ] **Step 7: Commit**
  `git add server/static/app.html server/static/manifest.webmanifest server/static/icon.svg server/server.py tests/test_server.py tests/app_e2e.mjs package.json && git commit -m "feat(app): add phone dictation page for telugu, hindi and english"`

---

### Task 5: README and real-phone check

**Files:**
- Modify: `README.md`
- Modify: `DESIGN.md` (components list: `/app`, per-language models, HTTPS mode)
- Modify: `docs/progress.md`

- [ ] **Step 1: README section "Phone app (Telugu / Hindi / English)"** covering, in order: `bash tools/fetch-models.sh` (one-time, ~1 GB download, needs ~3 GB disk for the convert venv); start with `HTTPS=1 .venv/bin/python server/server.py`; WSL port-forward, to run in an **admin** PowerShell:
  ```powershell
  netsh interface portproxy add v4tov4 listenport=8765 listenaddress=0.0.0.0 connectport=8765 connectaddress=<WSL IP from `hostname -I`>
  New-NetFirewallRule -DisplayName "Voice typing 8765" -Direction Inbound -LocalPort 8765 -Protocol TCP -Action Allow
  ```
  plus the matching `netsh interface portproxy delete v4tov4 listenport=8765 listenaddress=0.0.0.0` undo line; open the printed `https://<PC IP>:8765/app` on the phone (same Wi-Fi), accept the certificate warning, allow the mic, optionally "Add to Home screen". Note that cleanup is English-only and why; env vars `ASR_MODEL_EN/TE/HI`.

- [ ] **Step 2: Real-phone check** (manual, with the user): phone on the same Wi-Fi opens `/app`, dictates once in each language. Record in `docs/progress.md` what worked, phone model/browser, and any issue.

- [ ] **Step 3: Commit**
  `git add README.md DESIGN.md docs/progress.md && git commit -m "docs: document phone app setup and multilingual models"`
