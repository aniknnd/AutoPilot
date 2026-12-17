"""Anthropic adapter — POST /v1/messages with SSE streaming + tool use."""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.providers.base import (
    ConnectionResult, LLMProvider, ModelInfo, ProviderCapabilities, ProviderError,
    ToolCall, content_images, content_parts, content_to_text,
    message_tool_calls, normalize_tool,
)

ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_BASE_URL = "https://api.anthropic.com/v1"


def _model_caps(model_id: str) -> ProviderCapabilities:
    mid = model_id.lower()
    modern = mid.startswith(("claude-3", "claude-sonnet", "claude-opus",
                             "claude-haiku"))
    return ProviderCapabilities(streaming=True, vision=modern,
                                tool_calling=modern)


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, api_key: str = "", default_model: str = "",
                 base_url: str = DEFAULT_BASE_URL, timeout_s: float = 120.0,
                 max_tokens: int = 4096,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(transport=transport)
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.api_key = api_key or ""
        self.default_model = default_model
        self.timeout_s = timeout_s
        self.max_tokens = max_tokens
        self.capabilities = ProviderCapabilities(
            streaming=True, vision=True, tool_calling=True)

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": ANTHROPIC_VERSION,
        }
        if self.api_key:
            headers["x-api-key"] = self.api_key
        return headers

    def _client(self, timeout_s: float | None = None) -> httpx.AsyncClient:
        return super()._client(self.base_url, timeout_s or self.timeout_s,
                               headers=self._headers())

    def _require(self, model: str) -> str:
        if not self.api_key:
            raise ProviderError(
                "No API key configured for provider 'anthropic'. "
                "Add one in Settings.")
        model = model or self.default_model
        if not model:
            raise ProviderError(
                "No model selected for provider 'anthropic'. "
                "Pick one in Settings.")
        return model

    # -- translation --------------------------------------------------------

    @staticmethod
    def _translate(messages: list[dict]) -> tuple[str, list[dict]]:
        system_parts: list[str] = []
        out: list[dict] = []
        for msg in messages:
            role = msg.get("role", "user")
            if role == "system":
                text = content_to_text(msg.get("content"))
                if text:
                    system_parts.append(text)
                continue
            if role == "tool":
                out.append({
                    "role": "user",
                    "content": [{
                        "type": "tool_result",
                        "tool_use_id": str(msg.get("tool_call_id") or ""),
                        "content": content_to_text(msg.get("content")),
                    }],
                })
                continue
            blocks: list[dict] = []
            for part in content_parts(msg.get("content")):
                ptype = part.get("type")
                if ptype == "image":
                    blocks.append({
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": part.get("mime") or part.get("mime_type")
                                           or part.get("media_type") or "image/png",
                            "data": part.get("data") or "",
                        },
                    })
                elif ptype in ("text", "input_text", None):
                    text = str(part.get("text") or "")
                    if text:
                        blocks.append({"type": "text", "text": text})
            for tc in message_tool_calls(msg):
                blocks.append({
                    "type": "tool_use",
                    "id": tc["id"] or f"toolu_{len(blocks)}",
                    "name": tc["name"],
                    "input": tc["arguments"],
                })
            if not blocks:
                blocks = [{"type": "text", "text": ""}]
            # Anthropic accepts a plain string for simple text-only turns.
            if len(blocks) == 1 and blocks[0]["type"] == "text":
                out.append({"role": role, "content": blocks[0]["text"]})
            else:
                out.append({"role": role, "content": blocks})
        return "\n\n".join(system_parts), out

    @staticmethod
    def _translate_tools(tools: list[dict]) -> list[dict]:
        out: list[dict] = []
        for tool in tools or []:
            name, description, params = normalize_tool(tool)
            if not name:
                continue
            out.append({"name": name, "description": description,
                        "input_schema": params})
        return out

    def _payload(self, messages: list[dict], model: str, stream: bool,
                 tools: list[dict] | None = None) -> dict[str, Any]:
        system, translated = self._translate(messages)
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": self.max_tokens,
            "messages": translated,
            "stream": stream,
        }
        if system:
            payload["system"] = system
        if tools:
            payload["tools"] = self._translate_tools(tools)
        return payload

    # -- interface ----------------------------------------------------------

    async def test_connection(self) -> ConnectionResult:
        if not self.api_key:
            return ConnectionResult(
                False, "No API key configured for provider 'anthropic'. "
                       "Add one in Settings.")
        try:
            async with self._client(timeout_s=10.0) as c:
                r = await c.get("/models", params={"limit": 1})
                r.raise_for_status()
            return ConnectionResult(
                True, f"Provider 'anthropic' reachable at {self.base_url}")
        except Exception as exc:
            return ConnectionResult(
                False, f"Could not reach provider 'anthropic' at "
                       f"{self.base_url}. ({exc})")

    async def list_models(self) -> list[ModelInfo]:
        if not self.api_key:
            raise ProviderError(
                "No API key configured for provider 'anthropic'. "
                "Add one in Settings.")
        try:
            async with self._client(timeout_s=15.0) as c:
                r = await c.get("/models", params={"limit": 100})
                r.raise_for_status()
                data = r.json().get("data", [])
        except Exception as exc:
            raise ProviderError(
                f"Model list failed for provider 'anthropic': {exc}") from exc
        models: list[ModelInfo] = []
        for m in data:
            mid = (m or {}).get("id", "")
            if mid:
                models.append(ModelInfo(
                    id=mid, name=(m or {}).get("display_name") or mid,
                    capabilities=_model_caps(mid)))
        return models

    async def chat(self, messages: list[dict], model: str = "",
                   stream: bool = True) -> AsyncIterator[str]:
        model = self._require(model)
        payload = self._payload(messages, model, stream)
        try:
            async with self._client() as c:
                if stream:
                    async with c.stream("POST", "/messages",
                                        json=payload) as resp:
                        resp.raise_for_status()
                        async for line in resp.aiter_lines():
                            text = _anthropic_delta_text(line)
                            if text:
                                yield text
                else:
                    r = await c.post("/messages", json=payload)
                    r.raise_for_status()
                    yield _anthropic_response_text(r.json())
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(f"Chat failed for provider 'anthropic': {exc}") from exc

    async def chat_with_tools(self, messages: list[dict], tools: list[dict],
                              model: str = "") -> tuple[str | None, list[ToolCall]]:
        model = self._require(model)
        payload = self._payload(messages, model, False, tools=tools)
        try:
            async with self._client() as c:
                r = await c.post("/messages", json=payload)
                r.raise_for_status()
                data = r.json()
        except Exception as exc:
            raise ProviderError(
                f"Tool chat failed for provider 'anthropic': {exc}") from exc
        texts: list[str] = []
        calls: list[ToolCall] = []
        for block in data.get("content") or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and block.get("text"):
                texts.append(str(block["text"]))
            elif block.get("type") == "tool_use":
                inp = block.get("input")
                calls.append(ToolCall(
                    id=str(block.get("id") or ""),
                    name=str(block.get("name") or ""),
                    arguments=inp if isinstance(inp, dict) else {},
                ))
        calls = [c for c in calls if c.name]
        text = "".join(texts) or None
        return text, calls


def _anthropic_delta_text(line: str) -> str:
    if not line or not line.startswith("data:"):
        return ""
    payload = line[len("data:"):].strip()
    if not payload or payload == "[DONE]":
        return ""
    try:
        event = json.loads(payload)
    except ValueError:
        return ""
    if event.get("type") != "content_block_delta":
        return ""
    delta = event.get("delta") or {}
    if delta.get("type") == "text_delta":
        return str(delta.get("text") or "")
    return ""


def _anthropic_response_text(data: dict) -> str:
    texts = [
        str(b.get("text") or "")
        for b in (data.get("content") or [])
        if isinstance(b, dict) and b.get("type") == "text"
    ]
    return "".join(texts)
