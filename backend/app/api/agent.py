"""Agent run endpoints (Phase 7).

Router prefix /agent (mounted under /api by main.py):
  POST /run {task, provider?, model?, conversation_id?} -> {run_id} (async task)
  GET  /runs              list runs
  GET  /runs/{id}         one run incl. events[]
  POST /runs/{id}/stop    cancel task + emergency-stop pending approvals
Frontend polls run records; on_event appends {type, payload, ts}.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.agent.executor import ToolExecutor
from app.agent.memory import ConversationMemory
from app.agent.orchestrator import AgentOrchestrator
from app.security.approvals import get_permission_manager

router = APIRouter(prefix="/agent", tags=["agent"])

_runs: dict[str, dict] = {}
_tasks: dict[str, asyncio.Task] = {}


async def resolve_provider(request: Request, provider_name: str | None = None,
                           model: str | None = None):
    """(provider, name, model) — same resolution as api/screen.py."""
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
    try:
        from app.security.secret_store import get_secret
        secret = get_secret(name) if callable(get_secret) else None
        if secret:
            cfg["api_key"] = secret
    except Exception:
        pass
    return get_provider(name, cfg), name, (model or cfg.get("model") or "")


def _view(rec: dict) -> dict:
    return {k: v for k, v in rec.items() if k != "task"}


class RunBody(BaseModel):
    task: str
    provider: str | None = None
    model: str | None = None
    conversation_id: str | None = None


@router.post("/run")
async def run_agent(request: Request, body: RunBody) -> dict:
    run_id = uuid.uuid4().hex
    rec: dict[str, Any] = {
        "id": run_id, "status": "running", "task": body.task,
        "provider": body.provider or "", "model": body.model or "",
        "conversation_id": body.conversation_id,
        "events": [], "result": None, "error": None,
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    _runs[run_id] = rec

    async def _on_event(type_: str, payload: dict) -> None:
        rec["events"].append({
            "type": type_, "payload": payload,
            "ts": datetime.now(timezone.utc).isoformat()})

    async def _go() -> None:
        try:
            provider, name, model = await resolve_provider(request, body.provider, body.model)
            rec["provider"], rec["model"] = name, model
            repo = getattr(request.app.state, "repo", None)
            history = []
            if body.conversation_id and repo is not None:
                history = await ConversationMemory(repo).load(body.conversation_id)
            mcp_servers = []
            try:
                mcp_servers = (await repo.get_settings()).get("mcp_servers") or []
            except Exception:
                pass
            settings = getattr(request.app.state, "settings", None)
            ctx = {"mcp_servers": mcp_servers, "settings": settings,
                   "provider": provider, "model": model}
            orchestrator = AgentOrchestrator(
                get_permission_manager(), ToolExecutor(get_permission_manager(), ctx))
            result = await orchestrator.run(
                body.task, provider, model=model, on_event=_on_event,
                history=history, ctx=ctx)
            rec["result"] = result
            rec["status"] = "done"
        except asyncio.CancelledError:
            rec["status"] = "stopped"
            rec["error"] = "run cancelled"
            await _on_event("agent.error", {"detail": "run cancelled"})
            raise
        except Exception as exc:  # noqa: BLE001
            rec["status"] = "error"
            rec["error"] = str(exc)
            await _on_event("agent.error", {"detail": str(exc)})

    _tasks[run_id] = asyncio.create_task(_go())
    return {"run_id": run_id, "status": "running"}


@router.get("/runs")
async def list_runs() -> list[dict]:
    return [_view(r) for r in _runs.values()]


@router.get("/runs/{run_id}")
async def get_run(run_id: str) -> dict:
    rec = _runs.get(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="run not found")
    return _view(rec)


@router.post("/runs/{run_id}/stop")
async def stop_run(run_id: str) -> dict:
    rec = _runs.get(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="run not found")
    task = _tasks.get(run_id)
    if task is not None and not task.done():
        task.cancel()
    get_permission_manager().emergency_stop()
    rec["status"] = "stopped"
    return _view(rec)
