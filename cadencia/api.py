"""Local ephemeral API for Cadência."""
from __future__ import annotations

import shutil
import tempfile
import time
import uuid
import asyncio
from collections import OrderedDict
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from .core import MAX_BYTES, AudioError, analyze, process, probe

@asynccontextmanager
async def lifespan(_: FastAPI):
    async def sweep():
        while True:
            await asyncio.sleep(60)
            _clean(_sessions, 3)
            _clean(_exports, 3)
    task = asyncio.create_task(sweep())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        for store in (_sessions, _exports):
            for item in store.values():
                shutil.rmtree(item.directory, ignore_errors=True)
            store.clear()


app = FastAPI(title="Cadência API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"], allow_methods=["GET", "POST"], allow_headers=["*"])
TTL = 1800


@dataclass
class Session:
    created: float
    directory: Path
    path: Path
    filename: str


_sessions: OrderedDict[str, Session] = OrderedDict()
_exports: OrderedDict[str, Session] = OrderedDict()


def _clean(store: OrderedDict[str, Session], max_count: int):
    for key, item in list(store.items()):
        if time.time() - item.created > TTL:
            store.pop(key)
            shutil.rmtree(item.directory, ignore_errors=True)
    while len(store) > max_count:
        _, old = store.popitem(last=False)
        shutil.rmtree(old.directory, ignore_errors=True)


def _get(key: str) -> Session:
    _clean(_sessions, 3)
    item = _sessions.get(key)
    if item is None: raise HTTPException(404, "Sessão expirada. Importe novamente.")
    _sessions.move_to_end(key)
    return item


class AnalysisOptions(BaseModel):
    threshold: float = Field(default=-40, ge=-60, le=-20)
    minimum: float = Field(default=.6, ge=.3, le=3)


class RenderOptions(AnalysisOptions):
    trim_edges: bool = True
    shorten_pauses: bool = False
    normalize: bool = True
    output_format: str = Field(default="mp3", pattern="^(mp3|wav)$")


@app.get("/api/health")
def health():
    return {"status": "ok", "version": "0.1.0"}


@app.post("/api/audio")
async def upload(file: UploadFile = File(...)):
    filename = file.filename or ""
    ext = Path(filename).suffix.lower()
    if ext not in {".wav", ".mp3"}:
        raise HTTPException(415, "Envie um WAV ou MP3.")
    data = await file.read(MAX_BYTES+1)
    await file.close()
    if not data or len(data) > MAX_BYTES:
        raise HTTPException(413, "Arquivo vazio ou maior que 30 MB.")
    directory = Path(tempfile.mkdtemp(prefix="cadencia-source-"))
    source = directory / ("source"+ext)
    try:
        source.write_bytes(data)
        analysis = analyze(source)
    except (AudioError, OSError) as exc:
        shutil.rmtree(directory, ignore_errors=True)
        raise HTTPException(422, str(exc)) from exc
    key = uuid.uuid4().hex
    _sessions[key] = Session(time.time(), directory, source, Path(filename).name)
    _clean(_sessions, 3)
    return {"id": key, "filename": Path(filename).name, **analysis}


@app.get("/api/audio/{key}/source")
def source_audio(key: str):
    item = _get(key)
    media = "audio/mpeg" if item.path.suffix == ".mp3" else "audio/wav"
    return FileResponse(item.path, media_type=media, headers={"Cache-Control": "no-store"})


@app.post("/api/audio/{key}/analyze")
def reanalyze(key: str, options: AnalysisOptions):
    try: return analyze(_get(key).path, options.threshold, options.minimum)
    except AudioError as exc: raise HTTPException(422, str(exc)) from exc


@app.post("/api/audio/{key}/render")
def render(key: str, options: RenderOptions):
    item = _get(key)
    directory = Path(tempfile.mkdtemp(prefix="cadencia-export-"))
    output = directory / ("cadencia-processado."+options.output_format)
    try:
        analysis = analyze(item.path, options.threshold, options.minimum)
        report = process(item.path, output, analysis, trim_edges=options.trim_edges, shorten_pauses=options.shorten_pauses, normalize=options.normalize, output_format=options.output_format)
    except (AudioError, OSError) as exc:
        shutil.rmtree(directory, ignore_errors=True)
        raise HTTPException(422, str(exc)) from exc
    token = uuid.uuid4().hex
    _exports[token] = Session(time.time(), directory, output, output.name)
    _clean(_exports, 3)
    return {"export_id": token, "report": report, "filename": output.name}


@app.get("/api/exports/{token}")
def download(token: str):
    _clean(_exports, 3)
    item = _exports.pop(token, None)
    if item is None: raise HTTPException(404, "Download expirado. Processe novamente.")
    media = "audio/mpeg" if item.path.suffix == ".mp3" else "audio/wav"
    return FileResponse(item.path, media_type=media, filename=item.filename, headers={"Cache-Control": "no-store"}, background=BackgroundTask(shutil.rmtree, item.directory, ignore_errors=True))
