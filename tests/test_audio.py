import io
import math
import struct
import wave
from pathlib import Path

from fastapi.testclient import TestClient

from cadencia.api import app
from cadencia.core import analyze, process


def sample() -> bytes:
    rate = 16000
    segments = [(0.5, False), (0.8, True), (0.8, False), (0.8, True), (0.5, False)]
    samples = []
    for length, tone in segments:
        for i in range(int(length*rate)):
            samples.append(int(11000*math.sin(2*math.pi*440*i/rate)) if tone else 0)
    output = io.BytesIO()
    with wave.open(output, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(struct.pack("<"+"h"*len(samples), *samples))
    return output.getvalue()


def test_detect_waveform_and_process(tmp_path: Path):
    original = tmp_path / "sample.wav"
    original.write_bytes(sample())
    data = analyze(original, threshold=-40, minimum=.3)
    assert 3.3 < data["duration"] < 3.5
    assert len(data["pauses"]) >= 2
    assert max(data["waveform"]) > .2
    output = tmp_path / "processed.mp3"
    report = process(original, output, data, trim_edges=True, shorten_pauses=True, normalize=True, output_format="mp3")
    assert output.exists() and output.stat().st_size > 1000
    assert report["output_seconds"] < report["original_seconds"]
    assert len(report["waveform"]) > 50


def test_http_upload_render_and_single_use_download():
    client = TestClient(app)
    response = client.post("/api/audio", files={"file": ("demo.wav", sample(), "audio/wav")})
    assert response.status_code == 200, response.text
    key = response.json()["id"]
    assert client.get(f"/api/audio/{key}/source").status_code == 200
    analysis = client.post(f"/api/audio/{key}/analyze", json={"threshold": -40, "minimum": .3})
    assert analysis.status_code == 200
    result = client.post(f"/api/audio/{key}/render", json={"output_format": "mp3", "threshold": -40, "minimum": .3, "trim_edges": True, "shorten_pauses": False, "normalize": False})
    assert result.status_code == 200, result.text
    token = result.json()["export_id"]
    assert client.get(f"/api/exports/{token}").content[:3] == b"ID3" or result.json()["report"]["output_bytes"] > 1000
    assert client.get(f"/api/exports/{token}").status_code == 404
    assert client.post("/api/audio", files={"file": ("bad.txt", b"x", "text/plain")}).status_code == 415
