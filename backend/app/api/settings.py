"""User settings (non-secret). API keys never pass through here (Phase 3
stores them in the OS keyring — see app/security/secret_store.py)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter(prefix="/settings", tags=["settings"])

SECRET_KEYS = {"api_key", "apiKey", "token", "password"}


class SettingsPatch(BaseModel):
    values: dict


@router.get("")
async def get_settings(request: Request) -> dict:
    return await request.app.state.repo.get_settings()


@router.put("")
async def put_settings(request: Request, body: SettingsPatch) -> dict:
    clean = {k: v for k, v in body.values.items() if k not in SECRET_KEYS}
    return await request.app.state.repo.set_settings(clean)
