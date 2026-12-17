"""WebSocket event envelope (spec §15).

Every backend -> frontend event carries: id, type, timestamp,
conversation_id (when applicable) and a structured payload.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


class Event(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    type: str
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc))
    conversation_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    def to_wire(self) -> dict[str, Any]:
        data = self.model_dump(mode="json")
        return data


class ClientEvent(BaseModel):
    """Event sent by the frontend."""
    id: str | None = None
    type: str
    conversation_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
