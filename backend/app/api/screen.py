"""Screen understanding endpoints (Phase 5).

Router prefix /screen (mounted under /api by main.py):
  GET  /status            backend availability + last capture
  POST /capture           fresh screenshot -> {name, backend, width, height, url}
  GET  /file/{name}       serve a screenshot PNG (sanitized, inside screenshots dir)
  POST /ask {question, provider?, model?} -> {answer, via: vision|ocr, ...}
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.vision import capture as capture_mod
from app.vision.image_context import describe
from app.vision.ocr import ocr_image

router = APIRouter(prefix="/screen", tags=["screen"])


def _screenshots_dir(request: Request) -> Path:
    settings = getattr(request.app.state, "settings", None)
    base = getattr(settings, "data_dir", None)
    if base is None:
        from app.config import settings as default_settings
        base = default_settings.data_dir
    return Path(base) / "screenshots"


async def resolve_provider(request: Request, provider_name: str | None = None,
                           model: str | None = None):
    """(provider, name, model) from repo settings + guarded secret store."""
    from app.providers.registry import get_provider
    try:
        cfg_all = await request.app.state.repo.get_settings()
    except Exception:
        cfg_all = {}
    name = provider_name or cfg_all.get("active_provider") or "ollama"
    providers_cfg = cfg_all.get("providers_config") or {}
    pcfg = providers_cfg.get(name) if isinstance(providers_cfg, dict) else None
    pcfg = pcfg if isinstance(pcfg, dict) else {}
    settings = getattr(request.app.state, "settings", None)
    cfg = {
        "base_url": pcfg.get("base_url") or cfg_all.get(f"{name}_url") or cfg_all.get("ollama_url") or getattr(settings, "ollama_url", ""),
        "model": pcfg.get("model") or cfg_all.get(f"{name}_model") or cfg_all.get("ollama_model") or getattr(settings, "ollama_model", ""),
    }
    try:  # secret_store is lead's parallel Phase-3 workstream; import guarded.
        from app.security.secret_store import get_secret
        secret = get_secret(name) if callable(get_secret) else None
        if secret:
            cfg["api_key"] = secret
    except Exception:
        pass
    resolved_model = model or cfg.get("model") or ""
    return get_provider(name, cfg), name, resolved_model


@router.get("/status")
async def screen_status(request: Request) -> dict:
    return capture_mod.status()


@router.post("/capture")
async def screen_capture(request: Request) -> dict:
    try:
        shot = await capture_mod.capture_screen(_screenshots_dir(request))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {
        "name": shot.path.name, "path": shot.path.name, "backend": shot.backend,
        "width": shot.width, "height": shot.height,
        "url": f"/api/screen/file/{shot.path.name}",
    }


@router.get("/file/{name}")
async def screen_file(request: Request, name: str):
    shots_dir = _screenshots_dir(request).resolve()
    candidate = (shots_dir / Path(name).name).resolve()
    if candidate.parent != shots_dir or not candidate.is_file():
        raise HTTPException(status_code=404, detail="screenshot not found")
    return FileResponse(str(candidate), media_type="image/png", filename=candidate.name)


class AskBody(BaseModel):
    question: str
    provider: str | None = None
    model: str | None = None


@router.post("/ask")
async def screen_ask(request: Request, body: AskBody) -> dict:
    try:
        shot = await capture_mod.capture_screen(_screenshots_dir(request))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    base = {"backend": shot.backend, "name": shot.path.name,
            "width": shot.width, "height": shot.height,
            "url": f"/api/screen/file/{shot.path.name}"}
    provider = None
    provider_name = ""
    model = body.model or ""
    try:
        provider, provider_name, model = await resolve_provider(
            request, body.provider, body.model)
    except Exception as exc:  # noqa: BLE001 - fall through to OCR
        ocr = await asyncio.to_thread(ocr_image, shot.path)
        return {**base, "via": "ocr", "answer": ocr["text"][:8000],
                "ocr_engine": ocr["engine"], "vision_error": str(exc),
                "question": body.question}
    try:
        answer = await describe(body.question, shot.path, provider_name=provider_name,
                                model=model, provider=provider)
        return {**base, "via": "vision", "answer": answer, "question": body.question,
                "provider": provider_name, "model": model}
    except Exception as exc:  # noqa: BLE001 - vision unavailable -> OCR context
        try:
            ocr = await asyncio.to_thread(ocr_image, shot.path)
        except Exception as ocr_exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"{exc}; OCR also failed: {ocr_exc}") from exc
        return {**base, "via": "ocr", "answer": ocr["text"][:8000],
                "ocr_engine": ocr["engine"], "vision_error": str(exc),
                "question": body.question}
