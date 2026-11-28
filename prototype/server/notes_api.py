"""HTTP API for the voice records toolkit, mounted on the dictation server.

Notes hold personal data (names, phone numbers), so these routes accept requests only from
the server's own pages, even when the dictation socket is open to every site (extension mode).
Requests without an Origin header (curl or scripts on this machine) are allowed when they
address the server as localhost/127.0.0.1.
"""
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from notes import SAMPLE_RATE, NoteNotFound, decode_to_pcm16

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MIN_SECONDS = 0.3


def add_notes_routes(app: FastAPI, toolkit, allowed_origins: set[str]) -> None:
    # Same-origin GETs carry no Origin header, so also pin Host: a DNS-rebinding page
    # (evil.example re-pointed at 127.0.0.1) arrives with its own name in Host.
    allowed_hosts = {urlparse(o).netloc for o in allowed_origins}

    def same_origin_only(request: Request) -> None:
        origin = request.headers.get("origin")
        if origin is not None and origin not in allowed_origins:
            raise HTTPException(403, "origin not allowed")
        if request.headers.get("host") not in allowed_hosts:
            raise HTTPException(403, "host not allowed")

    router = APIRouter(dependencies=[Depends(same_origin_only)])

    @app.exception_handler(NoteNotFound)
    async def not_found(_request, _exc):
        return JSONResponse({"detail": "note not found"}, status_code=404)

    def bad_request(e: ValueError):
        return HTTPException(400, str(e))

    @router.post("/v1/notes")
    async def create_note(request: Request, type: str, lang: str):
        try:
            toolkit._check(type, lang)
        except ValueError as e:
            raise bad_request(e)
        body = await request.body()
        if len(body) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "recording too large")
        try:
            pcm = decode_to_pcm16(body)
        except ValueError as e:
            raise bad_request(e)
        if len(pcm) < SAMPLE_RATE * 2 * MIN_SECONDS:
            raise HTTPException(400, "recording too short")
        return await toolkit.run(pcm, type, lang)

    @router.get("/v1/notes")
    def list_notes(date: str | None = None, status: str | None = None):
        return toolkit.store.list(date=date, status=status)

    @router.get("/v1/record-types")
    def record_types():
        return [{"name": s["name"], "title": s.get("title"),
                 "fields": [{"name": f["name"], "required": bool(f.get("required")),
                             "source": f.get("source", "spoken")} for f in s["fields"]]}
                for s in toolkit.schemas.values()]

    @router.get("/v1/notes/{date}/{name}")
    def get_note(date: str, name: str):
        return toolkit.store.load(f"{date}/{name}")

    @router.get("/v1/notes/{date}/{name}/audio")
    def get_audio(date: str, name: str):
        return FileResponse(toolkit.store.audio_path(f"{date}/{name}"), media_type="audio/wav")

    @router.post("/v1/notes/{date}/{name}/transcribe")
    async def transcribe(date: str, name: str):
        return await toolkit.transcribe(f"{date}/{name}")

    @router.post("/v1/notes/{date}/{name}/extract")
    async def extract(date: str, name: str, type: str | None = None):
        try:
            return await toolkit.extract(f"{date}/{name}", type)
        except ValueError as e:
            raise bad_request(e)

    app.include_router(router)
