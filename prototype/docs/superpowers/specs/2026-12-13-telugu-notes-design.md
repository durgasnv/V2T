# Telugu voice notes: design

Date: 2026-12-13 · Status: approved in conversation
Extends: `2026-11-28-voice-records-toolkit-design.md` (Telugu was a non-goal there).

## Why
"Other Indian languages later" from the toolkit plan: Telugu speakers should be able to record a
gate entry or expense and get the same structured record as English and Hindi speakers.

## Goals
- `te` works in the notes page, the notes API and the command line, for every shipped record type.
- Names and reasons stay in Telugu script; numbers are digits.
- A wrong number is never marked `complete`.

## Non-goals
- Telugu in dictation (SDK, extension, demo page).
- Closing the same number-word gap for Hindi (separate fix).

## Evidence (2026-12-13, qwen2.5:3b, 4 typed gate entries, no audio)
- With two Telugu examples: names, phone and digit flat numbers right; one purpose left blank.
- "ఐదు వందల మూడు" (503) became 402, and 104 with the examples, both marked `complete`:
  digits are only checked when the transcript contains digits.
- Prompt reached ~1,400 of Ollama's 4,096 context tokens, so examples must stay few.
- Speech to text is untested on audio. The model's author reports 11.6% WER on FLEURS te_in.

## Approaches
| | Approach | Trade-off |
|---|---|---|
| **A (picked)** | Same route as Hindi: Telugu-trained Whisper small, numbers pass, examples in schemas, plus number words converted by rules and a strict number check | One more ~240 MB model in memory |
| B | One large multilingual Whisper | Slower on this CPU, weaker Telugu |
| C | Let the AI convert number words | Shown above to give wrong flats silently |

## Design
- **Speech:** `vasista22/whisper-telugu-small`, converted by `tools/fetch-models.sh` into
  `models/whisper-telugu-small-ct2`; `ASR_MODEL_TE` overrides. A missing model gives the existing
  readable error. Telugu notes also get the English numbers pass.
- **Numbers:** Telugu digits and number words in the transcript become digits before the AI sees
  them. The saved transcript keeps what Whisper wrote. Runs of single digits ("తొమ్మిది ఎనిమిది...")
  join into one number, as in a phone number. An ambiguous word ("ఒక", also "a") is not converted alone.
- **Check:** in Telugu notes every number in the record must match a whole number heard in the
  converted transcript or the numbers pass; otherwise `needs_review`.
- **Schemas:** Telugu title, hint and two examples in each record type.
- **Page:** తెలుగు button and Telugu text.
- **Measuring:** `tools/eval_sentences_te.txt` for the existing scoring tool.

## Done when
Unit tests pass, English and Hindi extraction is re-checked with the longer prompt, and the
converted model transcribes real Telugu audio. Accuracy on the user's own recordings and the
Telugu wording are for the user to confirm.
