"""OCR for screenshots (Phase 5 fallback when no vision model is available).

Engine order: tesseract binary (if installed) -> rapidocr-onnxruntime
(pip package, lazy-imported). Raises RuntimeError with install hints when
neither is available.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

_engine = None  # cached RapidOCR instance


def _ocr_tesseract(path: Path) -> str:
    proc = subprocess.run(
        [shutil.which("tesseract"), str(path), "stdout"],
        capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"tesseract failed: {proc.stderr.strip()}")
    return proc.stdout


def _ocr_rapidocr(path: Path) -> str:
    global _engine
    if _engine is None:
        from rapidocr_onnxruntime import RapidOCR
        _engine = RapidOCR()
    result, _elapse = _engine(str(path))
    if not result:
        return ""
    # result rows: [box, text, score]
    return "\n".join(str(row[1]) for row in result if len(row) > 1)


def ocr_image(path) -> dict:
    """Return {"text": str, "engine": "tesseract"|"rapidocr"}."""
    p = Path(path)
    if not p.exists():
        raise RuntimeError(f"image not found: {p}")
    if shutil.which("tesseract"):
        return {"text": _ocr_tesseract(p), "engine": "tesseract"}
    try:
        return {"text": _ocr_rapidocr(p), "engine": "rapidocr"}
    except ImportError as exc:
        raise RuntimeError(
            "no OCR engine available: install the `tesseract` binary "
            "(apt install tesseract-ocr) or `uv pip install rapidocr-onnxruntime`"
        ) from exc
