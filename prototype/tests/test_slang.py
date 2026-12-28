"""Slang and Indian-English words survive both steps: Whisper hears them, cleanup keeps them."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import pipeline as pipeline_module  # noqa: E402
from pipeline import CLEANUP_RULES, Pipeline, build_cleanup_messages  # noqa: E402

PCM = b"\x00\x00" * 16000


class Seg:
    def __init__(self, text):
        self.text = text


class FakeModel:
    def __init__(self):
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        return [Seg(" hi ")], None


def make_pipe():
    model = FakeModel()
    return Pipeline("small.en", loader=lambda _name: model), model


def test_english_dictation_hint_starts_with_slang_then_box_text(monkeypatch):
    monkeypatch.setattr(pipeline_module, "ASR_SLANG_PROMPT", "Arre yaar, gonna.")
    pipe, model = make_pipe()
    pipe.transcribe(PCM, "en", "Dear team,")
    assert model.calls[0]["initial_prompt"] == "Arre yaar, gonna. Dear team,"


def test_slang_hint_used_when_box_is_empty(monkeypatch):
    monkeypatch.setattr(pipeline_module, "ASR_SLANG_PROMPT", "Arre yaar, gonna.")
    pipe, model = make_pipe()
    pipe.transcribe(PCM, None, "")
    assert model.calls[0]["initial_prompt"] == "Arre yaar, gonna."


def test_slang_hint_skipped_for_other_languages(monkeypatch):
    monkeypatch.setattr(pipeline_module, "ASR_SLANG_PROMPT", "Arre yaar, gonna.")
    pipe, model = make_pipe()
    pipe.transcribe(PCM, "hi", "")
    assert model.calls[0]["initial_prompt"] is None


def test_slang_hint_can_be_turned_off(monkeypatch):
    monkeypatch.setattr(pipeline_module, "ASR_SLANG_PROMPT", "")
    pipe, model = make_pipe()
    pipe.transcribe(PCM, "en", "Dear team,")
    assert model.calls[0]["initial_prompt"] == "Dear team,"


def test_cleanup_rules_protect_slang():
    assert "slang" in CLEANUP_RULES
    assert "prepone" in CLEANUP_RULES


def test_cleanup_prompt_shows_a_slang_example():
    messages = build_cleanup_messages("hi", {})
    examples = " ".join(m["content"] for m in messages[1:-1] if m["role"] == "assistant")
    assert "yaar" in examples and "gonna" in examples


def run_cleanup(monkeypatch, raw, answer):
    async def fake_chat(_messages, fmt=None, num_predict=256):
        return answer, "fake"
    monkeypatch.setattr(pipeline_module, "ollama_chat", fake_chat)
    pipe = Pipeline.__new__(Pipeline)
    return asyncio.run(pipe.cleanup(raw, {}))


def test_cleanup_with_a_changed_number_falls_back_to_raw(monkeypatch):
    raw = "the flat costs like 45 lakh"
    assert run_cleanup(monkeypatch, raw, "The flat costs like 4.5 lakh.") == raw


def test_cleanup_may_drop_a_corrected_number(monkeypatch):
    raw = "meet at 3 no wait at 4"
    assert run_cleanup(monkeypatch, raw, "Meet at 4.") == "Meet at 4."


def test_cleanup_may_turn_number_words_into_digits(monkeypatch):
    # Whisper already writes digits; a few words to digits is fine, a new digit string is not.
    raw = "I'll be there in five mins"
    assert run_cleanup(monkeypatch, raw, "I'll be there in 5 mins.") == "I'll be there in 5 mins."


def test_cleanup_that_drops_a_slang_word_falls_back_to_raw(monkeypatch):
    raw = "So I'm gonna call you later yaar."
    assert run_cleanup(monkeypatch, raw, "So I'll call you later, arre?") == raw


def test_cleanup_that_keeps_slang_is_used(monkeypatch):
    raw = "um y'all ain't ready for this"
    assert run_cleanup(monkeypatch, raw, "Y'all ain't ready for this.") == "Y'all ain't ready for this."


def test_slang_check_ignores_curly_apostrophes_and_case(monkeypatch):
    raw = "arre don't take tension"
    assert run_cleanup(monkeypatch, raw, "Arre, don’t take tension.") == "Arre, don’t take tension."
