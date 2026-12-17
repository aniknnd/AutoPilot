from __future__ import annotations

import time

from fastapi import APIRouter

from app.config import settings

router = APIRouter(tags=["health"])
_started = time.time()


@router.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.version,
        "uptime_s": round(time.time() - _started, 1),
    }
