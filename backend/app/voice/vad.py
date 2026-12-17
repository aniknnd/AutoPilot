"""Voice activity detection: Silero VAD (ONNX) with an energy fallback.

Silero path uses the standard stateful inference loop: 512-sample
frames at 16kHz, persistent (h, c) state tensors of shape (2, 1, 128),
and a scalar ``sr`` input.  If the model file or onnxruntime is missing
the detector transparently falls back to an adaptive energy VAD and
``engine`` reports "energy".
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

SR = 16000
_FRAME = 512  # 32ms @ 16kHz


class SpeechActivityDetector:
    def __init__(self, model_path: str | Path | None = None):
        self.model_path = Path(model_path) if model_path else self._default_path()
        self.engine = "energy"
        self._session = None
        self._state = None
        if self.model_path is not None and Path(self.model_path).exists():
            try:
                import onnxruntime as ort

                opts = ort.SessionOptions()
                opts.log_severity_level = 3
                self._session = ort.InferenceSession(
                    str(self.model_path), sess_options=opts,
                    providers=["CPUExecutionProvider"])
                self.engine = "silero"
            except Exception:
                self._session = None
                self.engine = "energy"

    @staticmethod
    def _default_path() -> Path | None:
        try:
            from app.config import settings

            p = settings.models_dir / "vad" / "silero_vad.onnx"
            return p if p.exists() else None
        except Exception:
            return None

    # -- public -----------------------------------------------------------
    def timestamps(
        self,
        samples: np.ndarray,
        sr: int = SR,
        threshold: float = 0.5,
        min_silence_s: float = 0.3,
        pad_s: float = 0.05,
    ) -> list[tuple[float, float]]:
        """Speech segments as (start_s, end_s) pairs."""
        if samples is None or len(samples) == 0:
            return []
        samples = np.asarray(samples, dtype=np.float32)
        if sr != SR:  # cheap linear resample; callers normally pass 16k
            n_out = int(round(len(samples) * SR / sr))
            samples = np.interp(
                np.linspace(0, len(samples) - 1, n_out),
                np.arange(len(samples)), samples).astype(np.float32)
        if self.engine == "silero" and self._session is not None:
            flags = self._silero_flags(samples, threshold)
        else:
            flags = self._energy_flags(samples)
        return self._flags_to_segments(flags, pad_s=pad_s,
                                        min_silence_s=min_silence_s,
                                        total_s=len(samples) / SR)

    speech_timestamps = timestamps  # alias matching silero naming

    # -- silero -----------------------------------------------------------
    def _silero_flags(self, samples: np.ndarray, threshold: float) -> list[bool]:
        # Current silero-vad ONNX (v5+) expects each 512-sample frame
        # preceded by 64 samples of context (576 total) and a scalar
        # int64 `sr` tensor; state is (2, 1, 128).
        context = 64
        state = np.zeros((2, 1, 128), dtype=np.float32)
        sr_in = np.array(SR, dtype=np.int64)
        prev = np.zeros(context, dtype=np.float32)
        flags: list[bool] = []
        n_frames = int(np.ceil(len(samples) / _FRAME)) or 1
        for i in range(n_frames):
            frame = samples[i * _FRAME:(i + 1) * _FRAME]
            if len(frame) < _FRAME:
                frame = np.pad(frame, (0, _FRAME - len(frame)))
            inp = np.concatenate([prev, frame]).astype(np.float32)
            prev = frame[-context:]
            out, state = self._session.run(
                None,
                {"input": inp.reshape(1, -1), "state": state, "sr": sr_in},
            )
            flags.append(bool(float(np.asarray(out).reshape(-1)[0]) >= threshold))
        return flags

    # -- energy fallback ----------------------------------------------------
    @staticmethod
    def _energy_flags(samples: np.ndarray) -> list[bool]:
        n_frames = int(np.ceil(len(samples) / _FRAME)) or 1
        rms = np.empty(n_frames, dtype=np.float32)
        for i in range(n_frames):
            frame = samples[i * _FRAME:(i + 1) * _FRAME]
            rms[i] = float(np.sqrt(np.mean(np.square(frame)))) if len(frame) else 0.0
        # Adaptive threshold: a little above the quiet-floor (20th pct),
        # with absolute floors so digital silence never triggers.
        floor = float(np.percentile(rms, 20)) if len(rms) else 0.0
        thresh = max(0.01, floor * 2.5 + 0.002)
        return [bool(r >= thresh) for r in rms]

    # -- segment building ---------------------------------------------------
    @staticmethod
    def _flags_to_segments(flags, pad_s, min_silence_s, total_s):
        if not flags:
            return []
        frame_s = _FRAME / SR
        segments: list[tuple[float, float]] = []
        start = None
        last_speech = -1
        for i, is_speech in enumerate(flags):
            if is_speech:
                if start is None:
                    start = i * frame_s
                last_speech = i
            elif start is not None and (i - last_speech - 1) * frame_s >= min_silence_s:
                segments.append((start, (last_speech + 1) * frame_s))
                start = None
        if start is not None:
            segments.append((start, (last_speech + 1) * frame_s))
        out = []
        for s, e in segments:
            s = max(0.0, s - pad_s)
            e = min(total_s, e + pad_s)
            if out and s - out[-1][1] < min_silence_s:
                out[-1] = (out[-1][0], e)
            else:
                out.append((round(s, 3), round(e, 3)))
        return out
