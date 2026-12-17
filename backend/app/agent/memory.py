"""Conversation memory helper (Phase 7): repo history -> provider messages."""
from __future__ import annotations


class ConversationMemory:
    def __init__(self, repo=None) -> None:
        self.repo = repo

    async def load(self, conversation_id: str, limit: int = 20) -> list[dict]:
        if not conversation_id or self.repo is None:
            return []
        try:
            rows = await self.repo.list_messages(conversation_id)
        except Exception:
            return []
        messages = [
            {"role": m.role, "content": m.content}
            for m in rows if getattr(m, "role", None) in ("user", "assistant")
        ]
        return messages[-int(limit):] if limit else messages

    @staticmethod
    def build_provider_messages(system_prompt: str, history: list[dict],
                                task: str = "") -> list[dict]:
        messages = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        if task:
            messages.append({"role": "user", "content": task})
        return messages
