"""Audio helpers: ffmpeg decode to 16k mono wav, stdlib-wav loading."""
from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

TARGET_SR = 16000


def decode_to_wav16k(input_path: str | Path) -> Path:
    """Decode any ffmpeg-readable audio to a temp 16kHz mono s16 wav.

    Caller owns the returned temp file and should unlink it.
    """
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg not found on PATH — needed to decode audio uploads")
    fd, name = tempfile.mkstemp(suffix=".wav", prefix="bhai-decode-")
    import os

    os.close(fd)
    out = Path(name)
    cmd = [
        "ffmpeg", "-nostdin", "-y", "-v", "error",
        "-i", str(input_path),
        "-ar", str(TARGET_SR), "-ac", "1", "-c:a", "pcm_s16le",
        str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        out.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg failed to decode {input_path}: {(proc.stderr or '')[:500]}")
    return out


def _samples_from_wave(wf: wave.Wave_read) -> tuple[np.ndarray, int]:
    sr = wf.getframerate()
    nch = wf.getnchannels()
    width = wf.getsampwidth()
    raw = wf.readframes(wf.getnframes())
    if width == 2:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif width == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 4:
        data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise RuntimeError(f"unsupported wav sample width: {width}")
    if nch > 1:
        data = data.reshape(-1, nch).mean(axis=1)
    return data.astype(np.float32), sr


def _resample_to_16k(samples: np.ndarray, sr: int) -> np.ndarray:
    if sr == TARGET_SR or len(samples) == 0:
        return samples
    n_out = int(round(len(samples) * TARGET_SR / sr))
    xp = np.linspace(0, len(samples) - 1, num=len(samples))
    x_new = np.linspace(0, len(samples) - 1, num=n_out)
    return np.interp(x_new, xp, samples).astype(np.float32)


def load_wav_samples(path: str | Path) -> tuple[np.ndarray, int]:
    """Load a wav file as float32 mono samples resampled to 16kHz."""
    with wave.open(str(path), "rb") as wf:
        samples, sr = _samples_from_wave(wf)
    return _resample_to_16k(samples, sr), TARGET_SR


def wav_bytes_to_clip(data: bytes) -> tuple[np.ndarray, int]:
    """Decode in-memory wav bytes to (float32 mono 16k samples, 16000)."""
    with wave.open(io.BytesIO(data), "rb") as wf:
        samples, sr = _samples_from_wave(wf)
    return _resample_to_16k(samples, sr), TARGET_SR
