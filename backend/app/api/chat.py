"""WebSocket chat endpoint.

Protocol (envelopes defined in app/events.py):
  client -> server:
    {type: "chat.message", conversation_id?, payload: {content, provider?, model?}}
    {type: "chat.interrupt"}
    {type: "ping"}
  server -> client:
    system.hello        payload: {version, ollama: {reachable, detail, models}}
    chat.token          payload: {token}
    chat.completed      payload: {message_id, content}
    chat.error          payload: {detail}
    system.pong
    provider.connected / provider.disconnected

Language is preserved as-is: Bangla stays Bangla, English stays English.
No translation step is inserted before the LLM (spec §8).
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.events import ClientEvent, Event
from app.providers.base import ProviderError
from app.providers.registry import get_provider

router = APIRouter(tags=["chat"])

SYSTEM_PROMPT = (
    "You are BhaiAI, a helpful desktop assistant. Reply in the same "
    "language and script as the user (Bangla or English, or mixed)."
)


async def _send(ws: WebSocket, type_: str, payload: dict,
                conversation_id: str | None = None) -> None:
    await ws.send_json(Event(type=type_, payload=payload,
                             conversation_id=conversation_id).to_wire())


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    repo = ws.app.state.repo
    cfg_all = await repo.get_settings()
    provider_name = cfg_all.get("active_provider") or "ollama"
    providers_config = cfg_all.get("providers_config") or {}
    mine = providers_config.get(provider_name) or {}
    # Non-secret config (Phase 3): providers_config[active] wins; legacy
    # ollama_url/ollama_model remain the fallback for ollama.
    base_url = mine.get("base_url") or (cfg_all.get("ollama_url") if provider_name == "ollama" else "") or ""
    model = (mine.get("model")
             or (cfg_all.get("ollama_model") if provider_name == "ollama" else "")
             or ws.app.state.settings.ollama_model or "")
    # API key comes from the OS keyring only — never from SQLite.
    api_key = ""
    try:
        from app.security.secret_store import get_secret
        api_key = get_secret(provider_name) or ""
    except Exception:
        api_key = ""
    provider_cfg = {"base_url": base_url, "model": model, "api_key": api_key}

    # Handshake: report real provider reachability + discovered models.
    hello_ollama: dict = {"reachable": False, "detail": "", "models": []}
    try:
        provider = get_provider(provider_name, provider_cfg)
        conn = await provider.test_connection()
        hello_ollama["reachable"] = conn.ok
        hello_ollama["detail"] = conn.detail
        if conn.ok:
            hello_ollama["models"] = [m.id for m in await provider.list_models()]
            if not model and hello_ollama["models"]:
                model = hello_ollama["models"][0]
                provider_cfg["model"] = model
    except Exception as exc:  # never crash the socket on provider issues
        hello_ollama["detail"] = str(exc)

    await _send(ws, "system.hello", {
        "version": ws.app.state.settings.version,
        "active_provider": provider_name,
        "model": model,
        "ollama": hello_ollama,
    })
    await _send(ws, "provider.connected" if hello_ollama["reachable"]
                else "provider.disconnected",
                {"provider": provider_name, "detail": hello_ollama["detail"]})

    current_task: asyncio.Task | None = None

    async def run_chat(cid: str, content: str, history: list[dict]) -> None:
        messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history
        full = ""
        try:
            provider = get_provider(provider_name, provider_cfg)
            async for token in provider.chat(messages, model=model, stream=True):
                full += token
                await _send(ws, "chat.token", {"token": token}, cid)
        except ProviderError as exc:
            await _send(ws, "chat.error", {"detail": str(exc)}, cid)
            return
        except asyncio.CancelledError:
            await _send(ws, "chat.interrupted", {"partial": full}, cid)
            if full:
                await repo.add_message(cid, "assistant", full)
            raise
        msg = await repo.add_message(cid, "assistant", full)
        await _send(ws, "chat.completed",
                    {"message_id": msg.id, "content": full}, cid)

    try:
        while True:
            raw = await ws.receive_json()
            try:
                event = ClientEvent(**raw)
            except Exception as exc:
                await _send(ws, "chat.error", {"detail": f"bad event: {exc}"})
                continue

            if event.type == "ping":
                await _send(ws, "system.pong", {})
            elif event.type == "chat.interrupt":
                if current_task and not current_task.done():
                    current_task.cancel()
            elif event.type == "chat.message":
                content = (event.payload.get("content") or "").strip()
                if not content:
                    continue
                # Allow per-message model override from the UI.
                if event.payload.get("model"):
                    model = event.payload["model"]
                    provider_cfg["model"] = model
                cid = event.conversation_id
                if not cid:
                    conv = await repo.create_conversation(
                        title=content[:80], provider=provider_name, model=model)
                    cid = conv.id
                    await _send(ws, "chat.started", {"conversation_id": cid}, cid)
                await repo.add_message(cid, "user", content)
                prior = [
                    {"role": m.role, "content": m.content}
                    for m in await repo.list_messages(cid)
                    if m.role in ("user", "assistant")
                ]
                if current_task and not current_task.done():
                    current_task.cancel()
                current_task = asyncio.create_task(run_chat(cid, content, prior))
            else:
                await _send(ws, "chat.error",
                            {"detail": f"unknown event type: {event.type}"})
    except WebSocketDisconnect:
        if current_task and not current_task.done():
            current_task.cancel()
