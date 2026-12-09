"""FFmpeg-backed analysis and processing, with no shell invocation."""
from __future__ import annotations

import array
import json
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

MAX_BYTES = 30 * 1024 * 1024
MAX_DURATION = 30 * 60
MAX_OUTPUT = 180 * 1024 * 1024
POINTS = 640
START = re.compile(r"silence_start:\s*([\d.]+)")
END = re.compile(r"silence_end:\s*([\d.]+)\s*\|\s*silence_duration:\s*([\d.]+)")


class AudioError(ValueError):
    pass


def _run(args: list[str], timeout: int = 120) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise AudioError("FFmpeg e FFprobe precisam estar instalados no sistema.") from exc
    except subprocess.TimeoutExpired as exc:
        raise AudioError("O processamento excedeu o tempo limite.") from exc


def probe(path: Path) -> dict[str, Any]:
    result = _run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name,sample_rate,channels:format=duration", "-of", "json", str(path)])
    if result.returncode:
        raise AudioError("Não foi possível ler o áudio. Verifique se o arquivo é WAV ou MP3 válido.")
    try:
        payload = json.loads(result.stdout)
        stream = payload["streams"][0]
        duration = float(payload["format"]["duration"])
        codec = stream["codec_name"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise AudioError("O arquivo não contém uma faixa de áudio reconhecida.") from exc
    if not math.isfinite(duration) or not 0 < duration <= MAX_DURATION:
        raise AudioError("O áudio deve ter duração entre 0 e 30 minutos.")
    if codec not in {"mp3", "pcm_s16le", "pcm_s24le", "pcm_f32le", "pcm_f64le", "pcm_u8", "pcm_s32le"}:
        raise AudioError("Esta versão aceita MP3 ou WAV PCM.")
    return {"duration": round(duration, 3), "codec": codec, "sample_rate": int(stream["sample_rate"]), "channels": int(stream["channels"])}


def waveform(path: Path) -> list[float]:
    result = _run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", "4000", "-f", "s16le", "pipe:1"])
    if result.returncode:
        raise AudioError("Não foi possível calcular a forma de onda.")
    samples = array.array("h")
    samples.frombytes(result.stdout[:len(result.stdout)//2*2])
    if sys.byteorder != "little": samples.byteswap()
    if not samples: raise AudioError("O áudio não contém amostras.")
    width = max(1, math.ceil(len(samples) / POINTS))
    return [round(min(1, max(abs(v) for v in samples[i:i+width])/32768), 3) for i in range(0,len(samples),width)][:POINTS]


def detect(path: Path, threshold: float, minimum: float, duration: float) -> list[dict[str, float]]:
    if not (-60 <= threshold <= -20) or not (.3 <= minimum <= 3):
        raise AudioError("Sensibilidade ou duração mínima fora do intervalo.")
    result = _run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(path), "-map", "0:a:0", "-af", f"silencedetect=noise={threshold:.1f}dB:d={minimum:.2f}", "-f", "null", "-"])
    if result.returncode:
        raise AudioError("Não foi possível analisar as pausas.")
    events: list[dict[str, float]] = []
    begin: float | None = None
    for line in result.stderr.decode("utf-8", "replace").splitlines():
        start = START.search(line)
        end = END.search(line)
        if start:
            begin = float(start.group(1))
        elif end and begin is not None:
            finish = min(duration, float(end.group(1)))
            if finish > begin: events.append({"start": round(begin, 3), "end": round(finish, 3), "duration": round(finish-begin, 3)})
            begin = None
    if begin is not None and duration > begin:
        events.append({"start": round(begin, 3), "end": round(duration, 3), "duration": round(duration-begin, 3)})
    return events


def analyze(path: Path, threshold: float = -40, minimum: float = .6) -> dict[str, Any]:
    meta = probe(path)
    pauses = detect(path, threshold, minimum, meta["duration"])
    return {**meta, "threshold": threshold, "minimum": minimum, "pauses": pauses, "waveform": waveform(path), "pause_seconds": round(sum(item["duration"] for item in pauses), 3)}


def process(source: Path, destination: Path, analysis: dict[str, Any], *, trim_edges: bool, shorten_pauses: bool, normalize: bool, output_format: str) -> dict[str, Any]:
    if output_format not in {"mp3", "wav"}:
        raise AudioError("Formato de saída inválido.")
    duration = float(analysis["duration"])
    pauses = analysis["pauses"]
    start, end = 0.0, duration
    if trim_edges and pauses:
        if pauses[0]["start"] <= .05: start = max(0, pauses[0]["end"] - .08)
        if pauses[-1]["end"] >= duration-.05: end = min(duration, pauses[-1]["start"] + .08)
    if end-start < .1:
        raise AudioError("O corte removeria todo o áudio. Ajuste a sensibilidade.")
    filters: list[str] = []
    if trim_edges and (start > 0 or end < duration):
        filters.append(f"atrim=start={start:.3f}:end={end:.3f}")
        filters.append("asetpts=PTS-STARTPTS")
    if shorten_pauses:
        filters.append(f"silenceremove=stop_periods=-1:stop_duration={analysis['minimum']:.2f}:stop_threshold={analysis['threshold']:.1f}dB:stop_silence=0.25")
    if normalize:
        filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")
    if not filters: filters.append("anull")
    codec = ["-c:a", "libmp3lame", "-b:a", "192k"] if output_format == "mp3" else ["-c:a", "pcm_s16le"]
    command = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source), "-map", "0:a:0", "-vn", "-af", ",".join(filters), "-ar", "44100", "-ac", "2", *codec, str(destination)]
    result = _run(command, timeout=180)
    if result.returncode:
        raise AudioError("Falha no processamento: " + result.stderr.decode("utf-8", "replace")[-280:])
    if not destination.exists() or destination.stat().st_size > MAX_OUTPUT:
        raise AudioError("A saída excedeu 180 MB ou ficou vazia. Use MP3 ou um áudio menor.")
    output = probe(destination)
    return {"original_seconds": duration, "output_seconds": output["duration"], "removed_seconds": round(max(0, duration-output["duration"]), 3), "trim_edges": trim_edges, "shorten_pauses": shorten_pauses, "normalize": normalize, "format": output_format, "output_bytes": destination.stat().st_size, "waveform": waveform(destination)}
