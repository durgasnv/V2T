"""Per-language Whisper routing and the shared Ollama call, with fake models (no downloads)."""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import pipeline as pipeline_module  # noqa: E402
from pipeline import Pipeline, ollama_chat  # noqa: E402

PCM = b"\x00\x00" * 16000


class Seg:
    def __init__(self, text):
        self.text = text


class FakeModel:
    def __init__(self, name):
        self.name = name
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        return [Seg(" नमस्ते ")], None


class FakeLoader:
    def __init__(self):
        self.loaded = []
        self.models = {}

    def __call__(self, name):
        self.loaded.append(name)
        self.models[name] = FakeModel(name)
        return self.models[name]


def test_routes_languages_to_models(monkeypatch):
    monkeypatch.setitem(pipeline_module.ASR_MODELS, "hi", "small")
    loader = FakeLoader()
    pipe = Pipeline("small.en", loader=loader)
    text, model = pipe.transcribe_language(PCM, "hi")
    assert (text, model) == ("नमस्ते", "small")
    assert loader.models["small"].calls[0]["language"] == "hi"


def test_models_load_once(monkeypatch):
    monkeypatch.setitem(pipeline_module.ASR_MODELS, "hi", "small")
    loader = FakeLoader()
    pipe = Pipeline("small.en", loader=loader)
    pipe.transcribe_language(PCM, "hi")
    pipe.transcribe_language(PCM, "hi")
    pipe.transcribe_language(PCM, "en")
    assert loader.loaded.count("small") == 1
    assert loader.loaded == ["small.en", "small"]
    assert loader.models["small.en"].calls[0]["language"] == "en"


def test_unknown_language_rejected():
    pipe = Pipeline("small.en", loader=FakeLoader())
    with pytest.raises(ValueError, match="unsupported language: ta"):
        pipe.transcribe_language(PCM, "ta")


def test_ollama_chat_passes_format_and_falls_back(monkeypatch):
    requests = []

    class FakeResponse:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self.payload = payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError("model missing")

        def json(self):
            return self.payload

    class FakeAsyncClient:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def post(self, _url, json):
            requests.append(json)
            if json["model"] == pipeline_module.LLM_MODEL:
                return FakeResponse(404, {"error": "not found"})
            return FakeResponse(200, {"message": {"content": "{}"}})

    monkeypatch.setattr(pipeline_module.httpx, "AsyncClient", FakeAsyncClient)
    result = asyncio.run(ollama_chat([{"role": "user", "content": "x"}], fmt={"type": "object"}))
    assert requests[0]["format"] == {"type": "object"}
    assert result == ("{}", pipeline_module.LLM_FALLBACK_MODEL)


def test_broken_byte_characters_removed():
    class Broken(FakeModel):
        def transcribe(self, audio, **kwargs):
            return [Seg("�Paid Rs 400.�")], None

    pipe = Pipeline("small.en", loader=lambda name: Broken(name))
    assert pipe.transcribe_language(PCM, "en") == ("Paid Rs 400.", "small.en")


def test_hint_becomes_initial_prompt_and_timestamps_stay_on():
    loader = FakeLoader()
    pipe = Pipeline("small.en", loader=loader)
    pipe.transcribe_language(PCM, "en", prompt="Gate entry: visitor name, flat number.")
    call = loader.models["small.en"].calls[0]
    assert call["initial_prompt"] == "Gate entry: visitor name, flat number."
    # The Hindi-trained model cuts sentences short when timestamps are switched off.
    assert not call.get("without_timestamps")
    pipe.transcribe_language(PCM, "en")
    assert loader.models["small.en"].calls[1]["initial_prompt"] is None


def test_hindi_defaults_to_local_hindi_trained_model():
    assert pipeline_module.DEFAULT_HI_MODEL.endswith("models/whisper-hindi-small-ct2")


def test_telugu_defaults_to_local_telugu_trained_model():
    default = pipeline_module.DEFAULT_TE_MODEL
    assert default.replace("\\", "/").endswith("models/whisper-telugu-small-ct2")
    assert "te" in pipeline_module.ASR_MODELS


def test_missing_local_model_says_how_to_get_it(tmp_path):
    with pytest.raises(FileNotFoundError, match="fetch-models"):
        pipeline_module._load_whisper(str(tmp_path / "models" / "whisper-hindi-small-ct2"))


def test_warm_up_loads_every_language_model_and_reports_failures(monkeypatch):
    monkeypatch.setitem(pipeline_module.ASR_MODELS, "hi", "missing-hi")
    loader = FakeLoader()

    def load(name):
        if name == "missing-hi":
            raise FileNotFoundError("run tools/fetch-models.sh")
        return loader(name)

    pipe = Pipeline("small.en", loader=load)
    problems = pipe.warm_up(["en", "hi"])
    assert loader.loaded == ["small.en"]                      # en already loaded, not twice
    assert list(problems) == ["hi"] and "fetch-models" in problems["hi"]


def test_ollama_preload_sends_empty_chat_with_keep_alive(monkeypatch):
    requests = []

    class FakeResponse:
        status_code = 200

    class FakeAsyncClient:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def post(self, _url, json):
            requests.append(json)
            return FakeResponse()

    monkeypatch.setattr(pipeline_module.httpx, "AsyncClient", FakeAsyncClient)
    assert asyncio.run(pipeline_module.ollama_preload()) == pipeline_module.LLM_MODEL
    assert requests == [{"model": pipeline_module.LLM_MODEL, "messages": [],
                         "keep_alive": pipeline_module.LLM_KEEP_ALIVE}]


def test_numbers_pass_uses_english_model_and_returns_digit_groups(monkeypatch):
    class Numbers(FakeModel):
        def transcribe(self, audio, **kwargs):
            self.calls.append(kwargs)
            return [Seg("Hi, I am flat number 403."), Seg("Phone 912-345-6780, flat 403, 7")], None

    loaded = {}

    def load(name):
        loaded[name] = Numbers(name)
        return loaded[name]

    pipe = Pipeline("small.en", loader=load)
    numbers, model = pipe.transcribe_numbers(PCM)
    assert (numbers, model) == (["403", "9123456780"], "small.en")
    call = loaded["small.en"].calls[0]
    assert call["language"] == "en"
    assert call["temperature"] == 0.0                 # no retries: they made it slow
    assert call["no_repeat_ngram_size"] == 3          # stops "201, 201, 201..." loops


@pytest.mark.parametrize("text, expected", [
    ("my phone number is 912-345-6780.", ["9123456780"]),
    ("number 912 345 6780", ["9123456780"]),
    ("1,2,3,4,5,6,7,8,9,0", ["1234567890"]),
    ("1, 2, 3, 4, 5, 6, 7, 8, 9, 0", ["1234567890"]),
    ("flat 201, 1234567890", ["201", "1234567890"]),
    ("paid 2,500 rupees", ["2500"]),
    ("flat 201 and 201 again, 7 people", ["201"]),
])
def test_digit_groups(text, expected):
    assert pipeline_module.digit_groups(text) == expected


def test_digit_groups_offers_phone_said_in_parts():
    assert pipeline_module.digit_groups("flat 201, number 12345, 67890") == \
        ["201", "12345", "67890", "1234567890"]
    assert pipeline_module.digit_groups("98, 76, 54, 32, 10") == \
        ["98", "76", "54", "32", "10", "9876543210"]
