"""Ollama adapter — talks to a local or remote Ollama server.

No model is assumed to be installed; models are discovered via /api/tags.
Capability flags are reported conservatively (vision/tool-calling are
model-dependent and are not claimed blindly).

Phase 3 adds tool calling (``POST /api/chat`` with ``tools``) and vision
(image parts become the ``images`` field on the user message). Existing
chat/test behavior is unchanged.
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.providers.base import (
    ConnectionResult, LLMProvider, ModelInfo, ProviderCapabilities, ProviderError,
    ToolCall, content_images, content_parts, message_tool_calls, normalize_tool,
)


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, base_url: str, default_model: str = "",
                 timeout_s: float = 120.0,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(transport=transport)
        self.base_url = (base_url or "").rstrip("/")
        self.default_model = default_model
        self.timeout_s = timeout_s
        self.capabilities = ProviderCapabilities(
            streaming=True, vision=False, tool_calling=False)

    def _client(self, timeout_s: float | None = None) -> httpx.AsyncClient:  # type: ignore[override]
        return super()._client(self.base_url, timeout_s or self.timeout_s)

    @staticmethod
    def _translate_messages(messages: list[dict]) -> list[dict]:
        """OpenAI-style messages -> Ollama /api/chat messages.

        Image parts on a user message become ``images: [base64, ...]``;
        assistant tool calls become Ollama's ``tool_calls`` shape.
        """
        out: list[dict] = []
        for msg in messages:
            role = msg.get("role", "user")
            translated: dict[str, Any] = {"role": role}
            if role == "tool":
                translated["content"] = _text_of(msg.get("content"))
                if msg.get("name"):
                    translated["name"] = msg["name"]
                out.append(translated)
                continue
            translated["content"] = _text_of(msg.get("content"))
            images = [data for data, _mime in content_images(msg.get("content"))]
            if images:
                translated["images"] = images
            tool_calls = message_tool_calls(msg)
            if tool_calls:
                translated["tool_calls"] = [
                    {"function": {"name": tc["name"],
                                  "arguments": tc["arguments"]}}
                    for tc in tool_calls
                ]
            out.append(translated)
        return out

    @staticmethod
    def _translate_tools(tools: list[dict]) -> list[dict]:
        out: list[dict] = []
        for tool in tools or []:
            name, description, params = normalize_tool(tool)
            if not name:
                continue
            out.append({
                "type": "function",
                "function": {"name": name, "description": description,
                             "parameters": params},
            })
        return out

    async def test_connection(self) -> ConnectionResult:
        try:
            async with self._client(timeout_s=5.0) as c:
                r = await c.get("/api/version")
                r.raise_for_status()
                ver = r.json().get("version", "?")
                return ConnectionResult(True, f"Ollama {ver} reachable at {self.base_url}")
        except Exception as exc:  # network errors are expected when Ollama is off
            return ConnectionResult(
                False,
                f"Could not reach Ollama at {self.base_url}. "
                f"Start it with `ollama serve` or fix the URL in Settings. ({exc})")

    async def list_models(self) -> list[ModelInfo]:
        try:
            async with self._client(timeout_s=10.0) as c:
                r = await c.get("/api/tags")
                r.raise_for_status()
                models = r.json().get("models", [])
        except Exception as exc:
            raise ProviderError(f"Ollama model list failed: {exc}") from exc
        out: list[ModelInfo] = []
        for m in models:
            name = m.get("name", "")
            if not name:
                continue
            # Newer Ollama servers advertise per-model capabilities in
            # /api/tags; claim vision/tools only when actually listed.
            caps = m.get("capabilities") or []
            out.append(ModelInfo(
                id=name, name=name,
                capabilities=ProviderCapabilities(
                    streaming=True,
                    vision="vision" in caps,
                    tool_calling=("tools" in caps or "tool_calling" in caps),
                )))
        return out

    def _require_model(self, model: str) -> str:
        model = model or self.default_model
        if not model:
            raise ProviderError(
                "No Ollama model selected. Pick one in Settings "
                "(models are discovered from your Ollama server).")
        return model

    async def chat(self, messages: list[dict], model: str = "",
                   stream: bool = True) -> AsyncIterator[str]:
        model = self._require_model(model)
        payload = {"model": model, "messages": self._translate_messages(messages),
                   "stream": stream}
        try:
            async with self._client() as c:
                if stream:
                    async with c.stream("POST", "/api/chat", json=payload) as resp:
                        resp.raise_for_status()
                        async for line in resp.aiter_lines():
                            if not line.strip():
                                continue
                            try:
                                chunk = json.loads(line)
                            except json.JSONDecodeError:
                                continue
                            text = (chunk.get("message") or {}).get("content", "")
                            if text:
                                yield text
                            if chunk.get("done"):
                                break
                else:
                    r = await c.post("/api/chat", json=payload)
                    r.raise_for_status()
                    yield (r.json().get("message") or {}).get("content", "")
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(f"Ollama chat failed: {exc}") from exc

    async def chat_with_tools(self, messages: list[dict], tools: list[dict],
                              model: str = "") -> tuple[str | None, list[ToolCall]]:
        model = self._require_model(model)
        payload: dict[str, Any] = {
            "model": model,
            "messages": self._translate_messages(messages),
            "stream": False,
        }
        wire_tools = self._translate_tools(tools)
        if wire_tools:
            payload["tools"] = wire_tools
        try:
            async with self._client() as c:
                r = await c.post("/api/chat", json=payload)
                r.raise_for_status()
                data = r.json()
        except Exception as exc:
            raise ProviderError(f"Ollama tool chat failed: {exc}") from exc
        message = data.get("message") or {}
        text = message.get("content") or None
        calls: list[ToolCall] = []
        for i, raw in enumerate(message.get("tool_calls") or []):
            if not isinstance(raw, dict):
                continue
            fn = raw.get("function") if isinstance(raw.get("function"), dict) else raw
            name = str(fn.get("name") or raw.get("name") or "")
            args = fn.get("arguments", raw.get("arguments"))
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            calls.append(ToolCall(
                id=str(raw.get("id") or f"ollama-call-{i}"),
                name=name,
                arguments=args if isinstance(args, dict) else {},
            ))
        calls = [c for c in calls if c.name]
        return text, calls


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "".join(
        str(p.get("text") or "")
        for p in content_parts(content)
        if p.get("type") in ("text", "input_text", None)
    )
