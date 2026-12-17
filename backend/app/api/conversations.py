"""Conversation history REST endpoints (spec §12)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get("")
async def list_conversations(request: Request, limit: int = 50) -> list[dict]:
    rows = await request.app.state.repo.list_conversations(limit=limit)
    return [
        {"id": r.id, "title": r.title, "provider": r.provider, "model": r.model,
         "created_at": r.created_at.isoformat() if r.created_at else None,
         "updated_at": r.updated_at.isoformat() if r.updated_at else None}
        for r in rows
    ]


@router.get("/{cid}/messages")
async def list_messages(request: Request, cid: str) -> list[dict]:
    conv = await request.app.state.repo.get_conversation(cid)
    if conv is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    rows = await request.app.state.repo.list_messages(cid)
    return [
        {"id": r.id, "role": r.role, "content": r.content,
         "created_at": r.created_at.isoformat() if r.created_at else None}
        for r in rows
    ]


@router.delete("/{cid}")
async def delete_conversation(request: Request, cid: str) -> dict:
    ok = await request.app.state.repo.delete_conversation(cid)
    if not ok:
        raise HTTPException(status_code=404, detail="conversation not found")
    return {"deleted": cid}
