"""LLM provider endpoints.

Catalog + per-provider config (non-secret settings in SQLite, API keys in
the OS keyring via ``app.security.secret_store`` — keys are never returned).

Settings repo keys: ``active_provider``, ``providers_config``
(dict id -> {base_url, model}), plus legacy ``ollama_url`` / ``ollama_model``
respected (and kept in sync on write) for the ollama provider.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.providers.base import ProviderError
from app.providers.registry import (
    DEFAULT_BASE_URLS, available_providers, get_provider, provider_meta,
)
from app.security import secret_store
from app.security.secret_store import SecretStoreUnavailable

router = APIRouter(prefix="/providers", tags=["providers"])


class ProviderConfigBody(BaseModel):
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None  # omitted=keep, ""=delete, value=set


class ProviderTestBody(BaseModel):
    base_url: str = ""


# -- helpers ----------------------------------------------------------------


def _providers_config(repo_cfg: dict) -> dict:
    raw = repo_cfg.get("providers_config")
    return raw if isinstance(raw, dict) else {}


def _effective(pid: str, repo_cfg: dict, app_settings) -> tuple[str, str, dict]:
    """(base_url, model, stored-nonsecret-cfg) resolved: per-provider config,
    then legacy ollama keys, then app defaults."""
    pcfg = dict(_providers_config(repo_cfg).get(pid) or {})
    if pid == "ollama":
        base_url = pcfg.get("base_url") or repo_cfg.get("ollama_url") \
            or app_settings.ollama_url
        model = pcfg.get("model") or repo_cfg.get("ollama_model") \
            or app_settings.ollama_model or ""
    else:
        base_url = pcfg.get("base_url") or DEFAULT_BASE_URLS.get(pid, "")
        model = pcfg.get("model") or ""
    return base_url, model, pcfg


def _has_key(pid: str) -> bool:
    try:
        return secret_store.has_secret(pid)
    except SecretStoreUnavailable:
        return False  # catalog must stay readable with no keyring backend


def _entry(pid: str, repo_cfg: dict, app_settings) -> dict:
    meta = provider_meta(pid) or {}
    base_url, model, pcfg = _effective(pid, repo_cfg, app_settings)
    has_api_key = _has_key(pid)
    configured = bool(pcfg) or has_api_key or (
        pid == "ollama" and bool(repo_cfg.get("ollama_url") or repo_cfg.get("ollama_model")))
    return {
        "id": pid,
        "label": meta.get("label", pid),
        "phase": meta.get("phase", 3),
        "capabilities": meta.get("capabilities", {}),
        "configured": configured,
        "has_api_key": has_api_key,
        "base_url": base_url,
        "model": model,
        "active": repo_cfg.get("active_provider") == pid,
    }


def _require_provider(pid: str) -> dict:
    meta = provider_meta(pid)
    if meta is None:
        known = ", ".join(p["id"] for p in available_providers())
        raise HTTPException(
            status_code=404,
            detail=f"Unknown provider '{pid}'. Available providers: {known}.")
    return meta


def _resolved_cfg(pid: str, repo_cfg: dict, app_settings,
                  base_url_override: str = "") -> dict:
    base_url, model, _ = _effective(pid, repo_cfg, app_settings)
    if base_url_override:
        base_url = base_url_override
    try:
        api_key = secret_store.get_secret(pid) or ""
    except SecretStoreUnavailable:
        api_key = ""
    return {"base_url": base_url, "model": model, "api_key": api_key}


# -- endpoints --------------------------------------------------------------


@router.get("")
async def list_providers(request: Request) -> list[dict]:
    repo_cfg = await request.app.state.repo.get_settings()
    return [_entry(p["id"], repo_cfg, request.app.state.settings)
            for p in available_providers()]


@router.put("/{provider_id}/config")
async def put_provider_config(request: Request, provider_id: str,
                              body: ProviderConfigBody) -> dict:
    _require_provider(provider_id)
    fields = body.model_fields_set
    # Secret handling first: on keyring failure, persist nothing.
    if "api_key" in fields:
        try:
            if body.api_key:
                secret_store.set_secret(provider_id, body.api_key)
            elif body.api_key == "":
                secret_store.delete_secret(provider_id)
        except SecretStoreUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    repo = request.app.state.repo
    repo_cfg = await repo.get_settings()
    providers_config = {k: dict(v) for k, v in _providers_config(repo_cfg).items()
                        if isinstance(v, dict)}
    entry_cfg = dict(providers_config.get(provider_id) or {})
    if "base_url" in fields and body.base_url is not None:
        entry_cfg["base_url"] = body.base_url
    if "model" in fields and body.model is not None:
        entry_cfg["model"] = body.model
    providers_config[provider_id] = entry_cfg

    patch: dict = {"providers_config": providers_config}
    if provider_id == "ollama":  # keep legacy keys (chat.py) in sync
        if entry_cfg.get("base_url"):
            patch["ollama_url"] = entry_cfg["base_url"]
        if entry_cfg.get("model"):
            patch["ollama_model"] = entry_cfg["model"]
    await repo.set_settings(patch)

    repo_cfg = await repo.get_settings()
    return _entry(provider_id, repo_cfg, request.app.state.settings)


@router.delete("/{provider_id}/config")
async def delete_provider_config(request: Request, provider_id: str) -> dict:
    _require_provider(provider_id)
    try:
        secret_store.delete_secret(provider_id)
    except SecretStoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    repo = request.app.state.repo
    repo_cfg = await repo.get_settings()
    providers_config = {k: dict(v) for k, v in _providers_config(repo_cfg).items()
                        if isinstance(v, dict)}
    providers_config.pop(provider_id, None)
    patch: dict = {"providers_config": providers_config}
    if provider_id == "ollama":
        patch["ollama_url"] = ""
        patch["ollama_model"] = ""
    await repo.set_settings(patch)

    repo_cfg = await repo.get_settings()
    return _entry(provider_id, repo_cfg, request.app.state.settings)


@router.post("/{provider_id}/test")
async def test_provider(request: Request, provider_id: str,
                        body: ProviderTestBody) -> dict:
    _require_provider(provider_id)
    repo_cfg = await request.app.state.repo.get_settings()
    cfg = _resolved_cfg(provider_id, repo_cfg, request.app.state.settings,
                        base_url_override=body.base_url or "")
    provider = get_provider(provider_id, cfg)
    result = await provider.test_connection()
    return {"ok": result.ok, "detail": result.detail, "base_url": cfg["base_url"]}


@router.get("/{provider_id}/models")
async def provider_models(request: Request, provider_id: str) -> dict:
    _require_provider(provider_id)
    repo_cfg = await request.app.state.repo.get_settings()
    cfg = _resolved_cfg(provider_id, repo_cfg, request.app.state.settings)
    provider = get_provider(provider_id, cfg)
    try:
        models = await provider.list_models()
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"models": [m.id for m in models]}
