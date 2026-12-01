"""Voice records toolkit: capture -> transcribe -> record, each stage runnable on its own.

  python server/voicekit.py run note.wav --type gate_entry --lang hi    all three stages
  python server/voicekit.py capture note.m4a --type expense --lang en  stage 1 only, prints id
  python server/voicekit.py transcribe <id> | --all-pending            stage 2
  python server/voicekit.py extract <id> | --all-pending [--type ...]  stage 3 (re-run any time)
  python server/voicekit.py show <id>       python server/voicekit.py list [--date] [--status]
"""
import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from notes import LANGUAGES, NoteNotFound, NoteStore, decode_to_pcm16, now_iso
from pipeline import ollama_chat
from records import extract_record, load_names, load_schemas, transcription_hint

NOTES_DIR = Path(os.getenv("NOTES_DIR", Path(__file__).resolve().parent.parent / "notes"))


NAMES_FILE = Path(os.getenv("NAMES_FILE", Path(__file__).resolve().parent.parent / "names.txt"))

# Languages whose notes also get an English pass for numbers said in English (see
# Pipeline.transcribe_numbers). Indian speakers often say phone numbers in English.
NUMBERS_PASS = ("hi",)


def _error(e: Exception) -> str:
    return f"{type(e).__name__}: {e}"


class Toolkit:
    def __init__(self, store: NoteStore, transcriber, schemas: dict[str, dict], chat=ollama_chat):
        self.store, self.transcriber, self.schemas, self.chat = store, transcriber, schemas, chat

        self.names_file = NAMES_FILE

    def _check(self, record_type: str, language: str | None = None) -> None:
        if record_type not in self.schemas:
            raise ValueError(f"unknown record type: {record_type} "
                             f"(known: {', '.join(sorted(self.schemas))})")
        if language is not None and language not in LANGUAGES:
            raise ValueError(f"unsupported language: {language} (known: {', '.join(LANGUAGES)})")

    def capture(self, pcm: bytes, record_type: str, language: str,
                captured_at: datetime | None = None) -> dict:
        self._check(record_type, language)
        return self.store.save_audio(pcm, record_type, language, captured_at)

    async def transcribe(self, note_id: str) -> dict:
        note = self.store.load(note_id)
        t0 = time.monotonic()
        try:
            pcm = self.store.read_pcm(note_id)
            schema = self.schemas.get(note["record_type"])
            hint = (transcription_hint(schema, note["language"], load_names(self.names_file))
                    if schema else None)
            text, model = await asyncio.to_thread(
                self.transcriber.transcribe_language, pcm, note["language"], hint)
            result = {"text": text, "model": model, "prompt": hint}
            if note["language"] in NUMBERS_PASS:
                try:
                    numbers, numbers_model = await asyncio.to_thread(
                        self.transcriber.transcribe_numbers, pcm)
                    result.update(numbers=numbers, numbers_model=numbers_model)
                except Exception as e:
                    result["numbers_error"] = _error(e)
            result.update(ms=int((time.monotonic() - t0) * 1000), at=now_iso())
        except Exception as e:
            if "text" in (note.get("transcript") or {}):     # keep the earlier, good transcript
                return self.store.set_fields(note_id, transcript_error=_error(e))
            result = {"error": _error(e)}
        old = note.get("transcript") or {}
        changed = any(old.get(key) != result.get(key) for key in ("text", "numbers"))
        # A record made from a different transcript is out of date: drop it, so it is redone.
        stale = ("record",) if changed else ()
        return self.store.set_fields(note_id, remove=("transcript_error", *stale), transcript=result)

    async def extract(self, note_id: str, record_type: str | None = None) -> dict:
        note = self.store.load(note_id)
        if record_type:
            self._check(record_type)
            note = self.store.update(note_id, "record_type", record_type)
        transcript = note.get("transcript") or {}
        if "text" not in transcript:
            return self.store.update(note_id, "record", {"error": "no transcript"})
        try:
            record = await extract_record(transcript["text"], self.schemas[note["record_type"]],
                                          note["language"], note["captured_at"], chat=self.chat,
                                          numbers=transcript.get("numbers"))
        except Exception as e:
            record = {"error": _error(e)}
        return self.store.update(note_id, "record", record)

    async def run(self, pcm: bytes, record_type: str, language: str,
                  captured_at: datetime | None = None) -> dict:
        note_id = self.capture(pcm, record_type, language, captured_at)["id"]
        await self.transcribe(note_id)
        return await self.extract(note_id)

    def pending(self, stage: str, record_type: str | None = None) -> list[str]:
        notes = self.store.list()
        if record_type:
            self._check(record_type)
            notes = [n for n in notes if n["record_type"] == record_type]
        # A stage is pending if it never ran or it failed (e.g. Ollama was off): retry those.
        if stage == "transcribe":
            return [n["id"] for n in notes if "text" not in (n.get("transcript") or {})]
        return [n["id"] for n in notes
                if "text" in (n.get("transcript") or {})
                and ("record" not in n or "error" in n["record"])]


def _build_toolkit() -> Toolkit:
    from pipeline import Pipeline
    return Toolkit(NoteStore(NOTES_DIR), Pipeline(), load_schemas())


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="voicekit", description="Voice records toolkit")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("capture", "run"):
        s = sub.add_parser(name)
        s.add_argument("file")
        s.add_argument("--type", required=True)
        s.add_argument("--lang", required=True)
        s.add_argument("--at", help="capture time, ISO 8601 (default: now)")
    for name in ("transcribe", "extract"):
        s = sub.add_parser(name)
        s.add_argument("id", nargs="?")
        s.add_argument("--all-pending", action="store_true")
        if name == "extract":
            s.add_argument("--type")
    sub.add_parser("show").add_argument("id")
    s = sub.add_parser("list")
    s.add_argument("--date")
    s.add_argument("--status")
    return p


def _print_note(note: dict) -> None:
    print(json.dumps(note, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None, toolkit: Toolkit | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        tk = toolkit or _build_toolkit()
        if args.cmd in ("capture", "run"):
            at = datetime.fromisoformat(args.at) if args.at else None
            tk._check(args.type, args.lang)
            pcm = decode_to_pcm16(Path(args.file))
            if args.cmd == "capture":
                print(tk.capture(pcm, args.type, args.lang, at)["id"])
            else:
                _print_note(asyncio.run(tk.run(pcm, args.type, args.lang, at)))
        elif args.cmd in ("transcribe", "extract"):
            if not args.id and not args.all_pending:
                raise ValueError("give a note id or --all-pending")
            if args.id and args.all_pending:
                raise ValueError("give a note id or --all-pending, not both")
            # With --all-pending, --type picks which notes to run; with an id, it changes the type.
            record_type = getattr(args, "type", None)
            ids = tk.pending(args.cmd, record_type) if args.all_pending else [args.id]
            new_type = None if args.all_pending else record_type
            for note_id in ids:
                if args.cmd == "transcribe":
                    note = asyncio.run(tk.transcribe(note_id))
                    print(note_id, note.get("transcript_error") or note["transcript"].get("text")
                          or note["transcript"].get("error"))
                else:
                    note = asyncio.run(tk.extract(note_id, new_type))
                    print(note_id, note["record"].get("status") or note["record"].get("error"))
        elif args.cmd == "show":
            _print_note(tk.store.load(args.id))
        else:
            for n in tk.store.list(date=args.date, status=args.status):
                record = n.get("record") or {}
                status = record.get("status") or ("error" if "error" in record else "-")
                text = (n.get("transcript") or {}).get("text", "")
                print(f"{n['id']}  {status}  {text[:60]}")
        return 0
    except NoteNotFound as e:
        print(f"note not found: {e.args[0]}", file=sys.stderr)
        return 2
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
