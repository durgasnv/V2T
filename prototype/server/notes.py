"""Stage 1 of the voice records toolkit: keep every voice note as a file.

  notes/2026-11-28/094215-gate_entry-hi.wav    raw audio, 16 kHz mono PCM16, never modified
  notes/2026-11-28/094215-gate_entry-hi.json   metadata + each later stage's output

Each stage writes only its own key in the JSON sidecar, so any stage can be re-run alone.
"""
import io
import json
import logging
import os
import re
import tempfile
import wave
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
LANGUAGES = ("en", "hi")
# Time zone for capture times, e.g. "Asia/Kolkata". WSL often runs in UTC while Windows does not.
NOTES_TZ = os.getenv("NOTES_TZ") or None
ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}/\d{6}-[a-z_]+-[a-z]{2}(-\d+)?$")


def now() -> datetime:
    """Current time in NOTES_TZ (or the machine's local zone), with its UTC offset."""
    return datetime.now(ZoneInfo(NOTES_TZ)) if NOTES_TZ else datetime.now().astimezone()


def with_zone(at: datetime) -> datetime:
    """A time without a UTC offset means NOTES_TZ (or the machine's local zone)."""
    if at.tzinfo is not None:
        return at
    return at.replace(tzinfo=ZoneInfo(NOTES_TZ)) if NOTES_TZ else at.astimezone()


def now_iso() -> str:
    return now().isoformat(timespec="seconds")


class NoteNotFound(KeyError):
    pass


class NoteStore:
    def __init__(self, root: Path):
        self.root = Path(root)

    # ---- paths ------------------------------------------------------------------------------
    def _base(self, note_id: str) -> Path:
        """Path without extension. Only well-formed ids that exist on disk are accepted."""
        if not isinstance(note_id, str) or not ID_RE.match(note_id):
            raise NoteNotFound(note_id)
        base = self.root / note_id
        if not base.with_suffix(".json").is_file():
            raise NoteNotFound(note_id)
        return base

    def audio_path(self, note_id: str) -> Path:
        return self._base(note_id).with_suffix(".wav")

    # ---- writing ----------------------------------------------------------------------------
    def save_audio(self, pcm: bytes, record_type: str, language: str,
                   captured_at: datetime | None = None) -> dict:
        at = with_zone(captured_at) if captured_at else now()
        day = self.root / at.strftime("%Y-%m-%d")
        day.mkdir(parents=True, exist_ok=True)
        stem = f"{at.strftime('%H%M%S')}-{record_type}-{language}"
        name, n = stem, 1
        while (day / f"{name}.json").exists() or (day / f"{name}.wav").exists():
            n += 1
            name = f"{stem}-{n}"
        note_id = f"{at.strftime('%Y-%m-%d')}/{name}"
        with wave.open(str(day / f"{name}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(pcm)
        note = {
            "id": note_id,
            "captured_at": at.isoformat(timespec="seconds"),
            "record_type": record_type,
            "language": language,
            "audio_seconds": round(len(pcm) / (SAMPLE_RATE * 2), 2),
        }
        self._write(day / f"{name}.json", note)
        return note

    @staticmethod
    def _write(path: Path, note: dict) -> None:
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(note, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)

    def set_fields(self, note_id: str, remove: tuple[str, ...] = (), **values) -> dict:
        path = self._base(note_id).with_suffix(".json")
        note = json.loads(path.read_text(encoding="utf-8"))
        note.update(values)
        for key in remove:
            note.pop(key, None)
        self._write(path, note)
        return note

    def update(self, note_id: str, key: str, value) -> dict:
        return self.set_fields(note_id, **{key: value})

    # ---- reading ----------------------------------------------------------------------------
    def load(self, note_id: str) -> dict:
        return json.loads(self._base(note_id).with_suffix(".json").read_text(encoding="utf-8"))

    def read_pcm(self, note_id: str) -> bytes:
        with wave.open(str(self.audio_path(note_id))) as w:
            return w.readframes(w.getnframes())

    def list(self, date: str | None = None, status: str | None = None) -> list[dict]:
        if not self.root.is_dir():
            return []
        notes = []
        for path in self.root.glob("*/*.json"):
            note_id = f"{path.parent.name}/{path.stem}"
            if not ID_RE.match(note_id) or (date and path.parent.name != date):
                continue
            try:
                note = json.loads(path.read_text(encoding="utf-8"))
                missing = {"id", "record_type", "language"} - set(note)
                if missing:
                    raise ValueError(f"missing {', '.join(sorted(missing))}")
                at = with_zone(datetime.fromisoformat(note["captured_at"]))
            except (OSError, ValueError, KeyError, TypeError) as e:
                # One damaged file must not hide every other note.
                log.warning("skipping unreadable note %s: %s: %s", note_id, type(e).__name__, e)
                continue
            if status and (note.get("record") or {}).get("status") != status:
                continue
            notes.append((at, note))
        # Compare real instants: notes saved under different time zones still sort correctly.
        notes.sort(key=lambda pair: (pair[0], pair[1]["id"]), reverse=True)
        return [note for _at, note in notes]


def decode_to_pcm16(source: Path | bytes) -> bytes:
    """Any audio file PyAV can read -> 16 kHz mono PCM16 bytes."""
    import av
    try:
        container = av.open(io.BytesIO(source) if isinstance(source, (bytes, bytearray))
                            else str(source))
        with container:
            resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
            out = bytearray()
            for frame in container.decode(audio=0):
                for chunk in resampler.resample(frame):
                    out.extend(chunk.to_ndarray().tobytes())
            for chunk in resampler.resample(None):
                out.extend(chunk.to_ndarray().tobytes())
    except Exception as e:
        raise ValueError("could not decode audio") from e
    if not out:
        raise ValueError("could not decode audio")
    return bytes(out)
