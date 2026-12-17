"""Model catalog/download endpoints (Phase 2).

Mounted by main.py under /api (lead integrates):
  GET    /api/models                  catalog + status + disk/models_dir
  POST   /api/models/{id}/download    start background download
  POST   /api/models/{id}/cancel      cancel a running download
  GET    /api/models/downloads        active progress snapshot
  DELETE /api/models/{id}             remove model files + registry entry
"""
from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from app.config import settings
from app.models.manager import ModelManager, get_manager

router = APIRouter(tags=["models"])

_managers: dict[str, ModelManager] = {}


def _manager(request: Request | None = None) -> ModelManager:
    """Singleton bound to the app's settings.models_dir."""
    cfg = getattr(getattr(request, "app", None), "state", None)
    cfg = getattr(cfg, "settings", None) if cfg is not None else None
    models_dir = Path(cfg.models_dir) if cfg is not None else settings.models_dir
    key = str(models_dir)
    if key not in _managers:
        _managers[key] = get_manager(models_dir)
    return _managers[key]


# Public singleton accessor (no-arg -> settings.models_dir), for main.py
# to hook on_progress later.
def manager() -> ModelManager:
    return _manager()


@router.get("/models")
async def list_models(request: Request) -> dict:
    mgr = _manager(request)
    models = []
    for spec in mgr.catalog():
        entry = dict(spec)
        entry.update(mgr.status(spec["id"]))
        models.append(entry)
    try:
        free_gb = round(shutil.disk_usage(mgr.models_dir).free / 2**30, 1)
    except OSError:
        free_gb = 0.0
    return {"models": models, "disk_free_gb": free_gb,
            "models_dir": str(mgr.models_dir)}


@router.get("/models/downloads")
async def list_downloads(request: Request) -> dict:
    return _manager(request).downloads_snapshot()


@router.post("/models/{model_id}/download")
async def start_download(model_id: str, request: Request) -> dict:
    mgr = _manager(request)
    try:
        mgr.start(model_id)
    except KeyError:
        raise HTTPException(404, f"unknown model id {model_id!r}")
    except RuntimeError as exc:
        raise HTTPException(400, str(exc))
    return {"started": True, "model_id": model_id, "state": "downloading"}


@router.post("/models/{model_id}/cancel")
async def cancel_download(model_id: str, request: Request) -> dict:
    mgr = _manager(request)
    try:
        cancelled = mgr.cancel(model_id)
    except KeyError:
        raise HTTPException(404, f"unknown model id {model_id!r}")
    return {"cancelled": cancelled, "model_id": model_id}


@router.delete("/models/{model_id}")
async def delete_model(model_id: str, request: Request) -> dict:
    mgr = _manager(request)
    try:
        removed = mgr.remove(model_id)
    except KeyError:
        raise HTTPException(404, f"unknown model id {model_id!r}")
    return {"removed": removed, "model_id": model_id}
