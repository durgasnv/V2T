"""Toolkit orchestration (capture -> transcribe -> extract) and the voicekit CLI, with fakes."""
import asyncio
import json
import sys
import wave
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from notes import NoteStore  # noqa: E402
from records import load_schemas  # noqa: E402
from voicekit import Toolkit, main  # noqa: E402

ONE_SECOND = b"\0\0" * 16000
GATE_JSON = json.dumps({"visitor_name": "Ramesh", "flat": "711", "purpose": None, "phone": None})
EXPENSE_JSON = json.dumps({"amount": 400, "purpose": "auto fare", "paid_to": None})


class FakeTranscriber:
    def __init__(self, text="Ramesh has come for flat 711", error=None):
        self.text, self.error = text, error
        self.prompts = []
        self.numbers_error = None

    def transcribe_language(self, pcm, language, prompt=None):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.text, "fake-asr"

    def transcribe_numbers(self, pcm):
        if self.numbers_error:
            raise self.numbers_error
        return ["711", "9876543210"], "fake-en"


class FakeChat:
    def __init__(self, content=GATE_JSON):
        self.content = content

    async def __call__(self, messages, fmt=None, num_predict=256):
        if isinstance(self.content, Exception):
            raise self.content
        content = self.content
        if "amount" in fmt["properties"]:
            content = EXPENSE_JSON
        return content, "fake-llm"


def make_toolkit(tmp_path, transcriber=None, chat=None):
    tk = Toolkit(NoteStore(tmp_path / "notes"), transcriber or FakeTranscriber(),
                 load_schemas(), chat=chat or FakeChat())
    tk.names_file = tmp_path / "no-names.txt"        # never the developer's own names.txt
    return tk


def test_run_writes_all_stages(tmp_path):
    tk = make_toolkit(tmp_path)
    note = asyncio.run(tk.run(ONE_SECOND, "gate_entry", "en"))
    assert note["transcript"]["text"] == "Ramesh has come for flat 711"
    assert note["transcript"]["model"] == "fake-asr"
    assert note["record"]["fields"]["flat"] == "711"
    assert note["record"]["status"] == "complete"
    assert tk.store.load(note["id"]) == note


def test_capture_rejects_unknown_type_and_language(tmp_path):
    tk = make_toolkit(tmp_path)
    with pytest.raises(ValueError):
        tk.capture(ONE_SECOND, "stock", "en")
    with pytest.raises(ValueError):
        tk.capture(ONE_SECOND, "gate_entry", "ta")


def test_extract_failure_is_stored(tmp_path):
    tk = make_toolkit(tmp_path, chat=FakeChat(httpx.ConnectError("down")))
    note = asyncio.run(tk.run(ONE_SECOND, "gate_entry", "en"))
    assert note["record"] == {"error": "ConnectError: down"}
    assert note["transcript"]["text"]


def test_transcribe_failure_is_stored(tmp_path):
    tk = make_toolkit(tmp_path, transcriber=FakeTranscriber(error=ValueError("unsupported language: hi")))
    note = asyncio.run(tk.run(ONE_SECOND, "gate_entry", "hi"))
    assert "unsupported language: hi" in note["transcript"]["error"]
    assert note["record"] == {"error": "no transcript"}


def test_reextract_with_other_type(tmp_path):
    tk = make_toolkit(tmp_path)
    note = asyncio.run(tk.run(ONE_SECOND, "gate_entry", "en"))
    again = asyncio.run(tk.extract(note["id"], "expense"))
    assert again["id"] == note["id"]
    assert again["record_type"] == "expense"
    assert set(again["record"]["fields"]) == {"amount", "purpose", "paid_to", "paid_at"}


def test_pending(tmp_path):
    tk = make_toolkit(tmp_path)
    note_id = tk.capture(ONE_SECOND, "gate_entry", "en")["id"]
    assert tk.pending("transcribe") == [note_id]
    asyncio.run(tk.transcribe(note_id))
    assert tk.pending("transcribe") == []
    assert tk.pending("extract") == [note_id]


def test_cli_capture_list_show(tmp_path, capsys):
    tk = make_toolkit(tmp_path, transcriber=FakeTranscriber("paid 400 for auto fare"))
    wav = tmp_path / "in.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(ONE_SECOND)
    assert main(["capture", str(wav), "--type", "expense", "--lang", "en",
                 "--at", "2026-11-28T10:00:00+05:30"], toolkit=tk) == 0
    assert capsys.readouterr().out.strip() == "2026-11-28/100000-expense-en"
    assert main(["transcribe", "--all-pending"], toolkit=tk) == 0
    assert main(["extract", "--all-pending"], toolkit=tk) == 0
    capsys.readouterr()
    assert main(["list"], toolkit=tk) == 0
    out = capsys.readouterr().out
    assert "2026-11-28/100000-expense-en" in out and "complete" in out
    assert main(["show", "2026-11-28/100000-expense-en"], toolkit=tk) == 0
    assert json.loads(capsys.readouterr().out)["record"]["fields"]["amount"] == 400
    assert main(["show", "bad"], toolkit=tk) == 2
    assert main(["capture", str(wav), "--type", "stock", "--lang", "en"], toolkit=tk) == 2


def test_stage_times_use_notes_timezone(tmp_path, monkeypatch):
    import notes as notes_module
    monkeypatch.setattr(notes_module, "NOTES_TZ", "Asia/Kolkata")
    note = asyncio.run(make_toolkit(tmp_path).run(ONE_SECOND, "gate_entry", "en"))
    assert note["transcript"]["at"].endswith("+05:30")
    assert note["record"]["at"].endswith("+05:30")


def test_failed_stages_count_as_pending(tmp_path):
    down = make_toolkit(tmp_path, chat=FakeChat(httpx.ConnectError("down")))
    note_id = asyncio.run(down.run(ONE_SECOND, "gate_entry", "en"))["id"]
    assert down.pending("extract") == [note_id]          # Ollama was off: retry it
    up = make_toolkit(tmp_path)
    asyncio.run(up.extract(note_id))
    assert up.pending("extract") == []

    deaf = make_toolkit(tmp_path, transcriber=FakeTranscriber(error=RuntimeError("model missing")))
    other = asyncio.run(deaf.run(ONE_SECOND, "expense", "en"))["id"]
    assert deaf.pending("transcribe") == [other]
    assert other not in deaf.pending("extract")


def test_transcribe_uses_record_type_hint(tmp_path):
    tk = make_toolkit(tmp_path)
    note = asyncio.run(tk.run(ONE_SECOND, "gate_entry", "hi"))
    hint = tk.schemas["gate_entry"]["hints"]["hi"]
    assert tk.transcriber.prompts == [hint]
    assert note["transcript"]["prompt"] == hint


def test_hindi_notes_get_an_english_numbers_pass(tmp_path):
    tk = make_toolkit(tmp_path)
    hi = asyncio.run(tk.run(ONE_SECOND, "gate_entry", "hi"))
    assert hi["transcript"]["numbers"] == ["711", "9876543210"]
    assert hi["transcript"]["numbers_model"] == "fake-en"
    en = asyncio.run(tk.run(ONE_SECOND, "gate_entry", "en"))
    assert "numbers" not in en["transcript"]


def test_numbers_pass_failure_keeps_the_transcript(tmp_path):
    tk = make_toolkit(tmp_path)
    tk.transcriber.numbers_error = RuntimeError("boom")
    note = asyncio.run(tk.run(ONE_SECOND, "gate_entry", "hi"))
    assert note["transcript"]["text"] == "Ramesh has come for flat 711"
    assert note["transcript"]["numbers_error"] == "RuntimeError: boom"
    assert note["record"]["status"] == "complete"


def done_note(tk, record_type="gate_entry", lang="en"):
    return asyncio.run(tk.run(ONE_SECOND, record_type, lang))


def test_changed_transcript_drops_the_old_record(tmp_path):
    tk = make_toolkit(tmp_path)
    note_id = done_note(tk)["id"]
    tk.transcriber.text = "Suresh has come for flat 350"
    assert "record" not in asyncio.run(tk.transcribe(note_id))
    assert tk.pending("extract") == [note_id]


def test_changed_numbers_drop_the_old_record(tmp_path):
    tk = make_toolkit(tmp_path)
    note_id = done_note(tk, lang="hi")["id"]
    tk.transcriber.transcribe_numbers = lambda pcm: (["350"], "fake-en")
    assert "record" not in asyncio.run(tk.transcribe(note_id))


def test_same_transcript_keeps_the_record(tmp_path):
    tk = make_toolkit(tmp_path)
    note = done_note(tk)
    assert asyncio.run(tk.transcribe(note["id"]))["record"] == note["record"]


def test_failed_rerun_keeps_transcript_and_record(tmp_path, capsys):
    tk = make_toolkit(tmp_path)
    note = done_note(tk)
    tk.transcriber.error = RuntimeError("oom")
    after = asyncio.run(tk.transcribe(note["id"]))
    assert (after["transcript"], after["record"]) == (note["transcript"], note["record"])
    assert after["transcript_error"] == "RuntimeError: oom"
    main(["transcribe", note["id"]], toolkit=tk)
    assert "RuntimeError: oom" in capsys.readouterr().out
    tk.transcriber.error = None
    assert "transcript_error" not in asyncio.run(tk.transcribe(note["id"]))


def test_all_pending_type_is_a_filter(tmp_path):
    tk = make_toolkit(tmp_path)
    ids = {}
    for record_type in ("gate_entry", "expense"):
        ids[record_type] = tk.capture(ONE_SECOND, record_type, "en")["id"]
        asyncio.run(tk.transcribe(ids[record_type]))
    assert main(["extract", "--all-pending", "--type", "expense"], toolkit=tk) == 0
    assert "record" in tk.store.load(ids["expense"])
    gate = tk.store.load(ids["gate_entry"])
    assert gate["record_type"] == "gate_entry" and "record" not in gate


def test_all_pending_rejects_unknown_type(tmp_path):
    assert main(["extract", "--all-pending", "--type", "stock"], toolkit=make_toolkit(tmp_path)) == 2


def test_id_and_all_pending_together_are_rejected(tmp_path):
    tk = make_toolkit(tmp_path)
    note_id = tk.capture(ONE_SECOND, "expense", "en")["id"]
    assert main(["transcribe", note_id, "--all-pending"], toolkit=tk) == 2


def test_names_file_reaches_whisper_and_is_reread(tmp_path):
    tk = make_toolkit(tmp_path)
    tk.names_file = tmp_path / "names.txt"
    note_id = tk.capture(ONE_SECOND, "gate_entry", "en")["id"]
    for content, expected in ((None, None), ("# staff\nRamesh\n\n Divya Sharma \n", "Names: Ramesh, Divya Sharma."),
                              ("Imran\n", "Names: Imran.")):
        if content:
            tk.names_file.write_text(content, encoding="utf-8")
        asyncio.run(tk.transcribe(note_id))
        assert expected is None and "Names:" not in tk.transcriber.prompts[-1] \
            or tk.transcriber.prompts[-1].endswith(expected)


@pytest.mark.parametrize("content", [b"\xef\xbb\xbfRamesh\r\nJos\xe9\r\n", b"Ramesh\nImran"])
def test_names_file_from_windows_does_not_break_transcription(tmp_path, content):
    tk = make_toolkit(tmp_path)
    tk.names_file = tmp_path / "names.txt"
    tk.names_file.write_bytes(content)
    note_id = tk.capture(ONE_SECOND, "gate_entry", "en")["id"]
    assert "error" not in asyncio.run(tk.transcribe(note_id))["transcript"]
    assert "Names: Ramesh, " in tk.transcriber.prompts[-1]
