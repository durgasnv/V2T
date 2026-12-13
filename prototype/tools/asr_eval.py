"""Score speech-to-text models on your own recordings: word error rate, numbers, time.

1. Open http://localhost:8765/notes, pick the language, and record each line of
   tools/eval_sentences_<lang>.txt as its own note, in order (pick the record type each line is
   marked with).
2. Run (from prototype/):
     .venv/bin/python tools/asr_eval.py --lang en --models small.en,medium.en,large-v3-turbo
   The last N notes in that language (N = number of sentences) are paired with the sentences,
   oldest first. The pairing is printed so you can check it.

Other ways in:  --dir folder   (clip.wav + clip.txt pairs)   --show   (print every transcript)
Each model is tried with and without the record-type hint (--hint on|off|both).
"""
import argparse
import re
import sys
import time
import unicodedata
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

from telugu import words_to_digits  # noqa: E402

DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


# ---- scoring --------------------------------------------------------------------------------
def words(text: str) -> list[str]:
    """Lower-case words without punctuation. '98765 43210', '7-1-1' and 'B-204' count as one word.
    Telugu number words count as the number, as they do in the record step."""
    text = words_to_digits(text)
    text = text.translate(DEVANAGARI_DIGITS).casefold()
    text = re.sub(r"(?<=\d)[\s,.\-]+(?=\d)", "", text)
    text = re.sub(r"(?<!\S)([a-z])[\s\-]+(?=\d)", r"\1", text)      # "B-204", "B 204" -> "b204"
    text = "".join(c if unicodedata.category(c)[0] in "LNM" or c == "'" else " " for c in text)
    return text.replace("'", "").split()


def wer(reference: str, hypothesis: str) -> float:
    """Word error rate: (substitutions + deletions + insertions) / words in the reference."""
    ref, hyp = words(reference), words(hypothesis)
    if not ref:
        return float(bool(hyp))
    row = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        prev, row[0] = row[0], i
        for j, h in enumerate(hyp, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (r != h))
    return row[-1] / len(ref)


def numbers(text: str) -> list[str]:
    return [w for w in words(text) if w.isdigit()]


def numbers_right(reference: str, hypothesis: str) -> tuple[int, int]:
    """How many of the reference's numbers appear, exactly, in the transcript."""
    want, got = numbers(reference), set(numbers(hypothesis))
    return sum(n in got for n in want), len(want)


# ---- test clips -----------------------------------------------------------------------------
def read_sentences(path: Path) -> list[tuple[str, str]]:
    """Lines 'record_type | sentence'; blank lines and # comments skipped."""
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            record_type, _, sentence = line.partition("|")
            items.append((record_type.strip(), sentence.strip()))
    return items


def clips_from_notes(notes_dir: Path, lang: str, sentences: list[tuple[str, str]]):
    from notes import NoteStore
    store = NoteStore(notes_dir)
    recent = [n for n in store.list() if n["language"] == lang][:len(sentences)]
    if len(recent) < len(sentences):
        sys.exit(f"need {len(sentences)} {lang} notes, found {len(recent)}")
    for note, (record_type, ref) in zip(reversed(recent), sentences):
        yield note["id"], store.read_pcm(note["id"]), ref, note["record_type"] or record_type


def clips_from_dir(folder: Path, record_type: str):
    from notes import decode_to_pcm16
    for wav in sorted(folder.glob("*.wav")):
        txt = wav.with_suffix(".txt")
        if txt.is_file():
            yield wav.name, decode_to_pcm16(wav), txt.read_text(encoding="utf-8").strip(), record_type


def seconds(pcm: bytes) -> float:
    return len(pcm) / 32000


# ---- main -----------------------------------------------------------------------------------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", default="en")
    ap.add_argument("--models", default="small.en", help="comma-separated names or model folders")
    ap.add_argument("--beams", default="5", help="comma-separated beam sizes, e.g. 1,5")
    ap.add_argument("--hint", choices=("on", "off", "both"), default="both")
    ap.add_argument("--sentences", type=Path)
    ap.add_argument("--notes-dir", type=Path, default=ROOT / "notes")
    ap.add_argument("--dir", type=Path, help="folder of clip.wav + clip.txt instead of notes")
    ap.add_argument("--type", default="gate_entry", help="record type for --dir clips")
    ap.add_argument("--show", action="store_true", help="print every transcript")
    args = ap.parse_args(argv)

    import pipeline
    from records import load_schemas, transcription_hint
    schemas = load_schemas()

    if args.dir:
        clips = list(clips_from_dir(args.dir, args.type))
    else:
        sentences = read_sentences(args.sentences or ROOT / "tools" / f"eval_sentences_{args.lang}.txt")
        clips = list(clips_from_notes(args.notes_dir, args.lang, sentences))
        for clip_id, _pcm, ref, _t in clips:
            print(f"  {clip_id}  ←  {ref[:60]}")
    if not clips:
        sys.exit("no clips")
    audio_total = sum(seconds(pcm) for _i, pcm, _r, _t in clips)
    print(f"\n{len(clips)} clips, {audio_total:.0f} s of audio\n")

    hints = {"on": [True], "off": [False], "both": [False, True]}[args.hint]
    rows = []
    for name in args.models.split(","):
        pipeline.ASR_MODELS[args.lang] = name
        pipe = pipeline.Pipeline(name)
        pipe.transcribe_language(clips[0][1][:16000], args.lang)          # warm up
        for beam in (int(b) for b in args.beams.split(",")):
            pipeline.ASR_BEAM = beam
            for use_hint in hints:
                errors, right, total, times = [], 0, 0, []
                for clip_id, pcm, ref, record_type in clips:
                    hint = transcription_hint(schemas[record_type], args.lang) \
                        if use_hint and record_type in schemas else None
                    t0 = time.monotonic()
                    text, _ = pipe.transcribe_language(pcm, args.lang, hint)
                    times.append(time.monotonic() - t0)
                    errors.append(wer(ref, text))
                    r, n = numbers_right(ref, text)
                    right, total = right + r, total + n
                    if args.show:
                        print(f"  [{name} b{beam} {'hint' if use_hint else 'none'}] {errors[-1]:.0%}  {text}")
                rows.append((name, beam, "on" if use_hint else "off",
                             sum(errors) / len(errors), right, total, max(times), sum(times) / audio_total))
                print(f"done {name} beam {beam} hint {rows[-1][2]}", flush=True)

    print(f"\n{'model':38} {'beam':>4} {'hint':>4} {'WER':>6} {'numbers':>8} {'slowest':>8} {'x real-time':>11}")
    for name, beam, hint, err, right, total, slowest, rtf in sorted(rows, key=lambda r: r[3]):
        print(f"{Path(name).name:38} {beam:>4} {hint:>4} {err:>6.1%} {f'{right}/{total}':>8} "
              f"{slowest:>7.1f}s {rtf:>11.2f}")
    print("\nWER = share of words wrong (lower is better). x real-time = seconds of work per second"
          " of audio.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
