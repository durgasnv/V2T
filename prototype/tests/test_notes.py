"""Voice note store: naming, WAV + JSON sidecar, safe ids, listing, decoding."""
import struct
import sys
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from notes import NoteNotFound, NoteStore, decode_to_pcm16  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
AT = datetime(2026, 11, 28, 9, 42, 15, tzinfo=IST)
ONE_SECOND = b"\0\0" * 16000


def test_save_names_and_sidecar(tmp_path):
    store = NoteStore(tmp_path)
    note = store.save_audio(ONE_SECOND, "gate_entry", "hi", AT)
    assert note["id"] == "2026-11-28/094215-gate_entry-hi"
    assert note["audio_seconds"] == 1.0
    assert note["captured_at"] == "2026-11-28T09:42:15+05:30"
    assert (note["record_type"], note["language"]) == ("gate_entry", "hi")
    with wave.open(str(store.audio_path(note["id"]))) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
    assert store.load(note["id"]) == note


def test_same_second_gets_suffix(tmp_path):
    store = NoteStore(tmp_path)
    store.save_audio(ONE_SECOND, "gate_entry", "hi", AT)
    second = store.save_audio(ONE_SECOND, "gate_entry", "hi", AT)
    assert second["id"].endswith("-gate_entry-hi-2")
    assert store.read_pcm(second["id"]) == ONE_SECOND


def test_update_keeps_other_keys(tmp_path):
    store = NoteStore(tmp_path)
    note_id = store.save_audio(ONE_SECOND, "expense", "en", AT)["id"]
    store.update(note_id, "transcript", {"text": "paid 400"})
    note = store.update(note_id, "record", {"status": "complete"})
    assert note["transcript"] == {"text": "paid 400"}
    assert note["record"] == {"status": "complete"}
    assert note["captured_at"] == "2026-11-28T09:42:15+05:30"
    assert store.load(note_id) == note


@pytest.mark.parametrize("bad", ["../../etc/passwd", "2026-11-28/nope", "x/y",
                                 "2026-11-28/094215-gate_entry-hi"])
def test_rejects_bad_ids(tmp_path, bad):
    store = NoteStore(tmp_path)
    with pytest.raises(NoteNotFound):
        store.load(bad)
    with pytest.raises(NoteNotFound):
        store.read_pcm(bad)


def test_list_filters(tmp_path):
    store = NoteStore(tmp_path)
    a = store.save_audio(ONE_SECOND, "expense", "en", AT)["id"]
    b = store.save_audio(ONE_SECOND, "gate_entry", "en", AT + timedelta(minutes=5))["id"]
    c = store.save_audio(ONE_SECOND, "gate_entry", "en", AT + timedelta(days=1))["id"]
    store.update(b, "record", {"status": "needs_review"})
    assert [n["id"] for n in store.list()] == [c, b, a]
    assert [n["id"] for n in store.list(date="2026-11-28")] == [b, a]
    assert [n["id"] for n in store.list(status="needs_review")] == [b]


def test_decode_resamples_to_16k(tmp_path):
    path = tmp_path / "stereo48k.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(struct.pack("<hh", 1000, -1000) * 48000)
    pcm = decode_to_pcm16(path)
    assert abs(len(pcm) - 32000) <= 640
    assert abs(len(decode_to_pcm16(path.read_bytes())) - 32000) <= 640
    with pytest.raises(ValueError, match="could not decode audio"):
        decode_to_pcm16(b"junk")


def test_default_capture_time_uses_notes_timezone(tmp_path, monkeypatch):
    import notes as notes_module
    monkeypatch.setattr(notes_module, "NOTES_TZ", "Asia/Kolkata")
    note = NoteStore(tmp_path).save_audio(ONE_SECOND, "expense", "en")
    assert note["captured_at"].endswith("+05:30")


def test_list_orders_by_real_time_across_time_zones(tmp_path):
    store = NoteStore(tmp_path)
    ist_evening = store.save_audio(ONE_SECOND, "expense", "en", AT.replace(hour=21, minute=0))["id"]   # 15:30 UTC
    utc_later = store.save_audio(ONE_SECOND, "expense", "en",
                                 datetime(2026, 11, 28, 16, 0, tzinfo=timezone.utc))["id"]
    assert [n["id"] for n in store.list()] == [utc_later, ist_evening]


def test_capture_time_without_zone_gets_notes_timezone(tmp_path, monkeypatch):
    import notes as notes_module
    monkeypatch.setattr(notes_module, "NOTES_TZ", "Asia/Kolkata")
    note = NoteStore(tmp_path).save_audio(ONE_SECOND, "expense", "en", datetime(2026, 11, 28, 10))
    assert note["captured_at"] == "2026-11-28T10:00:00+05:30"


def test_list_includes_old_notes_saved_without_zone(tmp_path):
    store = NoteStore(tmp_path)
    a = store.save_audio(ONE_SECOND, "expense", "en", AT)["id"]
    b = store.save_audio(ONE_SECOND, "expense", "en", AT + timedelta(days=3))["id"]
    store.update(b, "captured_at", "2026-12-01T09:42:15")
    assert [n["id"] for n in store.list()] == [b, a]


@pytest.mark.parametrize("content", [b"{", b"[]", b"{}", b"\xff", b'{"captured_at": "soon"}',
                                     b'{"captured_at": 5}', b'{"captured_at": "2026-11-28T10:00:00Z"}'])
def test_list_skips_and_logs_unreadable_note(tmp_path, caplog, content):
    store = NoteStore(tmp_path)
    good = store.save_audio(ONE_SECOND, "expense", "en", AT)["id"]
    bad = store.save_audio(ONE_SECOND, "gate_entry", "en", AT)["id"]
    (tmp_path / f"{bad}.json").write_bytes(content)
    assert [n["id"] for n in store.list()] == [good]
    assert "gate_entry" in caplog.text
