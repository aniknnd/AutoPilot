"""Async repository over SQLAlchemy (SQLite via aiosqlite)."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings
from app.database.models import Base, ConversationRow, MessageRow, SettingRow


class Repository:
    def __init__(self) -> None:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.models_dir.mkdir(parents=True, exist_ok=True)
        self._engine = create_async_engine(settings.database_url, future=True)
        self._sessions = async_sessionmaker(self._engine, expire_on_commit=False)

    async def init(self) -> None:
        async with self._engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def close(self) -> None:
        await self._engine.dispose()

    # -- settings ---------------------------------------------------------
    async def get_settings(self) -> dict[str, Any]:
        async with self._sessions() as s:
            rows = (await s.execute(select(SettingRow))).scalars().all()
            return {r.key: json.loads(r.value) for r in rows}

    async def set_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        async with self._sessions() as s:
            for key, value in patch.items():
                row = await s.get(SettingRow, key)
                if row is None:
                    s.add(SettingRow(key=key, value=json.dumps(value)))
                else:
                    row.value = json.dumps(value)
            await s.commit()
        return await self.get_settings()

    # -- conversations ------------------------------------------------------
    async def create_conversation(self, title: str, provider: str = "",
                                    model: str = "") -> ConversationRow:
        async with self._sessions() as s:
            row = ConversationRow(title=title[:256], provider=provider, model=model)
            s.add(row)
            await s.commit()
            await s.refresh(row)
            return row

    async def list_conversations(self, limit: int = 50) -> list[ConversationRow]:
        async with self._sessions() as s:
            stmt = (select(ConversationRow)
                    .order_by(ConversationRow.updated_at.desc()).limit(limit))
            return list((await s.execute(stmt)).scalars().all())

    async def get_conversation(self, cid: str) -> ConversationRow | None:
        async with self._sessions() as s:
            return await s.get(ConversationRow, cid)

    async def delete_conversation(self, cid: str) -> bool:
        async with self._sessions() as s:
            res = await s.execute(
                delete(ConversationRow).where(ConversationRow.id == cid))
            await s.commit()
            return (res.rowcount or 0) > 0

    async def add_message(self, cid: str, role: str, content: str) -> MessageRow:
        async with self._sessions() as s:
            row = MessageRow(conversation_id=cid, role=role, content=content)
            s.add(row)
            conv = await s.get(ConversationRow, cid)
            if conv is not None:
                s.add(conv)  # bump updated_at via onupdate on flush
            await s.commit()
            await s.refresh(row)
            return row

    async def list_messages(self, cid: str) -> list[MessageRow]:
        async with self._sessions() as s:
            stmt = (select(MessageRow).where(MessageRow.conversation_id == cid)
                    .order_by(MessageRow.created_at))
            return list((await s.execute(stmt)).scalars().all())
