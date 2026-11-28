"""Notes HTTP API on the dictation server, with a fake toolkit backend (no real models)."""
import io
import sys
import wave
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from server import create_app  # noqa: E402
from test_voicekit import FakeChat, FakeTranscriber, make_toolkit  # noqa: E402

OWN = {"Origin": "http://127.0.0.1:8765"}
EVIL = {"Origin": "https://evil.example"}


class NoDictation:
    def transcribe(self, *_a, **_k):
        return ""

    async def cleanup(self, raw, ctx):
        return raw


def wav_bytes(seconds: float) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"\0\0" * int(16000 * seconds))
    return buf.getvalue()


def make_client(tmp_path, chat=None):
    tk = make_toolkit(tmp_path, chat=chat)
    # allowed_origins=set() is extension mode for the dictation socket: any website may connect.
    app = create_app(NoDictation(), allowed_origins=set(), partials=False,
                     toolkit=tk, notes_origins={"http://127.0.0.1:8765"})
    return TestClient(app, base_url="http://127.0.0.1:8765")


@pytest.fixture
def client(tmp_path):
    return make_client(tmp_path)


def post_note(client, body, type_="gate_entry", lang="en", headers=OWN):
    return client.post(f"/v1/notes?type={type_}&lang={lang}", content=body,
                       headers={**headers, "Content-Type": "audio/wav"})


def test_post_note_runs_all_stages(client):
    r = post_note(client, wav_bytes(1))
    assert r.status_code == 200, r.text
    note = r.json()
    assert note["record"]["fields"]["flat"] == "711"
    assert client.get(f"/v1/notes/{note['id']}", headers=OWN).json() == note
    audio = client.get(f"/v1/notes/{note['id']}/audio", headers=OWN)
    assert audio.headers["content-type"] == "audio/wav"
    assert [n["id"] for n in client.get("/v1/notes").json()] == [note["id"]]


def test_notes_api_rejects_foreign_origin_even_in_extension_mode(client):
    assert post_note(client, wav_bytes(1), headers=EVIL).status_code == 403
    assert client.get("/v1/notes", headers=EVIL).status_code == 403
    assert client.get("/v1/record-types", headers=EVIL).status_code == 403


def test_bad_input(client):
    assert post_note(client, wav_bytes(1), type_="stock").status_code == 400
    assert post_note(client, wav_bytes(1), lang="ta").status_code == 400
    assert post_note(client, b"junk").status_code == 400
    short = post_note(client, wav_bytes(0.1))
    assert short.status_code == 400 and "recording too short" in short.text
    assert post_note(client, b"\0" * (20 * 1024 * 1024 + 1)).status_code == 413


def test_bad_id_is_404(client):
    assert client.get("/v1/notes/2026-11-28/..%2F..%2Fsecret").status_code == 404
    assert client.get("/v1/notes/x/y").status_code == 404
    assert client.get("/v1/notes/x/y/audio").status_code == 404
    assert client.post("/v1/notes/x/y/extract").status_code == 404


def test_rerun_stages_over_http(client):
    note = post_note(client, wav_bytes(1)).json()
    again = client.post(f"/v1/notes/{note['id']}/extract?type=expense", headers=OWN).json()
    assert again["record_type"] == "expense"
    assert client.post(f"/v1/notes/{note['id']}/transcribe", headers=OWN).status_code == 200
    assert client.post(f"/v1/notes/{note['id']}/extract?type=stock", headers=OWN).status_code == 400


def test_post_note_with_llm_down(tmp_path):
    client = make_client(tmp_path, chat=FakeChat(httpx.ConnectError("down")))
    r = post_note(client, wav_bytes(1))
    assert r.status_code == 200
    assert r.json()["transcript"]["text"]
    assert "error" in r.json()["record"]


def test_record_types(client):
    types = {t["name"]: t for t in client.get("/v1/record-types").json()}
    assert set(types) == {"gate_entry", "expense"}
    assert "hi" in types["gate_entry"]["title"]
    assert {"name": "flat", "required": True, "source": "spoken"} in types["gate_entry"]["fields"]


def test_dictation_still_served(client):
    assert "Local Dictation" in client.get("/").text


def test_serves_notes_page(client):
    page = client.get("/notes")
    assert page.status_code == 200
    assert "Voice notes" in page.text and "/v1/record-types" in page.text
    worklet = client.get("/pcm16-worklet.js")
    assert "registerProcessor" in worklet.text
    assert worklet.headers["content-type"].startswith("application/javascript")


def test_dns_rebinding_without_origin_is_rejected(client):
    # Same-origin GETs carry no Origin header; a rebound attacker domain shows up in Host.
    rebound = {"Host": "evil.example:8765"}
    assert client.get("/v1/notes", headers=rebound).status_code == 403
    assert client.get("/v1/record-types", headers=rebound).status_code == 403
    assert client.get("/v1/notes", headers={"Host": "127.0.0.1:8765"}).status_code == 200
