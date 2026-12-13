# Telugu Voice Notes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Telugu voice notes become records the same way English and Hindi ones do, without wrong numbers passing as complete.

**Architecture:** Telugu follows Hindi's route (own Whisper model + English numbers pass). A new pure module turns Telugu number words into digits; `records.py` uses it before the prompt and for a strict number check that applies to `te` only.

**Tech Stack:** Python 3.12 (WSL `.venv`), faster-whisper, Ollama, plain HTML/JS, pytest.

**Spec:** `docs/superpowers/specs/2026-12-13-telugu-notes-design.md`

## Global Constraints
- Dictation, and `en`/`hi` validation results, do not change.
- The saved transcript keeps what Whisper wrote; conversion happens in stage 3.
- The prompt start stays identical for every language (`test_prompt_start_is_the_same_for_every_language`).
- At most two Telugu examples per record type. Model: `vasista22/whisper-telugu-small` → `models/whisper-telugu-small-ct2`, env `ASR_MODEL_TE`.

## Review Focus
1. Suffix stuck to the number ("ఐదు వందల మూడుకి") → 503 (Task 1).
2. Half-understood amounts ("రెండున్నర వందలు", 250) → words left alone, so flagged, never 100 (Tasks 1, 2).
3. Two separate numbers side by side ("వంద రెండు వందలు") → not glued together (Task 1).
4. Digits mixed with words ("2 వేల 500") → 2500 (Task 1).
5. Names that look like numbers (వందన, లక్ష్మి) → untouched (Task 1).

### Task 1: Number words → digits
**Files:** Create `server/telugu.py`, `tests/test_telugu.py`
**Interfaces:** Produces `words_to_digits(text: str) -> str`.

- [ ] Failing parametrised test covering: the Review Focus lines; 711, 1116, 150, 1500; digit runs ("ఏడు ఒకటి ఒకటి" → 711, ten-digit phone); English digits in Telugu script ("సెవెన్ డబుల్ వన్" → 711); Telugu digits ("౭౧౧"); "1,200" and "2,50,000"; "98765 43210" and "ఒక" unchanged.
- [ ] Run `.venv/bin/python -m pytest tests/test_telugu.py -q` → import error; implement; passes; commit.

Approach: split tokens into known number words (longest first, optional case suffix), parse runs by falling scale (lakh > thousand > hundred > rest). Groups under 100 in one run are joined; others are separated with ", ". A run touching a word that only starts like a number is left unconverted.

### Task 2: Records
**Files:** Modify `server/records.py`, `server/pipeline.py` (`digit_groups(text, shortest=2)`), both schemas, `tests/test_records.py`
**Interfaces:** Consumes `words_to_digits`. Produces `validate(raw, schema, transcript, captured_at, numbers=(), language=None)`.

- [ ] Failing tests: prompt for "సురేష్ ఫ్లాట్ ఐదు వందల మూడు" contains 503; flat "402" for it is flagged, "503" is complete; "రెండున్నర వందలు" with amount 100 is flagged; amount 200 for "1,200" is flagged; a name ending in a zero-width joiner passes; the same Hindi case keeps its present result; schemas have `te` title, hint and examples.
- [ ] Implement, run the full suite, commit.

### Task 3: Language wiring
**Files:** Modify `server/pipeline.py`, `server/notes.py`, `server/voicekit.py`, `server/static/notes.html`, `tools/fetch-models.sh`, tests; create `tools/eval_sentences_te.txt`
- [ ] Failing tests: default `te` model path; `te` note gets the numbers pass; unknown language still rejected.
- [ ] Implement (page falls back to `en` for an unknown saved language), run suite, commit.

### Task 4: Real check and docs
- [ ] Run `tools/fetch-models.sh`; transcribe real Telugu clips (FLEURS `te_in`, kept outside the repo) and score them.
- [ ] Re-check English, Hindi and Telugu extraction with the real LLM; compare en/hi with the previous prompt.
- [ ] Drive `/notes` in a browser with Telugu selected.
- [ ] README and progress notes with measured numbers; commit.
